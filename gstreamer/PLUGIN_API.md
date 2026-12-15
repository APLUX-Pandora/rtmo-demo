# GStreamer plugin API

`gstreamer/plugins/libgstpandorartmo.so` · elements `pandorartmopreproc`, `pandorartmoinfer`, `pandorartmopost` · One-stage multi-person 17-keypoint pose estimation (RTMO) split into a three-stage pipelined GStreamer chain on Qualcomm Adreno GPU / CPU and Hexagon NPU.

Back to the [GStreamer guide](README.md).

## Load the element

From the Demo root, source `setup_env.sh` and inspect all three elements and `pandoraoverlay`:

```bash
source gstreamer/setup_env.sh
gst-inspect-1.0 pandorartmopreproc
gst-inspect-1.0 pandorartmoinfer
gst-inspect-1.0 pandorartmopost
gst-inspect-1.0 pandoraoverlay
```

`pandorartmoinfer` loads the RTMO model during the `NULL -> READY` state transition. If the device does not have a valid Aidlux LMS license, the model directory or files are missing, the target SoC does not match, or `device-id` does not exist on the board, `pandorartmoinfer` posts a `GST_ELEMENT_ERROR` on the bus and refuses the state change.

## Pads and caps

| Element | Pad | Direction | Caps |
| --- | --- | --- | --- |
| `pandorartmopreproc` | `sink_%u` (Request) | Sink | `video/x-raw(memory:GBM), format=NV12`; `video/x-raw, format={NV12, RGB, BGR}` |
| `pandorartmopreproc` | `src` (Always) | Source | `application/x-pandora-rtmo-tensor` (negotiated NCHW input tensor) |
| `pandorartmoinfer` | `sink` (Always) | Sink | `application/x-pandora-rtmo-tensor` |
| `pandorartmoinfer` | `src` (Always) | Source | `application/x-pandora-rtmo-output` (batched raw QNN outputs) |
| `pandorartmopost` | `sink` (Always) | Sink | `application/x-pandora-rtmo-output` |
| `pandorartmopost` | `src_%u` (Request) | Source | Same caps as paired `preproc.sink_%u` (original frames with ROI metadata) |

Each analyzed stream requests `pandorartmopreproc.sink_%u` and a matching `pandorartmopost.src_%u`. One chain serves `1..32` concurrent streams (up to `max-batch`, default `32`) sharing a single NPU model instance; requesting more than `max-batch` pads is rejected. Pad indices may be non-contiguous and are reported as `stream-id` in bus messages.

**Unified `Pandora::VisionEgl` NV12 DMA-BUF zero-copy preprocessing and CPU NEON fallback:** `pandorartmopreproc` automatically negotiates the model input shape, quantization, channel order, and pad value from downstream `pandorartmoinfer` via caps. When hardware-decoded `NV12` DMA-BUF frames arrive (`video/x-raw(memory:GBM), format=NV12` on QCS8550 QTI IM SDK or `video/x-raw, format=NV12` with `GstDmabufMemory` from `v4l2h264dec` on IQ-series mainline V4L2) under `backend=auto` or `backend=egl`, `pandorartmopreproc` uses `pandora-vision` (`Pandora::VisionEgl`) EGL 1.5 + GLES 3.2 Compute Shader (supporting both QTI Adreno and mainline Mesa Freedreno via `dlopen`, with zero `LD_PRELOAD` and zero OpenCL) to import DMA-BUF zero-copy, followed by same-size NEON quantization into NCHW `GstBufferPool` tensors. For system-memory `NV12`, `RGB`, `BGR`, `backend=cpu`, or systems without hardware EGL, it automatically falls back to `pandora-vision` fused CPU NEON. **Do not insert `videoconvert ! video/x-raw,format=RGB` before `pandorartmopreproc`** when upstream already produces `NV12`.

Straight-line serial pipeline fragment:

```bash
... ! qtic2vdec ! "video/x-raw(memory:GBM),format=NV12" ! queue \
  ! pandorartmopreproc ! queue \
  ! pandorartmoinfer model=models/rtmo_s precision=w8a16 ! queue \
  ! pandorartmopost score-threshold=0.3 ! pandoraoverlay draw-boxes=false ! ...
```

### Choose the model and precision

RTMO is a single-stage pose model and requires only the `model` directory on `pandorartmoinfer` (no separate detector). Point `model` to a variant folder (`models/rtmo_t`, `models/rtmo_s`, `models/rtmo_m`, or `models/rtmo_l`) and optionally set `precision` (`w8a16`, default from `model.json`). Missing files or unsupported precisions fail at `NULL -> READY` with the missing path in the error message. Neither `pandorartmopreproc` nor `pandorartmopost` needs `model` in a standard chain.

### Choose the streams

Connect only the streams you want analyzed to `pandorartmopreproc.sink_%u` and take their annotated output from `pandorartmopost.src_%u`; unconnected streams bypass directly to downstream elements (for example, `qtivcomposer`). To run different models or settings on different streams, add a second three-element chain.

## Properties

### `pandorartmopreproc`

| Property | Type | Default | Range | Applies | Meaning |
| --- | --- | --- | --- | --- | --- |
| `backend` | `string` | `"auto"` | `auto`, `egl`, `cpu` | at start | Preprocessing backend (`auto` uses Adreno EGL for GBM NV12 with CPU NEON fallback) |
| `batch-timeout-ms` | `uint` | `40` | `1..1000` | at start | Maximum wait in ms while collecting a multi-stream batch |
| `max-batch` | `uint` | `32` | `1..32` | at start | Maximum streams/frames combined into one NPU batch |
| `model` | `string` | `""` | local path | at start | Optional fallback model folder used only if no `pandorartmoinfer` is linked downstream |
| `interval` | `uint` | `0` | `0..1000` | live | Frames to skip inference between analyzed frames per stream (`0` = every frame; skipped frames reuse last poses) |
| `batches` | `uint64` | `0` | read-only | read-only | Total preprocessed batches pushed downstream |
| `egl-active` | `bool` | `false` | read-only | read-only | `true` when EGL 1.5 + GLES 3.2 (`Pandora::VisionEgl`) Compute Shader preprocessing is active |

### `pandorartmoinfer`

| Property | Type | Default | Range | Applies | Meaning |
| --- | --- | --- | --- | --- | --- |
| `model` | `string` | `""` | local path | at start | Path to RTMO model folder (`model.json`, DCC weights, SoC binary) |
| `precision` | `string` | `""` | `w8a16` | at start | Quantization precision override (empty uses `default_precision`) |
| `performance-mode` | `string` | `"burst"` | `burst`, `sustained_high_performance`, `high_performance`, `balanced`, `low_balanced`, `high_power_saver`, `power_saver`, `low_power_saver`, `extreme_power_saver`, `system_settings` | at start | QNN HTP performance mode |
| `device-id` | `uint` | `0` | `0..15` | at start | Target Hexagon NPU device ID (e.g., `0` or `1` on dual-NPU SoCs; invalid IDs fail at `NULL -> READY`) |
| `batches` | `uint64` | `0` | read-only | read-only | Total completed NPU inference batches |
| `last-inference-ms` | `double` | `0.0` | read-only | read-only | Native QNN HTP execution duration of the last batch in milliseconds |

### `pandorartmopost`

| Property | Type | Default | Range | Applies | Meaning |
| --- | --- | --- | --- | --- | --- |
| `score-threshold` | `float` | `0.3` | `(0, 1]` | live | Minimum person detection confidence |
| `iou-threshold` | `float` | `0.65` | `[0, 1]` | live | Person NMS IoU threshold |
| `max-detections` | `uint` | `32` | `1..300` | live | Maximum persons decoded per frame |
| `attach-meta` | `bool` | `true` | `true` / `false` | live | Attach ROI, `PoseEstimation`, and `PandoraDrawing` metadata |
| `post-messages` | `bool` | `false` | `true` / `false` | live | Post `pandora-poses` element messages on the bus |
| `frames` | `uint64` | `0` | read-only | read-only | Total frames pushed downstream across all streams |

**at start** properties are read during `NULL -> READY`. **live** properties are thread-safe and take effect immediately on subsequent batches/frames while the pipeline is running. **read-only** properties report live counters and state.

## Set properties

Pipeline description:

```bash
pandorartmopreproc backend=auto interval=0 ! queue \
  ! pandorartmoinfer model=models/rtmo_s precision=w8a16 device-id=0 ! queue \
  ! pandorartmopost score-threshold=0.3 iou-threshold=0.65 max-detections=16
```

C (`g_object_set`):

```c
g_object_set(G_OBJECT(preproc), "interval", 1u, NULL);
g_object_set(G_OBJECT(post), "score-threshold", 0.4f, "max-detections", 16u, NULL);
```

Python (`set_property`):

```python
preproc.set_property("interval", 1)
post.set_property("score-threshold", 0.4)
post.set_property("max-detections", 16)
```

## Keypoints

Keypoints follow the 17 COCO body keypoints defined in `model.json` under `keypoint_names` (index = keypoint id). List them from any downloaded model folder:

```bash
python -c 'import json; print(list(enumerate(json.load(open("models/rtmo_s/model.json"))["keypoint_names"])))'
```

## Outputs

- **Buffer metadata (`attach-meta=true`)**: `pandorartmopost` attaches one `GstVideoRegionOfInterestMeta` per detected person (in source-image pixel coordinates, `id = 0..N-1`) carrying three parameters:
  - `ObjectDetection`: `label` (`"person"`), `confidence` (percentage `0..100`), `class-id` (`0`), `color` (`0x00E676FF`) — compatible with `pandoraoverlay` and `qtioverlay`.
  - `PoseEstimation`: `num-keypoints` (`17`), `det-score` (`double`), `keypoints` (`GBytes`, `17 × 2` `float32`), `scores` (`GBytes`, `17` `float32`).
  - `PandoraDrawing`: skeleton lines, keypoint coordinates, scores, colors, and stroke weights for `pandoraoverlay`.
- **Bus messages (`post-messages=true`)**: `pandorartmopost` posts an element message named `pandora-poses` for each inferred frame with fields `stream-id` (`uint`), `pts` (`uint64`), `count` (`uint`), `inference-ms` (`double`), and `poses` (array of structures with `x1`, `y1`, `x2`, `y2`, `score`, `num-keypoints`, `keypoints`, `scores`).

See [examples/04_read_results/](examples/04_read_results/README.md) for runnable Python and C readers.

## How it works

- **Three-stage pipelined serial execution**: `pandorartmopreproc` batches frames and runs Adreno EGL Compute (or CPU NEON fallback) into a `GstBufferPool` tensor buffer → `queue` → `pandorartmoinfer` executes one batched QNN HTP call into a `GstBufferPool` output buffer → `queue` → `pandorartmopost` runs stateless DCC keypoint decoding and demuxes original frames with attached ROI metadata to `src_%u`.
- **100% frame-to-skeleton synchronization**: original video frames travel alongside their batch metadata through the straight-line chain (no `tee` or `metamux`), guaranteeing every frame receives its exact pose results with zero drift.
- **Live-stream pacing**: place `queue max-size-buffers=1 leaky=downstream` before `pandorartmopreproc` for live RTSP/camera sources to keep latency bounded without frame corruption, and use `interval` (`0`, `1`, `2`, ...) to run inference every `N + 1` frames while passing intermediate frames straight through with the stream's latest poses.

## `pandoraoverlay`

`gstreamer/plugins/libgstpandoraoverlay.so` is the shared Pandora overlay element (`pandora-gstreamer 1.3.0`). It draws boxes, skeleton lines, and keypoints from `PandoraDrawing` metadata attached by `pandorartmopost`. Place `pandoraoverlay draw-boxes=false` after `pandorartmopost` and before any scaling or cropping.

## Errors and limits

| Situation | What happens |
| --- | --- |
| No valid device license | `pandorartmoinfer` `NULL -> READY` fails with `GST_ELEMENT_ERROR` reporting the authorization error |
| Invalid `device-id` | `pandorartmoinfer` `NULL -> READY` fails with `GST_ELEMENT_ERROR` from `pandora-runtime` (never silently falls back to `0`) |
| Missing `model` folder, binary, or DCC weights | `pandorartmoinfer` `NULL -> READY` fails with `GST_ELEMENT_ERROR` naming the missing file |
| Unsupported SoC or precision | `pandorartmoinfer` `NULL -> READY` fails with `GST_ELEMENT_ERROR` listing the detected SoC and available precisions |
| Invalid `backend` on `pandorartmopreproc` | `NULL -> READY` fails with `GST_ELEMENT_ERROR` (`auto`, `egl`, or `cpu` expected) |
| Odd `NV12` width or height | Rejected during preprocessing (`NV12` requires even width and height) |
| Requesting more than `max-batch` (up to 32) pads | `request_new_pad` returns `NULL` |

Shared board pipeline limits and notes are documented in [basics/README.md](basics/README.md).
