# GStreamer

Add one-stage multi-person 17-keypoint pose estimation to hardware-accelerated video pipelines on the board. `pandorartmo` is a GStreamer element: put it right after the board's hardware decoder (keeping frames in `NV12`), and it detects people and estimates their 17 COCO keypoints in every analyzed frame. `pandoraoverlay` draws the skeletons directly onto the video.

![RTMO pose estimation output drawn by pandoraoverlay](assets/quick_start.jpg)

## Quick start

Decode a video file, estimate poses on the NPU, draw skeletons, encode the result and serve it as an RTSP stream from the board. Then watch it on your computer.

```text
video file ─► hardware decoder (NV12) ─► pandorartmo ─► pandoraoverlay ─► hardware encoder ─► RTSP stream
                                          NPU poses      draws skeletons
```

On the board, from the Demo root, after [Install](../README.md#1-install) and [Get the model](../README.md#2-get-the-model):

```bash
source gstreamer/setup_env.sh          # makes the elements loadable
gstreamer/examples/01_quick_start.sh   # serves the result as an RTSP stream
```

It prints the stream's address:

```text
Model: models/rtmo_s (precision=w8a16, score-threshold=0.3, analysis-fps=10)
Pipeline: multifilesrc -> h264parse -> qtic2vdec (video/x-raw(memory:GBM),format=NV12 direct NV12) -> pandorartmo -> pandoraoverlay -> qtic2venc -> RTSP
Serving rtsp://<board-ip>:8554/pose  (Ctrl-C to stop)
```

On your computer, open that address in VLC (**Media › Open Network Stream**) or with ffplay:

```bash
ffplay -rtsp_transport tcp rtsp://<board-ip>:8554/pose
```

You should see the sample video looping with 17-keypoint skeletons drawn on each person. Open the stream in one player at a time. To pass your own H.264 MP4 file, run `gstreamer/examples/01_quick_start.sh /path/to/video.mp4`. Press `Ctrl-C` on the board to stop it.

### The pipeline

This is the pipeline in `01_quick_start.sh`. `gst-rtsp-server` runs it when a player connects (hardware element names come from [basics/profile.sh](basics/profile.sh)):

```text
multifilesrc loop=true ! h264parse       # read and loop the H.264 video
! $H264_DEC ! $HW_CAPS                   # hardware decode directly to NV12 (memory:GBM)
! pandorartmo model=models/rtmo_s        # fused NV12 NEON preprocess + NPU pose estimation
! pandoraoverlay draw-boxes=false        # draw 17-keypoint skeletons in-place
! $H264_ENC ! h264parse ! rtph264pay     # hardware H.264 encode and serve over RTSP
```

To add pose estimation to a pipeline of your own, insert `pandorartmo model=models/rtmo_s` right after the hardware decoder, and `pandoraoverlay draw-boxes=false` after it (before any scaling or cropping). **Do not insert `videoconvert ! video/x-raw,format=RGB` before `pandorartmo`**: the plugin automatically detects `NV12` (both `memory:GBM` and system memory, BT.601 / BT.709) and hits the fused `pandora-vision` NV12 NEON preprocessing fast path.

### Change the settings

| Property | Default | Meaning |
| --- | --- | --- |
| `model` | `""` | RTMO model folder (for example `models/rtmo_s`) |
| `precision` | `""` (`w8a16`) | Quantization precision (`w8a16`) |
| `score-threshold` | `0.3` | Person confidence threshold in `(0, 1]` |
| `max-detections` | `32` | Maximum persons per frame (`1..300`) |
| `analysis-fps` | `10.0` | Target pose analyses per second per stream (`0.1..120.0`) |

Pass overrides via environment variables (`MODEL`, `PRECISION`, `SCORE_THRESHOLD`, `IOU_THRESHOLD`, `MAX_DETECTIONS`, `ANALYSIS_FPS`). `score-threshold`, `iou-threshold`, `max-detections`, `analysis-fps`, `attach-meta`, and `post-messages` can also be changed live while the pipeline is running. See [PLUGIN_API.md](PLUGIN_API.md) for every property, [keypoints](PLUGIN_API.md#keypoints), and metadata fields.

## GStreamer basics

New to GStreamer or to the board's video elements? Start with the [GStreamer basics](basics/README.md): ten short steps without AI, each runnable in a minute. They cover hardware decoding and encoding, serving, pulling and pushing RTSP streams, combining streams into one view, snapshots, and running a pipeline from a C program. They are the same in every Pandora GStreamer Demo, and the examples below build on them.

## Examples

Advanced uses. Run them on the board from the Demo root, after `source gstreamer/setup_env.sh`.

| Example | What it does |
| --- | --- |
| [02 Many streams](#02-many-streams) | Decodes N videos in parallel, shares one `pandorartmo` across all (or selected) streams, composes one grid, encodes and serves as RTSP (`demo/gstreamer/` Web Demo runs the same pipeline) |
| [03 Pose RTSP](#03-pose-rtsp) | Pulls a live RTSP stream, runs hardware-decoded NV12 pose estimation, and re-serves the annotated RTSP stream |
| [04 Read the results](#04-read-the-results) | Reads `pandora-poses` bus messages and ROI metadata in your own Python or C code |
| [05 Input formats](#05-input-formats) | Compares the direct `NV12` hardware-decode fast path against `RGB` input on the same source video |

### 02 Many streams

```bash
gstreamer/examples/02_many_streams.sh
STREAMS=8 DETECT="1 3 5 7" MODEL=models/rtmo_s PRECISION=w8a16 gstreamer/examples/02_many_streams.sh
```

Open `rtsp://<board-ip>:8554/mosaic` in VLC or ffplay. Streams listed in `DETECT` pass through `pandorartmo` and `pandoraoverlay`; unlisted streams bypass directly to the hardware composer.

### 03 Pose RTSP

```bash
gstreamer/examples/03_pose_rtsp.sh                              # starts a local sample source automatically
gstreamer/examples/03_pose_rtsp.sh rtsp://<camera-ip>:554/live  # or pull a real IP camera
```

Open `rtsp://<board-ip>:8554/pose` in VLC or ffplay.

### 04 Read the results

Run the Python reader with system Python (`/usr/bin/python3` has `python3-gi`) from the Demo root:

```bash
/usr/bin/python3 gstreamer/examples/04_read_results/read_results.py
```

Output:

```text
msg#1: count=2 inference_ms=5.39
msg#2: count=2 inference_ms=5.30
msg#3: count=2 inference_ms=5.33
```

See [examples/04_read_results/README.md](examples/04_read_results/README.md) for the C reader as well.

### 05 Input formats

Compare the direct hardware-decoded `NV12` fast path (`$H264_DEC ! $HW_CAPS ! pandorartmo`) with `RGB` input (`FORMAT=nv12|rgb|all`):

```bash
gstreamer/examples/05_input_formats.sh
```

Output:

```text
[nv12] frames=60 elapsed=0.63s throughput= 94.6 fps | batches=10 msgs=10 avg_persons=2.1 avg_npu=5.26 ms
[rgb ] frames=60 elapsed=0.91s throughput= 66.2 fps | batches=16 msgs=16 avg_persons=2.1 avg_npu=5.25 ms
```

## Requirements

Linux AArch64 with GStreamer 1.20+, `python3-gi`, `gir1.2-gst-rtsp-server-1.0`, and Qualcomm IM SDK hardware video elements. You also need a device license: without a valid one (`sudo lms check`), `pandorartmo` refuses to start and reports the authorization error. On another board image, change only [basics/profile.sh](basics/profile.sh), which names the decoder, encoder and composer.

## Documentation

- [PLUGIN_API.md](PLUGIN_API.md): pads, properties, keypoints, outputs, errors and limits
- [basics/README.md](basics/README.md): the GStreamer basics, with links to the official GStreamer and Qualcomm documentation and notes from our boards
- `plugins/`: `libgstpandorartmo.so` and `libgstpandoraoverlay.so`; `setup_env.sh` makes them loadable with the Pandora Runtime installed in the Demo's environment
