#!/usr/bin/env bash
# 05 Input Formats: compare DMA-BUF NV12 EGL (Pandora::VisionEgl: QTI Adreno / Mesa Freedreno),
#   GBM NV12 CPU (pandora-vision fused NV12 NEON), and RGB system-memory paths on the same video.
#
# When to use each:
#   - GBM NV12 + EGL (default `backend=auto` or `backend=egl`, recommended for hardware pipelines):
#     connect $H264_DEC ($HW_CAPS) straight into pandorartmopreproc. Imports DMA-BUF zero-copy on
#     Adreno GPU and writes directly into persistent-mapped NCHW tensor buffers.
#   - GBM NV12 + CPU (`backend=cpu` or automatic fallback on non-GBM/non-Adreno systems):
#     uses pandora-vision fused NV12 NEON letterbox + quantization directly on NV12 planes.
#   - RGB / BGR (software sources, OpenCV, or appsrc producing RGB/BGR frames):
#     pass video/x-raw,format=RGB directly without converting to NV12 first.
#   - NEVER insert `videoconvert ! video/x-raw,format=RGB` before pandorartmopreproc when upstream
#     already outputs NV12, as that forces an unnecessary color conversion and bypasses zero-copy EGL.
#
# Usage (from Demo root):
#   gstreamer/examples/05_input_formats.sh                 # runs egl, cpu, and rgb (FORMAT=all)
#   FORMAT=egl gstreamer/examples/05_input_formats.sh
#   FORMAT=cpu gstreamer/examples/05_input_formats.sh
#   FORMAT=rgb gstreamer/examples/05_input_formats.sh
set -euo pipefail
source "$(dirname "$0")/_common.sh"

FORMAT="${FORMAT:-all}"
VIDEO="${1:-$ROOT_DIR/samples/videos/solo_dance.mp4}"
if [[ ! -s "$VIDEO" ]]; then
    echo "ERROR: Video not found: $VIDEO" >&2
    exit 1
fi

run_mode() {
    local mode="$1"
    "$SYSTEM_PYTHON" - "$mode" "$VIDEO" "$MODEL" "$PRECISION" "$SCORE_THRESHOLD" \
        "$IOU_THRESHOLD" "$DEVICE_ID" "$BOARD_STACK" "$H264_DEC" "$HW_CAPS" "$CONVERTER" "$CONVERTER_OPTS" "$QUEUE" <<'PY'
import sys
import time
import gi

gi.require_version("Gst", "1.0")
from gi.repository import GLib, Gst

(mode, video, model, prec, st, it, dev_id, stack, dec, hw_caps, conv, conv_opts, queue) = sys.argv[1:14]
Gst.init(None)

if mode == "egl":
    src_branch = f'filesrc location="{video}" ! qtdemux ! h264parse ! {dec} ! {hw_caps}'
    backend = "egl"
elif mode == "cpu":
    src_branch = f'filesrc location="{video}" ! qtdemux ! h264parse ! {dec} ! {hw_caps}'
    backend = "cpu"
elif mode == "rgb":
    rgb_conv = f'{conv} {conv_opts}' if stack == "qti" else "videoconvert"
    src_branch = (
        f'filesrc location="{video}" ! qtdemux ! h264parse ! {dec} ! {hw_caps} '
        f'! {rgb_conv} ! video/x-raw,format=RGB'
    )
    backend = "auto"
else:
    sys.exit(f"Unsupported FORMAT={mode}; expected egl, cpu, rgb, or all")

desc = (
    f'{src_branch} ! {queue} '
    f'! pandorartmopreproc name=pre backend={backend} ! {queue} '
    f'! pandorartmoinfer name=inf model="{model}" precision="{prec}" device-id={dev_id} ! {queue} '
    f'! pandorartmopost name=post score-threshold={st} iou-threshold={it} post-messages=true '
    f'! fakesink sync=false'
)
pipe = Gst.parse_launch(desc)
pre = pipe.get_by_name("pre")
inf = pipe.get_by_name("inf")
post = pipe.get_by_name("post")
loop = GLib.MainLoop()
counts = []
npu_ms = []
egl_seen = [False]
err_box = [None]

def on_msg(_bus, msg):
    if msg.type == Gst.MessageType.ELEMENT:
        s = msg.get_structure()
        if s and s.get_name() == "pandora-poses":
            egl_seen[0] = egl_seen[0] or bool(pre.get_property("egl-active"))
            counts.append(s.get_uint("count")[1])
            npu_ms.append(s.get_double("inference-ms")[1])
    elif msg.type == Gst.MessageType.ERROR:
        err_box[0] = msg.parse_error()[0]
        loop.quit()
    elif msg.type == Gst.MessageType.EOS:
        loop.quit()

bus = pipe.get_bus()
bus.add_signal_watch()
bus.connect("message", on_msg)
t0 = time.perf_counter()
pipe.set_state(Gst.State.PLAYING)
loop.run()
elapsed = time.perf_counter() - t0
frames = post.get_property("frames")
batches = inf.get_property("batches")
pipe.set_state(Gst.State.NULL)

if err_box[0] is not None:
    sys.exit(f"[{mode}] GStreamer error: {err_box[0]}")
if not counts:
    sys.exit(f"[{mode}] No pandora-poses messages received")

avg_persons = sum(counts) / len(counts)
avg_ms = sum(npu_ms) / len(npu_ms)
fps = frames / elapsed if elapsed > 0 else 0.0
print(
    f"[{mode:3s}] egl_active={str(egl_seen[0]):5s} frames={frames} elapsed={elapsed:.2f}s "
    f"throughput={fps:5.1f} fps | batches={batches} msgs={len(counts)} "
    f"avg_persons={avg_persons:.2f} avg_batch_npu={avg_ms:.2f} ms"
)
PY
}

case "$FORMAT" in
    egl) run_mode egl ;;
    cpu) run_mode cpu ;;
    rgb) run_mode rgb ;;
    all) run_mode egl; run_mode cpu; run_mode rgb ;;
    *)   echo "Usage: FORMAT=egl|cpu|rgb|all $0 [VIDEO.mp4]" >&2; exit 2 ;;
esac
