"""Curation policy for the Kodi profile. Pure functions, no Django.

The scoring is the one scripts/build-kodi-profile.py converged on: a US
primary is strongly preferred, foreign regions are penalised, preferred-token
matches win over everything else, and longer (noisier) names lose.
"""

BAD = ["ppv", "24/7", "24-7", "test", "adult", "xxx", "backup", "dummy"]

FOREIGN_PREFIXES = ("mx:", "la:", "rd:", "ar:", "es:", "fr:", "uk:", "ca:",
                    "br:", "lv:", "it:")


def score_candidate(name, prefer=()):
    """Score one candidate channel name for a curated slot. Higher wins."""
    low = (name or "").lower()
    if any(b in low for b in BAD):
        return None
    score = 0
    if low.startswith("us:"):
        score += 40
    for bad in FOREIGN_PREFIXES:
        if low.startswith(bad):
            score -= 25
    for i, p in enumerate(prefer):
        if p in low:
            score += 100 - i * 10
    if "hd" in low or "4k" in low:
        score += 5
    if "raw" in low:
        score += 2
    score -= len(low) / 100.0
    return score


def pick_best(names, aliases, prefer=(), exclude_extra=()):
    """Pick the best candidate name for a curated slot.

    names: iterable of candidate channel names (the caller resolves them from
    the provider catalog). A candidate must contain one of the aliases (case-
    insensitive), must contain no BAD word and none of exclude_extra, and is
    scored by score_candidate. Returns the winning name or None.
    """
    best_name, best_score = None, None
    for name in names:
        low = (name or "").lower()
        if not any(a.lower() in low for a in aliases):
            continue
        if any(x.lower() in low for x in exclude_extra):
            continue
        score = score_candidate(low, prefer)
        if score is None:
            continue
        if best_score is None or score > best_score:
            best_name, best_score = name, score
    return best_name


def sweep_to_no_guide(has_upcoming_programs, is_curated_pick):
    """True when a bulk-imported channel belongs in the trailing No Guide group.

    Only bulk imports are swept: hand-curated picks keep their slot even with
    no guide data (NFL RedZone carries none by design).
    """
    if is_curated_pick:
        return False
    return not has_upcoming_programs
