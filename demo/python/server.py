#!/usr/bin/env python3
"""Standalone single-image Web Demo for RTMO using the public pandora_rtmo Python SDK."""
from __future__ import annotations

import argparse
import atexit
import json
import signal
import sys
import threading
import time
from io import BytesIO
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory
from pandora_rtmo import COCO_SKELETON, PoseEstimationModel
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent
DEMO = ROOT.parent.parent
ASSETS = DEMO / "examples" / "assets"
MAX_PIXELS = 16_000_000
FORMATS = ("JPEG", "PNG", "WEBP")

SOCS = {
    603: ("qcs8550",),
    702: ("qcs8625",),
    675: ("qcs8275", "qcs8625"),
    676: ("qcs9075",),
    497: ("qcs6490",),
    498: ("qcs6490",),
}
MODEL_ORDER = ["rtmo_t", "rtmo_s", "rtmo_m", "rtmo_l"]
PRECISIONS = ("w8a16", "w8a8", "fp16")


def _samples():
    names = sorted(p.name for p in ASSETS.glob("*.jpg"))
    if "bus_stop.jpg" in names:
        names.remove("bus_stop.jpg")
        names.insert(0, "bus_stop.jpg")
    return names


def discover_models(root: Path):
    root = Path(root)
    try:
        socs = SOCS.get(int(Path("/sys/devices/soc0/soc_id").read_text()))
    except (OSError, ValueError):
        socs = None
    if not socs:
        return {}
    folders = [root] if (root / "model.json").is_file() else sorted(p.parent for p in root.glob("*/model.json"))
    models = {}
    for folder in folders:
        try:
            manifest = json.loads((folder / "model.json").read_text())
            if manifest.get("family") != "rtmo":
                continue
            targets = manifest["targets"]
            mname = manifest["name"]
            precisions = [
                p for p in PRECISIONS
                if any(p in targets.get(soc, ()) and (folder / soc / p / f"{mname}.bin.aidem").is_file() for soc in socs)
            ]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if precisions:
            models[folder.name] = {
                "path": folder,
                "name": mname,
                "precisions": precisions,
                "default_precision": manifest.get("default_precision", precisions[0]),
                "input": [manifest["input"]["width"], manifest["input"]["height"]],
            }
    return models


class ModelCache:
    def __init__(self, models_dir: Path):
        self.models_dir = models_dir
        self._lock = threading.Lock()
        self._key = None
        self._model: PoseEstimationModel | None = None

    def get(self, name: str, precision: str) -> PoseEstimationModel:
        with self._lock:
            key = (name, precision)
            if self._key == key and self._model is not None:
                return self._model
            avail = discover_models(self.models_dir)
            if name not in avail:
                raise ValueError(f"Unknown model: {name}")
            if precision not in avail[name]["precisions"]:
                raise ValueError(
                    f"Precision '{precision}' is not available for {name} "
                    f"(available: {', '.join(avail[name]['precisions'])})"
                )
            if self._model is not None:
                self._model.close()
                self._model = None
                self._key = None
            self._model = PoseEstimationModel.from_pretrained(avail[name]["path"], precision=precision)
            self._key = key
            return self._model

    def close(self):
        with self._lock:
            if self._model is not None:
                self._model.close()
                self._model = None
                self._key = None


def create_app(
    models_dir: Path,
    default_model_opt: str | None = None,
    default_precision_opt: str | None = None,
) -> Flask:
    app = Flask(__name__, static_folder=str(ROOT / "static"), static_url_path="")
    app.config["MAX_CONTENT_LENGTH"] = 32 * 1024 * 1024
    cache = ModelCache(models_dir)
    app.config["MODEL_CACHE"] = cache

    @app.get("/")
    def index():
        return send_from_directory(ROOT / "static", "index.html")

    @app.get("/api/info")
    def api_info():
        avail = discover_models(models_dir)
        ordered = [m for m in MODEL_ORDER if m in avail] + [m for m in sorted(avail) if m not in MODEL_ORDER]
        if default_model_opt and default_model_opt in avail:
            default_model = default_model_opt
        elif "rtmo_s" in avail:
            default_model = "rtmo_s"
        else:
            default_model = ordered[0] if ordered else ""
        default_precision = ""
        if default_model:
            precs = avail[default_model]["precisions"]
            if default_precision_opt and default_precision_opt in precs:
                default_precision = default_precision_opt
            else:
                default_precision = avail[default_model]["default_precision"]
        return jsonify({
            "family": "rtmo",
            "models": [
                {"name": k, "precisions": avail[k]["precisions"], "input": avail[k]["input"]}
                for k in ordered
            ],
            "default_model": default_model,
            "default_precision": default_precision,
            "samples": _samples(),
            "skeleton": COCO_SKELETON,
        })

    @app.get("/api/samples/<name>")
    def api_sample(name: str):
        if "/" in name or "\\" in name or not (ASSETS / name).is_file():
            return jsonify({"error": "sample not found"}), 404
        return send_from_directory(ASSETS, name)

    @app.post("/api/estimate")
    def api_estimate():
        avail = discover_models(models_dir)
        default_m = (
            default_model_opt if (default_model_opt and default_model_opt in avail)
            else ("rtmo_s" if "rtmo_s" in avail else (next(iter(avail)) if avail else ""))
        )
        model_name = request.form.get("model") or default_m
        precision = request.form.get("precision") or default_precision_opt or "w8a16"

        try:
            score_thr = float(request.form.get("score_threshold", "0.3"))
            iou_thr = float(request.form.get("iou_threshold", "0.65"))
            max_det = int(request.form.get("max_detections", "32"))
        except (TypeError, ValueError):
            return jsonify({"error": "score_threshold, iou_threshold, and max_detections must be numbers"}), 400

        if not (0.0 < score_thr <= 1.0):
            return jsonify({"error": "score_threshold must be in (0, 1]"}), 400
        if not (0.0 <= iou_thr <= 1.0):
            return jsonify({"error": "iou_threshold must be in [0, 1]"}), 400
        if not (1 <= max_det <= 300):
            return jsonify({"error": "max_detections must be in 1..300"}), 400

        try:
            if "image" in request.files:
                raw = request.files["image"].read()
                im = Image.open(BytesIO(raw))
            elif request.form.get("sample"):
                sname = request.form["sample"]
                if "/" in sname or "\\" in sname or not (ASSETS / sname).is_file():
                    return jsonify({"error": "sample not found"}), 400
                im = Image.open(ASSETS / sname)
            else:
                return jsonify({"error": "missing image or sample"}), 400

            im = ImageOps.exif_transpose(im)
            if im.width * im.height > MAX_PIXELS:
                return jsonify({"error": "image too large"}), 400
            rgb = im.convert("RGB")
        except (ValueError, TypeError, OSError) as exc:
            return jsonify({"error": f"Invalid image: {exc}"}), 400

        try:
            t0 = time.perf_counter()
            model = cache.get(model_name, precision)
            res = model(rgb, score_threshold=score_thr, iou_threshold=iou_thr, max_detections=max_det)
            e2e_ms = (time.perf_counter() - t0) * 1e3
        except (ValueError, TypeError) as exc:
            return jsonify({"error": str(exc)}), 400
        except (OSError, RuntimeError) as exc:
            return jsonify({"error": str(exc)}), 503

        return jsonify({
            "model": model.name,
            "precision": model.precision,
            "target": model.target,
            "image_size": list(res.image_size),
            "inference_ms": round(res.inference_ms, 2),
            "e2e_ms": round(e2e_ms, 2),
            "count": len(res),
            "keypoint_names": list(model.keypoint_names),
            "skeleton": COCO_SKELETON,
            "poses": [
                {
                    "bbox": [round(v, 2) for v in p.box],
                    "score": round(p.det_score, 4),
                    "keypoints": [[round(float(x), 2), round(float(y), 2)] for x, y in p.keypoints],
                    "scores": [round(float(s), 4) for s in p.scores],
                }
                for p in res
            ],
        })

    return app


def main() -> None:
    p = argparse.ArgumentParser(description="RTMO Single-Image Web Demo")
    p.add_argument("--models-dir", type=Path, default=DEMO / "models")
    p.add_argument("--model", help="Default RTMO model folder name (default: rtmo_s)")
    p.add_argument("--precision", choices=PRECISIONS, help="Default quantization precision (default: w8a16)")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8080)
    args = p.parse_args()
    app = create_app(args.models_dir, args.model, args.precision)
    cache: ModelCache = app.config["MODEL_CACHE"]
    atexit.register(cache.close)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        app.run(host=args.host, port=args.port, threaded=True, use_reloader=False)
    finally:
        cache.close()


if __name__ == "__main__":
    main()
