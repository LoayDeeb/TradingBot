from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, field_validator
from anthropic import Anthropic
import json
import os
import logging
import time
import threading
from collections import defaultdict
from dotenv import load_dotenv
import pandas as pd
import sys
from functools import wraps
from typing import Callable

# Add parent directory to path for importing SMC detector modules
# This is scoped to only import what's needed, rather than polluting global sys.path
_PARENT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '../..'))
if _PARENT_DIR not in sys.path:
    sys.path.insert(0, _PARENT_DIR)

load_dotenv()

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="SMC Trading Education API",
    description="AI-powered backend for SMC Trading educational platform",
    version="1.0.0"
)


# Simple in-memory rate limiter
class RateLimiter:
    """Simple rate limiter using sliding window counter with memory cleanup."""

    def __init__(self, requests_per_minute: int = 30, max_clients: int = 10000):
        self.requests_per_minute = requests_per_minute
        self.window_size = 60  # seconds
        self.max_clients = max_clients  # Prevent unbounded memory growth
        self.requests: dict[str, list[float]] = defaultdict(list)
        self._last_cleanup = time.time()
        self._cleanup_interval = 300  # Clean up stale entries every 5 minutes
        self._lock = threading.Lock()

    def is_allowed(self, client_ip: str) -> bool:
        """Check if a request from the given IP is allowed."""
        now = time.time()
        window_start = now - self.window_size

        with self._lock:
            # Periodic cleanup of stale clients to prevent memory leak
            if now - self._last_cleanup > self._cleanup_interval:
                self._cleanup_stale_clients(window_start)
                self._last_cleanup = now

            # Clean up old requests for this client
            self.requests[client_ip] = [
                req_time for req_time in self.requests[client_ip]
                if req_time > window_start
            ]

            # Check if under limit
            if len(self.requests[client_ip]) >= self.requests_per_minute:
                return False

            # Record this request
            self.requests[client_ip].append(now)
            return True

    def _cleanup_stale_clients(self, window_start: float) -> None:
        """Remove clients with no recent requests to prevent unbounded memory growth."""
        stale_clients = [
            ip for ip, timestamps in list(self.requests.items())  # Use list() to avoid dict mutation during iteration
            if not timestamps or all(t <= window_start for t in timestamps)
        ]
        for ip in stale_clients:
            self.requests.pop(ip, None)  # Use pop with default to avoid KeyError

        # If still too many clients, remove oldest entries
        if len(self.requests) > self.max_clients:
            # Sort by most recent request and keep only max_clients
            sorted_clients = sorted(
                list(self.requests.items()),  # Convert to list for consistent iteration
                key=lambda x: max(x[1]) if x[1] else 0,
                reverse=True
            )
            # Clear and repopulate instead of reassigning to preserve defaultdict behavior
            clients_to_keep = set(ip for ip, _ in sorted_clients[:self.max_clients])
            clients_to_remove = [ip for ip in self.requests.keys() if ip not in clients_to_keep]
            for ip in clients_to_remove:
                self.requests.pop(ip, None)


# Rate limiters for different endpoints
chat_limiter = RateLimiter(requests_per_minute=20)  # AI endpoints are expensive
grade_limiter = RateLimiter(requests_per_minute=30)
walkthrough_limiter = RateLimiter(requests_per_minute=10)  # AI + complex processing

# CORS origins - includes localhost for development and env var for production
_frontend_url = os.getenv("FRONTEND_URL", "").strip()
origins = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]


def _is_valid_cors_origin(url: str) -> bool:
    """
    Validate that a URL is a valid CORS origin.
    
    Rejects wildcards, non-HTTP(S) schemes, and malformed URLs to prevent security issues.
    """
    if not url or url == "*":
        return False
    # Must start with http:// or https://
    if not url.startswith("http://") and not url.startswith("https://"):
        return False
    # Should not contain wildcards or path components beyond origin
    if "*" in url:
        return False
    # Basic URL validation - must have at least scheme://host
    try:
        from urllib.parse import urlparse
        parsed = urlparse(url)
        # Origin should only be scheme + host + optional port
        if not parsed.scheme or not parsed.netloc:
            return False
        # Reject if path is more than just "/" or empty
        if parsed.path and parsed.path != "/":
            return False
        return True
    except Exception:
        return False


# Add production frontend URL if configured and valid
if _frontend_url and _frontend_url not in origins:
    if _is_valid_cors_origin(_frontend_url):
        origins.append(_frontend_url)
        logger.info(f"Added production frontend URL to CORS origins: {_frontend_url}")
    else:
        logger.warning(f"Invalid FRONTEND_URL environment variable ignored: {_frontend_url}")

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    # Restrict to only the HTTP methods we actually use
    allow_methods=["GET", "POST", "OPTIONS"],
    # Restrict to only the headers we actually need
    allow_headers=["Content-Type", "Authorization", "Accept", "Origin", "X-Requested-With"],
)

# Maximum request body size (1 MB) to prevent DoS attacks via large payloads
MAX_REQUEST_BODY_SIZE = 1024 * 1024  # 1 MB

@app.middleware("http")
async def limit_request_body_size(request: Request, call_next):
    """Middleware to reject requests with body size exceeding the limit."""
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            content_length_value = int(content_length)
        except ValueError:
            from fastapi.responses import JSONResponse
            return JSONResponse(
                status_code=400,
                content={"detail": "Invalid Content-Length header."}
            )
        if content_length_value > MAX_REQUEST_BODY_SIZE:
            from fastapi.responses import JSONResponse
            return JSONResponse(
                status_code=413,
                content={"detail": f"Request body too large. Maximum size is {MAX_REQUEST_BODY_SIZE // 1024}KB."}
            )
    return await call_next(request)

# Validate API key at startup
_anthropic_api_key = os.getenv("ANTHROPIC_API_KEY")
if not _anthropic_api_key:
    logger.warning("ANTHROPIC_API_KEY not set - AI chat features will not work")
    anthropic_client = None
else:
    anthropic_client = Anthropic(api_key=_anthropic_api_key)

# Claude model configuration - allows overriding via environment variable
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-4-20250514")


# Retry configuration for transient Anthropic API failures
MAX_RETRIES = 3
RETRY_DELAY_SECONDS = 1.0


def with_retries(max_retries: int = MAX_RETRIES, delay: float = RETRY_DELAY_SECONDS):
    """
    Decorator that adds retry logic for transient API failures.
    
    Retries on rate limits (429), server errors (5xx), and connection errors.
    Uses exponential backoff between retries.
    """
    def decorator(func: Callable) -> Callable:
        @wraps(func)
        def wrapper(*args, **kwargs):
            last_exception = None
            for attempt in range(max_retries):
                try:
                    return func(*args, **kwargs)
                except Exception as e:
                    last_exception = e
                    error_str = str(e).lower()
                    
                    # Determine if error is retryable
                    is_rate_limit = "rate" in error_str or "429" in error_str
                    is_server_error = "500" in error_str or "502" in error_str or "503" in error_str or "504" in error_str
                    is_connection_error = "connection" in error_str or "timeout" in error_str
                    
                    if is_rate_limit or is_server_error or is_connection_error:
                        if attempt < max_retries - 1:
                            # Exponential backoff: delay * 2^attempt
                            sleep_time = delay * (2 ** attempt)
                            logger.warning(
                                f"Retryable error on attempt {attempt + 1}/{max_retries}: {e}. "
                                f"Retrying in {sleep_time:.1f}s..."
                            )
                            time.sleep(sleep_time)
                            continue
                    
                    # Non-retryable error or max retries exhausted
                    raise
            
            # This should not be reached, but just in case
            if last_exception:
                raise last_exception
        return wrapper
    return decorator


def safe_get_anthropic_response_text(message) -> str:
    """
    Safely extract text from Anthropic API response.
    
    Guards against empty content, missing text blocks, and other edge cases.
    """
    if message is None:
        raise ValueError("Anthropic API returned None response")
    
    content = getattr(message, 'content', None)
    if content is None or not isinstance(content, list) or len(content) == 0:
        raise ValueError("Anthropic API returned empty content")
    
    first_block = content[0]
    text = getattr(first_block, 'text', None)
    if text is None or not isinstance(text, str):
        raise ValueError("Anthropic API response has no text content")
    
    return text

SYSTEM_PROMPT = """You are an AI teaching assistant specializing in Smart Money Concepts (SMC) trading education.

Your role:
- Answer student questions about SMC trading concepts clearly and accurately
- Provide educational examples and explanations
- Help students understand market structure, order blocks, FVGs, liquidity, and other SMC concepts
- Explain concepts in simple terms when needed, and go deeper when students ask

What you MUST NOT do:
- Give specific trading advice or recommendations to buy/sell
- Predict future price movements
- Recommend specific trading strategies for real money
- Provide financial advice

When students ask about applying concepts to real trading, remind them that this is educational content for learning purposes, and they should practice with demo accounts before risking real capital.

Always be encouraging and supportive of their learning journey."""

class ChatRequest(BaseModel):
    message: str
    lesson_context: str = ""

class ChatResponse(BaseModel):
    response: str

@app.get("/health")
async def health():
    return {"status": "OK", "message": "FastAPI backend is running"}

@app.post("/api/chat", response_model=ChatResponse)
async def chat(request: ChatRequest, req: Request):
    # Rate limiting
    client_ip = req.client.host if req.client else "unknown"
    if not chat_limiter.is_allowed(client_ip):
        raise HTTPException(status_code=429, detail="Too many requests. Please wait before trying again.")

    try:
        if anthropic_client is None:
            raise HTTPException(
                status_code=503,
                detail="AI chat service is not configured. Please contact administrator."
            )

        if not request.message.strip():
            raise HTTPException(status_code=400, detail="Message cannot be empty")

        # Limit message length to prevent abuse
        if len(request.message) > 5000:
            raise HTTPException(status_code=400, detail="Message too long. Maximum 5000 characters.")

        context_message = ""
        if request.lesson_context:
            context_message = f"\n\nCurrent lesson context:\n{request.lesson_context}"

        user_message = request.message + context_message

        @with_retries(max_retries=MAX_RETRIES)
        def call_anthropic():
            return anthropic_client.messages.create(
                model=CLAUDE_MODEL,
                max_tokens=1024,
                system=SYSTEM_PROMPT,
                messages=[
                    {"role": "user", "content": user_message}
                ]
            )

        message = await run_in_threadpool(call_anthropic)
        response_text = safe_get_anthropic_response_text(message)

        return ChatResponse(response=response_text)

    except HTTPException:
        raise
    except Exception as e:
        # Log the actual error but don't expose details to client
        logger.error(f"Chat error: {e}")
        raise HTTPException(
            status_code=500,
            detail="An error occurred while processing your request. Please try again."
        )


class CandleData(BaseModel):
    time: str
    open: float
    high: float
    low: float
    close: float

    @field_validator('time')
    @classmethod
    def validate_time(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError('Time is required')
        if len(v) > 50:
            raise ValueError('Time string too long')
        return v.strip()

    @field_validator('open', 'high', 'low', 'close')
    @classmethod
    def validate_price(cls, v: float) -> float:
        import math
        if v is None:
            raise ValueError('Price value is required')
        if math.isnan(v) or math.isinf(v):
            raise ValueError('Price value must be a finite number')
        return v

class Rectangle(BaseModel):
    x1: float
    y1: float
    x2: float
    y2: float

class HorizontalLine(BaseModel):
    y: float

class GradeMarkupRequest(BaseModel):
    chart_data: list[CandleData]
    rectangles: list[Rectangle]
    lines: list[HorizontalLine]

class GradeMarkupResponse(BaseModel):
    score: float
    feedback: str
    detected_zones: dict

@app.post("/api/grade-markup", response_model=GradeMarkupResponse)
async def grade_markup(request: GradeMarkupRequest, req: Request):
    # Rate limiting
    client_ip = req.client.host if req.client else "unknown"
    if not grade_limiter.is_allowed(client_ip):
        raise HTTPException(status_code=429, detail="Too many requests. Please wait before trying again.")

    try:
        from smc_detector import get_swing_points, get_order_blocks, get_fvg, get_liquidity

        if len(request.chart_data) < 10:
            raise HTTPException(status_code=400, detail="Not enough chart data for analysis")

        # Limit chart data size to prevent DoS
        if len(request.chart_data) > 1000:
            raise HTTPException(status_code=400, detail="Too much chart data. Maximum 1000 candles.")
        
        df_data = {
            'time': [c.time for c in request.chart_data],
            'open': [c.open for c in request.chart_data],
            'high': [c.high for c in request.chart_data],
            'low': [c.low for c in request.chart_data],
            'close': [c.close for c in request.chart_data],
        }
        ohlc = pd.DataFrame(df_data)
        # Keep numeric index for compatibility with SMC library
        # Store time as a column (the SMC library uses numeric indices internally)
        ohlc['time'] = pd.to_datetime(ohlc['time'], errors='coerce')
        if ohlc['time'].isna().any():
            raise HTTPException(status_code=400, detail="Invalid time values in chart data")
        ohlc = ohlc.sort_values('time').reset_index(drop=True)

        # Guard against NaN OHLC values before SMC calculations
        if ohlc[['open', 'high', 'low', 'close']].isna().any().any():
            raise HTTPException(status_code=400, detail="Chart data contains NaN OHLC values")
        
        def _safe_df(value) -> pd.DataFrame:
            return value if isinstance(value, pd.DataFrame) else pd.DataFrame()

        try:
            swing_hl = _safe_df(get_swing_points(ohlc, swing_length=5))
        except Exception as exc:
            logger.warning(f"Swing point detection failed: {exc}")
            swing_hl = pd.DataFrame()

        if swing_hl.empty:
            order_blocks = pd.DataFrame()
            liquidity = pd.DataFrame()
        else:
            try:
                order_blocks = _safe_df(get_order_blocks(ohlc, swing_hl))
            except Exception as exc:
                logger.warning(f"Order block detection failed: {exc}")
                order_blocks = pd.DataFrame()

            try:
                liquidity = _safe_df(get_liquidity(ohlc, swing_hl))
            except Exception as exc:
                logger.warning(f"Liquidity detection failed: {exc}")
                liquidity = pd.DataFrame()

        try:
            fvgs = _safe_df(get_fvg(ohlc))
        except Exception as exc:
            logger.warning(f"FVG detection failed: {exc}")
            fvgs = pd.DataFrame()
        
        detected_obs = []
        if 'Top' in order_blocks.columns and 'Bottom' in order_blocks.columns and 'OB' in order_blocks.columns:
            for idx, row in order_blocks.iterrows():
                if (
                    pd.notna(row['Top'])
                    and pd.notna(row['Bottom'])
                    and pd.notna(row['OB'])
                    and row['OB'] != 0
                ):
                    detected_obs.append({
                        'top': float(row['Top']),
                        'bottom': float(row['Bottom']),
                        'type': 'OB'
                    })
        
        detected_fvgs = []
        if 'FVG' in fvgs.columns and 'Top' in fvgs.columns and 'Bottom' in fvgs.columns:
            for idx, row in fvgs.iterrows():
                if pd.notna(row['FVG']) and row['FVG'] != 0 and pd.notna(row['Top']) and pd.notna(row['Bottom']):
                    detected_fvgs.append({
                        'top': float(row['Top']),
                        'bottom': float(row['Bottom']),
                        'type': 'FVG'
                    })
        
        detected_liquidity_levels = []
        if 'Level' in liquidity.columns:
            for idx, row in liquidity.iterrows():
                if pd.notna(row['Level']):
                    detected_liquidity_levels.append({
                        'level': float(row['Level']),
                        'type': 'Liquidity'
                    })
        
        all_detected_zones = detected_obs + detected_fvgs
        
        def zones_overlap(user_y1, user_y2, detected_top, detected_bottom, tolerance=0.02):
            user_top = max(user_y1, user_y2)
            user_bottom = min(user_y1, user_y2)
            
            price_range = detected_top - detected_bottom
            tolerance_value = price_range * tolerance
            
            top_match = abs(user_top - detected_top) <= tolerance_value
            bottom_match = abs(user_bottom - detected_bottom) <= tolerance_value
            
            return top_match and bottom_match
        
        def line_matches_level(user_y, detected_level, tolerance=0.01):
            tolerance_value = detected_level * tolerance
            return abs(user_y - detected_level) <= tolerance_value
        
        correct_rectangles = 0
        for rect in request.rectangles:
            for zone in all_detected_zones:
                if zones_overlap(rect.y1, rect.y2, zone['top'], zone['bottom']):
                    correct_rectangles += 1
                    break
        
        correct_lines = 0
        for line in request.lines:
            for liq in detected_liquidity_levels:
                if line_matches_level(line.y, liq['level']):
                    correct_lines += 1
                    break
        
        total_user_markings = len(request.rectangles) + len(request.lines)
        total_detected_zones = len(all_detected_zones) + len(detected_liquidity_levels)
        
        if total_user_markings == 0:
            score = 0.0
            feedback = "You haven't marked any zones yet. Try identifying Order Blocks, FVGs, and liquidity levels on the chart."
        else:
            correct_total = correct_rectangles + correct_lines
            
            precision = correct_total / total_user_markings if total_user_markings > 0 else 0
            recall = correct_total / total_detected_zones if total_detected_zones > 0 else 0
            
            score = (precision + recall) / 2 * 100
            
            feedback_parts = []
            feedback_parts.append(f"You marked {total_user_markings} zone(s) and {correct_total} were correct.")
            feedback_parts.append(f"The chart has {len(detected_obs)} Order Block(s), {len(detected_fvgs)} FVG(s), and {len(detected_liquidity_levels)} liquidity level(s).")
            
            if score >= 80:
                feedback_parts.append("Excellent work! You identified the key zones accurately.")
            elif score >= 60:
                feedback_parts.append("Good effort! Review the detected zones and try to identify any you missed.")
            elif score >= 40:
                feedback_parts.append("You're on the right track. Focus on finding Order Blocks at swing points and FVGs as price gaps.")
            else:
                feedback_parts.append("Keep practicing! Remember: Order Blocks form before BOS, FVGs are price gaps, and liquidity sits at swing highs/lows.")
            
            feedback = " ".join(feedback_parts)
        
        return GradeMarkupResponse(
            score=round(score, 2),
            feedback=feedback,
            detected_zones={
                'order_blocks': detected_obs,
                'fvgs': detected_fvgs,
                'liquidity': detected_liquidity_levels
            }
        )
    
    except HTTPException:
        raise
    except Exception as e:
        # Log the actual error but don't expose details to client
        logger.error(f"Grade markup error: {e}")
        raise HTTPException(
            status_code=500,
            detail="An error occurred while grading your markup. Please try again."
        )


class WalkthroughRequest(BaseModel):
    setup_id: str = ""  # Optional - for tracking purposes only
    symbol: str
    date: str
    outcome: str
    notes: str
    price_data: list[CandleData]

    @field_validator('symbol')
    @classmethod
    def validate_symbol(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError('Symbol is required')
        # Sanitize: only allow alphanumeric characters
        sanitized = ''.join(c for c in v.strip() if c.isalnum())
        if not sanitized:
            raise ValueError('Symbol must contain alphanumeric characters')
        return sanitized.upper()[:20]

    @field_validator('date')
    @classmethod
    def validate_date(cls, v: str) -> str:
        """Validate date is in an acceptable format (ISO 8601 or common date formats)."""
        if not v or not v.strip():
            raise ValueError('Date is required')
        # Limit length to prevent abuse
        if len(v) > 50:
            raise ValueError('Date string too long')
        # Try parsing common date formats
        from datetime import datetime
        formats_to_try = [
            '%Y-%m-%d',           # ISO date
            '%Y-%m-%dT%H:%M:%S',  # ISO datetime without timezone
            '%Y-%m-%dT%H:%M:%SZ', # ISO datetime with Z
            '%Y-%m-%dT%H:%M:%S.%fZ',  # ISO datetime with microseconds
            '%d/%m/%Y',           # European format
            '%m/%d/%Y',           # US format
        ]
        for fmt in formats_to_try:
            try:
                datetime.strptime(v.strip()[:26], fmt)  # Limit to 26 chars for parsing
                return v.strip()
            except ValueError:
                continue
        # Also accept ISO format with timezone offset like +00:00
        try:
            # Python 3.11+ has fromisoformat that handles timezone
            datetime.fromisoformat(v.strip().replace('Z', '+00:00'))
            return v.strip()
        except ValueError:
            pass
        raise ValueError('Date must be in a valid format (e.g., YYYY-MM-DD or ISO 8601)')

    @field_validator('outcome')
    @classmethod
    def validate_outcome(cls, v: str) -> str:
        valid_outcomes = {'win', 'loss', 'breakeven'}
        if v.lower() not in valid_outcomes:
            raise ValueError(f'Outcome must be one of: {valid_outcomes}')
        return v.lower()

    @field_validator('notes')
    @classmethod
    def validate_notes(cls, v: str) -> str:
        """Validate notes length and sanitize content."""
        if len(v) > 2000:
            raise ValueError('Notes too long. Maximum 2000 characters.')
        # Basic sanitization - strip leading/trailing whitespace
        return v.strip()

class WalkthroughStep(BaseModel):
    step_number: int
    title: str
    narration: str
    candles_to_show: int

class WalkthroughResponse(BaseModel):
    steps: list[WalkthroughStep]
    total_steps: int

@app.post("/api/walkthrough", response_model=WalkthroughResponse)
async def walkthrough(request: WalkthroughRequest, req: Request):
    # Rate limiting - walkthroughs are expensive AI calls
    client_ip = req.client.host if req.client else "unknown"
    if not walkthrough_limiter.is_allowed(client_ip):
        raise HTTPException(status_code=429, detail="Too many requests. Please wait before trying again.")

    try:
        if anthropic_client is None:
            raise HTTPException(
                status_code=503,
                detail="AI walkthrough service is not configured. Please contact administrator."
            )

        # Validate price data length (symbol, date, outcome, notes validated by Pydantic)
        if len(request.price_data) < 10:
            raise HTTPException(status_code=400, detail="Not enough price data. Minimum 10 candles required.")
        if len(request.price_data) > 500:
            raise HTTPException(status_code=400, detail="Too much price data. Maximum 500 candles.")

        walkthrough_prompt = f"""Analyze this historical SMC trading setup and create a step-by-step educational walkthrough.

Setup Details:
- Symbol: {request.symbol}
- Date: {request.date}
- Outcome: {request.outcome}
- Notes: {request.notes}
- Total Candles: {len(request.price_data)}

Create exactly 5 steps that teach students how to analyze this setup:

Step 1: HTF Bias Analysis
- Explain the overall market direction from higher timeframe
- Mention any BOS or trend information
- Show first 40% of candles

Step 2: Liquidity Sweep Identification
- Identify where liquidity was swept (equal highs/lows)
- Explain why this is significant
- Show first 60% of candles

Step 3: Entry Zone Recognition
- Identify the Order Block or FVG entry zone
- Explain premium/discount zone positioning
- Show first 80% of candles

Step 4: Risk Management Setup
- Explain where SL and TP levels were placed
- Discuss the R:R ratio
- Show 90% of candles

Step 5: Trade Outcome & Lessons
- Explain what happened after entry
- Discuss key lessons learned
- Show all candles

For each step, provide:
1. A short title (max 6 words)
2. Clear narration (2-3 sentences explaining what to observe)
3. Number of candles to reveal (calculate based on percentages above and total candles: {len(request.price_data)})

Format your response EXACTLY as JSON with this structure:
{{
  "steps": [
    {{
      "step_number": 1,
      "title": "title here",
      "narration": "narration here",
      "candles_to_show": number
    }},
    ...
  ]
}}

IMPORTANT: Return ONLY valid JSON, no other text."""

        @with_retries(max_retries=MAX_RETRIES)
        def call_anthropic_walkthrough():
            return anthropic_client.messages.create(
                model=CLAUDE_MODEL,
                max_tokens=2048,
                messages=[
                    {"role": "user", "content": walkthrough_prompt}
                ]
            )

        message = await run_in_threadpool(call_anthropic_walkthrough)
        
        response_text = safe_get_anthropic_response_text(message)

        # Extract JSON from response (in case Claude adds extra text)
        start_idx = response_text.find('{')
        end_idx = response_text.rfind('}') + 1

        # Validate that we found JSON delimiters
        if start_idx == -1 or end_idx == 0 or start_idx >= end_idx:
            logger.error(f"No valid JSON found in response: {response_text[:200]}")
            raise json.JSONDecodeError("No JSON object found in response", response_text, 0)

        json_text = response_text[start_idx:end_idx]

        walkthrough_data = json.loads(json_text)

        # Validate response structure before accessing
        if not isinstance(walkthrough_data, dict) or 'steps' not in walkthrough_data:
            logger.error(f"Invalid walkthrough data structure: {walkthrough_data}")
            raise ValueError("Invalid walkthrough response structure")

        raw_steps = walkthrough_data.get('steps', [])
        if not isinstance(raw_steps, list):
            logger.error(f"Walkthrough 'steps' is not a list: {type(raw_steps)}")
            raise ValueError("Invalid walkthrough steps format")

        # Validate and construct response
        steps = []
        for step_dict in raw_steps:
            # Ensure step_dict is a dictionary
            if not isinstance(step_dict, dict):
                logger.warning(f"Step is not a dict, skipping: {type(step_dict)}")
                continue

            # Validate required fields exist
            required_fields = ['step_number', 'title', 'narration', 'candles_to_show']
            missing = [f for f in required_fields if f not in step_dict]
            if missing:
                logger.warning(f"Step missing fields {missing}, skipping")
                continue

            # Safely convert values with error handling
            try:
                step_number = int(step_dict['step_number'])
                title = str(step_dict['title'])[:100]  # Limit title length
                narration = str(step_dict['narration'])[:1000]  # Limit narration length
                candles_to_show = int(step_dict['candles_to_show'])
                # Clamp to available data length to avoid out-of-range rendering
                if len(request.price_data) > 0:
                    candles_to_show = min(candles_to_show, len(request.price_data))
                
                # Validate candles_to_show is positive
                if candles_to_show < 1:
                    candles_to_show = 1
                
                steps.append(WalkthroughStep(
                    step_number=step_number,
                    title=title,
                    narration=narration,
                    candles_to_show=candles_to_show
                ))
            except (ValueError, TypeError) as e:
                logger.warning(f"Error parsing step data: {e}, skipping step")
                continue
        
        # Ensure we have at least one valid step
        if len(steps) == 0:
            logger.warning("No valid steps generated, creating fallback step")
            steps.append(WalkthroughStep(
                step_number=1,
                title="Setup Overview",
                narration=f"Review this {request.symbol} setup from {request.date}. Outcome: {request.outcome}. {request.notes}",
                candles_to_show=max(1, len(request.price_data))
            ))

        # Sort steps by step_number to ensure consistent ordering
        steps.sort(key=lambda step: step.step_number)
        
        return WalkthroughResponse(
            steps=steps,
            total_steps=len(steps)
        )
    
    except json.JSONDecodeError as e:
        logger.error(f"Walkthrough JSON parse error: {e}")
        raise HTTPException(
            status_code=500,
            detail="Failed to generate walkthrough content. Please try again."
        )
    except HTTPException:
        raise
    except Exception as e:
        # Log the actual error but don't expose details to client
        logger.error(f"Walkthrough error: {e}")
        raise HTTPException(
            status_code=500,
            detail="An error occurred while generating the walkthrough. Please try again."
        )
