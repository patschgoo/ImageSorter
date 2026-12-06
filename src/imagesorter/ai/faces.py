"""Finding faces and telling people apart, with two small open models.

- YuNet (MIT) finds faces and five points on each (eyes, nose, mouth corners).
- SFace (Apache-2.0) turns a face, straightened with those points, into 128
  numbers; two photos of the same person give similar numbers.

Both come from the OpenCV model zoo and run here with ONNX Runtime on the
processor (they are small), so no OpenCV is needed. Decoding and alignment
follow OpenCV's FaceDetectorYN and FaceRecognizerSF.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from imagesorter.ai.models import ModelFile, ModelSpec

log = logging.getLogger(__name__)

DETECT_SIZE = 640       # YuNet's fixed input
MIN_SCORE = 0.8         # how sure YuNet must be that it is a face
NMS_IOU = 0.3
MIN_FACE_PX = 36        # smaller faces (in the original picture) can't be told apart reliably
SAME_PERSON = 0.363     # SFace's own cosine threshold for "same person"

FACES = ModelSpec(
    id="faces-yunet-sface",
    title="Faces",
    blurb="Finds faces and groups them into people. Small; runs on the processor.",
    repo="opencv/face_detection_yunet",
    revision="3cc26e7f1014a5ee5d74a42acee58bafc9d0a310",
    files=(
        ModelFile("detect.onnx", "face_detection_yunet_2023mar.onnx", 232589,
                  "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"),
        ModelFile("recognize.onnx", "face_recognition_sface_2021dec.onnx", 38696353,
                  "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
                  repo="opencv/face_recognition_sface", revision="3d7082438a6e4551e840c9b2bb60b71e8da4b524"),
    ),
    image_size=112,
    dim=128,
    logit_scale=1.0,
    logit_bias=0.0,
)

# Where SFace expects the five points in its 112 x 112 input (OpenCV FaceRecognizerSF).
TEMPLATE = np.array(
    [[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366], [41.5493, 92.3655], [70.7299, 92.2041]],
    dtype=np.float64,
)


@dataclass
class Face:
    box: tuple[float, float, float, float]   # x, y, w, h in pixels of the picture given
    points: np.ndarray                        # 5 x 2 (right eye, left eye, nose, right and left mouth corner)
    score: float

    @property
    def size(self) -> float:
        return min(self.box[2], self.box[3])


def _letterbox(img: Image.Image) -> tuple[np.ndarray, float]:
    """The picture scaled into 640 x 640 (top left, rest black), as YuNet input (BGR, 0-255)."""
    scale = DETECT_SIZE / max(img.size)
    w, h = max(1, round(img.width * scale)), max(1, round(img.height * scale))
    small = img.convert("RGB").resize((w, h), Image.Resampling.BILINEAR)
    canvas = np.zeros((DETECT_SIZE, DETECT_SIZE, 3), np.float32)
    canvas[:h, :w] = np.asarray(small, dtype=np.float32)[:, :, ::-1]
    return canvas.transpose(2, 0, 1)[None], scale


def decode(outputs: dict[str, np.ndarray], min_score: float = MIN_SCORE) -> list[Face]:
    """YuNet's raw outputs to faces in 640 x 640 input pixels, overlaps removed."""
    boxes, points, scores = [], [], []
    for stride in (8, 16, 32):
        n = DETECT_SIZE // stride
        cls = np.clip(outputs[f"cls_{stride}"][0, :, 0], 0, 1)
        obj = np.clip(outputs[f"obj_{stride}"][0, :, 0], 0, 1)
        score = np.sqrt(cls * obj)
        keep = np.nonzero(score >= min_score)[0]
        if not len(keep):
            continue
        row, col = np.divmod(keep, n)
        b = outputs[f"bbox_{stride}"][0, keep]
        k = outputs[f"kps_{stride}"][0, keep].reshape(-1, 5, 2)
        cx, cy = (col + b[:, 0]) * stride, (row + b[:, 1]) * stride
        w, h = np.exp(b[:, 2]) * stride, np.exp(b[:, 3]) * stride
        boxes.append(np.stack([cx - w / 2, cy - h / 2, w, h], 1))
        points.append(np.stack([(k[:, :, 0] + col[:, None]) * stride, (k[:, :, 1] + row[:, None]) * stride], 2))
        scores.append(score[keep])
    if not boxes:
        return []
    B, P, S = np.concatenate(boxes), np.concatenate(points), np.concatenate(scores)
    return [Face(tuple(float(v) for v in B[i]), P[i], float(S[i])) for i in _nms(B, S)]


def _nms(boxes: np.ndarray, scores: np.ndarray) -> list[int]:
    order = list(np.argsort(-scores))
    x1, y1 = boxes[:, 0], boxes[:, 1]
    x2, y2 = x1 + boxes[:, 2], y1 + boxes[:, 3]
    area = boxes[:, 2] * boxes[:, 3]
    keep = []
    while order:
        i = order.pop(0)
        keep.append(i)
        rest = np.array(order, dtype=int)
        if not len(rest):
            break
        iw = np.clip(np.minimum(x2[i], x2[rest]) - np.maximum(x1[i], x1[rest]), 0, None)
        ih = np.clip(np.minimum(y2[i], y2[rest]) - np.maximum(y1[i], y1[rest]), 0, None)
        inter = iw * ih
        iou = inter / (area[i] + area[rest] - inter + 1e-9)
        order = [j for j, o in zip(rest.tolist(), iou, strict=True) if o <= NMS_IOU]
    return keep


def similarity_transform(src: np.ndarray, dst: np.ndarray) -> np.ndarray:
    """2 x 3 matrix (rotation, uniform scale, shift) that best maps src points onto dst (Umeyama)."""
    src, dst = np.asarray(src, np.float64), np.asarray(dst, np.float64)
    ms, md = src.mean(0), dst.mean(0)
    s, d = src - ms, dst - md
    cov = d.T @ s / len(src)
    U, D, Vt = np.linalg.svd(cov)
    E = np.eye(2)
    if np.linalg.det(U) * np.linalg.det(Vt) < 0:
        E[1, 1] = -1
    R = U @ E @ Vt
    scale = (D * np.diag(E)).sum() / s.var(0).sum()
    M = np.zeros((2, 3))
    M[:, :2] = scale * R
    M[:, 2] = md - scale * R @ ms
    return M


def align(img: Image.Image, points: np.ndarray, size: int = 112) -> Image.Image:
    """The face turned upright and scaled so its eyes, nose and mouth sit where SFace expects them."""
    M = similarity_transform(points, TEMPLATE * (size / 112))
    A = np.vstack([M, [0, 0, 1]])
    inv = np.linalg.inv(A)[:2]   # PIL wants output -> input
    return img.convert("RGB").transform((size, size), Image.Transform.AFFINE, tuple(inv.ravel()),
                                        resample=Image.Resampling.BILINEAR)


def crop(img: Image.Image, box: tuple[float, float, float, float], size: int = 160) -> Image.Image:
    """A square picture of the face with some room around it, for showing people."""
    x, y, w, h = box
    side = max(w, h) * 1.6
    cx, cy = x + w / 2, y + h / 2.2
    left, top = cx - side / 2, cy - side / 2
    face = img.convert("RGB").crop((round(left), round(top), round(left + side), round(top + side)))
    return face.resize((size, size), Image.Resampling.LANCZOS)


class FaceModel:
    """Detection and recognition sessions, loaded once and shared by worker threads."""

    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)
        self._lock = threading.Lock()
        self._det = self._rec = None

    def _load(self):
        with self._lock:
            if self._det is None:
                from imagesorter.ai.runtime import cpu_session

                self._det = cpu_session(self.folder / "detect.onnx", threads=2)
                self._det_out = [o.name for o in self._det.get_outputs()]
                self._rec = cpu_session(self.folder / "recognize.onnx", threads=2)
                self._rec_in = self._rec.get_inputs()[0].name
                log.info("face models loaded from %s", self.folder)
        return self._det, self._rec

    def detect(self, img: Image.Image, min_score: float = MIN_SCORE) -> list[Face]:
        """Faces in the picture, in its own pixels, biggest first."""
        det, _ = self._load()
        x, scale = _letterbox(img)
        out = dict(zip(self._det_out, det.run(None, {"input": x}), strict=True))
        faces = []
        for f in decode(out, min_score):
            bx, by, bw, bh = (v / scale for v in f.box)
            # Clip to the picture: YuNet may reach a little past the edge.
            x1, y1 = max(0.0, bx), max(0.0, by)
            x2, y2 = min(float(img.width), bx + bw), min(float(img.height), by + bh)
            if x2 - x1 < 4 or y2 - y1 < 4:
                continue
            faces.append(Face((x1, y1, x2 - x1, y2 - y1), f.points / scale, f.score))
        return sorted(faces, key=lambda f: -f.size)

    def vectors(self, img: Image.Image, faces: list[Face]) -> np.ndarray:
        """One normalized 128-number vector per face."""
        if not faces:
            return np.zeros((0, 128), np.float32)
        _, rec = self._load()
        out = []
        for f in faces:
            a = np.asarray(align(img, f.points), dtype=np.float32).transpose(2, 0, 1)[None]  # RGB, 0-255
            out.append(rec.run(None, {self._rec_in: a})[0][0])
        v = np.array(out, np.float32)
        return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)


_models: dict[str, FaceModel] = {}
_models_lock = threading.Lock()


def get_model(folder: Path) -> FaceModel:
    with _models_lock:
        m = _models.get(str(folder))
        if m is None:
            m = _models[str(folder)] = FaceModel(folder)
        return m
