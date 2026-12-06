#!/usr/bin/env python3
"""Demonstrate all four PoseEstimationModel input modes and compare latency and parity.

Input modes:
  1. File path (convenient single-image call; decodes JPEG/PNG via Pillow with EXIF transpose)
  2. PIL.Image.Image (in-memory Pillow image)
  3. C-contiguous HxWx3 uint8 RGB numpy.ndarray (zero-copy into native pandora-vision NEON preprocess)
  4. NV12Image (zero-copy into native pandora-vision fused NV12 NEON fast path, no RGB conversion)
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

import numpy as np
from pandora_rtmo import NV12Image, PoseEstimationModel
from PIL import Image, ImageOps


def rgb_to_nv12_bt601(rgb: np.ndarray) -> NV12Image:
    h, w, _ = rgb.shape
    w2, h2 = w & ~1, h & ~1
    f = rgb[:h2, :w2].astype(np.float32)
    r, g, b = f[..., 0], f[..., 1], f[..., 2]
    y = np.clip(np.round(0.257 * r + 0.504 * g + 0.098 * b + 16.0), 16, 235).astype(np.uint8)
    u = np.clip(np.round(-0.148 * r - 0.291 * g + 0.439 * b + 128.0), 16, 240)[::2, ::2].astype(np.uint8)
    v = np.clip(np.round(0.439 * r - 0.368 * g - 0.071 * b + 128.0), 16, 240)[::2, ::2].astype(np.uint8)
    uv = np.empty((h2 // 2, w2), dtype=np.uint8)
    uv[:, 0::2] = u
    uv[:, 1::2] = v
    buf = np.ascontiguousarray(np.concatenate([y.ravel(), uv.ravel()]))
    return NV12Image(buf, w2, h2, color_space="bt601")


def main() -> None:
    p = argparse.ArgumentParser(description="RTMO four-input-mode parity and latency demo")
    p.add_argument("image", nargs="?", type=Path, default=Path("examples/assets/bus_stop.jpg"), help="Input image path")
    p.add_argument("--model", type=Path, default=Path("models/rtmo_s"), help="RTMO model directory (default: models/rtmo_s)")
    p.add_argument("--precision", default=None, help="Precision override (e.g. w8a16)")
    p.add_argument("--runs", type=int, default=5, help="Timed runs per mode (default: 5)")
    args = p.parse_args()

    with Image.open(args.image) as raw:
        pil_im = ImageOps.exif_transpose(raw).convert("RGB")
    rgb = np.ascontiguousarray(np.asarray(pil_im, dtype=np.uint8))
    nv12 = rgb_to_nv12_bt601(rgb)

    modes = [
        ("path", args.image),
        ("PIL.Image", pil_im),
        ("RGB ndarray", rgb),
        ("NV12Image", nv12),
    ]

    with PoseEstimationModel.from_pretrained(args.model, precision=args.precision) as model:
        # Warmup
        ref = model(rgb)
        results = {}
        for label, inp in modes:
            e2e_list = []
            npu_list = []
            res = None
            for _ in range(max(1, args.runs)):
                t0 = time.perf_counter()
                res = model(inp)
                e2e_list.append((time.perf_counter() - t0) * 1e3)
                npu_list.append(res.inference_ms)
            results[label] = res
            assert len(res) == len(ref), f"{label} person count {len(res)} != ref {len(ref)}"
            if label == "NV12Image":
                vis = ref.scores >= 0.3
                diff = float(np.mean(np.abs(res.keypoints[vis] - ref.keypoints[vis]))) if np.any(vis) else 0.0
                parity = f"mean_vis_kpt_diff={diff:.2f} px (NV12 4:2:0 tolerance)"
            else:
                diff = float(np.max(np.abs(res.keypoints - ref.keypoints))) if len(ref) else 0.0
                assert diff < 1e-4, f"{label} max diff {diff}"
                parity = f"max_kpt_diff={diff:.4f} px (exact)"
            print(
                f"{label:12s} | persons={len(res)} | e2e={np.median(e2e_list):6.2f} ms | "
                f"npu={np.median(npu_list):5.2f} ms | {parity}"
            )


if __name__ == "__main__":
    main()
