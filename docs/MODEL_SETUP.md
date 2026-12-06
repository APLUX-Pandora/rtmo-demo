# Model setup

## Device requirements

- A compatible Linux device with Aidlux LMS (`sudo lms check` returns true), drivers, DSP firmware and BSP/FastRPC support.
- Python 3.10–3.12 in the Demo environment (see [Install](../README.md#1-install)).
- The SDK includes its QNN runtime libraries. Do not install QNN separately or set QNN paths.

## Targets

Four single-stage RTMO variants are published on Hugging Face (`APLUX-Pandora/RTMO`): `rtmo_t` (`416x416`), `rtmo_s` (`640x640`, default), `rtmo_m` (`640x640`), and `rtmo_l` (`640x640`). Because RTMO is single-stage, no separate person detector is needed. Each variant includes a device-specific `w8a16` QNN HTP context binary plus a shared `<pose>_dcc.bin.aidem` file containing encrypted CPU-side Dynamic Coordinate Classifier (DCC) weights used for per-person keypoint decoding after NMS.

| Device | Device folder | Precisions |
| --- | --- | --- |
| QCS8550 | `qcs8550` | `w8a16` |
| QCS9075 | `qcs9075` | `w8a16` |
| QCS8625 | `qcs8625` | `w8a16` |
| QCS8275 | `qcs8275` | `w8a16` |
| QCS6490 | `qcs6490` | `w8a16` |

## Download

From the Demo root, in the activated environment, download one pose model folder:

```bash
hf download APLUX-Pandora/RTMO --local-dir models --include "<pose>/model.json" --include "<pose>/<pose>_dcc.bin.aidem" --include "<pose>/<device>/<precision>/*"
```

Example for `rtmo_s` on `qcs8550`:

```bash
hf download APLUX-Pandora/RTMO --local-dir models --include "rtmo_s/model.json" --include "rtmo_s/rtmo_s_dcc.bin.aidem" --include "rtmo_s/qcs8550/w8a16/*"
```

## Folder layout

After the download, `models/` looks like this:

```text
models/
└── rtmo_s/
    ├── model.json
    ├── rtmo_s_dcc.bin.aidem
    └── qcs8550/
        └── w8a16/
            └── rtmo_s.bin.aidem
```

It reads `model.json`, detects the device, picks the precision (`default_precision` unless you ask for another), checks that the files are present, and reports what is missing. `hf download` verifies each large file's checksum.

## Troubleshooting

| Message or symptom | What to do |
| --- | --- |
| License / LMS check failed | Run `sudo lms check` and confirm it returns `true`. |
| Missing `model.json`, DCC weights, or target binary | Re-run the `hf download` command for your variant (`rtmo_t` / `rtmo_s` / `rtmo_m` / `rtmo_l`) and device folder from the Targets table. |
| Unsupported SoC or precision | Check `targets` in `model.json` and pass an available `precision` (e.g. `w8a16`). |
| Web Demo port already in use | Pass a free port with `--port <PORT>` to `demo/python/run.sh` or `demo/gstreamer/run.sh`. |
