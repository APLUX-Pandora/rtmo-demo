#!/usr/bin/env python3
"""Read pandora-poses bus messages and ROI metadata from the RTMO GStreamer v2 chain."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import gi

gi.require_version("Gst", "1.0")
gi.require_version("GstVideo", "1.0")
from gi.repository import GLib, Gst, GstVideo


def main() -> None:
    p = argparse.ArgumentParser(description="Read RTMO poses from GStreamer bus messages and ROI meta")
    p.add_argument("--model", default="models/rtmo_s", help="Path to RTMO model directory (default: models/rtmo_s)")
    p.add_argument("--precision", default="w8a16", help="Precision (default: w8a16)")
    p.add_argument("--video", default="samples/videos/solo_dance.mp4", help="Input H.264 MP4 video path")
    p.add_argument("--max-messages", type=int, default=15, help="Stop after N pose messages (default: 15)")
    p.add_argument("--score-threshold", type=float, default=0.3)
    args = p.parse_args()

    if not Path(args.model, "model.json").is_file():
        sys.exit(f"Model not found at {args.model}; see docs/MODEL_SETUP.md")
    if not Path(args.video).is_file():
        sys.exit(f"Sample video not found at {args.video}")

    profile = Path(__file__).resolve().parents[2] / "basics" / "profile.sh"
    dec = os.environ.get("H264_DEC", "")
    hw_caps = os.environ.get("HW_CAPS", "")
    if (not dec or not hw_caps) and profile.is_file():
        import subprocess
        out = subprocess.run(
            ["bash", "-c", '. "$1"; printf "%s\n%s\n" "$H264_DEC" "$HW_CAPS"', "_", str(profile)],
            capture_output=True, text=True, check=True,
        ).stdout.splitlines()
        if len(out) >= 2:
            dec = dec or out[0]
            hw_caps = hw_caps or out[1]
    if not dec or not hw_caps:
        sys.exit("Missing H264_DEC or HW_CAPS; source gstreamer/basics/profile.sh first.")

    Gst.init(None)
    desc = (
        f'filesrc location="{args.video}" ! qtdemux ! h264parse ! {dec} ! {hw_caps} ! queue '
        f'! pandorartmopreproc ! queue '
        f'! pandorartmoinfer model="{args.model}" precision="{args.precision}" ! queue '
        f'! pandorartmopost score-threshold={args.score_threshold} post-messages=true '
        f'! fakesink name=sink sync=false'
    )
    pipe = Gst.parse_launch(desc)
    sink = pipe.get_by_name("sink")
    loop = GLib.MainLoop()
    seen = [0]
    roi_seen = [0]
    had_error = [False]

    def on_buf(_pad, info):
        buf = info.get_buffer()
        if buf and GstVideo.buffer_get_video_region_of_interest_meta_id(buf, 0) is not None:
            roi_seen[0] += 1
        return Gst.PadProbeReturn.OK

    sink.get_static_pad("sink").add_probe(Gst.PadProbeType.BUFFER, on_buf)

    def on_msg(_bus, msg):
        if msg.type == Gst.MessageType.ELEMENT:
            s = msg.get_structure()
            if s and s.get_name() == "pandora-poses":
                cnt = s.get_uint("count")[1]
                ms = s.get_double("inference-ms")[1]
                seen[0] += 1
                print(f"msg#{seen[0]}: count={cnt} inference_ms={ms:.2f} roi_frames={roi_seen[0]}")
                if seen[0] >= args.max_messages:
                    loop.quit()
        elif msg.type == Gst.MessageType.ERROR:
            err, dbg = msg.parse_error()
            print(f"ERROR: {err} ({dbg})", file=sys.stderr)
            had_error[0] = True
            loop.quit()
        elif msg.type == Gst.MessageType.EOS:
            loop.quit()

    timeout_id = [None]

    def on_timeout():
        timeout_id[0] = None
        print("ERROR: Pipeline timed out waiting for EOS", file=sys.stderr)
        had_error[0] = True
        loop.quit()
        return False

    bus = pipe.get_bus()
    bus.add_signal_watch()
    bus.connect("message", on_msg)
    ret = pipe.set_state(Gst.State.PLAYING)
    if ret == Gst.StateChangeReturn.FAILURE:
        msg = bus.pop_filtered(Gst.MessageType.ERROR)
        if msg is not None:
            err, dbg = msg.parse_error()
            print(f"ERROR: {err} ({dbg})", file=sys.stderr)
        else:
            print("ERROR: Failed to set pipeline state to PLAYING", file=sys.stderr)
        pipe.set_state(Gst.State.NULL)
        sys.exit(1)

    timeout_id[0] = GLib.timeout_add_seconds(30, on_timeout)
    try:
        loop.run()
    finally:
        if timeout_id[0] is not None:
            GLib.source_remove(timeout_id[0])
        pipe.set_state(Gst.State.NULL)

    if had_error[0]:
        sys.exit(1)
    if seen[0] == 0:
        sys.exit("No pandora-poses messages received")


if __name__ == "__main__":
    main()
