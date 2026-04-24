"""
Run predictions for a single player/game/stat/line or a full slate.
Applies Kelly Criterion and EV computation.
Stores results in the predictions table.
"""
import json
import logging
import numpy as np
import pandas as pd
from datetime import datetime

from db import get_conn
from features import build_feature_row, FEATURE_COLUMNS
from trainer import load_model, get_model_meta

logger = logging.getLogger(__name__)

# American odds for PrizePicks standard line (even, -110 typical at books)
OVER_ODDS = -115
UNDER_ODDS = -115


def american_to_decimal(odds: int) -> float:
    if odds > 0:
        return odds / 100 + 1
    return 100 / abs(odds) + 1


def implied_prob_from_odds(odds: int) -> float:
    d = american_to_decimal(odds)
    return 1 / d


def kelly(prob: float, odds: int, fraction: float = 1.0) -> float:
    """Returns Kelly stake as a fraction of bankroll."""
    b = american_to_decimal(odds) - 1
    q = 1 - prob
    k = (b * prob - q) / b
    return max(0.0, round(k * fraction, 4))


def predict_single(player_id: int, game_id: int, stat_type: str, line: float,
                   prop_line_id: int = None, store: bool = True) -> dict:
    model = load_model(stat_type)
    if model is None:
        raise ValueError(f"No trained model for {stat_type}. Run /train first.")

    meta = get_model_meta(stat_type)

    try:
        feat = build_feature_row(player_id, game_id, stat_type, line)
    except Exception as e:
        raise ValueError(f"Feature build failed: {e}")

    X = pd.DataFrame([feat])[FEATURE_COLUMNS].fillna(0)
    prob_over = float(model.predict_proba(X)[0][1])
    prob_under = 1 - prob_over

    # PrizePicks has no vig — implied is exactly 0.5
    pp_implied = 0.5

    # Direction is whichever side has model edge
    direction = "OVER" if prob_over >= pp_implied else "UNDER"
    effective_prob = prob_over if direction == "OVER" else prob_under
    # edge_pct is always positive here; sign conveys direction already
    edge_pct = round((effective_prob - pp_implied) * 100, 2)

    # Confidence tier — No Edge picks are stored but hidden on the board
    if edge_pct >= 9:
        tier = "A"
    elif edge_pct >= 5:
        tier = "B"
    elif edge_pct >= 3:
        tier = "C"
    else:
        tier = "NONE"  # filtered out on board by default

    k_full = kelly(effective_prob, OVER_ODDS, 1.0)
    k_half = kelly(effective_prob, OVER_ODDS, 0.5)
    k_quarter = kelly(effective_prob, OVER_ODDS, 0.25)

    # EV per 1-unit stake at pick'em odds (pay 1 win 1)
    ev = round(effective_prob * 1.0 - (1 - effective_prob) * 1.0, 4)

    result = {
        "player_id": player_id,
        "game_id": game_id,
        "stat_type": stat_type,
        "line_score": line,
        "model_prob": round(prob_over, 4),
        "edge_pct": edge_pct,
        "confidence_tier": tier,
        "model_direction": direction,
        "kelly_full": k_full,
        "kelly_half": k_half,
        "kelly_quarter": k_quarter,
        "ev_per_unit": ev,
        "model_version": meta.get("version", "unknown"),
        "feature_json": feat,
        "prop_line_id": prop_line_id,
    }

    if store:
        with get_conn() as conn:
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO predictions
                  (player_id, game_id, prop_line_id, stat_type, line_score,
                   model_prob, edge_pct, confidence_tier, model_direction,
                   kelly_full, kelly_half, kelly_quarter, ev_per_unit,
                   model_version, feature_json)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT DO NOTHING
                RETURNING id
            """, (
                player_id, game_id, prop_line_id, stat_type, line,
                result["model_prob"], edge_pct, tier, direction,
                k_full, k_half, k_quarter, ev,
                result["model_version"], json.dumps(feat)
            ))
            row = cur.fetchone()
            if row:
                result["id"] = row["id"]

    return result


def run_slate_predictions() -> list:
    """Run predictions for all prop lines on today's games."""
    results = []
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT pl.id, pl.player_id, pl.game_id, pl.stat_type, pl.line_score
            FROM prop_lines pl
            JOIN games g ON g.id = pl.game_id
            WHERE DATE(g.game_time) = CURRENT_DATE
              AND g.status IN ('scheduled', 'in_progress')
        """)
        lines = cur.fetchall()

    for line_row in lines:
        try:
            pred = predict_single(
                player_id=line_row["player_id"],
                game_id=line_row["game_id"],
                stat_type=line_row["stat_type"],
                line=float(line_row["line_score"]),
                prop_line_id=line_row["id"],
            )
            results.append(pred)
        except Exception as e:
            logger.warning(f"Prediction skipped for line {line_row['id']}: {e}")

    return results
