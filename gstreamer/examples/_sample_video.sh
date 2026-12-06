#!/bin/bash
# Makes the examples' default non-crowd input: examples/assets/bus_stop.jpg (CC0-1.0, 2 people)
# as 10 s of 1080p30 H.264. Does nothing if the file already exists.
#   usage: gstreamer/examples/_sample_video.sh [OUTPUT.mp4=bus_stop.mp4]
set -eu
HERE=$(cd "$(dirname "$0")" && pwd); . "$HERE/../basics/profile.sh"
OUT=${1:-bus_stop.mp4}
[ -s "$OUT" ] && exit 0
mkdir -p "$(dirname "$OUT")"
IMG="$HERE/../../examples/assets/bus_stop.jpg"
if gst-inspect-1.0 jpegdec >/dev/null 2>&1; then
  gst-launch-1.0 -q filesrc location="$IMG" ! jpegdec ! videoconvert ! videoscale \
    ! video/x-raw,format=NV12,width=1920,height=1080,pixel-aspect-ratio=1/1 ! imagefreeze num-buffers=300 \
    ! video/x-raw,framerate=30/1 ! "$H264_ENC" control-rate=constant target-bitrate=4000000 ! h264parse \
    ! mp4mux ! filesink location="$OUT"
else
  PY="${PANDORA_PYTHON:-}"
  if [ -z "$PY" ] && [ -x "$HERE/../../.venv/bin/python" ]; then
    PY="$HERE/../../.venv/bin/python"
  fi
  PY="${PY:-python3}"
  TMP_RGB=$(mktemp --suffix=.rgb)
  trap 'rm -f "$TMP_RGB"' EXIT
  "$PY" -c "import sys; from PIL import Image; im = Image.open(sys.argv[1]).convert('RGB').resize((1920, 1080)); open(sys.argv[2], 'wb').write(im.tobytes())" "$IMG" "$TMP_RGB"
  gst-launch-1.0 -q filesrc location="$TMP_RGB" ! rawvideoparse width=1920 height=1080 format=rgb framerate=30/1 \
    ! videoconvert ! video/x-raw,format=NV12,width=1920,height=1080 ! imagefreeze num-buffers=300 \
    ! video/x-raw,framerate=30/1 ! "$H264_ENC" control-rate=constant target-bitrate=4000000 ! h264parse \
    ! mp4mux ! filesink location="$OUT"
fi
echo "Made $OUT from examples/assets/bus_stop.jpg (2-person sample, 10 s 1080p30 H.264)"
