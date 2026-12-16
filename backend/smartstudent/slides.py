"""Match local slides by normalized layout, removing dark meeting borders."""

import io
from pathlib import Path

import numpy as np
from PIL import Image


def signature(gray):
    import cv2

    thumbnail = cv2.resize(gray, (80, 60), interpolation=cv2.INTER_AREA)
    vector = thumbnail.astype(np.float32).ravel()
    vector -= vector.mean()
    return vector / max(float(np.linalg.norm(vector)), 1.0)


def build(root: Path):
    pages = []
    vectors = []
    for path in sorted(root.glob("*/*.jpg")):
        with Image.open(path) as slide:
            vectors.append(signature(np.asarray(slide.convert("L"))))
        pages.append((path.parent.name, path.stem))
    if pages:
        tmp = root / "features.tmp.npz"
        np.savez(tmp, slides=pages, vectors=vectors)
        tmp.replace(root / "features.npz")


class Matcher:
    def __init__(self, root: Path):
        with np.load(root / "features.npz", allow_pickle=False) as data:
            self.slides = data["slides"]
            self.vectors = data["vectors"]

    def match(self, raw: bytes):
        import cv2

        with Image.open(io.BytesIO(raw), formats=["JPEG"]) as image:
            if image.width > 2048 or image.height > 2048:
                raise ValueError("Oversized frame")
            gray = np.asarray(image.convert("L"))
        height, width = gray.shape
        candidates = [signature(gray)]
        # The meeting can add bars, controls, and a strip of participant videos.
        mask = cv2.threshold(gray, 182, 255, cv2.THRESH_BINARY)[1]
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            if w * h < width * height * 0.18 or h < 120:
                continue
            candidates.append(signature(gray[y : y + h, x : x + w]))
            for ratio in (4 / 3, 16 / 9):
                span = round(h * ratio)
                if span <= width:
                    left = min(max(0, x + (w - span) // 2), width - span)
                    candidates.append(signature(gray[y : y + h, left : left + span]))
        scores = np.max(self.vectors @ np.stack(candidates).T, axis=1)
        i = int(scores.argmax())
        if scores[i] < 0.72:
            return None
        did, page = self.slides[i]
        return str(did), int(page)
