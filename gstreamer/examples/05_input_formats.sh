#!/usr/bin/env bash
# 05 Input Formats: compare NV12 hardware-decode direct fast path vs RGB input path on the same
#   source video.
#
# When to use each:
#   - NV12 (recommended for hardware video pipelines): connect $H264_DEC ($HW_CAPS) directly into
#     pandorartmo. The plugin auto-detects NV12 and colorimetry (BT.601 / BT.709) and hits the
#     pandora-vision fused NV12 NEON preprocessing fast path. NEVER insert
#     `videoconvert ! video/x-raw,format=RGB` before pandorartmo when upstream already outputs NV12,
#     as that forces an expensive CPU color conversion and bypasses the fused NV12 optimization.
#   - RGB / BGR (for software sources, OpenCV, or appsrc that already produce RGB/BGR frames):
#     pass `video/x-raw,format=RGB` directly into pandorartmo without converting to NV12 first.
#
# Usage (from Demo root):
#   gstreamer/examples/05_input_formats.sh                   # runs both nv12 and rgb (FORMAT=all)
#   FORMAT=nv12 gstreamer/examples/05_input_formats.sh
#   FORMAT=rgb  gstreamer/examples/05_input_formats.sh
set -euo pipefail
source "$(dirname "$0")/_common.sh"

FORMAT="${FORMAT:-all}"
FRAMES="${FRAMES:-60}"
VIDEO="${1:-$ROOT_DIR/samples/videos/solo_dance.mp4}"
if [[ ! -s "$VIDEO" ]]; then
    "$SCRIPT_DIR/_sample_video.sh" "$VIDEO"
fi

run_mode() {
    local mode="$1"
    "$SYSTEM_PYTHON" - "$mode" "$VIDEO" "$FRAMES" "$MODEL" "$PRECISION" "$SCORE_THRESHOLD" \
        "$IOU_THRESHOLD" "$H264_DEC" "$HW_CAPS" "$CONVERTER" "$CONVERTER_OPTS" <<'PY'
import sys
import time
import gi

gi.require_version("Gst", "1.0")
from gi.repository import GLib, Gst

mode, video, frames_s, model, prec, st, it, dec, hw_caps, conv, conv_opts = sys.argv[1:12]
frames = int(frames_s)
Gst.init(None)

if mode == "nv12":
    # Hardware-decoded NV12 (memory:GBM) straight into pandorartmo -> fused NV12 NEON fast path
    src_branch = f'filesrc location="{video}" ! qtdemux ! h264parse ! {dec} ! {hw_caps}'
elif mode == "rgb":
    # RGB system-memory input path (e.g. OpenCV / appsrc producing RGB frames)
    src_branch = (
        f'filesrc location="{video}" ! qtdemux ! h264parse ! {dec} ! {hw_caps} '
        f'! {conv} {conv_opts} ! video/x-raw,format=RGB'
    )
else:
    sys.exit(f"Unsupported FORMAT={mode}; expected nv12, rgb, or all")

desc = (
    f'{src_branch} ! identity eos-after={frames} '
    f'! pandorartmo name=pose model="{model}" precision="{prec}" '
    f'  score-threshold={st} iou-threshold={it} analysis-fps=30 post-messages=true '
    f'! fakesink sync=false'
)
pipe = Gst.parse_launch(desc)
pose = pipe.get_by_name("pose")
loop = GLib.MainLoop()
counts = []
npu_ms = []
err_box = [None]

def on_msg(_bus, msg):
    if msg.type == Gst.MessageType.ELEMENT:
        s = msg.get_structure()
        if s and s.get_name() == "pandora-poses":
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
batches = pose.get_property("batches")
pipe.set_state(Gst.State.NULL)

if err_box[0] is not None:
    sys.exit(f"[{mode}] GStreamer error: {err_box[0]}")
if not counts:
    sys.exit(f"[{mode}] No pandora-poses messages received")

avg_persons = sum(counts) / len(counts)
avg_ms = sum(npu_ms) / len(npu_ms)
fps = frames / elapsed if elapsed > 0 else 0.0
print(
    f"[{mode:4s}] frames={frames} elapsed={elapsed:.2f}s throughput={fps:5.1f} fps | "
    f"batches={batches} msgs={len(counts)} avg_persons={avg_persons:.1f} avg_npu={avg_ms:.2f} ms"
)
PY
}

case "$FORMAT" in
    nv12) run_mode nv12 ;;
    rgb)  run_mode rgb ;;
    all)  run_mode nv12; run_mode rgb ;;
    *)    echo "Usage: FORMAT=nv12|rgb|all $0 [VIDEO.mp4]" >&2; exit 2 ;;
esac
