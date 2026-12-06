# GStreamer plugin API

`gstreamer/plugins/libgstpandorartmo.so` · element `pandorartmo` · One-stage multi-person 17-keypoint pose estimation (RTMO) on the Qualcomm Hexagon NPU.

Back to the [GStreamer guide](README.md).

## Load the element

From the Demo root, source `setup_env.sh` and inspect the element:

```bash
source gstreamer/setup_env.sh
gst-inspect-1.0 pandorartmo
```

The model loads during the `NULL -> READY` state transition. If the device does not have a valid Aidlux LMS license, the model directory or files are missing, or the target SoC does not match, `pandorartmo` posts a `GST_ELEMENT_ERROR` on the bus and refuses the state change.

## Pads and caps

| Pad | Direction | Caps |
| --- | --- | --- |
| `sink_%u` (Request) | Sink | `video/x-raw(memory:GBM), format=NV12`; `video/x-raw, format={NV12, RGB, BGR}` |
| `src_%u` (Sometimes) | Source | Same caps as the paired `sink_%u` (frames pass through unmodified) |

Each stream requests one `sink_%u` pad and gets a matching `src_%u` pad. One element serves `1..32` concurrent streams using a single NPU model instance; requesting a 33rd pad is rejected. Pad indices may be non-contiguous and are reported as `stream-id` in bus messages.

**NV12 fast path:** `pandorartmo` automatically detects the input format and colorimetry (`BT.601` / `BT.709`). Whenever `NV12` (`memory:GBM` or system memory) arrives, it automatically routes through the `pandora-vision` fused NV12 NEON preprocessing fast path with zero extra parameters. Do not insert `videoconvert ! video/x-raw,format=RGB` before `pandorartmo` when upstream already produces `NV12`.

### Choose the model and precision

RTMO is a single-stage pose model and requires only the `model` directory (no separate detector). Point `model` to a variant folder (`models/rtmo_t`, `models/rtmo_s`, `models/rtmo_m`, or `models/rtmo_l`) and optionally set `precision` (`w8a16`, default from `model.json`). Missing files or unsupported precisions fail at `NULL -> READY` with the missing path in the error message.

### Choose the streams

Connect only the streams you want analyzed to `pandorartmo`; unconnected streams bypass directly to downstream elements (for example, `qtivcomposer`). To run different models or thresholds on different streams, add a second `pandorartmo` element.

## Properties

| Property | Type | Default | Range | Applies | Meaning |
| --- | --- | --- | --- | --- | --- |
| `model` | `string` | `""` | local path | at start | Path to RTMO model folder (`model.json`, DCC weights, SoC binary) |
| `precision` | `string` | `""` | `w8a16` | at start | Quantization precision override (empty uses `default_precision`) |
| `performance-mode` | `string` | `"burst"` | `burst`, `sustained_high_performance`, `high_performance`, `balanced`, `low_balanced`, `high_power_saver`, `power_saver`, `low_power_saver`, `extreme_power_saver`, `system_settings` | at start | QNN HTP performance mode |
| `score-threshold` | `float` | `0.3` | `(0, 1]` | live | Minimum person confidence |
| `iou-threshold` | `float` | `0.65` | `[0, 1]` | live | Person NMS IoU threshold |
| `max-detections` | `uint` | `32` | `1..300` | live | Maximum persons per frame |
| `analysis-fps` | `double` | `10.0` | `0.1..120.0` | live | Target analysis rate per stream |
| `attach-meta` | `bool` | `true` | `true` / `false` | live | Attach ROI, `PoseEstimation`, and `PandoraDrawing` metadata |
| `post-messages` | `bool` | `false` | `true` / `false` | live | Post `pandora-poses` element messages on the bus |
| `batches` | `uint64` | `0` | read-only | live | Total completed NPU pose batches |
| `skipped` | `uint64` | `0` | read-only | live | Sampled frames skipped while NPU worker was busy |

**at start** properties are read during `NULL -> READY`. **live** properties are thread-safe and take effect on the next analyzed batch while the pipeline is running.

## Set properties

Pipeline description:

```bash
pandorartmo model=models/rtmo_s precision=w8a16 score-threshold=0.3 max-detections=16 analysis-fps=15
```

C (`g_object_set`):

```c
g_object_set(G_OBJECT(elem), "score-threshold", 0.4f, "max-detections", 16u, "analysis-fps", 15.0, NULL);
```

Python (`set_property`):

```python
elem.set_property("score-threshold", 0.4)
elem.set_property("analysis-fps", 15.0)
```

## Keypoints

Keypoints follow the 17 COCO body keypoints defined in `model.json` under `keypoint_names` (index = keypoint id). List them from any downloaded model folder:

```bash
python -c 'import json; print(list(enumerate(json.load(open("models/rtmo_s/model.json"))["keypoint_names"])))'
```

## Outputs

- **Buffer metadata (`attach-meta=true`)**: attaches one `GstVideoRegionOfInterestMeta` per detected person (in source-image pixel coordinates, `id = 0..N-1`) carrying three parameters:
  - `ObjectDetection`: `label` (`"person"`), `confidence` (percentage `0..100`), `class-id` (`0`), `color` (`0x00E676FF`) — compatible with `pandoraoverlay` and `qtioverlay`.
  - `PoseEstimation`: `num-keypoints` (`17`), `det-score` (`double`), `keypoints` (`GBytes`, `17 × 2` `float32`), `scores` (`GBytes`, `17` `float32`).
  - `PandoraDrawing`: skeleton lines, keypoint coordinates, scores, colors, and stroke weights for `pandoraoverlay`.
- **Bus messages (`post-messages=true`)**: posts an element message named `pandora-poses` after each analyzed frame with fields `stream-id` (`uint`), `pts` (`uint64`), `count` (`uint`), `inference-ms` (`double`), and `poses` (array of structures with `x1`, `y1`, `x2`, `y2`, `score`, `num-keypoints`, `keypoints`, `scores`).

See [examples/04_read_results/](examples/04_read_results/README.md) for runnable Python and C readers.

## How it works

- Frames are never held back: each stream's streaming thread copies sampled frames (paced by `analysis-fps`) and immediately pushes the buffer downstream with the stream's latest pose metadata attached.
- One background worker thread collects pending frames across active streams and executes a single true batched NPU call (`prtmo_estimate_batch`, up to 32 frames) per cycle.
- Results from each completed batch apply immediately to subsequent frames on that stream.

## `pandoraoverlay`

`gstreamer/plugins/libgstpandoraoverlay.so` is the shared Pandora overlay element (`pandora-gstreamer 1.3.0`). It draws boxes, skeleton lines, and keypoints from `PandoraDrawing` metadata attached by `pandorartmo`. Place `pandoraoverlay draw-boxes=false` after `pandorartmo` and before any scaling or cropping.

## Errors and limits

| Situation | What happens |
| --- | --- |
| No valid device license | `NULL -> READY` fails with `GST_ELEMENT_ERROR` reporting the authorization error |
| Missing `model` folder, binary, or DCC weights | `NULL -> READY` fails with `GST_ELEMENT_ERROR` naming the missing file |
| Unsupported SoC or precision | `NULL -> READY` fails with `GST_ELEMENT_ERROR` listing the detected SoC and available precisions |
| Odd `NV12` width or height | Rejected during preprocessing (`NV12` requires even width and height) |
| Requesting more than 32 pads | `request_new_pad` returns `NULL` |

Shared board pipeline limits and notes are documented in [basics/README.md](basics/README.md).
