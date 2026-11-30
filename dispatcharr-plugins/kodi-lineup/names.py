"""Name normalisation for the curated lineup. Pure functions, no Django.

The normalisation rules are the ones the legacy scripts converged on
(scripts/add-backup-streams.py, scripts/apply-stream-quality.py): two names
are the same channel only when their cores are equal.
"""
import re

# Provider prefixes dropped before comparing: "US: ESPN HD" ~ "AT&T: ESPN HD"
PREFIX = re.compile(
    r"^\s*(us|usa|at&t|att|prime|tv|go|rk|mx|uk|ca|4k|8k|vip|spectrum|bally|dazn)"
    r"\s*(\([^)]*\))?\s*[:\-|]\s*",
    re.I,
)
# Quality tokens carry no identity: "US: ESPN HD" ~ "US: ESPN"
QUALITY = re.compile(r"\b(hd|fhd|uhd|4k|8k|sd|raw|hevc|h|plus)\b", re.I)
# Filler words carry no identity: "HALLMARK CHANNEL" ~ "HALLMARK"
FILLER = re.compile(r"\b(channel|network|television|tv|feed|stream)\b", re.I)
# Provider event-slot names: "NFL  | 02 - 1pm Chargers at Bills", "NBA 06 :"
SLOT = re.compile(
    r"^\s*(?P<league>[A-Za-z&]{2,8})\s*\|?\s*(?P<num>\d+)\s*[-:]\s*(?P<label>.*)$"
)
SLOT_LEAGUE = re.compile(
    r"^\s*(NFL|NBA|MLB|NHL|NCAAF|NCAAB|SOCCER|UFC|WWE|BOXING|GOLF|TENNIS)\b", re.I
)
# Unicode small-caps decorations (ᴿᴬᵂ, ᴴᴰ) and nothing else
_DECORATION_ONLY = re.compile(r"^[\u1d00-\u1d7f\u2070-\u209f\s]*$")


def core(name):
    """Reduce a channel/stream name to its comparable core token.

    "US: HALLMARK HD" and "AT&T: HALLMARK CHANNEL" both reduce to "hallmark";
    "US: HALLMARK M & M HD" reduces to "hallmarkmm" and never matches.
    """
    t = str(name or "").lower()
    t = PREFIX.sub("", t)
    t = FILLER.sub(" ", t)
    t = QUALITY.sub(" ", t)
    return re.sub(r"[^a-z0-9]", "", t)


def region(name):
    """The leading region tag of a name ("US: ESPN HD" -> "US"), or None."""
    m = re.match(r"^\s*([A-Za-z]{2,4})\s*[:\-|]", str(name or ""))
    return m.group(1).upper() if m else None


def same_identity(a, b):
    """True when two names normalise to the same non-empty core."""
    ca, cb = core(a), core(b)
    return bool(ca and cb and ca == cb)


def same_region(a, b):
    """True when both names carry the same region tag, or either carries none."""
    ra, rb = region(a), region(b)
    if ra and rb:
        return ra == rb
    return True


def slot_label(stream_name):
    """Parse a provider event-slot stream name.

    Returns (league, label) with label stripped and upper-cased league, or
    None when the name is not a managed slot. An empty or decoration-only
    label ("NBA 06 :") comes back as an empty string: the slot has no event.
    """
    raw = str(stream_name or "")
    if not SLOT_LEAGUE.match(raw):
        return None
    m = SLOT.match(raw)
    if not m:
        return None
    league = m.group("league").upper()
    label = re.sub(r"\s+", " ", m.group("label").strip(" -:|")).strip()
    if label and _DECORATION_ONLY.match(label):
        label = ""
    return league, label


def slot_override_name(league, label, channel_name):
    """The ChannelOverride.name an event slot should carry.

    A slot with an event gets "LEAGUE: <event>" (durable across provider
    syncs); an empty slot gets the channel's own curated generic name - so a
    slot labelled last week does not keep a stale game.
    """
    if label:
        return "%s: %s" % (league, label)
    return str(channel_name or "")
