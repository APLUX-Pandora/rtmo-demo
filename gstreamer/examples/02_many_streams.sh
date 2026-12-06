#!/usr/bin/env bash
# 02 Many Streams: decode N streams in parallel via hardware decoder ($H264_DEC -> $HW_CAPS NV12
#   direct fast path), route selected streams (DETECT) through ONE shared pandorartmo instance,
#   draw skeletons with pandoraoverlay, compose into a single grid ($COMPOSER), hardware encode
#   ($H264_ENC), and serve as RTSP.
#
# Builds on basics/08_mosaic.sh + basics/05_rtsp_serve.sh.
#
# Usage (from Demo root):
#   gstreamer/examples/02_many_streams.sh                      # 4 streams, all analyzed
#   STREAMS=8 DETECT="1 3 5 7" gstreamer/examples/02_many_streams.sh
#   MODEL=models/rtmo_s PRECISION=w8a16 gstreamer/examples/02_many_streams.sh
set -euo pipefail
source "$(dirname "$0")/_common.sh"
ulimit -n 65536 2>/dev/null || true

STREAMS="${STREAMS:-4}"
DETECT="${DETECT:-}"
PORT="${PORT:-8554}"
MOUNT="${MOUNT:-/mosaic}"
VIDEO="${1:-$ROOT_DIR/samples/videos/solo_dance.mp4}"
if [[ ! -s "$VIDEO" ]]; then
    "$SCRIPT_DIR/_sample_video.sh" "$VIDEO"
fi

TMP_H264="$(mktemp /tmp/rtmo_many_XXXXXX.h264)"
MAIN_PID=""
cleanup() { [[ -n "${MAIN_PID:-}" ]] && kill "$MAIN_PID" 2>/dev/null || true; rm -f "$TMP_H264"; }
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
gst-launch-1.0 -q filesrc location="$VIDEO" ! qtdemux ! h264parse ! video/x-h264,stream-format=byte-stream ! filesink location="$TMP_H264"

IP="$(board_ip)"
echo "Streams: $STREAMS (DETECT=${DETECT:-all}), model=$MODEL, precision=$PRECISION, analysis-fps=$ANALYSIS_FPS"
echo "Serving rtsp://${IP}:${PORT}${MOUNT}  (Ctrl-C to stop)"

"$SYSTEM_PYTHON" - "$TMP_H264" "$STREAMS" "$DETECT" "$MODEL" "$PRECISION" "$SCORE_THRESHOLD" \
    "$IOU_THRESHOLD" "$MAX_DETECTIONS" "$ANALYSIS_FPS" "$PORT" "$MOUNT" \
    "$H264_DEC" "$H264_ENC" "$HW_CAPS" "$COMPOSER" "$COMPOSER_OPTS" "$QUEUE" <<'PY' &
import math
import signal
import sys
import gi

gi.require_version("Gst", "1.0")
gi.require_version("GstRtspServer", "1.0")
from gi.repository import GLib, Gst, GstRtspServer

(h264, n_str, detect_str, model, prec, st, it, max_det, fps, port, mount,
 dec, enc, hw_caps, composer, composer_opts, queue) = sys.argv[1:18]
n = int(n_str)
if not (1 <= n <= 16):
    sys.exit(f"STREAMS must be in 1..16, got {n}")
detect_set = {int(x) for x in detect_str.split()} if detect_str.strip() else set(range(1, n + 1))

cols = math.ceil(math.sqrt(n))
rows = math.ceil(n / cols)
cw, ch = 1920 // cols, 1080 // rows

comp_pads = " ".join(
    f"sink_{i}::position=<{(i % cols) * cw},{(i // cols) * ch}> sink_{i}::dimensions=<{cw},{ch}>"
    for i in range(n)
)
parts = [
    f'pandorartmo name=pose model="{model}" precision="{prec}" '
    f'score-threshold={st} iou-threshold={it} max-detections={max_det} analysis-fps={fps}',
    f'{composer} name=comp background=0 {composer_opts} {comp_pads} ! {hw_caps},width=1920,height=1080,framerate=30/1 ! {queue} '
    f'! {enc} control-rate=constant idr-interval=30 target-bitrate=8000000 ! h264parse '
    f'! rtph264pay name=pay0 pt=96 config-interval=1',
]
for i in range(n):
    sink = f'comp.sink_{i}'
    src = f'multifilesrc location="{h264}" loop=true caps="video/x-h264,stream-format=byte-stream,framerate=30/1" ! h264parse config-interval=-1 ! {dec} ! {hw_caps} ! {queue}'
    if (i + 1) in detect_set:
        parts.append(f'{src} ! pose.sink_{i} pose.src_{i} ! pandoraoverlay draw-boxes=false ! {queue} ! {sink}')
    else:
        parts.append(f'{src} ! {sink}')

Gst.init(None)
server = GstRtspServer.RTSPServer()
server.set_service(str(port))
factory = GstRtspServer.RTSPMediaFactory()
factory.set_launch("( " + " ".join(parts) + " )")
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
