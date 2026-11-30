"""EPG-binding policy for the curated stack. Pure functions, no Django.

Verbatim port of the decision logic in scripts/remap-epg.py (the call-sign
matcher, the region-aware name matcher and the wrong-region unbind rule), so
the plugin's rebind decisions are byte-for-byte comparable with the script's
dry run. Any change here must be mirrored there until the script retires.
"""
import re

CALLSIGN_RE = re.compile(r"\(([KW][A-Z]{2,4})\)")
DROP_TOKENS = re.compile(r"\b(hd|fhd|uhd|4k|sd|hevc|raw|vip|backup|plus|h)\b", re.I)

REGION_TAGS = {
    "US": "us", "MX": "mx", "DE": "de", "UK": "uk", "CA": "ca", "FR": "fr",
    "ES": "es", "IN": "in", "PL": "pl", "NL": "nl", "PT": "pt", "BR": "br",
    "AR": "ar", "IT": "it", "HU": "hu",
}

# Guide country tags acceptable for a channel in a given region. Anything else
# is a wrong binding and a candidate for unbinding.
ACCEPT = {
    "us": {"us", "us2", "us_locals1", "espn", "ca"},  # ca: CBC/CTV ride in US lists
    "mx": {"mx", "us2", "es"},                        # no real MX feed exists
    "ca": {"ca", "us2"},
    "uk": {"uk"},
    "es": {"es"},
    "fr": {"fr"},
    "de": {"de"},
    "it": {"it"},
    "pt": {"pt"},
    "pl": {"pl"},
    "nl": {"nl"},
    "in": {"in"},
}

# Countries whose guides may serve as fallbacks, per region, in preference order
FALLBACK_ORDER = {
    "us": ["us_locals1", "us2", "us"],
    "mx": ["mx", "us2", "es"],
}


def norm(text):
    """Normalise an EPG entry id or channel name to its comparable core.

    Strips the source tag epgshare ids carry (CNN.HD.us2, KXAN-DT.us_locals1),
    feed-position markers, region prefixes, quality tokens, punctuation.
    """
    t = str(text or "").lower()
    t = re.sub(r"[.\-_](us_locals1|us2|us|uk|ca|mx|de|fr|es|in|pl|nl|pt)\s*$", "", t)
    t = re.sub(r"\(pacific\)|\(east\)|\(west\)|\(sat\)|\bpacific\b", " ", t)
    t = re.sub(r"^(us|usa|mx|uk|ca|de|fr|es|al|spo|in)\s*[:\-|]\s*", "", t)
    t = DROP_TOKENS.sub(" ", t)
    return re.sub(r"[^a-z0-9]", "", t)


def region_of(group_name, name):
    """Best guess at which country's guide a channel should use.

    Group names win over channel names because providers are inconsistent with
    the name prefix ("US (ESPN+ 528) | ESPN+: Ottawa" has no colon after US).
    VIP: / MEXICO names map to mx.
    """
    group = str(group_name or "")
    name = str(name or "")
    for src in (group, name):
        m = re.match(r"\s*([A-Za-z]{2,3})\s*[:|\-(\s]", src)
        if m and m.group(1).upper() in REGION_TAGS:
            return REGION_TAGS[m.group(1).upper()]
    if name.upper().startswith("VIP:") or "MEXICO" in group.upper():
        return "mx"
    return None


def accepts(region, country):
    """Is `country` an acceptable guide for a channel in `region`?"""
    if region is None:
        return True  # unknown region: never judge, never unbind
    return country in ACCEPT.get(region, {region})


def parse_callsign(name):
    """The US call sign in a channel name ("US: NBC 36 (KXAN) AUSTIN" -> KXAN)."""
    m = CALLSIGN_RE.search(str(name or ""))
    return m.group(1) if m else None


def call_from_tvg(tvg):
    """The call sign of a locals EPG id (KXAN-DT.us_locals1 -> kxan), if valid."""
    call = re.split(r"[-.]", str(tvg or ""))[0].strip().lower()
    if re.fullmatch(r"[kw][a-z]{3,4}", call):
        return call
    return None


def better_candidate(candidate, existing):
    """Prefer a non-(pacific) feed over a (pacific) one for the same key."""
    if existing is None:
        return True
    if "(pacific)" in existing.lower() and "(pacific)" not in candidate.lower():
        return True
    return False


def fallback_order(region):
    """Guide-country fallbacks for a region, most preferred first."""
    order = [region] if region else []
    if region in ("us", None):
        order += FALLBACK_ORDER.get("us", [])
    elif region == "mx":
        order += FALLBACK_ORDER.get("mx", [])
    else:
        order += ["us2", "us"]
    return order


def plan_for_channel(name, group_name, current_tvg, noguid_tvg, index, call_index):
    """The full per-channel decision, pure.

    index: {normalised_name: {country_tag: tvg_id}}; call_index: {callsign: tvg_id}.
    Returns one of:
      ("keep", method)        - the current binding is already the right one
      ("rebind", tvg, method) - a better binding exists (method: callsign|region|fallback)
      ("unbind", method)      - the current binding is from the wrong country
      ("none", None)          - nothing to do
    """
    cur_tvg = str(current_tvg or "")
    cur_country = cur_tvg.rsplit(".", 1)[-1].lower() if cur_tvg else ""
    region = region_of(group_name, name)

    target, method = None, None

    call = parse_callsign(name)
    if call and region in ("us", None):
        cand = call_index.get(call.lower())
        if cand:
            target, method = cand, "callsign"

    if target is None:
        cands = index.get(norm(name), {})
        for c in fallback_order(region):
            if c and c in cands and accepts(region, c):
                target, method = cands[c], "region" if c == region else "fallback"
                break

    if target is not None:
        if cur_tvg.lower() == target.lower():
            return "keep", method
        return "rebind", target, method

    if cur_tvg and noguid_tvg and cur_tvg == noguid_tvg:
        return "keep", "already_blank"
    if cur_tvg and not accepts(region, cur_country):
        return "unbind", "wrong-region"
    return "none", None
