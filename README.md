# Polymarket Monitor: Fed Rate Decision

A news monitoring tool that predicts the Federal Reserve's next interest rate decision — **CUT**, **HOLD**, or **HIKE** — by scanning real-time news sources and scoring sentiment signals.

## How It Works

### Architecture

Same two-layer design as the Iran strike monitor:

```
Layer 1: Google News RSS (free, unlimited)
   |-- 10 search queries covering FOMC, Powell, CPI, rates
   |-- Filters to articles from last 48 hours
   |-- Scores each article for CUT / HOLD / HIKE signals
   |
   v
Layer 2: NewsData.io API (optional, 200 credits/day)
   |-- Deep search for confirmation
   |
   v
Decision Engine --> { "prediction": "CUT/HOLD/HIKE", "confidence": 0.0-1.0 }
```

### Scoring

Each article is scored against three sets of regex patterns:

- **CUT signals**: "fed cuts rates", "dovish pivot", "rate cut expected", "25bp reduction"
- **HOLD signals**: "fed holds rates", "rates unchanged", "wait-and-see", "data-dependent"
- **HIKE signals**: "fed hikes rates", "hawkish surprise", "monetary tightening"

Credible sources (Reuters, Bloomberg, CNBC, WSJ, Fed.gov) get a **2x score boost**. Speculative/opinion language gets penalized.

### Output

Returns whichever signal (CUT/HOLD/HIKE) has the highest aggregate score, plus confidence as a percentage of total signal strength.

## Setup

```bash
pip install -r requirements.txt

# Optional: NewsData.io key for deeper search
cp .env.example .env
```

## Usage

```bash
# Single check (RSS only)
python3 monitor.py --once --no-newsdata

# Single check with NewsData.io
python3 monitor.py --once

# Continuous monitoring every 5 minutes
python3 monitor.py

# Custom interval
python3 monitor.py --interval 600
```

## Sample Output

```json
{
  "prediction": "HOLD",
  "confidence": 0.55,
  "reason": "HOLD leads with 12.0 score (55% of total signal), backed by 4 credible sources",
  "scores": { "CUT": 6.0, "HOLD": 12.0, "HIKE": 2.0 },
  "credible_sources": { "CUT": 2, "HOLD": 4, "HIKE": 1 }
}
```

## Files

```
polymarket-fed-monitor/
├── monitor.py         # Main script
├── requirements.txt   # Python dependencies
├── .env.example       # API key template
├── README.md          # This file
└── logs/              # Timestamped scan results
```
