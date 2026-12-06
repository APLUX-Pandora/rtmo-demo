"""Skeleton & bounding-box rendering helper for RTMO 17-keypoint poses."""

from __future__ import annotations

from pandora_rtmo import COCO_SKELETON, Poses
from PIL import Image, ImageDraw

_LIMB_COLORS = [
    (255, 136, 34), (255, 136, 34),
    (51, 214, 255), (51, 214, 255),
    (46, 229, 157), (46, 229, 157), (46, 229, 157), (46, 229, 157),
    (240, 85, 168), (240, 85, 168),
    (245, 208, 51), (245, 208, 51),
    (122, 200, 255), (122, 200, 255), (122, 200, 255),
    (122, 200, 255), (122, 200, 255), (122, 200, 255), (122, 200, 255),
]


def draw_poses(
    image: Image.Image,
    result: Poses,
    *,
    keypoint_threshold: float = 0.3,
    draw_boxes: bool = True,
) -> Image.Image:
    out = image.convert("RGB").copy()
    draw = ImageDraw.Draw(out)
    w, h = out.size
    lw = max(2, int(round(min(w, h) / 280.0)))
    r = max(3, int(round(min(w, h) / 220.0)))

    for pose in result:
        if draw_boxes:
            x1, y1, x2, y2 = pose.box
            draw.rectangle([x1, y1, x2, y2], outline=(0, 230, 118), width=lw)
            draw.text((x1 + 4, max(0, y1 - 14)), f"person {pose.det_score:.2f}", fill=(0, 230, 118))

        kpts = pose.keypoints
        scores = pose.scores
        for idx, (a, b) in enumerate(COCO_SKELETON):
            if scores[a] >= keypoint_threshold and scores[b] >= keypoint_threshold:
                col = _LIMB_COLORS[idx % len(_LIMB_COLORS)]
                draw.line(
                    [(float(kpts[a, 0]), float(kpts[a, 1])), (float(kpts[b, 0]), float(kpts[b, 1]))],
                    fill=col,
                    width=lw,
                )

        for i in range(len(scores)):
            if scores[i] >= keypoint_threshold:
                x, y = float(kpts[i, 0]), float(kpts[i, 1])
                draw.ellipse([x - r, y - r, x + r, y + r], fill=(46, 229, 157), outline=(255, 255, 255))
    return out
