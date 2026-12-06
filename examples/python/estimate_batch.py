#!/usr/bin/env python3
"""Run batched RTMO multi-person pose estimation and verify parity with single-image calls."""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
from _draw import draw_poses
from pandora_rtmo import PoseEstimationModel
from PIL import Image, ImageOps

DEFAULT_IMAGES = [
    Path("examples/assets/bus_stop.jpg"),
    Path("examples/assets/street.jpg"),
    Path("examples/assets/canal_path.jpg"),
]


def main() -> None:
    p = argparse.ArgumentParser(description="RTMO batch pose estimation example")
    p.add_argument("images", type=Path, nargs="*", default=DEFAULT_IMAGES, help="Input image paths (default: 3 bundled samples)")
    p.add_argument("--model", type=Path, default=Path("models/rtmo_s"), help="RTMO model directory (default: models/rtmo_s)")
    p.add_argument("--precision", default=None, help="Precision override (e.g. w8a16)")
    p.add_argument("--score-threshold", type=float, default=None, help="Person score threshold in (0, 1]")
    p.add_argument("--iou-threshold", type=float, default=None, help="NMS IoU threshold in [0, 1]")
    p.add_argument("--max-detections", type=int, default=32, help="Max persons per image")
    p.add_argument("--save-dir", type=Path, default=None, help="Optional directory for annotated images")
    args = p.parse_args()

    images = args.images or DEFAULT_IMAGES
    with PoseEstimationModel.from_pretrained(args.model, precision=args.precision) as model:
        singles = [
            model(
                path,
                score_threshold=args.score_threshold,
                iou_threshold=args.iou_threshold,
                max_detections=args.max_detections,
            )
            for path in images
        ]
        batch = model.estimate_batch(
            images,
            score_threshold=args.score_threshold,
            iou_threshold=args.iou_threshold,
            max_detections=args.max_detections,
        )
        for path, s, b in zip(images, singles, batch, strict=True):
            assert len(s) == len(b), f"Person count mismatch on {path.name}: single={len(s)} batch={len(b)}"
            max_diff = float(np.max(np.abs(s.keypoints - b.keypoints))) if len(s) else 0.0
            print(f"{path.name}: {len(b)} person(s), NPU {b.inference_ms:.2f} ms/img (max_kpt_diff={max_diff:.4f} px)")
            if args.save_dir:
                args.save_dir.mkdir(parents=True, exist_ok=True)
                with Image.open(path) as im:
                    draw_poses(ImageOps.exif_transpose(im), b).save(args.save_dir / f"{path.stem}_rtmo.jpg")


if __name__ == "__main__":
    main()
