# Ralph Agent Instructions

## Overview

Ralph is an autonomous AI agent loop that runs Amp repeatedly until all PRD items are complete. Each iteration is a fresh Amp instance with clean context.

## Commands

```bash
# Run Ralph (from your project that has prd.json)
./ralph.sh [max_iterations]
```

## Key Files

- `ralph.sh` - The bash loop that spawns fresh Amp instances
- `prompt.md` - Instructions given to each Amp instance
- `prd.json.example` - Example PRD format
- `prd.json` - Your actual PRD (create from example or use skills)
- `progress.txt` - Progress log that persists across iterations

## Patterns

- Each iteration spawns a fresh Amp instance with clean context
- Memory persists via git history, `progress.txt`, and `prd.json`
- Stories should be small enough to complete in one context window
- Keep user-facing strings ASCII-safe; avoid encoding artifacts in bot and chart labels
- Convert price distance to pip distance using per-symbol pip sizes for position sizing
- Always update AGENTS.md with discovered patterns for future iterations
- MT5 OHLC uses `tick_volume`/`real_volume`, so map to `volume` or disable volume to keep mplfinance charts working
- Sort MT5 OHLC by time ascending and reset index after fetch so recent-bar logic and SMC indices stay consistent
- Normalize OHLC with `data_quality.normalize_ohlc` (UTC, sort, de-dup, NaN fill) before downstream SMC logic
- Drop rows that still contain NaNs in required OHLC columns after normalization
- Trim LTF data to HTF time ranges with `mtf_alignment.align_ltf_to_htf` to avoid boundary drift
- Apply instrument registry lot rounding (min/max + step) and return 0 when below min lot
- Use instrument registry price_decimals for symbol-specific display formatting
- Feature cache is keyed by (symbol, timeframe, last_bar_time) with TTL (bars) and max entries; skip caching when symbol is unknown
- Run `config.validate_config()` at startup when changing config defaults to catch invalid ranges early
- Premium/discount gating uses `premium_discount.resolve_dealing_range` and validates entry_price zone alignment (prefers impulse range when available)
- Liquidity enhancement adds `EqualLevel`, `LiquidityType`, and `Rejection` fields; confluence sweep checks can require rejection and prefer internal sweeps
- BOS/CHoCH indices from SMC are integer-based; map to plotted positions (or skip out-of-window labels) after reindexing to time
- SMC indicator helpers can return None or empty; normalize to empty DataFrames before downstream checks
- For python-telegram-bot, capture the Application event loop via `post_init` to safely schedule coroutines from worker threads
- Draw OB/FVG zones using their index positions (skip out-of-window zones) instead of spanning the full chart
- Preserve original integer indices before reindexing OHLC to time so OB/FVG/liquidity markers can be mapped into the visible chart window
- For mplfinance charts with datetime indices, convert overlay x-coordinates to matplotlib date numbers and compute widths using candle time deltas
- Drop rows with invalid `time` values before setting DateTimeIndex for mplfinance charts to avoid NaN index errors
- MT5 connection pooling should detect already-initialized terminals via `terminal_info` even if the local flag is stale
- SMC detection in FastAPI handlers should guard against exceptions and fall back to empty DataFrames to avoid 500s
- SMC liquidity direction column is `Liquidity` (1/-1); do not expect `Direction`
- On Windows, `rg` fails on a `nul` file; exclude it with `rg -g '!nul'`
- Lesson progress: create a progress record on view, but only mark completed after quiz pass (or immediately if no quiz)
- Frontend API calls to FastAPI should use `NEXT_PUBLIC_API_URL` instead of hard-coded localhost
- Walkthrough UI should guard against empty steps to avoid divide-by-zero progress
- Clamp replay indices when chart data length changes to prevent out-of-range progress calculations
- Keep UI- and seed-data strings ASCII-safe to prevent encoding artifacts
- Use a non-interactive chart mode when embedding walkthrough charts
- Normalize lightweight-charts Time values to UTC timestamps before drawing/serializing markup zones
- Practice markup payloads should map rectangles/lines to API schema (x1,y1,x2,y2 and y)
- Sort historical setup price data by time and drop invalid timestamps before returning to the frontend to keep charts and replay order consistent
- Use `os.makedirs(dir, exist_ok=True)` to avoid race conditions when multiple threads create directories
- Filter out 0-lot signals before broadcasting (position_size <= 0 means untradeable)
- Use `concurrent.futures.TimeoutError` (not built-in `TimeoutError`) when catching `future.result(timeout=N)` timeouts
- Add `timeout=5.0` to SQLite connections for thread safety under concurrent access
- Use explicit signal_type validation ("BUY"/"SELL") instead of else-default to catch unexpected values
- Wrap blocking Anthropic API calls with `run_in_threadpool()` in async FastAPI routes
- Add threading.Lock to in-memory rate limiters for thread safety under concurrent requests
- Serialize all MT5 API calls under a single threading.Lock to prevent segmentation faults; keep DataFrame conversion outside the lock
- Use `asyncio.to_thread()` to offload blocking SQLite calls in async Telegram handlers
- Guard against NaN values from OHLC data (check with `pd.isna()`) before calculations
- Validate entry zones have `top > bottom` before using them for SL/TP calculations
- Add explicit direction validation (1/-1) to risk functions instead of else-default patterns
- Use UUID fragments in chart filenames to prevent collisions under high throughput
- Enable SQLite WAL mode (`PRAGMA journal_mode=WAL`) for better concurrent read/write performance
- Handle `concurrent.futures.CancelledError` when checking future.exception() in callbacks
- Use centralized MT5 lifecycle (data_fetcher module) instead of duplicate init/shutdown calls
- Ensure SQLite DB parent directories exist before connecting when DB paths are configurable
- Normalize parsed DB timestamps to UTC-aware datetimes to avoid sorting errors with mixed tz data
- Guard risk/rr calculations against non-numeric inputs (e.g., None) to avoid TypeError
- Ensure modules using `os.path` utilities import `os` to avoid runtime NameError (e.g., cache DB helpers)
- Avoid dynamic SQL construction with f-strings; use pre-built query maps to prevent SQL injection vectors
- Parse environment variables (like TELEGRAM_CHAT_ID) with try/except to handle invalid string values
- Add AbortController timeouts to frontend fetch calls (30s for API calls, 60s for AI-generated content)
- Validate API response structure before accessing fields (check for expected keys/types)
- Wrap ChartCanvas and other complex interactive components with ErrorBoundary for graceful failure
- Use sanitization functions for user-generated content displayed with dangerouslySetInnerHTML
- Historical setup IDs may use legacy formats (e.g., 'setup-001'); don't restrict validation to CUID format only
- Clear intervals before setting new ones in useEffect to prevent duplicate timers
- For progress bar calculations with indices, use `(index + 1) / length * 100` instead of `index / (length - 1) * 100` to avoid divide-by-zero
- Rate limiters in Next.js API routes: use explicit check-then-increment pattern and add memory cleanup for stale entries
- In-memory rate limiters are not shared across serverless instances; document this limitation or use distributed storage
- Frontend error messages should distinguish between timeout errors (AbortError) and other network/server errors
- Use useCallback for memoizing handlers that are passed to child components or used in dependency arrays
- Use Prisma upsert for creating user progress records to avoid race conditions from concurrent tab opens
- Add FRONTEND_URL env var support to FastAPI CORS for production deployments
- Use refs to hold latest callback versions when event handlers need access to fresh closures (e.g., redrawCanvasRef pattern)
- Avoid dangerouslySetInnerHTML for plain text content - React auto-escapes for XSS protection
- Add explicit direction validation (1/-1) in all SMC helper functions that take direction params
- Guard Quiz/progress bar calculations against empty arrays to prevent divide-by-zero
- Add NaN guards using pd.isna() before accessing DataFrame values that could be missing
- Always validate response structure from external APIs before accessing nested properties
- Validate calculate_equilibrium inputs for NaN/infinity and return Optional[float] instead of crashing
- Cap position sizes at maximum lot size (e.g., 100 lots) to prevent catastrophic trades from edge cases
- Add table size limits (MAX_CACHE_SIZE) to SQLite cache tables as defense against unbounded growth
- Handle OHLC data with NaN values by forward/back-filling before chart generation
- Add debug logging to swallowed exceptions (even expected ones) to aid debugging
- Remove unused component props to prevent confusion and potential bugs
- AI-generated content (walkthroughs) should have fallback steps when parsing fails
- Clamp AI walkthrough `candles_to_show` to available data length and sort steps by step_number
- Validate AI response fields individually and skip malformed entries rather than failing entirely
- Use useCallback for handlers passed to child components to prevent unnecessary re-renders
- Disable event handlers (onClick, onMouseMove) when interactive mode is false, not just hide UI
- Throttle cleanup operations (e.g., file deletion) to prevent excessive I/O under high throughput
- Make database paths configurable via environment variables for deployment flexibility
- Use symbol-aware decimal precision when displaying prices (indices: 1dp, metals: 2dp, forex: 5dp)
- Add rate limiting to all API endpoints, especially those with database queries
- Use Pydantic field validators for input validation instead of inline handler checks
- Use wait=False in APScheduler shutdown to prevent blocking on running jobs
- Use isolation_level=None with explicit BEGIN/COMMIT for atomic SQLite transactions
- Add retry logic with exponential backoff for Anthropic API calls (rate limits, 5xx errors)
- Validate Anthropic response structure (message.content may be empty) before accessing
- Return Optional from config functions for unknown symbols rather than unsafe defaults
- CORS should use explicit method/header lists rather than wildcards
- Add query LIMIT clauses to prevent unbounded result sets from history queries
- Verify MT5 symbol exists with symbol_info() when symbol_select() returns False
- Log swallowed exceptions at debug level to aid debugging even when they're expected
- Validate all numeric inputs (including swing_high, swing_low) for NaN and infinity in zone calculations
- Add maximum message history limits to chat widgets to prevent unbounded memory growth
- Prefer standard `import threading` over `__import__('threading')` for cleaner code
- Guard against empty options arrays in quiz components before rendering
- Remove unused imports (e.g., TypeVar) to keep code clean and avoid confusion
- Validate video URLs against an allowlist of trusted domains before embedding in iframes
- Add referrerPolicy and sandbox attributes to iframes for defense-in-depth security
- Make AI model names configurable via environment variables (e.g., CLAUDE_MODEL) for easier updates
- Add database indexes on frequently queried columns (userId, lessonId) for performance
- Validate JSON fields from database before returning to frontend to prevent crashes
- Enforce chart file count limits (MAX_CHART_FILES) in addition to age-based cleanup
- Trigger cache cleanup proactively when approaching size limits, not just on schedule
- Add rate limiting to all authenticated API endpoints to prevent abuse
- Differentiate error messages for timeout, network, rate limit, and server errors for better UX
- Normalize emails to lowercase (trim) for registration and login to avoid case-sensitive duplicates
- Always clear AbortController timeouts in finally blocks to avoid dangling timers
- Ensure modules referenced in except clauses (e.g., json.JSONDecodeError) are imported at module scope to avoid NameError during exception matching
- Validate Content-Length headers and handle non-integer values to avoid 500s in request size middleware
- When grading markup zones, require OB/FVG indicator columns to be non-zero before counting detections
- Premium/discount thresholds are config-driven; current defaults are 70/30 with 40-60 equilibrium (stricter than classic 50/50)
- Liquidity sweep is OPTIONAL confluence by default; use `require_liquidity_sweep=True` for strict ICT sequence
- Wrap risk calculation calls (calculate_sl, calculate_tp) in try/except to handle edge case ValueErrors
- Liquidity sweep sequence validation fails closed when index comparison is not possible (no false positives)
- Log when zone indices are not found in OHLC - indicates potential freshness overestimation
- Check SMC DataFrame index compatibility with OHLC to detect library misalignment issues
- Zone freshness check should return -1 (unknown) when index not found in OHLC, and caller should skip zones with unknown freshness
- HTF dealing range should use "most recent swing + nearest prior opposite swing" pair, not arbitrary latest high/low
- Optional require_htf_bias_alignment flag enforces trade direction matches HTF BOS for stricter ICT compliance
- smartmoneyconcepts library prints Unicode on import; use PYTHONIOENCODING=utf-8 on Windows to avoid encoding errors
- When PYTHONIOENCODING is not set, reconfigure sys.stdout to UTF-8 before importing smartmoneyconcepts (e.g., sys.stdout.reconfigure(encoding="utf-8")) to avoid UnicodeEncodeError
- ICT-CORRECT OTE: Use the impulse leg (from structure confirmation) for OTE calculation, not generic HTF dealing range
- has_structure_confirmation now returns impulse_high/impulse_low for accurate OTE zone calculation
- FVG partial mitigation (<50% filled): allow second-chance entries; only reject FVGs >50% filled as "mitigated"
- Entry zone selection should prefer OB/FVG formed BEFORE structure break (ICT causality - origin of impulse)
- Pass structure_details from gate check to confluence to ensure same structure event is used for scoring
- Liquidity sweep sequence validation should use MTF structure_bar_index when available for proper cross-TF sequence
- For displacement gating, align the MTF structure time to the nearest LTF bar using the `time` column; fall back to the latest LTF bar if unavailable
- Structure confirmation details (type, bar_index, impulse_high/low) should flow through signal_engine to entry/confluence
- For a 50/50 ICT split, set `PREMIUM_DISCOUNT.premium_threshold` and `discount_threshold` to 0.5
- Avoid redundant zone validation in entry.py - signal_engine.py is the single source of truth for zone_type
- For backtesting, always enable `allow_near_zone=True` since OHLC close may not be exactly inside OB/FVG bounds
- smartmoneyconcepts library: OB returns OB(1/-1), Top, Bottom, MitigatedIndex, BrokenIndex; FVG returns FVG(1/-1), Top, Bottom, MitigatedIndex
- A 20% "equilibrium dead zone" (40-60%) blocked most valid setups; standard ICT has no dead zone
- Entry zone finding should only filter by: direction match, price proximity (with buffer), mitigation, and touch count
- SMC library MitigatedIndex/BrokenIndex convention: 0.0 means NOT mitigated; only positive values indicate actual mitigation at that bar index. Check `float(val) != 0.0` not just `pd.notna(val)`.
- FVG fill calculation must EXCLUDE the current bar from the fill check; otherwise the entry bar itself registers as 100% fill, blocking all entries
- In trending markets, all zones get tested quickly; use max_touches=6 and allow_near_zone=True for live trading to generate signals
- FVG partial fill threshold of 50% is too aggressive; 75% allows valid second-chance entries while still filtering exhausted zones
- Zone touch counting must EXCLUDE the current bar; the entry bar touching the zone is the ENTRY, not a prior touch
- Inverse FVG strategy: trigger on close break beyond opposite-direction FVG; limit to the most recent N FVGs per swing leg (use last opposite swing to next opposite swing); optional HTF overlap can relax
- Inverse FVG hierarchy: prefer sweep + PD array overlap, then PD array only, then sweep only; apply separate fill thresholds (INVERSE_FVG_PARTIAL_FILL_THRESHOLD/INVERSE_FVG_MAX_FILL_THRESHOLD)
- min_rr=2.0 is too strict for intraday trading; use SMC_MIN_RR_RATIO=1.5 from config.py for more signal opportunities
- Force TP1 to fixed 1:3 RR when `FORCE_FIXED_RR` is enabled; skip min RR gating
- When price is deep in premium zone (>80%), RR for SELL setups is naturally lower; this is expected behavior
- Start Telegram bot in background thread and wait for ready event before starting scheduler to avoid race conditions with initial scans
- Set ax.set_xlim() after drawing overlays on mplfinance charts to prevent bbox_inches='tight' from creating massive images with datetime indices

- Multi-strategy entry zone A/B testing: generate_signal_with_strategy_comparison() runs 5 strategies (CLASSIC, OTE_STRICT, DISPLACEMENT, MTF_CONFLUENCE, SESSION_AWARE) and sends comparison to Telegram
- ENABLE_STRATEGY_COMPARISON env var controls whether multi-strategy comparison is sent with each signal
- Entry zone quality scoring: freshness (touch count), displacement (impulse strength), OTE alignment (62-79% fib), MTF confluence, session quality
- Displacement scoring weights body ratio, ATR multiple, FVG creation, momentum overlap, and wick commitment; allow precomputed ATR for consistency
- SMC opposing zones for TP: only filter BROKEN zones (BrokenIndex != 0); mitigated zones are still valid TP targets
- Session-based levels (PDH/PDL, PWH/PWL) are valid SMC TP targets with institutional significance
- When LiquidityType is present, label liquidity targets as `liquidity_internal`/`liquidity_external` and prefer external liquidity for TP2 runners (fallback to any liquidity)
- ICT TP priority: External liquidity (unswept + session levels) > PD arrays (OBs/FVGs) > Swing levels
- For TP on opposing OBs/FVGs, use entry-facing edge (near edge) as target, not midpoint
- _detect_volatility_regime must pass full ohlc to _calculate_atr (requires period+1 bars)
- find_opposing_zones needs current_bar_index param to avoid look-ahead bias in backtesting (compare BrokenIndex to current bar)
- find_opposing_zones must also check zone FORMATION time - exclude zones that formed AFTER current_bar_index (future zones)
- _is_zone_mitigated with current_bar_index=None should treat positive BrokenIndex as broken (live trading = zone is invalid)
- On index comparison failure in _is_zone_mitigated: default to NOT mitigated (permissive for entries)
- On index comparison failure in _is_zone_valid_for_tp: default to broken (conservative for TPs)
- Use resilient column access for OHLC (e.g., ohlc.get('high', ohlc.get('High'))) to handle both cases
- calculate_tp's ohlc param must be truncated to current bar for backtesting to avoid look-ahead in session levels
- MT5 OHLC uses integer index with 'time' column; session level functions must handle both DatetimeIndex and integer index by checking for 'time' column
- find_opposing_zones needs current_bar_index to filter zones by formation time and broken status to avoid look-ahead bias
- SMC library BrokenIndex/MitigatedIndex convention: 0.0 means NOT broken/mitigated; only positive values indicate actual events at that bar index

- TPMode.SMC (default) prioritizes swing levels and opposing zones for conservative zone-to-zone TP targets
- TPMode.ICT prioritizes liquidity pools and session levels for aggressive "price seeks liquidity" TP targets
- SMC mode typically produces lower R:R signals (conservative), ICT mode produces higher R:R (aggressive)
- Swing level TPs require minimum TP_MIN_SWING_ATR_MULTIPLIER (0.5x ATR) distance from entry for partial TP system
- Partial TP system: calculate_tp returns (tp1, tp2, tp1_source, tp2_source) tuple - handle all 4 values
- TP1 targets STRUCTURE_TP_SOURCES (swing, opposing_ob, opposing_fvg) for conservative 60% profit
- TP2 targets LIQUIDITY_TP_SOURCES (liquidity, pdh, pdl, pwh, pwl) for aggressive 40% runner
- Signal model has partial TP fields: tp1_fraction, tp2_fraction, tp1_position_size, tp2_position_size, move_sl_to_be_on_tp1, tp1_source, tp2_source
- ENABLE_PARTIAL_TP config flag controls whether partial TP metadata is populated (defaults True)
- Partial TP position sizing: require position_size >= 0.02 lots (2x minimum) to split; otherwise use full position at TP1
- Partial TP lot size rounding: after rounding, adjust tp2_position_size = position_size - tp1_position_size to avoid sum mismatch
- When changing function return signatures (e.g., 2-tuple to 4-tuple), grep for all callers and update them before testing
- Entry zone price_near_zone buffer must be capped (0.5% of price) to prevent accepting zones far from current price on high-priced instruments
- For TP calculation, the entry_price from entry_zone (not current_price) is used - if zone is far from price, TPs will be misaligned
- TP direction filtering uses _distance_from_entry: for SELL targets must be BELOW entry (positive distance = entry - price)
- Low RR signals often indicate entry zone is too close to nearest valid TP (structural market condition, not code bug)
- Entry refinement should step down D1 -> H4 -> H1 -> M15 -> M1 and use M1 only when it nests inside the M15 zone
- LIQUIDITY_SMC strategy is pure SMC (no ICT): uses liquidity_swept, ob_fvg_confluence, freshness, displacement, htf_alignment - excludes OTE and kill zones
- LIQUIDITY_SMC requires gates: structure_confirmed, displacement_present, zone_unmitigated, touches <= 2
- OB+FVG confluence = A+ SMC setup when OB overlaps with FVG (same direction)
- Pass liquidity DataFrame and structure_confirmed/displacement_present flags to find_entry_zone_multi_strategy for LIQUIDITY_SMC
- Maintain a zone registry that tracks lifecycle (formation index, touches, mitigated/broken, last_signaled_at) and deduplicates signals with cooldowns
- ZoneRegistry zone IDs for order blocks use `ob:{direction}:{index}:{top:.5f}:{bottom:.5f}` to keep dedup deterministic
- order_block_detector scoring can consume precomputed OB DataFrames (smc.ob output) and should skip zones with unknown touch counts (-1)
- Use scored OB DataFrames for entry/confluence, but keep raw OBs for opposing-zone TP selection
- Include `zone_id` on entry zone payloads so the signal engine can call `ZoneRegistry.mark_signaled`
- ZoneRegistry cooldowns only apply when `max_signals_per_zone` allows multiple signals; adjust config when validating cooldown behavior
- FVG zone IDs use `fvg:{direction}:{index}:{top:.5f}:{bottom:.5f}` and should be propagated to entry zones
- Use scored FVG DataFrames for entry/confluence, but keep raw FVGs for opposing-zone TP selection
- Confluence detection uses OB+FVG overlap for A++ setups and optional MTF stacking for A+++; handle FVG `fill_state` as a string value (e.g., `unfilled`)
- Premium/discount gating should validate the candidate entry price (zone CE/boundary) in addition to current price to avoid blocking limit setups
- Capture a per-signal decision trace (gate results + metrics) and persist it for debugging and backtest analysis
- Backtests should model spread/slippage/commission and enforce portfolio-level risk limits (max daily loss, max open trades, cooldown)
- RiskGuard tracks daily loss, consecutive losses, open trades, and per-symbol cooldowns in memory; call record_trade_open/close to update state before gating
- Execution model: apply spread/slippage to entry and SL for RR gating; adjust RR for commission using pip_value and pip_size
- Decision traces: write GateResult lists via `signal_audit.record_trace` to `AUDIT_LOG_PATH` (default `audit/decision_traces.jsonl`) and log every block plus success
- Cache computed features per symbol/timeframe to avoid recomputation and inconsistent indicator values across gates
- Signal metadata should capture entry_price, zone source/id, price position pct, structure type, displacement score, and notes for explainability (ASCII-safe)
- Data quality tests should assert invalid `time` rows are dropped, duplicates removed, and remaining NaNs are filled or dropped after normalization
- For MT5 parity tests, capture snapshot fixtures via `scripts/capture_mt5_snapshot.py` and load them in tests; skip tests when snapshot files are missing
- Entry zones should include `invalidation` key (distal edge for OB, original boundary for FVG) to separate entry zone from SL anchor
- SL calculation uses `invalidation` anchor when provided, allowing refined (smaller) entry zones while keeping proper SL at true invalidation level
- Buffer calculation for SL is ATR-based (not zone-size-based) to prevent oversized SL when entry zones are large
- OTE (Optimal Trade Entry) uses 62-79% Fibonacci retracement of impulse leg; sweet spot is 70.5% (OTE_FIB_SWEET_SPOT in config.py)
- `_get_optimal_entry_price` with `entry_style="ote"` calculates OTE using impulse_high/impulse_low (swing bounds); falls back to zone bounds if not provided
- For LONG entries, OTE price = impulse_low + (1 - 0.705) * impulse_range (29.5% from bottom); for SHORT, OTE = impulse_low + 0.705 * impulse_range (70.5% from bottom)

## Signal Learning System

- Feature snapshots are captured for every signal via `feature_snapshot.capture_signal_features()` and stored in the Signal model
- Signal outcomes are tracked via `outcome_tracker.match_pending_signals()` which runs every 15 minutes via scheduler
- MT5 trade history is matched to signals by: symbol, direction, entry time window (24h), entry price tolerance (0.5%)
- Outcomes are classified as: WIN/LOSS/BREAKEVEN/PARTIAL_WIN/PENDING/EXPIRED
- Feature importance analysis correlates features with win/loss outcomes via `feature_analyzer.analyze_feature_importance()`
- Gate performance analysis identifies which gates should be stricter/relaxed via `feature_analyzer.analyze_gate_performance()`
- Confluence factor analysis ranks factors by predictive power via `feature_analyzer.analyze_confluence_factors()`
- Analytics CLI provides: `python analytics_cli.py summary|features|gates|confluence|recommendations|export|match`
- Telegram commands: `/stats [days]`, `/performance <SYMBOL>`, `/recommendations`
- AI export format includes data dictionary and full feature snapshots for external analysis
- Database schema extended with: outcome, outcome_pnl, outcome_rr_achieved, outcome_details, closed_at, mt5_ticket, feature_snapshot

## IDM (Inducement) Detection

- IDM is the internal swing point between BOS/CHoCH events that gets swept before continuation
- IDM detection requires both swing_hl and bos_choch DataFrames from SMC library
- For LONG entries, look for sell-side IDM sweep (direction=-1); for SHORT, look for buy-side IDM sweep (direction=1)
- IDM sweep is optional confluence by default (require_idm_sweep=False, prefer_idm_sweep=True)
- IDM classification: major (>=0.8 ATR), minor (>=0.5 ATR), weak (<0.5 ATR)
- IDM size validation: min_swing_size_atr=0.3, max_swing_size_atr=2.0 filters noise and external liquidity
- Use `idm_detector.detect_idm()` to find IDM points, `check_idm_swept()` to mark sweeps
- Use `get_active_idm()` to find relevant IDM for entry validation
- Use `score_idm_confluence()` to add IDM sweep bonus to confluence score
- IDM detection should select the last internal swing before the next structure break, not the absolute extreme
- IDM sweep checks should be bounded to the structure leg end to avoid post-break sweeps and look-ahead bias
- Pass current_bar_index to `check_idm_swept()` in backtests to avoid future sweeps
- Capture IDM metrics (detected, swept, type, distance, bars since sweep) in signal feature snapshots
- IDM intraday module should build a daily map (PDH/PDL + Asia AH/AL) from LTF UTC bars and gate on Asia range size before evaluating sweeps
- IDM intraday intents can run alongside the main signal engine; dedup by entry price using `get_cache_tolerance`
- IDM intraday backtests can be run via `python backtest_idm_intraday.py` and should include session breakdown metrics
- IDM daily map should use the previous available trading day (not just calendar day) to avoid no_previous_day skips

## Prerequisites

- [Amp CLI](https://ampcode.com) installed and authenticated
- `jq` installed (for JSON parsing)
- A git repository for your project
