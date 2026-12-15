#!/usr/bin/env bash
# 03 Live RTSP Pose Relay: pull an input RTSP H.264 stream -> hardware decode ($H264_DEC ->
#   $HW_CAPS NV12 direct fast path) -> leaky live queue (max-size-buffers=1 leaky=downstream)
#   -> pandorartmopreproc -> pandorartmoinfer -> pandorartmopost -> pandoraoverlay
#   -> hardware encode ($H264_ENC) -> re-serve as an annotated RTSP stream.
#
# Builds on basics/06_rtsp_pull.sh + basics/05_rtsp_serve.sh.
#
# Usage (from Demo root):
#   gstreamer/examples/03_pose_rtsp.sh rtsp://<camera-ip>:554/stream
#   # Or without arguments, starts a local sample source RTSP stream on port 8555 automatically:
#   gstreamer/examples/03_pose_rtsp.sh
set -euo pipefail
source "$(dirname "$0")/_common.sh"

IN_URL="${1:-}"
OUT_PORT="${PORT:-8554}"
OUT_MOUNT="${MOUNT:-/pose}"
SRC_PID=""
MAIN_PID=""
TMP_H264=""

cleanup() {
    [[ -n "$MAIN_PID" ]] && kill "$MAIN_PID" 2>/dev/null || true
    [[ -n "$SRC_PID" ]] && kill "$SRC_PID" 2>/dev/null || true
    [[ -n "$TMP_H264" ]] && rm -f "$TMP_H264"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

if [[ -z "$IN_URL" ]]; then
    VIDEO="$ROOT_DIR/samples/videos/solo_dance.mp4"
    if [[ ! -s "$VIDEO" ]]; then
        echo "ERROR: Bundled sample video not found: $VIDEO" >&2
        exit 1
    fi
    TMP_H264="$(mktemp /tmp/rtmo_src_XXXXXX.h264)"
    gst-launch-1.0 -q filesrc location="$VIDEO" ! qtdemux ! h264parse ! video/x-h264,stream-format=byte-stream ! filesink location="$TMP_H264"
    "$SYSTEM_PYTHON" - "$TMP_H264" <<'PY' &
import signal, sys, threading, gi
gi.require_version("Gst", "1.0")
gi.require_version("GstApp", "1.0")
gi.require_version("GstRtspServer", "1.0")
from gi.repository import GLib, Gst, GstApp, GstRtspServer
Gst.init(None)

lock = threading.Lock()
clients = []

def on_sample(sink):
    sample = sink.emit("pull-sample")
    if sample is None:
        return Gst.FlowReturn.OK
    buf = sample.get_buffer()
    with lock:
        targets = list(clients)
    for src in targets:
        copy = buf.copy()
        copy.pts = copy.dts = Gst.CLOCK_TIME_NONE
        src.emit("push-buffer", copy)
    return Gst.FlowReturn.OK

src_pipe = Gst.parse_launch(
    f'multifilesrc location="{sys.argv[1]}" loop=true '
    f'caps="video/x-h264,stream-format=byte-stream,framerate=30/1" '
    f'! h264parse config-interval=-1 ! video/x-h264,stream-format=byte-stream,alignment=au '
    f'! identity sync=true ! appsink name=sink sync=false emit-signals=true max-buffers=4 drop=true'
)
src_pipe.get_by_name("sink").connect("new-sample", on_sample)
src_pipe.set_state(Gst.State.PLAYING)

def on_media(factory, media):
    src = media.get_element().get_by_name("src")
    with lock:
        clients.append(src)
    def on_unprepared(_media):
        with lock:
            if src in clients:
                clients.remove(src)
    media.connect("unprepared", on_unprepared)

s = GstRtspServer.RTSPServer()
s.set_service("8555")
f = GstRtspServer.RTSPMediaFactory()
f.set_launch(
    '( appsrc name=src is-live=true format=time do-timestamp=true '
    'caps=video/x-h264,stream-format=byte-stream,alignment=au,framerate=30/1 '
    '! h264parse config-interval=-1 ! rtph264pay name=pay0 pt=96 config-interval=1 )'
)
f.set_shared(True)
f.connect("media-configure", on_media)
s.get_mount_points().add_factory("/source", f)
s.attach(None)

loop = GLib.MainLoop()
signal.signal(signal.SIGINT, lambda *_: loop.quit())
signal.signal(signal.SIGTERM, lambda *_: loop.quit())
try:
    loop.run()
finally:
    src_pipe.set_state(Gst.State.NULL)
PY
    SRC_PID=$!
    sleep 1
    IN_URL="rtsp://127.0.0.1:8555/source"
fi

IP="$(board_ip)"
echo "Pulling: $IN_URL"
echo "Serving: rtsp://${IP}:${OUT_PORT}${OUT_MOUNT}  (Ctrl-C to stop)"

"$SYSTEM_PYTHON" - "$IN_URL" "$MODEL" "$PRECISION" "$SCORE_THRESHOLD" "$IOU_THRESHOLD" \
    "$MAX_DETECTIONS" "$INTERVAL" "$BACKEND" "$DEVICE_ID" "$OUT_PORT" "$OUT_MOUNT" \
    "$H264_DEC" "$H264_ENC" "$(h264_enc_opts 4000000)" "$HW_CAPS" "$QUEUE" <<'PY' &
import signal
import sys
import gi

gi.require_version("Gst", "1.0")
gi.require_version("GstRtspServer", "1.0")
from gi.repository import GLib, Gst, GstRtspServer

(in_url, model, prec, st, it, max_det, interval, backend, dev_id, port, mount,
 dec, enc, enc_opts, hw_caps, queue) = sys.argv[1:17]
Gst.init(None)

launch = (
    f'( rtspsrc location="{in_url}" protocols=tcp latency=100 ! rtph264depay ! h264parse '
    f'! {dec} ! {hw_caps} ! queue max-size-buffers=1 leaky=downstream '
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
