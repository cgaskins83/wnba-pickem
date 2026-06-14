"""
market_odds.py — Phase 2: market consensus + divergence engine.

Pulls WNBA player prop odds from The Odds API (FanDuel/DraftKings),
devigs them into true probabilities, stores everything raw, and produces
a divergence report against standard PrizePicks lines.

Env: ODDS_API_KEY (Render environment variable)

Scheduler registration (add to start_scheduler in scheduler.py):
    scheduler.add_job(run_market_fetch, CronTrigger(hour=9,  minute=30), id="market_fetch_am",  replace_existing=True)
    scheduler.add_job(run_market_fetch, CronTrigger(hour=14, minute=30), id="market_fetch_pm",  replace_existing=True)
    scheduler.add_job(divergence_summary_discord_today, CronTrigger(hour=14, minute=45), id="divergence_report", replace_existing=True)

Schema (add to schema.py migrations):
    CREATE TABLE IF NOT EXISTS market_lines (
        id            INTEGER PRIMARY KEY,
        event_id      TEXT NOT NULL,
        commence_time TEXT,
        player_name   TEXT NOT NULL,
        player_id     INTEGER,
        stat_type     TEXT NOT NULL,
        book          TEXT NOT NULL,
        line_score    REAL NOT NULL,
        over_price    INTEGER,
        under_price   INTEGER,
        fetched_at    TEXT DEFAULT (datetime('now'))
    );
    CREATE INDEX IF NOT EXISTS idx_market_lines_lookup
        ON market_lines(player_name, stat_type, fetched_at);
"""

import os
import logging
from collections import Counter

import httpx

from db import get_conn

logger = logging.getLogger(__name__)

API_BASE      = "https://api.the-odds-api.com/v4"
SPORT_KEY     = "basketball_wnba"
REGION        = "us"
CREDIT_FLOOR  = 50
DEVIG_BOOKS   = ("fanduel", "draftkings")

MARKET_MAP = {
    "player_points":                  "PTS",
    "player_rebounds":                "REB",
    "player_assists":                 "AST",
    "player_points_rebounds_assists": "PRA",
    "player_points_rebounds":         "PR",
    "player_points_assists":          "PA",
    "player_threes":                  "3PM",
}
MARKETS_PARAM = ",".join(MARKET_MAP.keys())

PICKEM_BREAKEVEN = 0.542
MIN_DIVERGENCE   = 0.03


# ── Helpers ───────────────────────────────────────────────────────

def _api_key() -> str:
    key = os.getenv("ODDS_API_KEY")
    if not key:
        raise RuntimeError("ODDS_API_KEY not set in environment")
    return key


def _log_credits(resp: httpx.Response, label: str) -> int:
    used      = resp.headers.get("x-requests-last", "?")
    remaining = resp.headers.get("x-requests-remaining", "-1")
    logger.info(f"OddsAPI [{label}] cost={used} remaining={remaining}")
    try:
        return int(float(remaining))
    except (TypeError, ValueError):
        return -1


def _discord_notify(message: str):
    """Local copy — avoids circular import with scheduler at module load time."""
    webhook_url = os.getenv("DISCORD_WEBHOOK_URL")
    if not webhook_url:
        return
    try:
        httpx.post(webhook_url, json={"content": message}, timeout=10)
    except Exception as e:
        logger.warning(f"Discord notify failed: {e}")


# ── Fetch ─────────────────────────────────────────────────────────

def fetch_events() -> list:
    url = f"{API_BASE}/sports/{SPORT_KEY}/events"
    r = httpx.get(url, params={"apiKey": _api_key()}, timeout=30)
    r.raise_for_status()
    _log_credits(r, "events")
    return r.json()


def fetch_event_odds(event_id: str) -> dict | None:
    url = f"{API_BASE}/sports/{SPORT_KEY}/events/{event_id}/odds"
    r = httpx.get(url, params={
        "apiKey":     _api_key(),
        "regions":    REGION,
        "markets":    MARKETS_PARAM,
        "oddsFormat": "american",
    }, timeout=30)
    if r.status_code == 422:
        logger.warning(f"OddsAPI 422 for event {event_id}: {r.text[:200]}")
        return None
    r.raise_for_status()
    remaining = _log_credits(r, f"odds:{event_id[:8]}")
    if 0 <= remaining < CREDIT_FLOOR:
        raise RuntimeError(
            f"Credit floor reached ({remaining} < {CREDIT_FLOOR}) — halting fetches"
        )
    return r.json()


def _resolve_player_id(conn, name: str):
    row = conn.execute(
        "SELECT id FROM players WHERE name = ? COLLATE NOCASE", (name,)
    ).fetchone()
    if row:
        return row["id"]
    # Loose fallback: first + last-before-hyphen handles 'Diggins' vs 'Diggins-Smith'
    parts = name.split()
    if len(parts) >= 2:
        first, last_stem = parts[0], parts[-1].split("-")[0]
        row = conn.execute(
            "SELECT id FROM players WHERE name LIKE ? COLLATE NOCASE LIMIT 1",
            (f"{first} {last_stem}%",)
        ).fetchone()
        return row["id"] if row else None
    return None


def store_event_odds(data: dict) -> int:
    if not data:
        return 0
    stored   = 0
    event_id = data["id"]
    commence = data.get("commence_time")

    with get_conn() as conn:
        for book in data.get("bookmakers", []):
            book_key = book["key"]
            for market in book.get("markets", []):
                stat = MARKET_MAP.get(market["key"])
                if not stat:
                    continue
                pairs = {}
                for o in market.get("outcomes", []):
                    k = (o["description"], o.get("point"))
                    pairs.setdefault(k, {})[o["name"]] = o.get("price")
                for (player_name, point), sides in pairs.items():
                    if point is None:
                        continue
                    pid = _resolve_player_id(conn, player_name)
                    conn.execute("""
                        INSERT INTO market_lines
                          (event_id, commence_time, player_name, player_id,
                           stat_type, book, line_score, over_price, under_price)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (event_id, commence, player_name, pid, stat, book_key,
                          float(point), sides.get("Over"), sides.get("Under")))
                    stored += 1
    return stored


def run_market_fetch():
    """Entry point: fetch odds for all upcoming WNBA events within 36h, store raw lines."""
    from datetime import datetime, timedelta, timezone
    try:
        events = fetch_events()
    except Exception as e:
        logger.error(f"OddsAPI events fetch failed: {e}")
        return
    cutoff = datetime.now(timezone.utc) + timedelta(hours=36)
    events = [
        e for e in events
        if datetime.fromisoformat(
            e["commence_time"].replace("Z", "+00:00")
        ) < cutoff
    ]
    logger.info(f"Fetching odds for {len(events)} events within 36h window")
    total = 0
    for ev in events:
        try:
            data  = fetch_event_odds(ev["id"])
            n     = store_event_odds(data)
            total += n
            logger.info(f"  {ev.get('away_team')} @ {ev.get('home_team')}: {n} lines")
        except RuntimeError as e:
            logger.error(str(e))   # credit floor — stop entirely
            break
        except Exception as e:
            logger.error(f"  event {ev.get('id')}: {e}")
    logger.info(f"Market fetch complete: {total} lines stored")
    return total


# ── Devig ─────────────────────────────────────────────────────────

def american_to_prob(price) -> float | None:
    if price is None:
        return None
    price = float(price)
    return -price / (-price + 100.0) if price < 0 else 100.0 / (price + 100.0)


def devig_pair(over_price, under_price) -> float | None:
    """Multiplicative devig → true p(over)."""
    po, pu = american_to_prob(over_price), american_to_prob(under_price)
    if po is None or pu is None or (po + pu) <= 0:
        return None
    return po / (po + pu)


def market_consensus(player_name: str, stat_type: str, conn=None) -> dict | None:
    """
    Latest-fetch consensus for one player/stat across DEVIG_BOOKS.
    Pins each book to its newest snapshot via correlated subquery, then
    averages only books sharing the modal line. Sets line_disagreement=True
    when books hang different lines — those rows are the most interesting signal.

    Returns {'line', 'p_over', 'books', 'line_disagreement'} or None.
    """
    def _run(c):
        rows = c.execute("""
            SELECT book, line_score, over_price, under_price
            FROM market_lines
            WHERE player_name = ? COLLATE NOCASE
              AND stat_type   = ?
              AND book        IN ({q})
              AND over_price  IS NOT NULL
              AND under_price IS NOT NULL
              AND fetched_at  = (
                  SELECT MAX(m2.fetched_at) FROM market_lines m2
                  WHERE m2.player_name = market_lines.player_name COLLATE NOCASE
                    AND m2.stat_type   = market_lines.stat_type
                    AND m2.book        = market_lines.book
              )
        """.format(q=",".join("?" * len(DEVIG_BOOKS))),
            (player_name, stat_type, *DEVIG_BOOKS)
        ).fetchall()

        if not rows:
            return None
        lines      = Counter(r["line_score"] for r in rows)
        modal_line = lines.most_common(1)[0][0]
        probs = [
            devig_pair(r["over_price"], r["under_price"])
            for r in rows if r["line_score"] == modal_line
        ]
        probs = [p for p in probs if p is not None]
        if not probs:
            return None
        return {
            "line":              modal_line,
            "p_over":            sum(probs) / len(probs),
            "books":             len(probs),
            "line_disagreement": len(lines) > 1,
        }

    if conn is not None:
        return _run(conn)
    with get_conn() as c:
        return _run(c)


# ── Divergence report ─────────────────────────────────────────────

def divergence_report(target_date_pt: str) -> list[dict]:
    """
    Compare standard PrizePicks edges against market consensus for target_date_pt.
    Logs "No market match" for every edge that didn't resolve — monitor these
    in week one to patch name mismatches.
    Returns rows sorted by |line_gap| desc, then edge_vs_breakeven desc.
    """
    out = []
    with get_conn() as conn:
        edges = conn.execute("""
            SELECT pe.stat_type, pe.line_score, pe.model_direction, pe.model_prob,
                   pl.name AS player_name
            FROM prizepicks_edges pe
            JOIN players pl ON pl.id = pe.player_id
            WHERE date(datetime(pe.game_time, '-7 hours')) = ?
              AND COALESCE(pe.odds_type, 'unknown') = 'standard'
              AND (pe.tier IS NULL OR pe.tier != 'WATCH')
        """, (target_date_pt,)).fetchall()

        for e in edges:
            mc = market_consensus(e["player_name"], e["stat_type"], conn)
            if mc is None:
                logger.info(f"No market match: {e['player_name']} {e['stat_type']}")
                continue
            pp_line, mkt_line = e["line_score"], mc["line"]
            p_over     = mc["p_over"]
            best_side  = "OVER" if p_over >= 0.5 else "UNDER"
            best_prob  = max(p_over, 1 - p_over)
            edge_vs_be = best_prob - PICKEM_BREAKEVEN
            out.append({
                "player":            e["player_name"],
                "stat":              e["stat_type"],
                "pp_line":           pp_line,
                "mkt_line":          mkt_line,
                "line_gap":          round(pp_line - mkt_line, 1),
                "mkt_p_over":        round(p_over, 3),
                "market_side":       best_side,
                "edge_vs_breakeven": round(edge_vs_be, 3),
                "model_dir":         e["model_direction"],
                "model_prob":        e["model_prob"],
                "agree":             best_side == e["model_direction"],
                "books":             mc["books"],
                "line_disagreement": mc["line_disagreement"],
            })

    out.sort(key=lambda r: (abs(r["line_gap"]), r["edge_vs_breakeven"]), reverse=True)
    return out


def divergence_summary_discord(target_date_pt: str):
    rows = divergence_report(target_date_pt)
    header = f"📐 Market Divergence — {target_date_pt}"

    if not rows:
        _discord_notify(f"{header}\n\n⚪ No market-matched lines today.")
        return

    playable = [r for r in rows if r["edge_vs_breakeven"] >= 0]
    lean     = [r for r in rows if -0.02 <= r["edge_vs_breakeven"] < 0]
    noise    = len(rows) - len(playable) - len(lean)

    def _fmt_row(r, show_marker=False):
        prob_pct = f"{max(r['mkt_p_over'], 1 - r['mkt_p_over']) * 100:.0f}%"
        books    = f"({r['books']}bk)"
        # positive gap = PP above market = UNDER has value; negative = PP below = OVER has value
        if r["line_gap"] != 0:
            direction = "UNDER" if r["line_gap"] > 0 else "OVER"
            gap_note  = f"  ·  PP {r['pp_line']} vs mkt {r['mkt_line']} ({direction} value)"
        else:
            gap_note = ""
        marker = ("🟢🟢" if r["agree"] else "🟢⚠️") if show_marker else " "
        return f"  {marker} {r['player']} {r['stat']} — market {r['market_side']} {prob_pct} {books}{gap_note}"

    lines = [header]

    if not playable:
        lines.append(
            f"\n⚪ No edges today. {len(rows)} lines checked, all near coin-flip.\n"
            f"   PrizePicks is in line with the market — correct play is to pass."
        )
    else:
        lines.append(f"\n🟢 PLAYABLE ({len(playable)}) — market clears breakeven")
        lines.extend(_fmt_row(r, show_marker=True) for r in playable)

    if lean:
        lines.append(f"\n🟡 LEAN ({len(lean)}) — close, not quite breakeven")
        lines.extend(_fmt_row(r) for r in lean)

    if noise > 0:
        lines.append(f"\n_{noise} more line{'s' if noise != 1 else ''} near coin-flip (not shown)._")

    _discord_notify("\n".join(lines))


def divergence_summary_discord_today():
    """Scheduler entry point — uses today's PT date."""
    from datetime import date
    divergence_summary_discord(date.today().isoformat())
