# Product Requirements Document: SMC Trading System

| Field | Value |
|-------|-------|
| **Version** | 1.0 |
| **Date** | January 9, 2026 |
| **Author** | Loay |
| **Status** | Draft |

---

## 1. Introduction

This PRD outlines the requirements for building an SMC (Smart Money Concepts) Trading System consisting of two main components: an automated signals bot that detects trading opportunities using SMC methodology, and an educational platform that teaches users how to trade using these concepts.

The system targets precious metals (XAU/USD, XAG/USD) and US indices (US30, US100, US500), leveraging MetaTrader 5 for price data and Telegram for signal delivery. The educational platform will provide interactive learning through AI-powered explanations, video content, quizzes, and real-time chart practice.

---

## 2. Objective

Build a comprehensive SMC trading ecosystem that:

1. **Signals Bot**: Automatically detects high-probability SMC setups across multiple timeframes and instruments, delivering actionable signals via Telegram with proper risk management calculations.

2. **Educational Platform**: Provides an interactive educational platform that teaches SMC methodology through AI tutoring, practical exercises, and real-time market analysis.

---

## 3. Success Metrics

| Metric | Target | Measurement |
|--------|--------|-------------|
| Signal Win Rate | >55% | Backtested + Live tracking |
| Average Risk:Reward | >1:2 | Per-signal calculation |
| Signal Delivery Latency | <30 seconds | Detection to Telegram |
| User Learning Completion | >70% | Course completion rate |
| Quiz Pass Rate | >80% | After lesson completion |

---

## 4. User Stories

### 4.1 Signals Bot User Stories

- **As a trader**, I want to receive automated SMC signals on my phone, so that I never miss high-probability setups even when I'm away from charts.

- **As a trader**, I want signals with clear entry zones, stop loss, and take profit levels, so that I can execute trades without second-guessing.

- **As a trader**, I want position sizing calculated based on my account balance, so that I maintain consistent risk per trade.

- **As a trader**, I want to choose between swing, intraday, or scalping modes, so that signals match my trading style and schedule.

- **As a trader**, I want to see a confluence score explaining why a signal was generated, so that I understand the setup's strength.

- **As a trader**, I want chart screenshots with marked zones (Order Blocks, FVGs, liquidity levels), so that I can visually verify the setup.

### 4.2 Educational Platform User Stories

- **As a learner**, I want structured lessons that take me from zero to proficient in SMC, so that I can learn the methodology systematically.

- **As a learner**, I want to ask the AI teacher questions about any SMC concept, so that I can clarify doubts immediately.

- **As a learner**, I want interactive quizzes after each lesson, so that I can test my understanding before moving forward.

- **As a learner**, I want to practice marking zones on historical charts and get AI feedback, so that I develop pattern recognition skills.

- **As a learner**, I want the AI to walk me through real historical setups step-by-step, so that I see how concepts apply in practice.

- **As a learner**, I want embedded YouTube videos explaining concepts visually, so that I can learn through multiple formats.

---

## 5. Functional Requirements

### 5.1 Phase 1: SMC Signals Bot

#### 5.1.1 MT5 Integration

1. The system must connect to MetaTrader 5 using the official Python API
2. The system must support the following symbols: XAUUSD, XAGUSD, US30, US100, US500
3. The system must fetch OHLCV data for multiple timeframes: M5, M15, H1, H4, D1
4. The system must handle connection failures gracefully with automatic reconnection
5. The system must retrieve current account balance for position sizing calculations

#### 5.1.2 SMC Pattern Detection

1. The system must detect Swing Highs and Swing Lows using configurable lookback periods
2. The system must identify Break of Structure (BOS) when price closes beyond swing points
3. The system must identify Change of Character (CHoCH) when trend direction reverses
4. The system must detect Fair Value Gaps (FVG) using the 3-candle imbalance pattern
5. The system must identify Order Blocks as the last opposing candle before impulsive moves
6. The system must detect Liquidity pools (equal highs/lows within defined range)
7. The system must track FVG and OB mitigation (when price returns to these zones)
8. The system must calculate Premium/Discount zones using 50% equilibrium of dealing range

#### 5.1.3 Multi-Timeframe Analysis

The system must support three trading modes with corresponding timeframe combinations:

| Mode | HTF (Bias) | MTF (Structure) | LTF (Entry) |
|------|------------|-----------------|-------------|
| Swing | Daily | H4 | H1 |
| Intraday | H4 | H1 | M15 |
| Scalping | H1 | M15 | M5 |

1. HTF determines overall bias (bullish/bearish based on market structure)
2. MTF confirms structure alignment and identifies Points of Interest (POI)
3. LTF provides precise entry triggers (BOS/CHoCH confirmation at POI)

#### 5.1.4 Signal Generation Logic

A valid signal requires the following confluence factors (scored 0-5):

| Factor | Points | Condition |
|--------|--------|-----------|
| HTF Bias Alignment | +1 | Trade direction matches HTF structure |
| Liquidity Sweep | +1 | Recent sweep of equal highs/lows |
| BOS/CHoCH Confirmation | +1 | Structure break on LTF in trade direction |
| Order Block at Entry | +1 | Price at valid OB in discount/premium |
| FVG Confluence | +1 | OB overlaps with unmitigated FVG |

1. Minimum confluence score of 3/5 required to generate a signal
2. Signals must only trigger when price enters the POI zone (not in advance)
3. System must prevent duplicate signals for the same setup within 4 hours

#### 5.1.5 Risk Management Calculations

1. **Stop Loss**: Placed beyond the Order Block (for longs: below OB low, for shorts: above OB high)
2. **Take Profit 1 (TP1)**: Previous swing high/low (1:1 to 1:2 RR target)
3. **Take Profit 2 (TP2)**: Next liquidity pool or opposing Order Block (2:1+ RR)
4. **Position Size Formula**: `(Account Balance × Risk%) / (Entry - Stop Loss) / Pip Value`
5. **Default risk per trade**: 1% of account balance (configurable 0.5% - 2%)
6. **Minimum Risk:Reward ratio**: 1:2 (signals below this threshold are filtered out)

#### 5.1.6 Chart Generation

1. Generate candlestick chart showing last 100 candles on LTF
2. Mark Order Blocks as filled rectangles (blue for bullish, red for bearish)
3. Mark Fair Value Gaps as semi-transparent zones (green for bullish, orange for bearish)
4. Draw horizontal lines for liquidity levels (equal highs/lows)
5. Mark Entry, Stop Loss, and Take Profit levels with labeled lines
6. Include BOS/CHoCH labels at structure break points
7. Save charts as PNG images (1200x800 resolution minimum)

#### 5.1.7 Telegram Integration

1. Create Telegram bot using python-telegram-bot library
2. Send signals as formatted messages with chart image attachment
3. Support commands: `/start`, `/status`, `/setmode`, `/setrisk`, `/balance`, `/history`
4. Allow users to acknowledge signals with reaction buttons
5. Send daily summary of signals generated and their outcomes (if trackable)

---

### 5.2 Phase 2: Educational Platform

#### 5.2.1 Lesson Content System

1. Structure lessons in modules: Fundamentals → Market Structure → Advanced Concepts → Live Practice
2. Each lesson includes: written explanation, chart examples, video (YouTube embed), quiz
3. Track user progress through lessons with completion percentage
4. Lock advanced lessons until prerequisites are completed with passing quiz score

**Curriculum Structure:**

| Module | Topics |
|--------|--------|
| 1. Fundamentals | What is SMC, Institutional vs Retail, Reading Candlesticks, Timeframes |
| 2. Market Structure | Swing Highs/Lows, Trends, BOS, CHoCH, Premium/Discount Zones |
| 3. Key Concepts | Order Blocks, Fair Value Gaps, Liquidity, Inducement, Mitigation |
| 4. Entry Models | Multi-TF Analysis, Entry Triggers, SL/TP Placement, Risk Management |
| 5. Live Practice | Chart Markup Exercises, Historical Replay, Signal Analysis |

#### 5.2.2 AI Teacher (Chatbot)

1. Integrate LLM (Claude API) for conversational explanations
2. AI must answer questions about any SMC concept with examples
3. AI must be context-aware of user's current lesson and progress
4. AI must provide encouragement and correct misconceptions gently
5. AI must refuse to give direct trading advice or guarantees

#### 5.2.3 Interactive Quizzes

1. Multiple choice questions for concept verification
2. Chart-based questions: "Identify the Order Block in this chart"
3. Scenario questions: "Given this setup, where would you place SL?"
4. Minimum 80% score required to pass and unlock next lesson
5. Show explanations for wrong answers to reinforce learning

#### 5.2.4 Chart Practice Simulator

1. Load historical price data for practice sessions
2. Allow users to draw/mark zones on charts (OB, FVG, liquidity)
3. AI grades user markings against system-detected zones
4. Provide feedback: "Good OB identification, but the FVG extends further"
5. Replay mode: step through candles one-by-one to practice real-time analysis

#### 5.2.5 Historical Setup Walkthrough

1. Curate library of 50+ historical setups with documented outcomes
2. AI walks through each setup step-by-step with narration
3. Show: HTF bias → liquidity sweep → entry trigger → outcome
4. Include both winning and losing setups to teach proper expectations

---

## 6. Input/Output Specifications

### 6.1 Signals Bot I/O

**Inputs:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| symbol | String | Yes | Trading symbol (e.g., 'XAUUSD') |
| trading_mode | Enum | Yes | 'swing', 'intraday', or 'scalping' |
| account_balance | Float | Yes | Current account balance in USD |
| risk_percent | Float | No | Risk per trade (default: 1.0, range: 0.5-2.0) |
| min_rr_ratio | Float | No | Minimum risk:reward (default: 2.0) |
| min_confluence | Integer | No | Minimum confluence score (default: 3, range: 1-5) |

**Output (Signal Message):**

| Field | Type | Example |
|-------|------|---------|
| signal_type | String | 'BUY' or 'SELL' |
| symbol | String | 'XAUUSD' |
| entry_zone | Object | {low: 2340.50, high: 2342.00} |
| stop_loss | Float | 2335.00 |
| take_profit_1 | Float | 2355.00 |
| take_profit_2 | Float | 2370.00 |
| risk_reward | String | '1:2.5' |
| position_size | Float | 0.15 (lots) |
| confluence_score | String | '4/5' |
| confluence_factors | Array | ['HTF Bullish', 'Liquidity Swept', 'BOS Confirmed', 'OB Entry'] |
| chart_image | Binary | PNG image with marked zones |
| timestamp | DateTime | '2026-01-09T14:30:00Z' |

---

## 7. Test Cases

### 7.1 Signals Bot Test Cases

| ID | Description | Expected Result |
|----|-------------|-----------------|
| TC-001 | Valid bullish setup with 4/5 confluence | BUY signal generated with entry at OB, SL below OB, TP at liquidity |
| TC-002 | Setup with only 2/5 confluence | No signal generated (below minimum threshold) |
| TC-003 | Setup with R:R below 1:2 | Signal filtered out despite high confluence |
| TC-004 | Duplicate signal within 4 hours | Second signal suppressed to prevent spam |
| TC-005 | MT5 connection failure | System retries 3 times, then sends error alert to Telegram |
| TC-006 | Position size with $1000 balance, 1% risk | Correct lot size calculated based on SL distance |
| TC-007 | FVG detection on 3-candle pattern | Gap correctly identified between candle 1 high and candle 3 low |
| TC-008 | Order Block identification | Last bearish candle before bullish impulse marked as bullish OB |
| TC-009 | BOS detection | Structure break confirmed only on candle CLOSE beyond swing point |
| TC-010 | Multi-timeframe alignment check | Signal only when HTF, MTF, and LTF all confirm direction |
| TC-011 | Chart generation with all markings | PNG includes OB, FVG, liquidity, entry/SL/TP lines, BOS labels |
| TC-012 | Telegram message delivery | Formatted message + chart delivered within 30 seconds of detection |

### 7.2 Educational Platform Test Cases

| ID | Description | Expected Result |
|----|-------------|-----------------|
| TC-013 | User asks AI "What is an Order Block?" | AI provides clear explanation with chart example reference |
| TC-014 | Quiz score below 80% | User cannot proceed to next lesson, shown explanations for wrong answers |
| TC-015 | User marks OB correctly on practice chart | AI grades as correct with positive feedback |
| TC-016 | User marks OB in wrong location | AI shows correct location and explains the difference |
| TC-017 | User requests historical setup walkthrough | AI narrates through setup with step-by-step chart progression |
| TC-018 | YouTube video embed in lesson | Video plays inline without leaving platform |
| TC-019 | Progress tracking across sessions | User returns and continues from last completed lesson |
| TC-020 | User asks for trading advice | AI declines politely, offers to explain concepts instead |

---

## 8. Technical Architecture

### 8.1 Signals Bot Architecture

**Technology Stack:**

- **Language**: Python 3.11+
- **Price Data**: MetaTrader5 Python API
- **SMC Detection**: smartmoneyconcepts package + custom extensions
- **Charting**: mplfinance + matplotlib
- **Telegram**: python-telegram-bot
- **Scheduler**: APScheduler
- **Database**: SQLite (signal history, performance tracking)

### 8.2 Educational Platform Architecture

**Technology Stack:**

- **Frontend**: Next.js 14+ with TypeScript
- **Backend**: Python FastAPI
- **AI Teacher**: Claude API (Anthropic)
- **Chart Component**: Lightweight Charts (TradingView) or custom canvas
- **Database**: PostgreSQL (users, progress, quiz results)
- **Video**: YouTube iframe embeds
- **Authentication**: NextAuth.js

---

## 9. Technical Constraints (MANDATORY)

> ⚠️ **IMPORTANT**: The following technical constraints are MANDATORY and must be followed during implementation. AI coding assistants must use the specified libraries and function signatures exactly as documented.

### 9.1 Required Package: smartmoneyconcepts

- **GitHub**: https://github.com/joshyattridge/smart-money-concepts
- **PyPI**: `pip install smartmoneyconcepts`
- **Version**: 0.0.26 or later

This package **MUST** be used for all SMC pattern detection. **Do NOT** implement custom detection logic for any of the following patterns.

#### 9.1.1 Function Signatures (Use Exactly)

**Import:**
```python
from smartmoneyconcepts import smc
```

**Data Format Requirement:**
OHLC DataFrame must have lowercase column names: `['open', 'high', 'low', 'close', 'volume']`

| Function | Returns |
|----------|---------|
| `smc.swing_highs_lows(ohlc, swing_length=50)` | HighLow (1=high, -1=low), Level |
| `smc.fvg(ohlc, join_consecutive=False)` | FVG (1=bullish, -1=bearish), Top, Bottom, MitigatedIndex |
| `smc.bos_choch(ohlc, swing_highs_lows, close_break=True)` | BOS (1/-1), CHOCH (1/-1), Level, BrokenIndex |
| `smc.ob(ohlc, swing_highs_lows, close_mitigation=False)` | OB (1=bullish, -1=bearish), Top, Bottom, OBVolume, Percentage |
| `smc.liquidity(ohlc, swing_highs_lows, range_percent=0.01)` | Liquidity (1/-1), Level, End, Swept |
| `smc.previous_high_low(ohlc, time_frame='1D')` | PreviousHigh, PreviousLow, BrokenHigh, BrokenLow |
| `smc.sessions(ohlc, session, start_time, end_time, time_zone='UTC')` | Active (1/0), High, Low |
| `smc.retracements(ohlc, swing_highs_lows)` | Direction (1/-1), CurrentRetracement%, DeepestRetracement% |

#### 9.1.2 Usage Pattern (Follow This Exactly)

```python
# Step 1: Always calculate swing_highs_lows FIRST
swing_hl = smc.swing_highs_lows(ohlc, swing_length=10)

# Step 2: Pass swing_hl to dependent functions
bos_choch = smc.bos_choch(ohlc, swing_hl, close_break=True)
order_blocks = smc.ob(ohlc, swing_hl)
liquidity = smc.liquidity(ohlc, swing_hl)

# Step 3: FVG does NOT need swing_hl
fvg = smc.fvg(ohlc, join_consecutive=True)
```

#### 9.1.3 What Requires Custom Code

The following logic is **NOT** provided by the package and **MUST** be implemented:

- **Multi-timeframe coordination**: Run detection on HTF, MTF, LTF separately, then combine results
- **HTF Bias determination**: Check if latest BOS on HTF is bullish (1) or bearish (-1)
- **Premium/Discount calculation**: Find last swing high and low, calculate 50% level (equilibrium)
- **Confluence scoring**: Check each factor and sum points
- **Entry zone identification**: When price enters unmitigated OB that overlaps with FVG
- **SL/TP calculation**: Based on OB boundaries and next liquidity/swing levels
- **Position sizing**: `(Balance * Risk%) / (Entry - SL) / pip_value`

### 9.2 MT5 Integration Pattern

Use the official MetaTrader5 Python package:

```python
import MetaTrader5 as mt5
import pandas as pd

mt5.initialize()
rates = mt5.copy_rates_from_pos('XAUUSD', mt5.TIMEFRAME_H1, 0, 500)
ohlc = pd.DataFrame(rates)
ohlc.columns = [c.lower() for c in ohlc.columns]  # CRITICAL: lowercase!
```

### 9.3 DO NOT Implement

The following **MUST NOT** be implemented from scratch. Use the smartmoneyconcepts package:

- ❌ Fair Value Gap detection algorithm
- ❌ Order Block detection algorithm
- ❌ Swing High/Low detection algorithm
- ❌ BOS/CHoCH detection algorithm
- ❌ Liquidity pool detection algorithm
- ❌ Session/Kill Zone detection

---

## 10. Dependencies

- MetaTrader 5 terminal installed and logged into broker account
- Telegram Bot Token (from @BotFather)
- Anthropic API key for AI teacher functionality
- Curated YouTube videos or permission to embed third-party content
- Historical price data for practice sessions (minimum 2 years)
- Domain and hosting for educational platform

---

## 11. Risks & Mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| SMC patterns are subjective | High - inconsistent signals | Use strict algorithmic rules, backtest extensively |
| MT5 API rate limits | Medium - delayed signals | Cache data, optimize fetch frequency |
| Users lose money following signals | High - legal/reputation | Clear disclaimers, educational focus, no guarantees |
| AI provides incorrect explanations | Medium - user confusion | Use RAG with verified SMC content, human review |
| Platform used for financial advice | High - regulatory issues | Position as educational only, block advice requests |

---

## 12. Future Enhancements

- Auto-execution mode (place trades automatically via MT5)
- Signal performance dashboard with win rate tracking
- Community features (share setups, leaderboard)
- Mobile app for education platform
- Additional instruments (forex majors, crypto)
- ICT-specific models (Silver Bullet, Judas Swing)
- Subscription monetization for premium signals/content

---

## 13. Estimated Timeline

| Phase | Deliverables | Duration |
|-------|--------------|----------|
| 1.1 | MT5 integration + SMC detection engine | 2 weeks |
| 1.2 | Signal logic + risk management | 2 weeks |
| 1.3 | Chart generation + Telegram bot | 1 week |
| 1.4 | Testing + backtesting + refinement | 2 weeks |
| 2.1 | Educational platform scaffolding + lessons | 3 weeks |
| 2.2 | AI teacher integration | 2 weeks |
| 2.3 | Quizzes + chart practice simulator | 3 weeks |
| 2.4 | Historical walkthrough + polish | 2 weeks |

**Total Estimated Duration: 17 weeks** (Phase 1: 7 weeks, Phase 2: 10 weeks)

---

## 14. Approval

| Role | Name | Date |
|------|------|------|
| Product Owner | | |
| Technical Lead | | |
