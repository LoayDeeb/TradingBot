# PRD: Signal Learning & Analytics System

## Introduction

Build a comprehensive signal learning system that tracks trading signal outcomes by matching signals to MT5 trade history, captures full feature data for AI-driven analysis, provides detailed analytics dashboards, and enables ML-based signal scoring with parameter tuning recommendations.

The system addresses the need to continuously improve signal quality by understanding which conditions (gates, confluence factors, entry strategies, market context) correlate with winning vs losing trades.

## Goals

- Auto-track signal outcomes by matching signals to MT5 closed trade history
- Capture complete feature snapshots for every signal (all metadata, gate results, market context)
- Provide analytics dashboard with full feature importance analysis
- Export signal data in AI-consumable format for pain point identification
- Build ML model to score signals before sending (filter low-probability setups)
- Generate parameter tuning recommendations based on historical performance
- Enable manual review workflow with comprehensive historical statistics

## User Stories

### US-001: Extend Signal Model with Outcome Tracking Fields
**Description:** As a developer, I need to store signal outcomes and additional tracking metadata so we can analyze performance.

**Acceptance Criteria:**
- [ ] Add outcome fields to Signal model: `outcome` (WIN/LOSS/BREAKEVEN/PENDING), `outcome_pnl`, `outcome_rr_achieved`, `closed_at`
- [ ] Add `mt5_ticket` field to link signal to MT5 trade
- [ ] Add `feature_snapshot` JSON field to store complete feature state at signal time
- [ ] Create database migration for new columns
- [ ] Typecheck passes

### US-002: Create Feature Snapshot Capture
**Description:** As a developer, I need to capture a complete snapshot of all features/conditions when a signal is generated for later analysis.

**Acceptance Criteria:**
- [ ] Create `feature_snapshot.py` module with `capture_signal_features()` function
- [ ] Capture all gate results (name, passed, details) from decision trace
- [ ] Capture all confluence factors with individual scores
- [ ] Capture market context: session, volatility regime, HTF bias, price position %
- [ ] Capture entry zone details: type, source, touches, freshness, displacement score
- [ ] Capture OTE alignment, structure type, liquidity sweep status
- [ ] Capture strategy name and quality score if using multi-strategy
- [ ] Store as JSON-serializable dict in signal's `feature_snapshot` field
- [ ] Typecheck passes

### US-003: Build MT5 Trade Outcome Matcher
**Description:** As a system, I want to automatically match sent signals to closed MT5 trades so outcomes are tracked without manual input.

**Acceptance Criteria:**
- [ ] Create `outcome_tracker.py` module
- [ ] Implement `match_signals_to_trades()` function that queries MT5 history
- [ ] Match by: symbol, direction, entry time window (signal_time to signal_time + 24h)
- [ ] Match by: entry price within tolerance of signal's entry zone
- [ ] Handle partial TP scenarios (TP1 hit, TP2 hit, full close)
- [ ] Calculate actual R:R achieved based on entry and exit prices
- [ ] Update signal record with outcome, pnl, rr_achieved, mt5_ticket
- [ ] Run matcher on scheduler (every 15 minutes for recent signals)
- [ ] Typecheck passes

### US-004: Create Outcome Classification Logic
**Description:** As a system, I need to classify trade outcomes consistently for analysis.

**Acceptance Criteria:**
- [ ] WIN: Trade closed at TP1, TP2, or TP3 with positive PnL
- [ ] LOSS: Trade closed at SL with negative PnL
- [ ] BREAKEVEN: Trade closed at entry price (+/- small tolerance)
- [ ] PARTIAL_WIN: TP1 hit but final close was at loss (moved SL to BE failed)
- [ ] PENDING: Signal sent but no matching trade found yet
- [ ] EXPIRED: Signal older than 48h with no matching trade (zone invalidated)
- [ ] Store classification reasoning in `outcome_details` JSON field
- [ ] Typecheck passes

### US-005: Create Signal Analytics Database Schema
**Description:** As a developer, I need analytics tables to store aggregated performance metrics.

**Acceptance Criteria:**
- [ ] Create `signal_analytics` table with daily/weekly aggregations
- [ ] Track: total_signals, wins, losses, breakeven, win_rate, avg_rr, expectancy
- [ ] Create `feature_performance` table linking features to outcomes
- [ ] Create `gate_performance` table tracking pass/fail correlation with wins
- [ ] Create `confluence_performance` table for per-factor analysis
- [ ] Add indexes for efficient querying by date range, symbol, strategy
- [ ] Typecheck passes

### US-006: Build Feature Importance Analyzer
**Description:** As a user, I want to see which features correlate most strongly with winning trades.

**Acceptance Criteria:**
- [ ] Create `feature_analyzer.py` module
- [ ] Calculate win rate per feature value bucket (e.g., displacement_score 0.6-0.7 vs 0.7-0.8)
- [ ] Calculate correlation coefficient between each numeric feature and outcome
- [ ] Identify top 10 features most predictive of wins
- [ ] Identify features that strongly predict losses (pain points)
- [ ] Support filtering by symbol, timeframe, date range
- [ ] Return results as structured dict for dashboard/AI consumption
- [ ] Typecheck passes

### US-007: Build Gate Performance Analyzer
**Description:** As a user, I want to see which gates are most predictive of winning trades.

**Acceptance Criteria:**
- [ ] Analyze each gate's pass/fail correlation with trade outcome
- [ ] Calculate: gate_name, pass_win_rate, fail_win_rate, lift (difference)
- [ ] Identify gates that should be stricter (high pass rate, low win rate when passed)
- [ ] Identify gates that should be relaxed (low pass rate, high win rate when passed)
- [ ] Generate recommendations like "Increase DISPLACEMENT.min_score to 0.7"
- [ ] Typecheck passes

### US-008: Build Confluence Factor Analyzer
**Description:** As a user, I want to see which confluence factors contribute most to winning trades.

**Acceptance Criteria:**
- [ ] Track win rate when each confluence factor is present vs absent
- [ ] Calculate: factor_name, presence_win_rate, absence_win_rate, lift
- [ ] Rank factors by predictive power
- [ ] Identify factor combinations that have highest win rates
- [ ] Support time-based analysis (recent performance vs all-time)
- [ ] Typecheck passes

### US-009: Create Analytics API Endpoints
**Description:** As a frontend/AI consumer, I need API endpoints to retrieve analytics data.

**Acceptance Criteria:**
- [ ] GET `/analytics/summary` - Overall performance stats
- [ ] GET `/analytics/signals?status=all&days=30` - Signal list with outcomes
- [ ] GET `/analytics/features/importance` - Feature importance ranking
- [ ] GET `/analytics/gates/performance` - Gate performance analysis
- [ ] GET `/analytics/confluence/performance` - Confluence factor analysis
- [ ] GET `/analytics/export/ai` - Full dataset export for AI analysis
- [ ] All endpoints support date range filtering
- [ ] Typecheck passes

### US-010: Create AI Export Format
**Description:** As a user, I want to export signal data in a format optimized for AI analysis to identify pain points.

**Acceptance Criteria:**
- [ ] Export all signals with full feature snapshots as JSONL
- [ ] Include: signal details, all features, gate results, outcome, market context
- [ ] Include summary statistics at top of export
- [ ] Include data dictionary explaining each field
- [ ] Generate markdown summary of key findings
- [ ] Support filtering by outcome type (losses only, wins only, all)
- [ ] Typecheck passes

### US-011: Build ML Signal Scorer
**Description:** As a system, I want to score new signals based on historical win probability before sending.

**Acceptance Criteria:**
- [ ] Create `signal_scorer.py` module
- [ ] Train lightweight model (logistic regression or gradient boosting) on historical data
- [ ] Features: all numeric values from feature_snapshot
- [ ] Target: binary win/loss (exclude pending/breakeven for training)
- [ ] Output: win_probability score 0.0-1.0
- [ ] Require minimum 100 closed signals before enabling scoring
- [ ] Retrain model weekly on new data
- [ ] Store model metrics (accuracy, precision, recall, AUC)
- [ ] Typecheck passes

### US-012: Integrate ML Score into Signal Flow
**Description:** As a system, I want to filter or flag low-probability signals based on ML score.

**Acceptance Criteria:**
- [ ] Add `ml_score` field to Signal model
- [ ] Score every signal before sending to Telegram
- [ ] Add configurable threshold `ML_MIN_SCORE` (default 0.5)
- [ ] When score < threshold: either block signal or add warning to message
- [ ] Add `ML_FILTER_MODE` config: "block" | "warn" | "disabled"
- [ ] Log all scored signals (including blocked) for analysis
- [ ] Typecheck passes

### US-013: Build Parameter Recommendation Engine
**Description:** As a user, I want the system to suggest parameter changes based on historical performance.

**Acceptance Criteria:**
- [ ] Create `param_recommender.py` module
- [ ] Analyze feature distributions for wins vs losses
- [ ] Generate recommendations for threshold changes (e.g., "Set DISPLACEMENT.min_score to 0.68 based on win rate analysis")
- [ ] Calculate expected impact of each recommendation
- [ ] Rank recommendations by potential improvement
- [ ] Output as structured JSON and human-readable markdown
- [ ] Typecheck passes

### US-014: Create Analytics Dashboard CLI
**Description:** As a user, I want a CLI command to view analytics and recommendations.

**Acceptance Criteria:**
- [ ] `python analytics_cli.py summary` - Show overall stats
- [ ] `python analytics_cli.py features` - Show feature importance
- [ ] `python analytics_cli.py gates` - Show gate performance
- [ ] `python analytics_cli.py recommendations` - Show parameter recommendations
- [ ] `python analytics_cli.py export --format=ai` - Export for AI analysis
- [ ] Support `--days=N` flag for date range
- [ ] Support `--symbol=X` flag for symbol filtering
- [ ] Typecheck passes

### US-015: Add Telegram Analytics Commands
**Description:** As a user, I want to query analytics via Telegram bot.

**Acceptance Criteria:**
- [ ] `/stats` - Show win rate, total signals, expectancy for last 7 days
- [ ] `/stats 30` - Show stats for last 30 days
- [ ] `/performance EURUSD` - Show per-symbol performance
- [ ] `/recommendations` - Show top 3 parameter recommendations
- [ ] `/export` - Send AI export file as document
- [ ] Typecheck passes

### US-016: Create Automated Performance Reports
**Description:** As a user, I want to receive periodic performance reports via Telegram.

**Acceptance Criteria:**
- [ ] Generate weekly performance report every Sunday
- [ ] Include: win rate, expectancy, best/worst symbols, top features, recommendations
- [ ] Send as formatted Telegram message
- [ ] Make report frequency configurable (daily/weekly/disabled)
- [ ] Typecheck passes

### US-017: Build Historical Backfill Tool
**Description:** As a user, I want to backfill outcomes for existing signals that were sent before this system.

**Acceptance Criteria:**
- [ ] Create `backfill_outcomes.py` script
- [ ] Query MT5 history for configurable date range
- [ ] Match historical trades to existing signals in database
- [ ] Update signals with outcomes, pnl, rr_achieved
- [ ] Report: signals matched, signals unmatched, trades unmatched
- [ ] Support dry-run mode to preview matches
- [ ] Typecheck passes

### US-018: Add Feature Snapshot to Existing Signals
**Description:** As a developer, I need to handle signals that don't have feature snapshots gracefully.

**Acceptance Criteria:**
- [ ] Analytics queries handle NULL feature_snapshot gracefully
- [ ] Exclude signals without snapshots from ML training
- [ ] Show warning in analytics when snapshot coverage is low
- [ ] Typecheck passes

## Functional Requirements

- FR-1: Store complete feature snapshots for every generated signal
- FR-2: Match signals to MT5 trades within 24h window using symbol, direction, entry price
- FR-3: Classify outcomes as WIN/LOSS/BREAKEVEN/PARTIAL_WIN/PENDING/EXPIRED
- FR-4: Calculate feature importance using correlation analysis
- FR-5: Track gate performance (pass/fail correlation with outcomes)
- FR-6: Track confluence factor performance (presence/absence correlation)
- FR-7: Train ML model on 100+ closed signals to predict win probability
- FR-8: Score new signals and filter/flag based on configurable threshold
- FR-9: Generate parameter recommendations from distribution analysis
- FR-10: Provide API endpoints for all analytics queries
- FR-11: Export data in AI-consumable format with data dictionary
- FR-12: Run outcome matching every 15 minutes via scheduler
- FR-13: Generate weekly performance reports automatically

## Non-Goals

- No real-time P&L tracking (only closed trade outcomes)
- No automated parameter application (manual review only)
- No complex deep learning models (keep scoring lightweight)
- No integration with external analytics platforms
- No mobile app or web dashboard (CLI + Telegram + API only for now)

## Technical Considerations

- Use SQLite for analytics tables (same as signals.db)
- Feature snapshots stored as JSON blobs for flexibility
- ML model uses scikit-learn (already in requirements or add)
- Model persistence using joblib
- Keep scoring inference fast (<100ms) for real-time signal flow
- Consider memory usage for large feature snapshots
- Use incremental statistics where possible to avoid full table scans

## Success Metrics

- 95%+ of signals have feature snapshots captured
- 80%+ of signals matched to MT5 trades within 48h
- ML model achieves AUC > 0.6 after 200+ training samples
- Win rate improves by 10%+ after applying recommendations
- Analytics queries complete in <2s for 30-day windows

## Open Questions

- Should we track signals that were blocked by gates (to analyze near-misses)?
- What's the minimum sample size before showing feature importance?
- Should ML scoring be applied to all signals or only certain strategies?
- How to handle signals for demo vs live accounts?
