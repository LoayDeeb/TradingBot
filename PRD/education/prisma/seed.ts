import { PrismaClient } from '@prisma/client'

const prisma = new PrismaClient()

async function main() {
  console.log('Seeding database...')

  // Module 1: Fundamentals
  const module1 = await prisma.module.upsert({
    where: { order: 1 },
    update: {},
    create: {
      title: 'Fundamentals',
      description: 'Introduction to Smart Money Concepts and foundational principles of institutional trading.',
      order: 1,
      lessons: {
        create: [
          {
            title: 'Introduction to Smart Money Concepts',
            content: `# Introduction to Smart Money Concepts

Smart Money Concepts (SMC) is a trading methodology that focuses on understanding how institutional traders (banks, hedge funds) move the markets. Instead of relying on traditional retail indicators, SMC teaches you to read price action and market structure.

## Key Principles

1. **Follow the Smart Money**: Institutions control the majority of market volume
2. **Market Structure**: Understanding how markets create trends through Break of Structure (BOS) and Change of Character (CHoCH)
3. **Liquidity**: Where stop losses and pending orders accumulate
4. **Fair Value Gaps (FVG)**: Imbalances in price that often get filled
5. **Order Blocks (OB)**: Zones where institutions entered positions

## Why SMC Works

Traditional retail trading focuses on lagging indicators. SMC focuses on forward-looking market structure and institutional behavior patterns that repeat consistently across all timeframes and instruments.`,
            videoUrl: null,
            order: 1,
          },
          {
            title: 'Market Participants and Liquidity',
            content: `# Market Participants and Liquidity

## Types of Market Participants

### Retail Traders
- Small position sizes
- Often use stop losses at obvious levels
- Tend to follow indicators and traditional patterns
- Provide liquidity for institutions

### Institutional Traders (Smart Money)
- Large position sizes
- Cannot enter/exit quickly without affecting price
- Need liquidity pools to fill orders
- Create the market structure we trade

## Understanding Liquidity

Liquidity refers to areas where many stop losses and pending orders exist. Institutions need these pools to fill their large orders.

### Common Liquidity Zones
- Equal highs/lows (double tops/bottoms)
- Obvious support/resistance levels
- Round numbers (psychological levels)
- Trendline breaks

### Liquidity Sweeps
When price moves to take out stops before reversing in the opposite direction. This is a key SMC concept for identifying entries.`,
            videoUrl: null,
            order: 2,
          },
          {
            title: 'Price Action Basics',
            content: `# Price Action Basics

## Candlestick Anatomy
Understanding basic candlestick structure is essential:
- **Open**: Starting price of the period
- **Close**: Ending price of the period
- **High**: Highest price reached
- **Low**: Lowest price reached
- **Body**: Distance between open and close
- **Wick/Shadow**: Distance from body to high/low

## Candle Patterns in SMC
Unlike traditional candlestick patterns, SMC focuses on:
- **Displacement candles**: Large candles showing institutional interest
- **Rejection wicks**: Failed attempts to break levels
- **Consolidation**: Tight ranges before institutional moves

## Timeframe Correlation
Higher timeframes control lower timeframes. A bullish higher timeframe will eventually pull price up even if lower timeframes show bearish structure.`,
            videoUrl: null,
            order: 3,
          },
        ],
      },
    },
  })

  // Module 2: Market Structure
  const module2 = await prisma.module.upsert({
    where: { order: 2 },
    update: {},
    create: {
      title: 'Market Structure',
      description: 'Learn to identify trends, reversals, and key structural changes using BOS and CHoCH.',
      order: 2,
      lessons: {
        create: [
          {
            title: 'Understanding Market Structure',
            content: `# Understanding Market Structure

Market structure is the framework that defines trend direction. It's based on the formation of swing highs and swing lows.

## Bullish Market Structure
- Price makes Higher Highs (HH)
- Price makes Higher Lows (HL)
- Trend continues until structure breaks

## Bearish Market Structure
- Price makes Lower Lows (LL)
- Price makes Lower Highs (LH)
- Trend continues until structure breaks

## Swing Points
Swing highs and lows are local peaks and troughs that define market structure:
- **Swing High**: A high with lower highs on both sides
- **Swing Low**: A low with higher lows on both sides

The swing length parameter determines how many candles must be lower/higher on each side.`,
            videoUrl: null,
            order: 1,
          },
          {
            title: 'Break of Structure (BOS)',
            content: `# Break of Structure (BOS)

A Break of Structure occurs when price breaks a previous swing point in the direction of the trend, confirming trend continuation.

## Bullish BOS
- Price breaks above the most recent swing high
- Confirms bullish momentum
- Indicates continuation of uptrend

## Bearish BOS
- Price breaks below the most recent swing low
- Confirms bearish momentum
- Indicates continuation of downtrend

## Trading with BOS
BOS signals are used to:
1. Confirm trend direction
2. Validate entry setups
3. Identify high-probability continuation trades

After a BOS, look for pullbacks into order blocks for entries in the direction of the break.`,
            videoUrl: null,
            order: 2,
          },
          {
            title: 'Change of Character (CHoCH)',
            content: `# Change of Character (CHoCH)

A Change of Character signals a potential trend reversal. It occurs when price breaks structure against the current trend.

## Identifying CHoCH

### In an Uptrend (Bullish)
- Price fails to make a new higher high
- Price breaks below the most recent higher low
- Signals potential trend reversal to bearish

### In a Downtrend (Bearish)
- Price fails to make a new lower low
- Price breaks above the most recent lower high
- Signals potential trend reversal to bullish

## CHoCH vs BOS
- **BOS**: Continuation of trend (with trend structure break)
- **CHoCH**: Reversal signal (against trend structure break)

## Trading CHoCH
After a CHoCH, wait for:
1. Confirmation with opposite direction BOS
2. Formation of new order blocks in reversal direction
3. Liquidity sweep on the opposite side`,
            videoUrl: null,
            order: 3,
          },
        ],
      },
    },
  })

  // Module 3: Key Concepts
  const module3 = await prisma.module.upsert({
    where: { order: 3 },
    update: {},
    create: {
      title: 'Key Concepts',
      description: 'Deep dive into Order Blocks, Fair Value Gaps, and Premium/Discount zones.',
      order: 3,
      lessons: {
        create: [
          {
            title: 'Order Blocks (OB)',
            content: `# Order Blocks (OB)

Order Blocks are zones where institutions placed large orders, causing a significant move in price. These zones often act as strong support or resistance when price returns to them.

## Bullish Order Block
- The last down candle before a strong bullish move
- Forms support when price returns
- Entry zone for long positions

## Bearish Order Block
- The last up candle before a strong bearish move
- Forms resistance when price returns
- Entry zone for short positions

## Identifying Valid Order Blocks
1. **Strong displacement**: Large move away from the block
2. **Break of Structure**: Should be followed by BOS
3. **Unmitigated**: Block hasn't been touched by price yet
4. **Fresh**: More recent blocks are generally more valid

## Trading Order Blocks
When price returns to an order block:
- Wait for confirmation (rejection wick, engulfing candle)
- Place stop loss beyond the block
- Target next liquidity pool or swing point`,
            videoUrl: null,
            order: 1,
          },
          {
            title: 'Fair Value Gaps (FVG)',
            content: `# Fair Value Gaps (FVG)

A Fair Value Gap is a three-candle pattern showing an imbalance in price where one candle's wick doesn't overlap with the previous and next candles' wicks.

## Bullish FVG
- Gap between candle 1's high and candle 3's low
- Formed during upward displacement
- Price often returns to fill the gap (support)

## Bearish FVG
- Gap between candle 1's low and candle 3's high
- Formed during downward displacement
- Price often returns to fill the gap (resistance)

## FVG Characteristics
- **Imbalance**: Represents inefficient price delivery
- **Mitigation**: Price filling part or all of the gap
- **Confluence**: Overlapping with OB increases probability

## Trading FVGs
1. Identify the gap (3-candle pattern)
2. Wait for price to return to the gap
3. Look for rejection at 50% or full gap fill
4. Enter in direction of original displacement
5. FVG + OB confluence provides highest probability setups`,
            videoUrl: null,
            order: 2,
          },
          {
            title: 'Premium and Discount Zones',
            content: `# Premium and Discount Zones

The concept of premium and discount helps determine whether price is "expensive" or "cheap" relative to recent range.

## Equilibrium (50% Level)
- Midpoint between swing high and swing low
- Neutral zone
- Divides premium from discount

## Discount Zone (Below 50%)
- Price is "cheap"
- Favorable for buying (long entries)
- Institutions accumulate longs here
- Look for bullish order blocks in discount

## Premium Zone (Above 50%)
- Price is "expensive"
- Favorable for selling (short entries)
- Institutions accumulate shorts here
- Look for bearish order blocks in premium

## Trading Strategy
1. **Buy in Discount, Sell in Premium**: Core SMC principle
2. **HTF Bias**: Use higher timeframe to determine if you should buy or sell
3. **Entry Zones**: Only take longs in discount during bullish bias, shorts in premium during bearish bias

## Risk Management
Trading against this principle (buying in premium during bearish HTF) is low probability and should be avoided.`,
            videoUrl: null,
            order: 3,
          },
        ],
      },
    },
  })

  // Module 4: Entry Models
  const module4 = await prisma.module.upsert({
    where: { order: 4 },
    update: {},
    create: {
      title: 'Entry Models',
      description: 'Learn high-probability entry setups combining multiple SMC concepts for confluence.',
      order: 4,
      lessons: {
        create: [
          {
            title: 'Multi-Timeframe Analysis',
            content: `# Multi-Timeframe Analysis

Trading with multiple timeframe analysis dramatically increases win rate by ensuring all timeframes align.

## The Three-Timeframe Approach

### Higher Timeframe (HTF)
- **Purpose**: Determine overall bias (bullish or bearish)
- **Swing**: Daily (D1)
- **Intraday**: 4-Hour (H4)
- **Scalping**: 1-Hour (H1)
- **Look for**: Latest BOS direction sets the bias

### Mid Timeframe (MTF)
- **Purpose**: Identify structure and key zones
- **Swing**: 4-Hour (H4)
- **Intraday**: 1-Hour (H1)
- **Scalping**: 15-Minute (M15)
- **Look for**: Order blocks, FVGs, liquidity pools

### Lower Timeframe (LTF)
- **Purpose**: Precise entry timing
- **Swing**: 1-Hour (H1)
- **Intraday**: 15-Minute (M15)
- **Scalping**: 5-Minute (M5)
- **Look for**: Entry confirmation, refined stop loss

## Alignment Rule
Only trade when:
- HTF bias is clear (bullish or bearish)
- MTF shows valid setup (OB/FVG in correct zone)
- LTF confirms entry (CHoCH, BOS, or displacement)`,
            videoUrl: null,
            order: 1,
          },
          {
            title: 'Confluence Scoring System',
            content: `# Confluence Scoring System

Confluence is the combination of multiple factors supporting your trade. Higher confluence = higher probability.

## The 5 Confluence Factors

### 1. HTF Bias Alignment (+1)
- Trade direction matches HTF trend
- Example: Bullish HTF + long trade

### 2. Liquidity Sweep (+1)
- Price swept liquidity before setup
- Example: Equal highs taken before bearish OB

### 3. BOS/CHoCH Confirmation (+1)
- Structure break confirms direction
- Example: Bullish BOS before long entry

### 4. Order Block at Entry (+1)
- Entry zone is a valid OB
- Better if OB is fresh and unmitigated

### 5. FVG Confluence (+1)
- FVG overlaps with OB
- Increases probability significantly

## Minimum Requirements
- **3/5 Confluence**: Acceptable for trading
- **4/5 Confluence**: High probability setup
- **5/5 Confluence**: Premium setup (rare)

## Example High-Confluence Setup
1. [x] HTF Daily shows bullish BOS
2. [x] Price sweeps equal lows (liquidity)
3. [x] H1 shows bullish CHoCH (reversal)
4. [x] Bullish OB in discount zone
5. [x] FVG overlaps with OB
= 5/5 Confluence`,
            videoUrl: null,
            order: 2,
          },
          {
            title: 'Entry, Stop Loss, and Take Profit',
            content: `# Entry, Stop Loss, and Take Profit

Proper trade management is crucial for long-term profitability.

## Entry Execution

### Entry Zone
- Place limit order at OB boundary (top for shorts, bottom for longs)
- Or use market order on LTF confirmation candle
- Entry should be in correct premium/discount zone

### Entry Confirmation
- **Conservative**: Wait for rejection wick or engulfing pattern
- **Aggressive**: Enter on first touch of OB/FVG

## Stop Loss Placement

### Below/Above Order Block
- **Long**: SL below OB low with small buffer
- **Short**: SL above OB high with small buffer
- Buffer: ~0.01% of price to avoid stop hunts

### SL Tips
- Never move SL closer
- Don't use tight SL that invalidates setup
- OB invalidation = trade idea is wrong

## Take Profit Strategy

### TP1 (Partial Exit)
- Previous swing high/low
- Take 50% profit
- Move SL to breakeven

### TP2 (Full Exit)
- Next liquidity pool
- Opposite premium/discount zone
- Unmitigated OB on opposing side

## Risk:Reward Ratio
- Minimum 1:2 (risk $1 to make $2)
- Ideal 1:3 or higher
- Calculate before entering trade
- Reject setups with poor R:R`,
            videoUrl: null,
            order: 3,
          },
          {
            title: 'Common Mistakes to Avoid',
            content: `# Common Mistakes to Avoid

Learn from common pitfalls to accelerate your SMC journey.

## 1. Trading Against HTF Bias
**Problem**: Taking shorts when HTF is bullish
**Solution**: Always check HTF before entering. Only trade WITH the bias.

## 2. Entering in Wrong Zone
**Problem**: Buying in premium during bullish bias
**Solution**: Buy in discount zones, sell in premium zones. Wait for price to reach correct zone.

## 3. Ignoring Confluence
**Problem**: Trading every OB without checking other factors
**Solution**: Require minimum 3/5 confluence score before entering.

## 4. Poor Risk Management
**Problem**: Risking 5-10% per trade, no position sizing
**Solution**: Risk maximum 1-2% per trade. Calculate position size based on SL distance.

## 5. No Trade Journal
**Problem**: Repeating same mistakes without awareness
**Solution**: Log every trade with confluence factors, outcome, and lessons learned.

## 6. Overtrading
**Problem**: Forcing trades when no valid setup exists
**Solution**: Wait for high-confluence setups. Quality over quantity.

## 7. Moving Stop Loss
**Problem**: Moving SL closer or removing it when price approaches
**Solution**: Set SL at OB invalidation and never touch it. If hit, setup was invalid.

## 8. Ignoring Market Context
**Problem**: Trading during low-volume times or major news
**Solution**: Avoid trading during Asian session (low volume) and high-impact news events.`,
            videoUrl: null,
            order: 4,
          },
        ],
      },
    },
  })

  // Module 5: Live Practice
  const module5 = await prisma.module.upsert({
    where: { order: 5 },
    update: {},
    create: {
      title: 'Live Practice',
      description: 'Apply your knowledge with interactive chart markup practice and historical setup analysis.',
      order: 5,
      lessons: {
        create: [
          {
            title: 'Chart Markup Practice',
            content: `# Chart Markup Practice

Practice identifying and marking SMC concepts on real charts.

## What You'll Practice
- Identifying swing highs and lows
- Marking order blocks (bullish and bearish)
- Spotting fair value gaps
- Drawing liquidity zones
- Labeling BOS and CHoCH points

## How It Works
1. You'll receive a historical chart
2. Use drawing tools to mark zones
3. Submit your markup for AI grading
4. Receive detailed feedback on accuracy

## Grading Criteria
- **Order Blocks**: Are OBs at correct candles?
- **FVGs**: Are gaps identified with correct 3-candle pattern?
- **Liquidity**: Are equal highs/lows marked?
- **Structure**: Are BOS/CHoCH labeled correctly?

## Tips for Success
- Start with higher timeframes for clarity
- Mark obvious levels first
- Don't overthink - trust the patterns
- Review feedback to improve

Visit the Practice page to start marking charts!`,
            videoUrl: null,
            order: 1,
          },
          {
            title: 'Historical Setup Analysis',
            content: `# Historical Setup Analysis

Study real historical setups to understand how SMC concepts play out in live markets.

## What You'll Learn
- How institutional moves develop
- Common patterns before big moves
- Why certain setups win or lose
- Real-world application of theory

## Walkthrough Features
1. **Step-by-Step Narration**: AI guides you through the setup
2. **HTF to LTF Analysis**: See multi-timeframe alignment
3. **Entry Timing**: Understand why timing matters
4. **Outcome Review**: Learn from both wins and losses

## Sample Setups Include
- Liquidity sweep reversals
- Trend continuation after BOS
- Failed breakouts (CHoCH signals)
- High-confluence entries with 5/5 score

## How to Use
1. Select a historical setup
2. Follow the narration step-by-step
3. Observe how price action unfolds
4. Note the confluence factors
5. Study the outcome

Visit the Walkthroughs page to explore setups!`,
            videoUrl: null,
            order: 2,
          },
          {
            title: 'Candle Replay Mode',
            content: `# Candle Replay Mode

Experience the market as it develops in real-time using candle replay.

## What is Candle Replay?
Candle replay allows you to:
- Load historical chart data
- Reveal candles one at a time
- Make predictions before seeing outcome
- Practice real-time decision making

## How to Use Replay Mode
1. Load a historical chart
2. Use play/pause controls
3. Step forward/backward through candles
4. Adjust playback speed
5. Mark your zones as price develops

## Practice Exercises
- **Exercise 1**: Identify the trend change
  - Watch for CHoCH signals
  - Mark where you'd expect reversal
  
- **Exercise 2**: Find entry zones
  - Wait for liquidity sweep
  - Mark OB when it forms
  - Set your entry, SL, TP
  
- **Exercise 3**: Multi-timeframe practice
  - Start on HTF to get bias
  - Switch to MTF for setup
  - Use LTF for entry timing

## Benefits
- Builds pattern recognition
- Improves decision-making speed
- Safe practice without risk
- Instant feedback on predictions`,
            videoUrl: null,
            order: 3,
          },
        ],
      },
    },
  })

  // Get lesson IDs for Module 1 to add quiz questions
  const module1Lessons = await prisma.lesson.findMany({
    where: { moduleId: module1.id },
    orderBy: { order: 'asc' },
  })

  // Quiz questions for Lesson 1: Introduction to Smart Money Concepts
  if (module1Lessons[0]) {
    await prisma.quizQuestion.upsert({
      where: { lessonId_order: { lessonId: module1Lessons[0].id, order: 1 } },
      update: {},
      create: {
        lessonId: module1Lessons[0].id,
        question: 'What is the primary focus of Smart Money Concepts (SMC)?',
        options: JSON.stringify([
          'Following traditional retail indicators',
          'Understanding how institutional traders move markets',
          'Day trading penny stocks',
          'Using complex mathematical algorithms'
        ]),
        correctAnswer: 'Understanding how institutional traders move markets',
        explanation: 'SMC focuses on understanding how institutional traders (banks, hedge funds) move the markets, rather than relying on traditional retail indicators.',
        order: 1,
      },
    })

    await prisma.quizQuestion.upsert({
      where: { lessonId_order: { lessonId: module1Lessons[0].id, order: 2 } },
      update: {},
      create: {
        lessonId: module1Lessons[0].id,
        question: 'Which of the following is NOT a key principle of SMC?',
        options: JSON.stringify([
          'Following the Smart Money',
          'Understanding Market Structure',
          'Using lagging indicators',
          'Identifying Fair Value Gaps'
        ]),
        correctAnswer: 'Using lagging indicators',
        explanation: 'SMC focuses on forward-looking market structure rather than lagging indicators. The key principles include following smart money, market structure, liquidity, FVGs, and Order Blocks.',
        order: 2,
      },
    })

    await prisma.quizQuestion.upsert({
      where: { lessonId_order: { lessonId: module1Lessons[0].id, order: 3 } },
      update: {},
      create: {
        lessonId: module1Lessons[0].id,
        question: 'What does BOS stand for in SMC?',
        options: JSON.stringify([
          'Break of Support',
          'Break of Structure',
          'Bullish Order Signal',
          'Base of Swing'
        ]),
        correctAnswer: 'Break of Structure',
        explanation: 'BOS stands for Break of Structure, which indicates a continuation of the current trend when a key level is broken.',
        order: 3,
      },
    })
  }

  // Quiz questions for Lesson 2: Market Participants and Liquidity
  if (module1Lessons[1]) {
    await prisma.quizQuestion.upsert({
      where: { lessonId_order: { lessonId: module1Lessons[1].id, order: 1 } },
      update: {},
      create: {
        lessonId: module1Lessons[1].id,
        question: 'Why do institutional traders need liquidity pools?',
        options: JSON.stringify([
          'To pay lower fees',
          'To fill their large orders without significantly affecting price',
          'To avoid regulations',
          'To trade faster than retail traders'
        ]),
        correctAnswer: 'To fill their large orders without significantly affecting price',
        explanation: 'Institutions have large position sizes and cannot enter/exit quickly without affecting price. They need liquidity pools (areas with many stop losses and pending orders) to fill their orders efficiently.',
        order: 1,
      },
    })

    await prisma.quizQuestion.upsert({
      where: { lessonId_order: { lessonId: module1Lessons[1].id, order: 2 } },
      update: {},
      create: {
        lessonId: module1Lessons[1].id,
        question: 'What is a liquidity sweep?',
        options: JSON.stringify([
          'When price consolidates in a tight range',
          'When price moves to take out stops before reversing',
          'When volume increases significantly',
          'When multiple timeframes align'
        ]),
        correctAnswer: 'When price moves to take out stops before reversing',
        explanation: 'A liquidity sweep occurs when price moves to take out stop losses at obvious levels before reversing in the opposite direction. This is a key SMC concept for identifying potential entry points.',
        order: 2,
      },
    })

    await prisma.quizQuestion.upsert({
      where: { lessonId_order: { lessonId: module1Lessons[1].id, order: 3 } },
      update: {},
      create: {
        lessonId: module1Lessons[1].id,
        question: 'Which of the following is a common liquidity zone?',
        options: JSON.stringify([
          'Moving average crossovers',
          'Equal highs or lows',
          'RSI divergence',
          'Bollinger Band squeeze'
        ]),
        correctAnswer: 'Equal highs or lows',
        explanation: 'Equal highs/lows (double tops/bottoms) are common liquidity zones where many retail traders place stop losses. Other examples include obvious support/resistance levels, round numbers, and trendline breaks.',
        order: 3,
      },
    })
  }

  // Quiz questions for Lesson 3: Price Action Basics
  if (module1Lessons[2]) {
    await prisma.quizQuestion.upsert({
      where: { lessonId_order: { lessonId: module1Lessons[2].id, order: 1 } },
      update: {},
      create: {
        lessonId: module1Lessons[2].id,
        question: 'In SMC, what do displacement candles indicate?',
        options: JSON.stringify([
          'Market uncertainty',
          'Institutional interest',
          'Low volume periods',
          'Technical indicator signals'
        ]),
        correctAnswer: 'Institutional interest',
        explanation: 'Displacement candles are large candles that show strong directional movement, indicating institutional interest and participation in the market.',
        order: 1,
      },
    })

    await prisma.quizQuestion.upsert({
      where: { lessonId_order: { lessonId: module1Lessons[2].id, order: 2 } },
      update: {},
      create: {
        lessonId: module1Lessons[2].id,
        question: 'What is the relationship between higher and lower timeframes?',
        options: JSON.stringify([
          'They are completely independent',
          'Lower timeframes control higher timeframes',
          'Higher timeframes control lower timeframes',
          'They have no correlation'
        ]),
        correctAnswer: 'Higher timeframes control lower timeframes',
        explanation: 'Higher timeframes control lower timeframes. A bullish higher timeframe will eventually pull price up even if lower timeframes show bearish structure temporarily.',
        order: 2,
      },
    })

    await prisma.quizQuestion.upsert({
      where: { lessonId_order: { lessonId: module1Lessons[2].id, order: 3 } },
      update: {},
      create: {
        lessonId: module1Lessons[2].id,
        question: 'What does a rejection wick represent in SMC?',
        options: JSON.stringify([
          'Successful level break',
          'Failed attempts to break levels',
          'Strong trend continuation',
          'Volume increase'
        ]),
        correctAnswer: 'Failed attempts to break levels',
        explanation: 'Rejection wicks represent failed attempts to break key levels. They show that price was pushed back, often indicating the presence of institutional orders defending that level.',
        order: 3,
      },
    })
  }

  // Historical Setups
  const setup1Data = {
    symbol: 'XAUUSD',
    date: new Date('2024-03-15T10:30:00Z'),
    outcome: 'WIN',
    notes: 'Bullish liquidity sweep on H4 followed by strong rally from discount zone. HTF bias was bullish (D1 showing BOS). Price swept equal lows, then tapped into a bullish order block. Entry at 2050, TP1 at 2075 (previous swing high), TP2 at 2095 (unswept liquidity). Result: TP2 hit for 450 pips profit.',
    priceData: [
      { time: '2024-03-10', open: 2070, high: 2075, low: 2065, close: 2068 },
      { time: '2024-03-11', open: 2068, high: 2072, low: 2060, close: 2062 },
      { time: '2024-03-12', open: 2062, high: 2065, low: 2055, close: 2058 },
      { time: '2024-03-13', open: 2058, high: 2060, low: 2050, close: 2052 },
      { time: '2024-03-14', open: 2052, high: 2056, low: 2048, close: 2055 },
      { time: '2024-03-15', open: 2055, high: 2058, low: 2048, close: 2051 },
      { time: '2024-03-16', open: 2051, high: 2053, low: 2045, close: 2046 },
      { time: '2024-03-17', open: 2046, high: 2049, low: 2044, close: 2047 },
      { time: '2024-03-18', open: 2047, high: 2062, low: 2046, close: 2060 },
      { time: '2024-03-19', open: 2060, high: 2078, low: 2059, close: 2076 },
      { time: '2024-03-20', open: 2076, high: 2097, low: 2074, close: 2095 },
      { time: '2024-03-21', open: 2095, high: 2102, low: 2090, close: 2098 }
    ]
  }
  const setup1 = await prisma.historicalSetup.upsert({
    where: { id: 'setup-001' },
    update: setup1Data,
    create: { id: 'setup-001', ...setup1Data }
  })

  const setup2Data = {
    symbol: 'XAGUSD',
    date: new Date('2024-04-22T08:00:00Z'),
    outcome: 'LOSS',
    notes: 'Failed bearish setup - entered premium zone sell but HTF showed bullish BOS. Ignored HTF bias, focused only on LTF CHoCH. Entry at 28.50, SL at 28.80, TP1 at 27.90. Price continued higher, SL hit for -30 pips loss. Key lesson: Always align with HTF bias.',
    priceData: [
      { time: '2024-04-15', open: 27.50, high: 27.65, low: 27.40, close: 27.55 },
      { time: '2024-04-16', open: 27.55, high: 27.80, low: 27.50, close: 27.75 },
      { time: '2024-04-17', open: 27.75, high: 27.95, low: 27.70, close: 27.90 },
      { time: '2024-04-18', open: 27.90, high: 28.10, low: 27.85, close: 28.05 },
      { time: '2024-04-19', open: 28.05, high: 28.20, low: 27.95, close: 28.15 },
      { time: '2024-04-20', open: 28.15, high: 28.25, low: 28.00, close: 28.20 },
      { time: '2024-04-21', open: 28.20, high: 28.35, low: 28.15, close: 28.30 },
      { time: '2024-04-22', open: 28.30, high: 28.55, low: 28.25, close: 28.50 },
      { time: '2024-04-23', open: 28.50, high: 28.85, low: 28.45, close: 28.82 },
      { time: '2024-04-24', open: 28.82, high: 29.10, low: 28.75, close: 29.05 },
      { time: '2024-04-25', open: 29.05, high: 29.25, low: 28.95, close: 29.18 }
    ]
  }
  const setup2 = await prisma.historicalSetup.upsert({
    where: { id: 'setup-002' },
    update: setup2Data,
    create: { id: 'setup-002', ...setup2Data }
  })

  const setup3Data = {
    symbol: 'US30',
    date: new Date('2024-05-10T14:30:00Z'),
    outcome: 'WIN',
    notes: 'High-confluence bearish setup (5/5 score). HTF bearish bias, liquidity sweep of equal highs on H1, CHoCH confirmation, entry at bearish OB in premium zone with FVG confluence. Entry at 38500, SL at 38650, TP1 at 38200, TP2 at 37950. TP2 hit for +550 points.',
    priceData: [
      { time: '2024-05-03', open: 38100, high: 38180, low: 38050, close: 38150 },
      { time: '2024-05-04', open: 38150, high: 38250, low: 38120, close: 38220 },
      { time: '2024-05-05', open: 38220, high: 38300, low: 38180, close: 38280 },
      { time: '2024-05-06', open: 38280, high: 38380, low: 38250, close: 38350 },
      { time: '2024-05-07', open: 38350, high: 38420, low: 38300, close: 38380 },
      { time: '2024-05-08', open: 38380, high: 38450, low: 38340, close: 38400 },
      { time: '2024-05-09', open: 38400, high: 38480, low: 38350, close: 38350 },
      { time: '2024-05-10', open: 38350, high: 38520, low: 38340, close: 38500 },
      { time: '2024-05-11', open: 38500, high: 38530, low: 38480, close: 38490 },
      { time: '2024-05-12', open: 38490, high: 38495, low: 38150, close: 38180 },
      { time: '2024-05-13', open: 38180, high: 38220, low: 37920, close: 37950 },
      { time: '2024-05-14', open: 37950, high: 38050, low: 37900, close: 38020 }
    ]
  }
  const setup3 = await prisma.historicalSetup.upsert({
    where: { id: 'setup-003' },
    update: setup3Data,
    create: { id: 'setup-003', ...setup3Data }
  })

  const setup4Data = {
    symbol: 'US100',
    date: new Date('2024-06-05T09:15:00Z'),
    outcome: 'WIN',
    notes: 'Bullish continuation after BOS on H4. Discount zone entry with OB support. Confluence: HTF bias aligned, FVG fill, liquidity sweep below. Entry at 15100, TP1 at 15250, TP2 at 15380. TP1 hit quickly, TP2 hit next day for +280 points total.',
    priceData: [
      { time: '2024-05-28', open: 15200, high: 15250, low: 15180, close: 15220 },
      { time: '2024-05-29', open: 15220, high: 15240, low: 15150, close: 15160 },
      { time: '2024-05-30', open: 15160, high: 15180, low: 15100, close: 15120 },
      { time: '2024-05-31', open: 15120, high: 15140, low: 15050, close: 15070 },
      { time: '2024-06-01', open: 15070, high: 15100, low: 15040, close: 15085 },
      { time: '2024-06-02', open: 15085, high: 15095, low: 15060, close: 15075 },
      { time: '2024-06-03', open: 15075, high: 15090, low: 15055, close: 15080 },
      { time: '2024-06-04', open: 15080, high: 15088, low: 15065, close: 15078 },
      { time: '2024-06-05', open: 15080, high: 15095, low: 15070, close: 15090 },
      { time: '2024-06-06', open: 15090, high: 15120, low: 15085, close: 15110 },
      { time: '2024-06-07', open: 15110, high: 15265, low: 15105, close: 15255 },
      { time: '2024-06-08', open: 15255, high: 15390, low: 15240, close: 15380 }
    ]
  }
  const setup4 = await prisma.historicalSetup.upsert({
    where: { id: 'setup-004' },
    update: setup4Data,
    create: { id: 'setup-004', ...setup4Data }
  })

  const setup5Data = {
    symbol: 'US500',
    date: new Date('2024-07-18T15:00:00Z'),
    outcome: 'BREAKEVEN',
    notes: 'Bearish setup with partial profit. Entry at premium OB after liquidity sweep. Price moved to TP1 but reversed before TP2. Moved SL to breakeven after TP1 hit, then stopped out at entry. Result: Small profit from partial close at TP1. Lesson: Secure profits with breakeven stops.',
    priceData: [
      { time: '2024-07-11', open: 5420, high: 5435, low: 5415, close: 5430 },
      { time: '2024-07-12', open: 5430, high: 5450, low: 5425, close: 5445 },
      { time: '2024-07-13', open: 5445, high: 5460, low: 5440, close: 5455 },
      { time: '2024-07-14', open: 5455, high: 5468, low: 5450, close: 5462 },
      { time: '2024-07-15', open: 5462, high: 5475, low: 5458, close: 5470 },
      { time: '2024-07-16', open: 5470, high: 5482, low: 5465, close: 5478 },
      { time: '2024-07-17', open: 5478, high: 5488, low: 5472, close: 5480 },
      { time: '2024-07-18', open: 5480, high: 5492, low: 5478, close: 5485 },
      { time: '2024-07-19', open: 5485, high: 5488, low: 5455, close: 5458 },
      { time: '2024-07-20', open: 5458, high: 5490, low: 5455, close: 5485 },
      { time: '2024-07-21', open: 5485, high: 5495, low: 5480, close: 5490 }
    ]
  }
  const setup5 = await prisma.historicalSetup.upsert({
    where: { id: 'setup-005' },
    update: setup5Data,
    create: { id: 'setup-005', ...setup5Data }
  })

  const setup6Data = {
    symbol: 'XAUUSD',
    date: new Date('2024-08-12T11:00:00Z'),
    outcome: 'WIN',
    notes: 'Textbook bearish liquidity grab. Equal highs swept on M15, immediate rejection from premium zone OB. HTF showed bearish BOS on H4. Entry at 2435, SL at 2445, TP1 at 2415, TP2 at 2395. Both targets hit within 6 hours for +400 pips.',
    priceData: [
      { time: '2024-08-05', open: 2380, high: 2395, low: 2375, close: 2390 },
      { time: '2024-08-06', open: 2390, high: 2405, low: 2385, close: 2400 },
      { time: '2024-08-07', open: 2400, high: 2415, low: 2395, close: 2410 },
      { time: '2024-08-08', open: 2410, high: 2422, low: 2405, close: 2418 },
      { time: '2024-08-09', open: 2418, high: 2428, low: 2415, close: 2425 },
      { time: '2024-08-10', open: 2425, high: 2432, low: 2420, close: 2428 },
      { time: '2024-08-11', open: 2428, high: 2435, low: 2425, close: 2430 },
      { time: '2024-08-12', open: 2428, high: 2437, low: 2426, close: 2435 },
      { time: '2024-08-13', open: 2435, high: 2436, low: 2410, close: 2413 },
      { time: '2024-08-14', open: 2413, high: 2418, low: 2392, close: 2395 },
      { time: '2024-08-15', open: 2395, high: 2402, low: 2388, close: 2398 }
    ]
  }
  const setup6 = await prisma.historicalSetup.upsert({
    where: { id: 'setup-006' },
    update: setup6Data,
    create: { id: 'setup-006', ...setup6Data }
  })

  const setup7Data = {
    symbol: 'XAGUSD',
    date: new Date('2024-09-03T13:30:00Z'),
    outcome: 'LOSS',
    notes: 'Premature entry - entered before CHoCH confirmation. Saw FVG and OB alignment but price continued lower without confirming structure break. Entry at 26.80, SL at 26.50, hit for -30 pips. Lesson: Wait for confirmation, don\'t anticipate.',
    priceData: [
      { time: '2024-08-27', open: 27.50, high: 27.60, low: 27.40, close: 27.45 },
      { time: '2024-08-28', open: 27.45, high: 27.55, low: 27.30, close: 27.35 },
      { time: '2024-08-29', open: 27.35, high: 27.45, low: 27.20, close: 27.25 },
      { time: '2024-08-30', open: 27.25, high: 27.35, low: 27.10, close: 27.15 },
      { time: '2024-08-31', open: 27.15, high: 27.25, low: 27.00, close: 27.05 },
      { time: '2024-09-01', open: 27.05, high: 27.10, low: 26.90, close: 26.95 },
      { time: '2024-09-02', open: 26.95, high: 27.00, low: 26.85, close: 26.90 },
      { time: '2024-09-03', open: 26.90, high: 26.95, low: 26.75, close: 26.80 },
      { time: '2024-09-04', open: 26.80, high: 26.85, low: 26.40, close: 26.45 },
      { time: '2024-09-05', open: 26.45, high: 26.60, low: 26.35, close: 26.50 },
      { time: '2024-09-06', open: 26.50, high: 26.55, low: 26.30, close: 26.40 }
    ]
  }
  const setup7 = await prisma.historicalSetup.upsert({
    where: { id: 'setup-007' },
    update: setup7Data,
    create: { id: 'setup-007', ...setup7Data }
  })

  const setup8Data = {
    symbol: 'US30',
    date: new Date('2024-10-07T16:00:00Z'),
    outcome: 'WIN',
    notes: 'Strong bullish trend continuation. BOS on D1, retracement to discount H1 OB with FVG fill. Multiple touches of OB provided excellent entry. Entry at 41200, SL at 41000, TP1 at 41500, TP2 at 41750. TP2 hit in 2 days for +550 points.',
    priceData: [
      { time: '2024-09-30', open: 40800, high: 40900, low: 40750, close: 40880 },
      { time: '2024-10-01', open: 40880, high: 40980, low: 40850, close: 40950 },
      { time: '2024-10-02', open: 40950, high: 41050, low: 40920, close: 41020 },
      { time: '2024-10-03', open: 41020, high: 41100, low: 40980, close: 41080 },
      { time: '2024-10-04', open: 41080, high: 41150, low: 41050, close: 41120 },
      { time: '2024-10-05', open: 41120, high: 41180, low: 41080, close: 41150 },
      { time: '2024-10-06', open: 41150, high: 41200, low: 41100, close: 41160 },
      { time: '2024-10-07', open: 41150, high: 41220, low: 41140, close: 41200 },
      { time: '2024-10-08', open: 41200, high: 41380, low: 41190, close: 41370 },
      { time: '2024-10-09', open: 41370, high: 41520, low: 41360, close: 41510 },
      { time: '2024-10-10', open: 41510, high: 41780, low: 41500, close: 41755 }
    ]
  }
  const setup8 = await prisma.historicalSetup.upsert({
    where: { id: 'setup-008' },
    update: setup8Data,
    create: { id: 'setup-008', ...setup8Data }
  })

  const setup9Data = {
    symbol: 'US100',
    date: new Date('2024-11-14T10:30:00Z'),
    outcome: 'WIN',
    notes: 'Scalping setup on M15 timeframe. Quick liquidity sweep and reversal from OB. Entry at 16580, SL at 16600, TP at 16540. Hit TP in 45 minutes for +40 points. Low R:R (2:1) but high probability with tight stop.',
    priceData: [
      { time: '2024-11-14T08:00', open: 16520, high: 16535, low: 16515, close: 16530 },
      { time: '2024-11-14T08:15', open: 16530, high: 16545, low: 16525, close: 16540 },
      { time: '2024-11-14T08:30', open: 16540, high: 16555, low: 16535, close: 16550 },
      { time: '2024-11-14T08:45', open: 16550, high: 16560, low: 16545, close: 16555 },
      { time: '2024-11-14T09:00', open: 16555, high: 16565, low: 16550, close: 16560 },
      { time: '2024-11-14T09:15', open: 16560, high: 16572, low: 16555, close: 16568 },
      { time: '2024-11-14T09:30', open: 16568, high: 16578, low: 16565, close: 16575 },
      { time: '2024-11-14T09:45', open: 16575, high: 16585, low: 16570, close: 16580 },
      { time: '2024-11-14T10:00', open: 16570, high: 16595, low: 16568, close: 16580 },
      { time: '2024-11-14T10:15', open: 16580, high: 16585, low: 16575, close: 16578 },
      { time: '2024-11-14T10:30', open: 16578, high: 16580, low: 16535, close: 16540 }
    ]
  }
  const setup9 = await prisma.historicalSetup.upsert({
    where: { id: 'setup-009' },
    update: setup9Data,
    create: { id: 'setup-009', ...setup9Data }
  })

  const setup10Data = {
    symbol: 'US500',
    date: new Date('2024-12-01T14:00:00Z'),
    outcome: 'WIN',
    notes: 'Perfect bearish reversal setup. HTF CHoCH on D1, premium zone rejection, liquidity sweep of triple top, FVG confluence. Entry at 5925, SL at 5950, TP1 at 5875, TP2 at 5835. Both TPs hit within 3 days for +90 points total. 5/5 confluence score.',
    priceData: [
      { time: '2024-11-24', open: 5850, high: 5865, low: 5845, close: 5860 },
      { time: '2024-11-25', open: 5860, high: 5878, low: 5855, close: 5875 },
      { time: '2024-11-26', open: 5875, high: 5890, low: 5870, close: 5885 },
      { time: '2024-11-27', open: 5885, high: 5900, low: 5880, close: 5895 },
      { time: '2024-11-28', open: 5895, high: 5910, low: 5890, close: 5905 },
      { time: '2024-11-29', open: 5905, high: 5918, low: 5900, close: 5915 },
      { time: '2024-11-30', open: 5915, high: 5925, low: 5910, close: 5920 },
      { time: '2024-12-01', open: 5920, high: 5930, low: 5918, close: 5925 },
      { time: '2024-12-02', open: 5925, high: 5928, low: 5870, close: 5873 },
      { time: '2024-12-03', open: 5873, high: 5880, low: 5830, close: 5835 },
      { time: '2024-12-04', open: 5835, high: 5845, low: 5820, close: 5840 }
    ]
  }
  const setup10 = await prisma.historicalSetup.upsert({
    where: { id: 'setup-010' },
    update: setup10Data,
    create: { id: 'setup-010', ...setup10Data }
  })

  console.log('Database seeded successfully!')
  console.log(`Created ${5} modules with lessons:`)
  console.log(`- Module 1: ${module1.title} (3 lessons with 9 quiz questions)`)
  console.log(`- Module 2: ${module2.title} (3 lessons)`)
  console.log(`- Module 3: ${module3.title} (3 lessons)`)
  console.log(`- Module 4: ${module4.title} (4 lessons)`)
  console.log(`- Module 5: ${module5.title} (3 lessons)`)
  console.log(`Created ${10} historical setups (6 wins, 2 losses, 1 breakeven, 1 loss)`)
}

main()
  .then(async () => {
    await prisma.$disconnect()
  })
  .catch(async (e) => {
    console.error(e)
    await prisma.$disconnect()
    process.exit(1)
  })
