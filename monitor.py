"""
Polymarket Monitor: Fed Rate Decision
Monitors news for signals about the Federal Reserve's next interest rate
decision and returns a prediction: CUT, HOLD, or HIKE.

Tracks:
- FOMC meeting statements and minutes
- Fed governor speeches and comments
- CPI, jobs, and inflation data releases
- Market expectations (CME FedWatch-style signals)
"""

import os
import re
import time
import json
import logging
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Optional
from urllib.parse import quote

import feedparser
import requests
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

NEWSDATA_API_KEY = os.getenv("NEWSDATA_API_KEY", "")

# Google News RSS search queries
RSS_QUERIES = [
    "Federal Reserve interest rate decision",
    "FOMC rate decision",
    "Fed rate cut",
    "Fed rate hike",
    "Fed holds rates",
    "Fed pause rates",
    "Jerome Powell interest rate",
    "Fed funds rate March 2026",
    "CPI inflation data",
    "Federal Reserve monetary policy",
]

NEWSDATA_QUERY = "Federal Reserve rate decision OR FOMC OR Fed rate cut OR Fed rate hike"

# --- Signal patterns for each outcome ---

CUT_SIGNALS = [
    r"fed\s+(cuts?|slashes?|lowers?|reduces?|eases?)\s+(interest\s+)?rates?",
    r"rate\s+cut\s+(expected|likely|imminent|confirmed|announced)",
    r"fomc\s+(cuts?|lowers?|reduces?)\s+rates?",
    r"(25|50|75|100)\s*(bp|bps|basis\s+points?)\s+(cut|reduction|decrease)",
    r"powell\s+.{0,30}(cut|lower|ease|dovish)",
    r"dovish\s+(fed|fomc|powell|stance|pivot|shift|turn)",
    r"rate\s+cut\s+odds\s+(rise|surge|jump|increase)",
    r"fed\s+easing",
    r"monetary\s+(easing|loosening|accommodation)",
    r"fed\s+pivot",
]

HOLD_SIGNALS = [
    r"fed\s+(holds?|maintains?|keeps?|leaves?|unchanged)\s+(interest\s+)?rates?",
    r"rates?\s+(unchanged|steady|on\s+hold|held\s+steady)",
    r"fomc\s+(holds?|maintains?|keeps?)\s+rates?",
    r"fed\s+pause",
    r"no\s+(rate\s+)?change",
    r"wait[\s-]and[\s-]see",
    r"data[\s-]dependent",
    r"patient\s+(approach|stance|fed|fomc)",
    r"fed\s+stands?\s+pat",
    r"rates?\s+(on\s+)?hold",
]

HIKE_SIGNALS = [
    r"fed\s+(hikes?|raises?|increases?|tightens?)\s+(interest\s+)?rates?",
    r"rate\s+hike\s+(expected|likely|imminent|confirmed|announced)",
    r"fomc\s+(hikes?|raises?|increases?)\s+rates?",
    r"(25|50|75|100)\s*(bp|bps|basis\s+points?)\s+(hike|increase|raise)",
    r"powell\s+.{0,30}(hike|raise|hawkish|tighten)",
    r"hawkish\s+(fed|fomc|powell|stance|shift|turn|surprise)",
    r"rate\s+hike\s+odds\s+(rise|surge|jump|increase)",
    r"fed\s+tightening",
    r"monetary\s+tightening",
]

# Speculative / noise patterns to discount
NOISE_SIGNALS = [
    r"could\s+(cut|hike|raise|hold)",
    r"might\s+(cut|hike|raise|hold)",
    r"may\s+(cut|hike|raise|hold)",
    r"should\s+(the\s+)?fed\s+(cut|hike|raise|hold)",
    r"betting\s+odds",
    r"polymarket",
    r"prediction\s+market",
    r"what\s+if",
    r"scenario",
    r"opinion\b",
    r"editorial\b",
]

CREDIBLE_SOURCES = {
    "reuters", "associated press", "ap news", "bbc", "cnn", "bloomberg",
    "cnbc", "wall street journal", "wsj", "new york times", "financial times",
    "ft", "washington post", "fox business", "marketwatch", "barron's",
    "the economist", "fed", "federal reserve", "federalreserve.gov",
}

IGNORED_SOURCES = {"polymarket", "predictit", "kalshi", "metaculus"}

MAX_ARTICLE_AGE_HOURS = 48  # Fed news has a longer relevance window

# ---------------------------------------------------------------------------
# RSS Layer
# ---------------------------------------------------------------------------

def parse_pub_date(date_str: str) -> Optional[datetime]:
    if not date_str:
        return None
    try:
        return parsedate_to_datetime(date_str)
    except Exception:
        return None


def is_recent(article: dict) -> bool:
    dt = parse_pub_date(article.get("published", ""))
    if dt is None:
        return True
    cutoff = datetime.now(timezone.utc) - timedelta(hours=MAX_ARTICLE_AGE_HOURS)
    return dt >= cutoff


def fetch_google_news_rss(query: str) -> list:
    url = f"https://news.google.com/rss/search?q={quote(query)}&hl=en-US&gl=US&ceid=US:en"
    feed = feedparser.parse(url)
    articles = []
    for entry in feed.entries:
        source = entry.get("source", {}).get("title", "").lower() if hasattr(entry, "source") else ""
        if any(ign in source for ign in IGNORED_SOURCES):
            continue
        articles.append({
            "title": entry.get("title", ""),
            "link": entry.get("link", ""),
            "published": entry.get("published", ""),
            "source": source,
        })
    return articles


def poll_rss() -> list:
    seen_links = set()
    all_articles = []
    for query in RSS_QUERIES:
        articles = fetch_google_news_rss(query)
        for a in articles:
            if a["link"] not in seen_links:
                seen_links.add(a["link"])
                all_articles.append(a)
    log.info(f"RSS returned {len(all_articles)} unique articles")
    return all_articles


# ---------------------------------------------------------------------------
# NewsData.io Layer
# ---------------------------------------------------------------------------

def fetch_newsdata(query: str) -> list:
    if not NEWSDATA_API_KEY:
        log.warning("No NEWSDATA_API_KEY set — skipping NewsData.io search")
        return []

    url = "https://newsdata.io/api/1/latest"
    params = {"apikey": NEWSDATA_API_KEY, "q": query, "language": "en"}
    try:
        resp = requests.get(url, params=params, timeout=15)
        resp.raise_for_status()
        data = resp.json()
        articles = []
        for item in data.get("results", []):
            articles.append({
                "title": item.get("title", ""),
                "description": item.get("description", ""),
                "link": item.get("link", ""),
                "source": (item.get("source_id") or "").lower(),
                "published": item.get("pubDate", ""),
            })
        log.info(f"NewsData.io returned {len(articles)} articles")
        return articles
    except requests.RequestException as e:
        log.error(f"NewsData.io request failed: {e}")
        return []


# ---------------------------------------------------------------------------
# Scoring Engine
# ---------------------------------------------------------------------------

def score_article(article: dict) -> dict:
    text = f"{article.get('title', '')} {article.get('description', '')}".lower()

    cut_hits = sum(1 for p in CUT_SIGNALS if re.search(p, text))
    hold_hits = sum(1 for p in HOLD_SIGNALS if re.search(p, text))
    hike_hits = sum(1 for p in HIKE_SIGNALS if re.search(p, text))
    noise_hits = sum(1 for p in NOISE_SIGNALS if re.search(p, text))

    source = article.get("source", "").lower()
    is_credible = any(cs in source for cs in CREDIBLE_SOURCES)
    boost = 2.0 if is_credible else 1.0
    penalty = noise_hits * 1.5

    return {
        "cut_score": (cut_hits * boost) - penalty,
        "hold_score": (hold_hits * boost) - penalty,
        "hike_score": (hike_hits * boost) - penalty,
        "noise_hits": noise_hits,
        "is_credible": is_credible,
    }


# ---------------------------------------------------------------------------
# Decision Logic
# ---------------------------------------------------------------------------

def evaluate(scored_articles: list) -> dict:
    """
    Aggregate scores across all articles and determine the most
    likely Fed action: CUT, HOLD, or HIKE.
    """
    total_cut = sum(a["cut_score"] for a in scored_articles if a["cut_score"] > 0)
    total_hold = sum(a["hold_score"] for a in scored_articles if a["hold_score"] > 0)
    total_hike = sum(a["hike_score"] for a in scored_articles if a["hike_score"] > 0)

    credible_cut = sum(1 for a in scored_articles if a["cut_score"] > 0 and a["is_credible"])
    credible_hold = sum(1 for a in scored_articles if a["hold_score"] > 0 and a["is_credible"])
    credible_hike = sum(1 for a in scored_articles if a["hike_score"] > 0 and a["is_credible"])

    scores = {"CUT": total_cut, "HOLD": total_hold, "HIKE": total_hike}
    credible_counts = {"CUT": credible_cut, "HOLD": credible_hold, "HIKE": credible_hike}

    total = total_cut + total_hold + total_hike
    if total == 0:
        return {
            "prediction": "HOLD",
            "confidence": 0.0,
            "reason": "No meaningful signals — defaulting to HOLD",
            "scores": scores,
            "credible_sources": credible_counts,
        }

    prediction = max(scores, key=scores.get)
    confidence = round(scores[prediction] / total, 2) if total > 0 else 0.0

    # Build top articles for each signal
    cut_articles = sorted(
        [a for a in scored_articles if a["cut_score"] > 0],
        key=lambda x: x["cut_score"], reverse=True
    )[:3]
    hold_articles = sorted(
        [a for a in scored_articles if a["hold_score"] > 0],
        key=lambda x: x["hold_score"], reverse=True
    )[:3]
    hike_articles = sorted(
        [a for a in scored_articles if a["hike_score"] > 0],
        key=lambda x: x["hike_score"], reverse=True
    )[:3]

    return {
        "prediction": prediction,
        "confidence": confidence,
        "reason": f"{prediction} leads with {scores[prediction]:.1f} score ({confidence:.0%} of total signal), backed by {credible_counts[prediction]} credible sources",
        "scores": scores,
        "credible_sources": credible_counts,
        "top_cut_articles": cut_articles,
        "top_hold_articles": hold_articles,
        "top_hike_articles": hike_articles,
    }


# ---------------------------------------------------------------------------
# File Output
# ---------------------------------------------------------------------------

LOGS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")


def save_result(result: dict, all_articles: list) -> str:
    os.makedirs(LOGS_DIR, exist_ok=True)
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    filename = f"scan_{timestamp}.json"
    filepath = os.path.join(LOGS_DIR, filename)

    output = {
        "ran_at": datetime.now(timezone.utc).isoformat(),
        "prediction": result["prediction"],
        "confidence": result["confidence"],
        "reason": result["reason"],
        "scores": result["scores"],
        "credible_sources": result["credible_sources"],
        "total_articles_scanned": len(all_articles),
        "articles": all_articles,
    }

    with open(filepath, "w") as f:
        json.dump(output, f, indent=2, default=str)

    log.info(f"Results saved to {filepath}")
    return filepath


# ---------------------------------------------------------------------------
# Main Monitor Loop
# ---------------------------------------------------------------------------

def check_once(use_newsdata: bool = True) -> dict:
    rss_articles = poll_rss()
    recent_articles = [a for a in rss_articles if is_recent(a)]
    log.info(f"Filtered to {len(recent_articles)} articles from last {MAX_ARTICLE_AGE_HOURS}h")

    scored = []
    for article in recent_articles:
        score = score_article(article)
        scored.append({**article, **score})

    if use_newsdata:
        newsdata_articles = fetch_newsdata(NEWSDATA_QUERY)
        for article in newsdata_articles:
            score = score_article(article)
            scored.append({**article, **score})

    result = evaluate(scored)
    filepath = save_result(result, scored)
    return result, scored, filepath


def monitor(interval_seconds: int = 300, use_newsdata: bool = True):
    log.info(f"Starting Fed monitor — checking every {interval_seconds}s")
    while True:
        try:
            result, scored, filepath = check_once(use_newsdata=use_newsdata)
            timestamp = datetime.now(timezone.utc).isoformat()
            summary = {k: v for k, v in result.items()
                       if k not in ("top_cut_articles", "top_hold_articles", "top_hike_articles")}
            print(json.dumps({"timestamp": timestamp, **summary}, indent=2))
        except Exception as e:
            log.error(f"Check failed: {e}")

        time.sleep(interval_seconds)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Monitor: Fed Rate Decision")
    parser.add_argument("--once", action="store_true", help="Run a single check and exit")
    parser.add_argument("--interval", type=int, default=300, help="Seconds between checks (default: 300)")
    parser.add_argument("--no-newsdata", action="store_true", help="Skip NewsData.io (RSS only)")
    args = parser.parse_args()

    if args.once:
        result, scored, filepath = check_once(use_newsdata=not args.no_newsdata)
        summary = {k: v for k, v in result.items()
                   if k not in ("top_cut_articles", "top_hold_articles", "top_hike_articles")}
        print(json.dumps(summary, indent=2))
        print(f"\nFull results saved to: {filepath}")
    else:
        monitor(interval_seconds=args.interval, use_newsdata=not args.no_newsdata)
