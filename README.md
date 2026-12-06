# RTMO

<p align="center">
  <a href="https://huggingface.co/APLUX-Pandora/RTMO"><img src="https://img.shields.io/badge/Hugging%20Face-RTMO-E3B800?style=for-the-badge&amp;logo=huggingface&amp;logoColor=FFD21E&amp;labelColor=555555" alt="Hugging Face: RTMO"></a>
  <a href="https://github.com/APLUX-Pandora/rtmo-demo"><img src="https://img.shields.io/badge/GitHub-RTMO-000000?style=for-the-badge&amp;logo=github&amp;logoColor=white&amp;labelColor=555555" alt="GitHub: RTMO"></a>
</p>

One-stage multi-person 17-keypoint COCO pose estimation running on the Qualcomm Hexagon NPU through QNN HTP, with a Python SDK, C ABI, GStreamer plugin, and Web Demos.

Based on [RTMO](https://github.com/open-mmlab/mmpose/tree/main/projects/rtmo).

**Demo recording:** reserved for a post-release recording.

## 1. Install

Clone the Demo and enter its root directory:

```bash
git clone https://github.com/APLUX-Pandora/rtmo-demo.git
cd rtmo-demo
```

### Prepare the device

Use a compatible Linux device with Aidlux LMS and the required drivers, DSP firmware and BSP/FastRPC support. The SDK includes its QNN runtime libraries; no separate QNN installation or path configuration is required.

Check the activation:

```bash
sudo lms check
```

Continue only when it returns true.

Install the system packages the Demo needs (required only for the GStreamer plugin and multi-stream GStreamer Web Demo):

```bash
sudo apt install gstreamer1.0-tools gstreamer1.0-plugins-base gstreamer1.0-plugins-good python3-gi gir1.2-gstreamer-1.0 gir1.2-gst-rtsp-server-1.0
```

### Install the Demo and SDK

Use Python 3.10–3.12. Create and activate the Demo environment, then install:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

This installs the SDK, the Web Demo and the Hugging Face CLI. To use only the SDK in your own application, see the [SDK installation](sdk/README.md#install).

## 2. Get the model

Each model is a folder with `model.json`, its CPU-side DCC (Dynamic Coordinate Classifier) keypoint decoding weights (`<model>_dcc.bin.aidem`, shared across all SoCs), and one NPU model file per device and precision. Download only what you use.

For a private model, run `hf auth login` first.

```bash
hf download APLUX-Pandora/RTMO --local-dir models --include "rtmo_s/model.json" --include "rtmo_s/rtmo_s_dcc.bin.aidem" --include "rtmo_s/qcs8550/w8a16/*"
```

Download the sample videos for the GStreamer Web Demo and GStreamer examples (`samples/videos/solo_dance.mp4` and `samples/videos/duo_workout.mp4`):

```bash
hf download APLUX-Pandora/RTMO --local-dir . --include "samples/videos/*"
```

The command above downloads `rtmo_s` (`w8a16`) for QCS8550 (RTMO is a single-stage pose model and requires no separate person detector). For another device or variant (`rtmo_t`, `rtmo_s`, `rtmo_m`, `rtmo_l`), see the [targets table](docs/MODEL_SETUP.md#targets).

## 3. Run the Web Demo

This repository ships two independent Web Demos: a pure Python SDK single-image Web Demo (`demo/python/`, no GStreamer dependency) and a GStreamer multi-stream RTSP Web Demo (`demo/gstreamer/`):

```bash
bash demo/python/run.sh --port 8080
bash demo/gstreamer/run.sh --port 51121
```

Open `http://<device-ip>:8080/` for single-image pose estimation or `http://<device-ip>:51121/` for multi-stream RTSP video. Stop either server with `Ctrl+C`. See the [Web Demo guide](demo/README.md).

## 4. Python Usage

In the same environment, from the Demo root:

```python
from pandora_rtmo import PoseEstimationModel

with PoseEstimationModel.from_pretrained("models/rtmo_s", precision="w8a16") as model:
    poses = model("examples/assets/bus_stop.jpg", score_threshold=0.3, max_detections=32)

for p in poses:
    print(p.det_score, p.box, p.keypoints.shape, p.scores.shape)
print(poses.inference_ms)
```

The model folder selects the RTMO variant (`rtmo_t`, `rtmo_s`, `rtmo_m`, `rtmo_l`), and `precision` selects the quantization precision:

| Where | Pose model | Precision |
| --- | --- | --- |
| Python | `PoseEstimationModel.from_pretrained("models/rtmo_s")` | `precision="w8a16"` |
| GStreamer element | `model=models/rtmo_s` | `precision=w8a16` |
| GStreamer examples | `MODEL=models/rtmo_s` | `PRECISION=w8a16` |
| Web Demo | Selector in page (or `--model rtmo_s`) | Selector in page (or `--precision w8a16`) |

More in the [Python API](sdk/PYTHON_API.md) and [examples](examples/README.md).

## 5. GStreamer

`pandorartmo` adds one-stage multi-person pose estimation to video pipelines built from the board's hardware elements. Run the quick start to decode a sample video, estimate poses directly on hardware-decoded NV12 frames, draw skeletons with `pandoraoverlay`, and serve the result over RTSP:

```bash
source gstreamer/setup_env.sh
gstreamer/examples/01_quick_start.sh   # prints rtsp://<device-ip>:8554/pose
```

Open the printed `rtsp://` address in VLC or ffplay on your computer. More in the [GStreamer guide](gstreamer/README.md): the pipeline, the GStreamer basics and advanced examples.

## Documentation

- [Model setup](docs/MODEL_SETUP.md): device requirements, targets, download and folder layout
- [Python API](sdk/PYTHON_API.md): every public class, method and parameter
- [Runtime API](sdk/RUNTIME_API.md): optional CPU affinity, QNN performance mode, priority and NPU device settings
- [C ABI](docs/C_ABI.md): native integration
- [Examples](examples/README.md): runnable Python and C examples
- [GStreamer guide](gstreamer/README.md): quick start, basics and multi-stream video examples
- [GStreamer plugin API](gstreamer/PLUGIN_API.md): pads, properties, keypoints, outputs and limits
- [Web Demo guide](demo/README.md): standalone Python single-image and GStreamer multi-stream Web Demos

## License

See [LICENSING.md](LICENSING.md), [NOTICE](NOTICE) and [LICENSES](LICENSES/).
