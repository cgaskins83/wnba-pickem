"""
Injury feed utilities.
normalize_name: strips accents and common suffixes for fuzzy matching.
is_risky: returns True if a player is known to be Out/Doubtful.
"""
import re
import unicodedata


def normalize_name(name: str) -> str:
    """Lowercase, strip accents, remove suffixes like Jr./Sr./II/III."""
    name = unicodedata.normalize("NFD", name)
    name = "".join(c for c in name if unicodedata.category(c) != "Mn")
    name = name.lower().strip()
    name = re.sub(r"\b(jr|sr|ii|iii|iv)\.?\b", "", name)
    name = re.sub(r"\s+", " ", name).strip()
    return name


def is_risky(player_name: str) -> bool:
    """
    Returns True if the player is known to be Out or Doubtful.
    Currently a stub — will be populated by an injury sync job.
    """
    return False
