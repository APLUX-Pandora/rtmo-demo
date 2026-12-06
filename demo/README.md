# Web Demos

This repository splits the Web Demo into two independent applications with separate dependencies:

| Demo | Command | Default port | Responsibilities |
| --- | --- | --- | --- |
| Single-image Python SDK Web Demo | `bash demo/python/run.sh --port 8080` | `8080` | Pure Python SDK (`pandora_rtmo`) single-image pose estimation; zero GStreamer / `python3-gi` dependency; displays pure NPU `result.inference_ms` and interactive skeleton visualization |
| Multi-stream GStreamer Web Demo | `bash demo/gstreamer/run.sh --port 51121` | `51121` | Multi-stream hardware-decoded RTSP pose estimation (`pandorartmo` + `pandoraoverlay`), per-stream model selection, live `Analysis FPS` control (`Full / 15 / 10 / 5 / 1`), `/overview` and `/zoom` RTSP outputs, per-stream video FPS + model FPS HUD, and CPU/memory/pipeline telemetry |

Run either server from the Demo root in the activated `.venv` after [Install](../README.md#1-install) and [Get the model](../README.md#2-get-the-model). Stop one before starting the other so they do not compete for the NPU.
