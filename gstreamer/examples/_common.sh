#!/usr/bin/env bash
# Shared setup for RTMO GStreamer v2 examples.
# Sources basics/profile.sh for board hardware element names (never hardcode element names).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GST_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
ROOT_DIR="$(cd "$GST_DIR/.." && pwd)"

# shellcheck source=../basics/profile.sh
source "$GST_DIR/basics/profile.sh"
# shellcheck source=../setup_env.sh
source "$GST_DIR/setup_env.sh"

MODEL="${MODEL:-$ROOT_DIR/models/rtmo_s}"
PRECISION="${PRECISION:-w8a16}"
SCORE_THRESHOLD="${SCORE_THRESHOLD:-0.3}"
IOU_THRESHOLD="${IOU_THRESHOLD:-0.65}"
MAX_DETECTIONS="${MAX_DETECTIONS:-32}"
INTERVAL="${INTERVAL:-0}"
BACKEND="${BACKEND:-auto}"
DEVICE_ID="${DEVICE_ID:-0}"
SYSTEM_PYTHON="${SYSTEM_PYTHON:-/usr/bin/python3}"

if [[ ! -f "$MODEL/model.json" ]]; then
    echo "ERROR: RTMO model not found at $MODEL (missing model.json)." >&2
    echo "Download models/rtmo_s first; see docs/MODEL_SETUP.md." >&2
    exit 1
fi

board_ip() {
    hostname -I 2>/dev/null | awk '{print $1}' || echo "127.0.0.1"
}
