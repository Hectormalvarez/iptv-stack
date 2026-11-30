#!/usr/bin/env bash
# Deploy store plugins into Dispatcharr by direct copy — the target architecture's
# own path (docs/architecture.md: scripts/deploy-plugins.sh).
#
#   scripts/deploy-plugins.sh <slug> <version> [slug version ...]
#   scripts/deploy-plugins.sh epg-janitor 1.26.2971931
#
# Why not the store installer: this Dispatcharr is 0.30.0 and the registry now ships
# manifest_version > 0 packages that it rejects on instances at or below v0.33.0.
# Direct deployment bypasses that gate; version choice stays our responsibility, so
# the script refuses anything the registry metadata does not pin with a sha256.
#
# Version + checksum source of truth:
#   https://raw.githubusercontent.com/Dispatcharr/Plugins/releases/metadata/<slug>/manifest.json
#
# Activation: Dispatcharr discovers plugins from its plugins dir at startup, so the
# script ends by restarting the container. (The REST reload endpoint needs API auth;
# the restart does not. Expect a few seconds of proxy downtime.)
set -euo pipefail

cd "$(dirname "$0")/.."
PLUGINS_DIR="${PLUGINS_DIR:-dispatcharr/data/plugins}"
METADATA_BASE="https://raw.githubusercontent.com/Dispatcharr/Plugins/releases/metadata"
RELEASE_BASE="https://github.com/Dispatcharr/Plugins/releases/download"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

if [ "$#" -eq 0 ] || [ $(("$#" % 2)) -ne 0 ]; then
    echo "usage: $0 <slug> <version> [slug version ...]" >&2
    exit 1
fi

while [ "$#" -ge 2 ]; do
    slug=$1
    version=$2
    shift 2
    echo "== $slug $version"

    # Local plugin: dispatcharr-plugins/<slug> deploys by direct copy; the version
    # argument is ignored in favour of the plugin's own manifest.
    if [ -d "dispatcharr-plugins/$slug" ]; then
        local_version=$(python3 -c "import json; print(json.load(open('dispatcharr-plugins/$slug/plugin.json'))['version'])")
        echo "== $slug (local plugin $local_version)"
        rm -rf "$PLUGINS_DIR/$slug"
        mkdir -p "$PLUGINS_DIR"
        cp -a "dispatcharr-plugins/$slug" "$PLUGINS_DIR/$slug"
        echo "   deployed -> $PLUGINS_DIR/$slug"
        continue
    fi

    meta="$WORK/$slug.json"
    curl -fsSL "$METADATA_BASE/$slug/manifest.json" -o "$meta"

    pair=$(python3 - "$meta" "$version" <<'PY'
import json, sys
m = json.load(open(sys.argv[1]))["manifest"]
want = sys.argv[2]
entry = next((v for v in m["versions"] if v["version"] == want), None)
if entry is None:
    known = ", ".join(v["version"] for v in m["versions"])
    raise SystemExit(f"{want} is not in the registry metadata (known: {known})")
print(entry["url"])
print(entry["checksum_sha256"])
PY
)
    url=$(printf '%s\n' "$pair" | sed -n 1p)
    sha=$(printf '%s\n' "$pair" | sed -n 2p)

    zip="$WORK/$slug.zip"
    curl -fsSL "$RELEASE_BASE/$url" -o "$zip"
    echo "$sha  $zip" | sha256sum -c -

    stage="$WORK/stage-$slug"
    mkdir -p "$stage"
    unzip -q "$zip" -d "$stage"
    src=$(find "$stage" -name plugin.json -exec dirname {} \; | head -1)
    if [ -z "$src" ]; then
        echo "ERROR: no plugin.json inside the $slug zip" >&2
        exit 1
    fi

    rm -rf "$PLUGINS_DIR/$slug"
    mkdir -p "$PLUGINS_DIR"
    cp -a "$src" "$PLUGINS_DIR/$slug"
    echo "   deployed -> $PLUGINS_DIR/$slug"
done

echo "== restarting dispatcharr for plugin discovery"
docker compose restart dispatcharr
