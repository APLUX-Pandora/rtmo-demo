# RTMO SDK

One-stage multi-person 17-keypoint COCO pose estimation SDK for Qualcomm Hexagon NPU (`pandora_rtmo`).

## What's included

| Path | Content |
| --- | --- |
| `pandora_rtmo/` | Python package (`from pandora_rtmo import PoseEstimationModel`) |
| `include/` | C header |
| `lib/` | Prebuilt native library with its QNN runtime |
| `SHA256SUMS` | Checksums of the shipped files |

The Python package source is packaged under `python/pandora_rtmo/`, and the bundled `pandora-runtime` wheel is under `wheels/`.

## Install

In your application's activated Python 3.10–3.12 environment, from the Demo root:

```bash
python -m pip install sdk/wheels/pandora_runtime-*.whl
python -m pip install ./sdk
```

The device must pass `sudo lms check`. The SDK does not install LMS or drivers and does not download models; see [Get the model](../README.md#2-get-the-model).

## Usage

```python
from pandora_rtmo import PoseEstimationModel

with PoseEstimationModel.from_pretrained("models/rtmo_s", precision="w8a16") as model:
    poses = model("examples/assets/bus_stop.jpg", score_threshold=0.3, max_detections=16)

for p in poses:
    print(p.det_score, p.box, p.keypoints.shape, p.scores.shape)
print(poses.inference_ms)
```

## Documentation

- [Python API](PYTHON_API.md)
- [Runtime API](RUNTIME_API.md)
- [C ABI](../docs/C_ABI.md)
- [Examples](../examples/README.md)
- [Licensing](../LICENSING.md)
