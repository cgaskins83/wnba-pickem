"""
Probability helpers for WNBA prop predictions.

Basketball counting stats are overdispersed: Var(X) >> mean(X).
The Tweedie model estimates expected count mu and overdispersion phi.

    sigma = sqrt(phi * mu)
    P(X > line) ≈ Normal_SF(floor(line) + 0.5, mu, sigma)   [continuity correction]
"""
import math
from scipy.stats import norm as _norm


def p_over(mu: float, line: float, sigma: float) -> float:
    """
    P(stat > line) using Normal approximation with continuity correction.
    Works for both integer and half-point lines.
    """
    return float(_norm.sf(math.floor(line) + 0.5, loc=mu, scale=max(sigma, 0.01)))


def p_under(mu: float, line: float, sigma: float) -> float:
    """
    P(stat < line) using Normal approximation with continuity correction.
    Half-point (22.5): P(X <= 22) ≈ P(N < 22.5)
    Integer   (22.0): P(X <= 21) ≈ P(N < 21.5)  — push at X=line is excluded
    """
    if line != math.floor(line):   # half-point: no push possible
        return float(_norm.cdf(math.floor(line) + 0.5, loc=mu, scale=max(sigma, 0.01)))
    else:                           # integer: under = X <= line-1
        return float(_norm.cdf(line - 0.5, loc=mu, scale=max(sigma, 0.01)))


def pick_ev(mu: float, line: float, sigma: float) -> tuple[float, float, float]:
    """
    Returns (p_ov, p_un, ev) for a standard pick'em leg (2x payout, no juice).
    EV = max(p_over, p_under) * 2 - 1
    Positive EV = expected profit per unit staked.
    """
    po = round(p_over(mu, line, sigma), 4)
    pu = round(p_under(mu, line, sigma), 4)
    ev = round(max(po, pu) * 2 - 1, 4)
    return po, pu, ev
