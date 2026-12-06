# Examples

## Overview

| Example | What it shows |
| --- | --- |
| [python/estimate.py](python/estimate.py) | Single-image 17-keypoint pose estimation with optional skeleton rendering |
| [python/estimate_batch.py](python/estimate_batch.py) | True batched NPU pose estimation across multiple images with single-image parity verification |
| [python/input_modes.py](python/input_modes.py) | All four input modes (file path, `PIL.Image`, zero-copy RGB `ndarray`, zero-copy `NV12Image`) with parity and latency comparison |
| [c/estimate_pose.c](c/estimate_pose.c) | Native C99 pose estimation against `pandora_rtmo.h` and `libpandora_rtmo.so` |

`python/_draw.py` is a shared skeleton-rendering helper used by the Python examples.

## Before you run

Complete [Install](../README.md#1-install) and [Get the model](../README.md#2-get-the-model). Run every command from the Demo root in the activated environment. Stop the Web Demo first; examples and the Web Demo share the NPU.

## Python examples

### estimate.py

Single-image pose estimation on the bundled sample image.

```bash
python examples/python/estimate.py
```

| Option | Default | Effect |
| --- | --- | --- |
| `image` | `examples/assets/bus_stop.jpg` | Input image path |
| `--model` | `models/rtmo_s` | RTMO model folder |
| `--precision` | `None` (`w8a16`) | Precision override |
| `--score-threshold` | `None` (`0.3`) | Person confidence threshold in `(0, 1]` |
| `--iou-threshold` | `None` (`0.65`) | NMS IoU threshold in `[0, 1]` |
| `--keypoint-threshold` | `0.3` | Keypoint visibility threshold for drawing |
| `--max-detections` | `32` | Maximum persons per image (`1..300`) |
| `--save` | `None` | Save annotated skeleton image to path |

Output:

```text
rtmo_s (w8a16, qcs8550): 2 person(s), NPU 5.36 ms
  [0] det_score=0.983 box=[535.5, 136.1, 1017.9, 1233.3] visible_kpts=15/17
  [1] det_score=0.968 box=[931.9, 77.7, 1219.8, 1211.1] visible_kpts=14/17
```

### estimate_batch.py

True batched NPU pose estimation on the three bundled sample images, verifying parity against single-image calls.

```bash
python examples/python/estimate_batch.py
```

Output:

```text
bus_stop.jpg: 2 person(s), NPU 5.86 ms/img (max_kpt_diff=0.0000 px)
street.jpg: 5 person(s), NPU 5.86 ms/img (max_kpt_diff=0.0000 px)
canal_path.jpg: 3 person(s), NPU 5.86 ms/img (max_kpt_diff=0.0000 px)
```

### input_modes.py

Compares all four `PoseEstimationModel` input modes on the same image: file path, `PIL.Image`, C-contiguous RGB `numpy.ndarray` (zero-copy), and `NV12Image` (zero-copy fused NV12 NEON fast path).

```bash
python examples/python/input_modes.py
```

Output:

```text
path         | persons=2 | e2e= 23.26 ms | npu= 5.30 ms | max_kpt_diff=0.0000 px (exact)
PIL.Image    | persons=2 | e2e= 11.53 ms | npu= 5.27 ms | max_kpt_diff=0.0000 px (exact)
RGB ndarray  | persons=2 | e2e=  9.60 ms | npu= 5.21 ms | max_kpt_diff=0.0000 px (exact)
NV12Image    | persons=2 | e2e=  8.62 ms | npu= 5.13 ms | mean_vis_kpt_diff=1.61 px (NV12 4:2:0 tolerance)
```

## C example

### estimate_pose.c

Loads an RTMO model and runs single-image pose estimation on a binary PPM (P6) image using the C99 ABI.

Build against the headers and prebuilt library in `sdk/`:

```bash
runtime_dir=$(python -c "import pathlib,pandora_runtime; print(pathlib.Path(pandora_runtime.__file__).parent)")
cc -std=c99 -Wall -Wextra -Werror -I sdk/include examples/c/estimate_pose.c -L sdk/lib -L"$runtime_dir" -Wl,--no-as-needed -l:libpandora_runtime.so.5 -Wl,--as-needed -Wl,-rpath,"$runtime_dir" -lpandora_rtmo -Wl,-rpath,'$ORIGIN/sdk/lib' -o estimate_pose
python -c 'from PIL import Image, ImageOps; ImageOps.exif_transpose(Image.open("examples/assets/bus_stop.jpg")).convert("RGB").save("bus_stop.ppm")'
./estimate_pose models/rtmo_s bus_stop.ppm
```

Output:

```text
Loaded rtmo_s (w8a16, qcs8550, 640x640, 17 keypoints)
Detected 2 person(s) in 5.46 ms (NPU)
  [0] score=0.983 bbox=[535.5, 136.1, 1017.9, 1233.3] nose=(715.7, 254.8)
  [1] score=0.968 bbox=[931.9, 77.7, 1219.8, 1211.1] nose=(971.4, 208.7)
```

See [C ABI](../docs/C_ABI.md) for ownership and error handling.
