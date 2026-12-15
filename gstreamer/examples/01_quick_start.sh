#!/usr/bin/env bash
# 01 Quick Start: single-stream video -> hardware H.264 decode (NV12 GBM direct fast path)
#   -> pandorartmopreproc (EGL/CPU) -> pandorartmoinfer (NPU) -> pandorartmopost (DCC decode)
#   -> pandoraoverlay (skeletons) -> hardware H.264 encode -> RTSP server.
#
# Builds on basics/05_rtsp_serve.sh by inserting the three-element straight-line serial chain
# directly after the hardware decoder's NV12 output (no videoconvert to RGB, hitting Adreno EGL
# zero-copy DMA-BUF compute preprocessing with automatic CPU NEON fallback).
#
# Usage (from Demo root):
#   gstreamer/examples/01_quick_start.sh [VIDEO.mp4]
#   MODEL=models/rtmo_m PRECISION=w8a16 INTERVAL=0 gstreamer/examples/01_quick_start.sh
#
# Open the printed rtsp://<board-ip>:8554/pose URL in VLC or ffplay on your computer.
set -euo pipefail
source "$(dirname "$0")/_common.sh"

PORT="${PORT:-8554}"
MOUNT="${MOUNT:-/pose}"
VIDEO="${1:-$ROOT_DIR/samples/videos/solo_dance.mp4}"
if [[ ! -s "$VIDEO" ]]; then
    echo "ERROR: Video not found: $VIDEO" >&2
    exit 1
fi

TMP_H264="$(mktemp /tmp/rtmo_qs_XXXXXX.h264)"
MAIN_PID=""
cleanup() { [[ -n "${MAIN_PID:-}" ]] && kill "$MAIN_PID" 2>/dev/null || true; rm -f "$TMP_H264"; }
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
gst-launch-1.0 -q filesrc location="$VIDEO" ! qtdemux ! h264parse ! video/x-h264,stream-format=byte-stream ! filesink location="$TMP_H264"

IP="$(board_ip)"
echo "Model: $MODEL (precision=$PRECISION, backend=$BACKEND, interval=$INTERVAL, score-threshold=$SCORE_THRESHOLD)"
echo "Pipeline: multifilesrc -> h264parse -> $H264_DEC ($HW_CAPS direct NV12) -> pandorartmopreproc -> pandorartmoinfer -> pandorartmopost -> pandoraoverlay -> $H264_ENC -> RTSP"
echo "Serving rtsp://${IP}:${PORT}${MOUNT}  (Ctrl-C to stop)"

"$SYSTEM_PYTHON" - "$TMP_H264" "$MODEL" "$PRECISION" "$SCORE_THRESHOLD" "$IOU_THRESHOLD" \
    "$MAX_DETECTIONS" "$INTERVAL" "$BACKEND" "$DEVICE_ID" "$PORT" "$MOUNT" \
    "$H264_DEC" "$H264_ENC" "$(h264_enc_opts 4000000)" "$HW_CAPS" "$QUEUE" <<'PY' &
import signal
import sys
import gi

gi.require_version("Gst", "1.0")
gi.require_version("GstRtspServer", "1.0")
from gi.repository import GLib, Gst, GstRtspServer

(h264, model, prec, st, it, max_det, interval, backend, dev_id, port, mount,
 dec, enc, enc_opts, hw_caps, queue) = sys.argv[1:17]
Gst.init(None)

launch = (
    f'( multifilesrc location="{h264}" loop=true '
    f'caps="video/x-h264,stream-format=byte-stream,framerate=30/1" '
    f'! h264parse config-interval=-1 ! identity sync=true '
    f'! {dec} ! {hw_caps} ! {queue} '
    f'! pandorartmopreproc backend={backend} interval={interval} ! {queue} '
    f'! pandorartmoinfer model="{model}" precision="{prec}" device-id={dev_id} ! {queue} '
    f'! pandorartmopost score-threshold={st} iou-threshold={it} max-detections={max_det} '
    f'! pandoraoverlay draw-boxes=false ! {queue} '
    f'! {enc} {enc_opts} ! h264parse '
    f'! rtph264pay name=pay0 pt=96 config-interval=1 )'
)

server = GstRtspServer.RTSPServer()
server.set_service(str(port))
factory = GstRtspServer.RTSPMediaFactory()
factory.set_launch(launch)
factory.set_shared(True)
server.get_mount_points().add_factory(mount, factory)
server.attach(None)

loop = GLib.MainLoop()
signal.signal(signal.SIGINT, lambda *_: loop.quit())
signal.signal(signal.SIGTERM, lambda *_: loop.quit())
loop.run()
PY
MAIN_PID=$!
wait "$MAIN_PID"
