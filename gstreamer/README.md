# GStreamer

Add one-stage multi-person 17-keypoint pose estimation to hardware-accelerated video pipelines on the board. `pandorartmopreproc`, `pandorartmoinfer`, and `pandorartmopost` form a three-stage pipelined GStreamer chain: put them straight after the board's hardware decoder (keeping frames in `NV12`), and they estimate 17 COCO keypoints per person with frame-accurate synchronization. `pandoraoverlay` draws the skeletons directly onto the video.

![RTMO pose estimation output drawn by pandoraoverlay](assets/quick_start.jpg)

## Quick start

Decode a video file, estimate poses on the NPU, draw skeletons, encode the result and serve it as an RTSP stream from the board. Then watch it on your computer.

```text
video file ─► hardware decoder (NV12) ─► pandorartmopreproc ─► pandorartmoinfer ─► pandorartmopost ─► pandoraoverlay ─► hardware encoder ─► RTSP stream
                                          EGL/CPU batch         NPU batch           DCC decode & meta  draws skeletons
```

On the board, from the Demo root, after [Install](../README.md#1-install) and [Get the model](../README.md#2-get-the-model):

```bash
source gstreamer/setup_env.sh          # makes the elements loadable
gstreamer/examples/01_quick_start.sh   # serves the result as an RTSP stream
```

It prints the stream's address:

```text
Model: models/rtmo_s (precision=w8a16, backend=auto, interval=0, score-threshold=0.3)
Pipeline: multifilesrc -> h264parse -> qtic2vdec (video/x-raw(memory:GBM),format=NV12 direct NV12) -> pandorartmopreproc -> pandorartmoinfer -> pandorartmopost -> pandoraoverlay -> qtic2venc -> RTSP
Serving rtsp://<board-ip>:8554/pose  (Ctrl-C to stop)
```

On your computer, open that address in VLC (**Media › Open Network Stream**) or with ffplay:

```bash
ffplay -rtsp_transport tcp rtsp://<board-ip>:8554/pose
```

You should see the bundled sample video looping with 17-keypoint skeletons drawn on each person. Open the stream in one player at a time. To pass your own H.264 MP4 file, run `gstreamer/examples/01_quick_start.sh /path/to/video.mp4`. Press `Ctrl-C` on the board to stop it.

### The pipeline

This is the pipeline in `01_quick_start.sh`. `gst-rtsp-server` runs it when a player connects (hardware element names come from [basics/profile.sh](basics/profile.sh)):

```text
multifilesrc loop=true ! h264parse ! identity sync=true   # read and pace the H.264 video
! $H264_DEC ! $HW_CAPS ! $QUEUE                           # hardware decode directly to NV12 (memory:GBM)
! pandorartmopreproc backend=auto interval=0 ! $QUEUE     # Pandora::VisionEgl NV12 zero-copy batching (CPU NEON fallback)
! pandorartmoinfer model=models/rtmo_s precision=w8a16 ! $QUEUE  # batched QNN HTP NPU inference
! pandorartmopost score-threshold=0.3                     # stateless DCC decode and ROI metadata
! pandoraoverlay draw-boxes=false ! $QUEUE                # draw 17-keypoint skeletons in-place
! $H264_ENC ! h264parse ! rtph264pay                      # hardware H.264 encode and serve over RTSP
```

To add pose estimation to a pipeline of your own, insert `pandorartmopreproc ! queue ! pandorartmoinfer model=models/rtmo_s ! queue ! pandorartmopost` right after the hardware decoder, and `pandoraoverlay draw-boxes=false` after `pandorartmopost` (before any scaling or cropping). **Do not insert `videoconvert ! video/x-raw,format=RGB` before `pandorartmopreproc`**: the preprocessor automatically imports hardware-decoded `NV12` DMA-BUF frames via `Pandora::VisionEgl` (QTI Adreno on QCS8550 and Mesa Freedreno on IQ-series, with zero `LD_PRELOAD`) and falls back to `pandora-vision` fused CPU NEON on system memory or CPU-only systems.

### Change the settings

| Property | Default | Meaning |
| --- | --- | --- |
| `model` (`infer`) | `""` | RTMO model folder (for example `models/rtmo_s`) |
| `precision` (`infer`) | `""` (`w8a16`) | Quantization precision (`w8a16`) |
| `device-id` (`infer`) | `0` | Target Hexagon NPU device ID |
| `interval` (`preproc`) | `0` | Frames to skip inference between analyzed frames (`0` = every frame) |
| `score-threshold` (`post`) | `0.3` | Person confidence threshold in `(0, 1]` |
| `max-detections` (`post`) | `32` | Maximum persons per frame (`1..300`) |

Pass overrides via environment variables (`MODEL`, `PRECISION`, `BACKEND`, `INTERVAL`, `DEVICE_ID`, `SCORE_THRESHOLD`, `IOU_THRESHOLD`, `MAX_DETECTIONS`). `interval` on `pandorartmopreproc` and `score-threshold`, `iou-threshold`, `max-detections`, `attach-meta`, `post-messages` on `pandorartmopost` can also be changed live while the pipeline is running. See [PLUGIN_API.md](PLUGIN_API.md) for every property, [keypoints](PLUGIN_API.md#keypoints), and metadata fields.

## GStreamer basics

New to GStreamer or to the board's video elements? Start with the [GStreamer basics](basics/README.md): ten short steps without AI, each runnable in a minute. They cover hardware decoding and encoding, serving, pulling and pushing RTSP streams, combining streams into one view, snapshots, and running a pipeline from a C program. They are the same in every Pandora GStreamer Demo, and the examples below build on them.

## Examples

Advanced uses. Run them on the board from the Demo root, after `source gstreamer/setup_env.sh`.

| Example | What it does |
| --- | --- |
| [02 Many streams](#02-many-streams) | Decodes N videos in parallel, batches selected streams through one three-element chain, composes one grid, encodes and serves as RTSP (`demo/gstreamer/` Web Demo runs the same pipeline) |
| [03 Pose RTSP](#03-pose-rtsp) | Pulls a live RTSP stream with a leaky live queue, runs hardware-decoded NV12 pose estimation, and re-serves the annotated RTSP stream |
| [04 Read the results](#04-read-the-results) | Reads `pandora-poses` bus messages and ROI metadata in your own Python or C code |
| [05 Input formats](#05-input-formats) | Compares `GBM NV12 EGL`, `GBM NV12 CPU` (NEON), and `RGB` input paths on the same source video |

### 02 Many streams

```bash
gstreamer/examples/02_many_streams.sh
STREAMS=8 DETECT="1 3 5 7" INTERVAL=1 MODEL=models/rtmo_s PRECISION=w8a16 gstreamer/examples/02_many_streams.sh
```

Open `rtsp://<board-ip>:8554/mosaic` in VLC or ffplay. Streams listed in `DETECT` pass through `pandorartmopreproc -> pandorartmoinfer -> pandorartmopost` and `pandoraoverlay`; unlisted streams bypass directly to the hardware composer.

### 03 Pose RTSP

```bash
gstreamer/examples/03_pose_rtsp.sh                              # starts a local sample source automatically
gstreamer/examples/03_pose_rtsp.sh rtsp://<camera-ip>:554/live  # or pull a real IP camera
```

Open `rtsp://<board-ip>:8554/pose` in VLC or ffplay. A leaky queue (`queue max-size-buffers=1 leaky=downstream`) before `pandorartmopreproc` keeps live-stream latency bounded while preserving 100% frame-to-skeleton alignment.

### 04 Read the results

Run the Python reader with system Python (`/usr/bin/python3` has `python3-gi`) from the Demo root:

```bash
/usr/bin/python3 gstreamer/examples/04_read_results/read_results.py
```

Output:

```text
msg#1: count=2 inference_ms=5.42 roi_frames=1
msg#2: count=2 inference_ms=5.31 roi_frames=2
msg#3: count=2 inference_ms=5.35 roi_frames=3
```

See [examples/04_read_results/README.md](examples/04_read_results/README.md) for the C reader as well.

### 05 Input formats

Compare the three preprocessing paths (`FORMAT=egl|cpu|rgb|all`) on the bundled sample video:

```bash
gstreamer/examples/05_input_formats.sh
```

Verify that `egl` activates `Pandora::VisionEgl` Compute (`egl_active=True`), `cpu` uses `pandora-vision` fused NV12 NEON (`egl_active=False`), and `rgb` handles RGB system-memory inputs with consistent person detections. Avoid converting `NV12` to `RGB` before `pandorartmopreproc` in hardware video pipelines.

## Requirements

Linux AArch64 with GStreamer 1.20+, `python3-gi`, and `gir1.2-gst-rtsp-server-1.0` (tested on QCS8550 AidLux 22.04 QTI IM SDK and compatible with IQ-series Ubuntu 24.04 mainline V4L2/Mesa). You also need a device license: without a valid one (`sudo lms check`), `pandorartmoinfer` refuses to start and reports the authorization error. [basics/profile.sh](basics/profile.sh) auto-detects the board's decoder, encoder and composer (`qtic2vdec`/`qtic2venc`/`qtivcomposer` vs `v4l2h264dec`/`v4l2h264enc`/`compositor`).

## Documentation

- [PLUGIN_API.md](PLUGIN_API.md): pads, properties, keypoints, outputs, errors and limits
- [basics/README.md](basics/README.md): the GStreamer basics, with links to the official GStreamer and Qualcomm documentation and notes from our boards
- `plugins/`: `libgstpandorartmo.so` and `libgstpandoraoverlay.so`; `setup_env.sh` makes them loadable with the Pandora Runtime installed in the Demo's environment
