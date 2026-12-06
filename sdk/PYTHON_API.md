# Python API

`pandora_rtmo` · One-stage multi-person 17-keypoint COCO pose estimation SDK for Qualcomm Hexagon NPU.

## Quick start

```python
from pandora_rtmo import PoseEstimationModel

with PoseEstimationModel.from_pretrained("models/rtmo_s", precision="w8a16") as model:
    poses = model("examples/assets/bus_stop.jpg", score_threshold=0.3, max_detections=16)

for p in poses:
    print(p.det_score, p.box, p.keypoints.shape, p.scores.shape)
print(poses.inference_ms)
```

## API overview

| Name | Signature | Returns | Purpose |
| --- | --- | --- | --- |
| `PoseEstimationModel.from_pretrained` | `(model_dir, detector=None, *, precision=None, detector_precision=None, runtime=None)` | `PoseEstimationModel` | Load a local RTMO model folder (single-stage; `detector` must be `None`) |
| `PoseEstimationModel.__call__` | `(image, *, score_threshold=None, iou_threshold=None, max_detections=32)` | `Poses` | Estimate all person poses in one image |
| `PoseEstimationModel.estimate_batch` | `(images, *, score_threshold=None, iou_threshold=None, max_detections=32)` | `list[Poses]` | True batched NPU execution for `1..max_batch` images |
| `PoseEstimationModel.close` | `()` | `None` | Release native NPU resources; safe to call twice |
| `NV12Image` | `(data, width, height, *, y_stride=None, uv_stride=None, color_space="bt601")` | `NV12Image` | Zero-copy NV12 input container for fused NEON preprocessing |
| `version` | `()` | `str` | Native SDK version string |
| `COCO_SKELETON` | constant `tuple[tuple[int, int], ...]` | — | 19 COCO-17 skeleton limb index pairs |

Read-only properties on `PoseEstimationModel`: `name`, `precision`, `target`, `input_size` (`(W, H)`), `num_keypoints` (`17`), `keypoint_names` (read-only `tuple[str, ...]`), `max_batch` (`32`), `closed`, `default_score_threshold`, `default_iou_threshold`.

`Runtime`, `CpuOptions`, `QnnOptions`, and `RuntimeNativeError` are re-exported from `pandora_runtime`; see [Runtime API](RUNTIME_API.md).

## Parameters

### `PoseEstimationModel.from_pretrained`

| Parameter | Type | Default | Range / unit | Meaning |
| --- | --- | --- | --- | --- |
| `model_dir` | `str \| os.PathLike` | required | local path | Local RTMO variant folder containing `model.json`, `<model>_dcc.bin.aidem`, and `<soc>/<precision>/<model>.bin.aidem` |
| `detector` | `None` | `None` | must be `None` | Reserved by the shared pose contract; RTMO is single-stage and rejects non-`None` values with `ValueError` |
| `precision` | `str \| None` | `None` (`model.json` `default_precision`, `w8a16`) | `"w8a16"` | Quantization precision override; unsupported precisions raise `OSError` |
| `detector_precision` | `None` | `None` | must be `None` | Reserved by the shared pose contract; rejects non-`None` values with `ValueError` |
| `runtime` | `Runtime \| None` | `None` | `Runtime` | Optional shared `Runtime`; `None` creates a model-owned default Runtime |

### `__call__` and `estimate_batch`

| Parameter | Type | Default | Range / unit | Meaning |
| --- | --- | --- | --- | --- |
| `image` / `images` | `ImageInput` / `Sequence[ImageInput]` | required | 1 image / `1..32` images | Input image(s); empty or `>32` sequence raises `ValueError` |
| `score_threshold` | `float \| None` | `None` (`0.3` from `model.json`) | `(0, 1]` | Minimum person confidence; `bool` raises `TypeError`, out-of-range or NaN raises `ValueError` |
| `iou_threshold` | `float \| None` | `None` (`0.65` from `model.json`) | `[0, 1]` | Person NMS IoU threshold; `bool` raises `TypeError`, out-of-range raises `ValueError` |
| `max_detections` | `int` | `32` | `1..300` | Maximum persons returned per frame (sorted by `det_score` descending); `bool` or `float` raises `TypeError` |

Keypoint scores are never truncated or replaced with NaN in the inference layer; downstream code filters keypoints using its own visibility threshold.

### Input formats and performance

`__call__` and `estimate_batch` accept four input types (dimensions must be `1..16384 px` per side):

1. **File path (`str` / `os.PathLike`)**: Convenient for single-image scripts. Opens the file with Pillow, applies EXIF orientation (`ImageOps.exif_transpose`), converts to RGB, and copies into a contiguous buffer.
2. **`PIL.Image.Image`**: Converts to RGB if needed and copies into a contiguous buffer.
3. **`H×W×3 uint8` RGB `numpy.ndarray`**: Recommended for high-FPS in-memory RGB loops. C-contiguous arrays are passed **zero-copy** directly into the native `pandora-vision` NEON letterbox/quantization kernel (non-contiguous arrays are copied automatically).
4. **`NV12Image`**: Recommended whenever an upstream decoder, camera, or ISP already produces NV12 frames. Passed **zero-copy** directly into the native `pandora-vision` fused NV12 NEON preprocessing fast path (no intermediate RGB conversion in Python or CPU). `width` and `height` must be positive even integers (`2..16384`), `y_stride`/`uv_stride` default to `width`, and `color_space` is `"bt601"` (default) or `"bt709"`.

See [examples/python/input_modes.py](../examples/python/input_modes.py) for a side-by-side parity and latency comparison of all four inputs.

## Results and cleanup

### `Poses`

| Field | Type | Meaning |
| --- | --- | --- |
| `keypoints` | `np.ndarray` `(N, 17, 2)` `float32` | Read-only `(x, y)` coordinates in source-image pixels; `(0, 17, 2)` when `N == 0` |
| `scores` | `np.ndarray` `(N, 17)` `float32` | Read-only per-keypoint visibility scores; `(0, 17)` when `N == 0` |
| `boxes` | `np.ndarray` `(N, 4)` `float32` | Read-only `[x1, y1, x2, y2]` person boxes clipped to source image; `(0, 4)` when `N == 0` |
| `det_scores` | `np.ndarray` `(N,)` `float32` | Read-only person confidence scores in descending order; `(0,)` when `N == 0` |
| `image_size` | `tuple[int, int]` | Source image `(width, height)` |
| `detection_ms` | `float` | `0.0` (single-stage model) |
| `pose_ms` | `float` | Native QNN NPU execution time in ms (equals `inference_ms`) |
| `inference_ms` | `float` | Native QNN `graphExecute` time in ms per image (excluding pre/post-processing) |

Supports `len(poses)`, `poses[i]` (returns `Pose`), `poses[a:b]` (returns `Poses`), and iteration yielding `Pose`.

### `Pose`

| Field | Type | Meaning |
| --- | --- | --- |
| `keypoints` | `np.ndarray` `(17, 2)` `float32` | Read-only `(x, y)` coordinates in source pixels |
| `scores` | `np.ndarray` `(17,)` `float32` | Read-only per-keypoint scores |
| `box` | `tuple[float, float, float, float]` | `(x1, y1, x2, y2)` clipped to source image |
| `det_score` | `float` | Person detection confidence |
| `image_size` | `tuple[int, int]` | Source image `(width, height)` |
| `inference_ms` | `float` | Native QNN NPU execution time in ms |

`len(pose)` returns `17`.

### Errors

| Exception | When |
| --- | --- |
| `TypeError` | Direct `PoseEstimationModel()` construction, wrong input type, or passing `bool` for numeric parameters |
| `ValueError` | Out-of-range thresholds, `max_detections` outside `1..300`, empty or `>32` batch, invalid image/NV12 shape, or non-`None` `detector` |
| `OSError` | Missing model directory or files, unsupported SoC or precision, or invalid device license |
| `RuntimeError` | Calling inference after `close()` or after `os.fork()`, or backend execution failure |

### Lifecycle

Use `with PoseEstimationModel.from_pretrained(...) as model:` or call `model.close()` explicitly (`close()` is idempotent). Returned `Poses` and `Pose` objects are independent read-only snapshots that remain valid after `model.close()`. Concurrent calls on the same model instance are serialized by an internal lock; using a model across `os.fork()` raises `RuntimeError`.

## Advanced

See the [examples](../examples/README.md) for batched inference and all four input modes. For CPU affinity, QNN performance modes, priority, and NPU device selection, see [Runtime API](RUNTIME_API.md).
