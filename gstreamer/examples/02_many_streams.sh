#!/usr/bin/env bash
# 02 Many Streams: decode N streams in parallel via hardware decoder ($H264_DEC -> $HW_CAPS NV12
#   direct fast path), batch selected streams (DETECT) through ONE shared three-element serial
#   chain (pandorartmopreproc -> pandorartmoinfer -> pandorartmopost), draw skeletons with
#   pandoraoverlay, compose into a single grid ($COMPOSER), hardware encode ($H264_ENC), and
#   serve as RTSP.
#
# Builds on basics/08_mosaic.sh + basics/05_rtsp_serve.sh.
#
# Usage (from Demo root):
#   gstreamer/examples/02_many_streams.sh                              # 4 streams, all analyzed
#   STREAMS=8 DETECT="1 3 5 7" gstreamer/examples/02_many_streams.sh
#   STREAMS=16 INTERVAL=1 MODEL=models/rtmo_s PRECISION=w8a16 gstreamer/examples/02_many_streams.sh
set -euo pipefail
source "$(dirname "$0")/_common.sh"
ulimit -n 65536 2>/dev/null || true

STREAMS="${STREAMS:-4}"
DETECT="${DETECT:-}"
PORT="${PORT:-8554}"
MOUNT="${MOUNT:-/mosaic}"
VIDEO="${1:-$ROOT_DIR/samples/videos/solo_dance.mp4}"
if [[ ! -s "$VIDEO" ]]; then
    echo "ERROR: Video not found: $VIDEO" >&2
    exit 1
fi

TMP_H264="$(mktemp /tmp/rtmo_many_XXXXXX.h264)"
MAIN_PID=""
cleanup() { [[ -n "${MAIN_PID:-}" ]] && kill "$MAIN_PID" 2>/dev/null || true; rm -f "$TMP_H264"; }
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
gst-launch-1.0 -q filesrc location="$VIDEO" ! qtdemux ! h264parse ! video/x-h264,stream-format=byte-stream ! filesink location="$TMP_H264"

IP="$(board_ip)"
echo "Streams: $STREAMS (DETECT=${DETECT:-all}), model=$MODEL, precision=$PRECISION, backend=$BACKEND, interval=$INTERVAL"
echo "Serving rtsp://${IP}:${PORT}${MOUNT}  (Ctrl-C to stop)"

if ! [[ "$STREAMS" =~ ^[0-9]+$ ]] || (( STREAMS < 1 || STREAMS > 16 )); then
    echo "STREAMS must be in 1..16, got $STREAMS" >&2
    exit 1
fi
COLS=1
while (( COLS * COLS < STREAMS )); do COLS=$((COLS + 1)); done
ROWS=$(( (STREAMS + COLS - 1) / COLS ))
CW=$(( 1920 / COLS ))
CH=$(( 1080 / ROWS ))
COMP_PADS=""
for (( i = 0; i < STREAMS; i++ )); do
    COMP_PADS+=" $(composer_pad_opts "$i" "$(( (i % COLS) * CW ))" "$(( (i / COLS) * CH ))" "$CW" "$CH")"
done
COMP_PADS="${COMP_PADS# }"

"$SYSTEM_PYTHON" - "$TMP_H264" "$STREAMS" "$DETECT" "$MODEL" "$PRECISION" "$SCORE_THRESHOLD" \
    "$IOU_THRESHOLD" "$MAX_DETECTIONS" "$INTERVAL" "$BACKEND" "$DEVICE_ID" "$PORT" "$MOUNT" \
    "$H264_DEC" "$H264_ENC" "$(h264_enc_opts 8000000)" "$HW_CAPS" "$COMPOSER" "$COMPOSER_OPTS" "$COMPOSER_BG" "$COMP_PADS" "$QUEUE" <<'PY' &
import signal
import sys
import gi

gi.require_version("Gst", "1.0")
gi.require_version("GstRtspServer", "1.0")
from gi.repository import GLib, Gst, GstRtspServer

(h264, n_str, detect_str, model, prec, st, it, max_det, interval, backend, dev_id, port, mount,
 dec, enc, enc_opts, hw_caps, composer, composer_opts, composer_bg, comp_pads, queue) = sys.argv[1:23]
n = int(n_str)
detect_set = {int(x) for x in detect_str.split()} if detect_str.strip() else set(range(1, n + 1))
batch_q = "queue max-size-buffers=1 max-size-bytes=0 max-size-time=0"
leaky_q = f"{queue} leaky=downstream"
parts = []
if any((i + 1) in detect_set for i in range(n)):
    parts.append(
        f'pandorartmopreproc name=pre backend={backend} interval={interval} '
        f'pre.src ! {batch_q} '
        f'! pandorartmoinfer name=inf model="{model}" precision="{prec}" device-id={dev_id} ! {batch_q} '
        f'! pandorartmopost name=post score-threshold={st} iou-threshold={it} max-detections={max_det}'
    )
parts.append(
    f'{composer} name=comp background={composer_bg} {composer_opts} {comp_pads} ! {hw_caps},width=1920,height=1080,framerate=30/1 ! {leaky_q} '
    f'! {enc} {enc_opts} ! h264parse '
    f'! rtph264pay name=pay0 pt=96 config-interval=1'
)
for i in range(n):
    sink = f'comp.sink_{i}'
    src = (
        f'multifilesrc location="{h264}" loop=true caps="video/x-h264,stream-format=byte-stream,framerate=30/1" '
        f'! h264parse config-interval=-1 ! identity sync=true ! {dec} ! {hw_caps} ! {leaky_q}'
    )
    if (i + 1) in detect_set:
        parts.append(f'{src} ! pre.sink_{i} post.src_{i} ! {leaky_q} ! pandoraoverlay draw-boxes=false ! {leaky_q} ! {sink}')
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
