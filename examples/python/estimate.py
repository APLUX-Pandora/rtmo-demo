#!/usr/bin/env python3
"""Run one-stage RTMO multi-person pose estimation on a single image."""

from __future__ import annotations

import argparse
from pathlib import Path

from _draw import draw_poses
from pandora_rtmo import PoseEstimationModel
from PIL import Image, ImageOps


def main() -> None:
    p = argparse.ArgumentParser(description="RTMO 17-keypoint pose estimation example")
    p.add_argument("image", nargs="?", type=Path, default=Path("examples/assets/bus_stop.jpg"), help="Input image path")
    p.add_argument("--model", type=Path, default=Path("models/rtmo_s"), help="RTMO model directory (default: models/rtmo_s)")
    p.add_argument("--precision", default=None, help="Precision override (e.g. w8a16)")
    p.add_argument("--score-threshold", type=float, default=None, help="Person score threshold in (0, 1]")
    p.add_argument("--iou-threshold", type=float, default=None, help="NMS IoU threshold in [0, 1]")
    p.add_argument("--keypoint-threshold", type=float, default=0.3, help="Keypoint visibility threshold for drawing")
    p.add_argument("--max-detections", type=int, default=32, help="Max persons per image (1..300)")
    p.add_argument("--save", type=Path, default=None, help="Optional annotated output image path")
    args = p.parse_args()

    with PoseEstimationModel.from_pretrained(args.model, precision=args.precision) as model:
        res = model(
            args.image,
            score_threshold=args.score_threshold,
            iou_threshold=args.iou_threshold,
            max_detections=args.max_detections,
        )
        print(f"{model.name} ({model.precision}, {model.target}): {len(res)} person(s), NPU {res.inference_ms:.2f} ms")
        for i, pose in enumerate(res):
            vis = int((pose.scores >= args.keypoint_threshold).sum())
            print(f"  [{i}] det_score={pose.det_score:.3f} box={[round(v, 1) for v in pose.box]} visible_kpts={vis}/{model.num_keypoints}")

        if args.save:
            with Image.open(args.image) as im:
                rendered = draw_poses(ImageOps.exif_transpose(im), res, keypoint_threshold=args.keypoint_threshold)
                args.save.parent.mkdir(parents=True, exist_ok=True)
                rendered.save(args.save)
                print(f"Saved annotated image to {args.save}")


if __name__ == "__main__":
    main()
