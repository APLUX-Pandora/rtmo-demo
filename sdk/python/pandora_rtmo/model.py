"""Public Python API for Pandora RTMO one-stage multi-person pose estimation."""

from __future__ import annotations

import ctypes
import math
import os
import threading
from pathlib import Path
from typing import Iterator, List, Optional, Sequence, Tuple, Union, overload

import numpy as np
from pandora_runtime import Runtime
from PIL import Image, ImageOps

NUM_KEYPOINTS = 17
MAX_BATCH = 32
MAX_DETECTIONS_LIMIT = 300
MAX_SIDE = 16384

COCO_SKELETON: Tuple[Tuple[int, int], ...] = (
    (15, 13), (13, 11), (16, 14), (14, 12), (11, 12),
    (5, 11), (6, 12), (5, 6), (5, 7), (6, 8),
    (7, 9), (8, 10), (1, 2), (0, 1), (0, 2),
    (1, 3), (2, 4), (3, 5), (4, 6),
)

_PRTMO_OK = 0
_PRTMO_INVALID_ARGUMENT = -1
_PRTMO_MODEL_ERROR = -2
_PRTMO_BACKEND_ERROR = -3
_PRTMO_STATE_ERROR = -4
_PRTMO_INTERNAL_ERROR = -5

_PRTMO_FORMAT_RGB = 0
_PRTMO_FORMAT_BGR = 1
_PRTMO_FORMAT_NV12 = 2
_PRTMO_COLOR_BT601 = 0
_PRTMO_COLOR_BT709 = 1

_CONSTRUCT_TOKEN = object()


class _PrtmoImage(ctypes.Structure):
    _fields_ = [
        ("format", ctypes.c_int),
        ("width", ctypes.c_uint32),
        ("height", ctypes.c_uint32),
        ("data", ctypes.c_void_p),
        ("stride", ctypes.c_uint32),
        ("uv", ctypes.c_void_p),
        ("uv_stride", ctypes.c_uint32),
        ("color", ctypes.c_int),
    ]


class _PrtmoPose(ctypes.Structure):
    _fields_ = [
        ("x1", ctypes.c_float),
        ("y1", ctypes.c_float),
        ("x2", ctypes.c_float),
        ("y2", ctypes.c_float),
        ("score", ctypes.c_float),
        ("keypoints", ctypes.c_float * (NUM_KEYPOINTS * 2)),
        ("kpt_scores", ctypes.c_float * NUM_KEYPOINTS),
        ("num_keypoints", ctypes.c_uint32),
    ]


class _PrtmoPoseList(ctypes.Structure):
    _fields_ = [
        ("poses", ctypes.POINTER(_PrtmoPose)),
        ("capacity", ctypes.c_uint32),
        ("count", ctypes.c_uint32),
    ]


class _PrtmoModelInfo(ctypes.Structure):
    _fields_ = [
        ("input_width", ctypes.c_uint32),
        ("input_height", ctypes.c_uint32),
        ("num_keypoints", ctypes.c_uint32),
        ("default_score_threshold", ctypes.c_float),
        ("default_iou_threshold", ctypes.c_float),
        ("name", ctypes.c_char_p),
        ("precision", ctypes.c_char_p),
        ("target", ctypes.c_char_p),
    ]


_LIB: Optional[ctypes.CDLL] = None
_LIB_LOCK = threading.Lock()


def _find_library() -> Path:
    env = os.environ.get("PANDORA_RTMO_LIB")
    if env:
        p = Path(env)
        if p.is_file():
            return p
    here = Path(__file__).resolve().parent
    candidates = [
        here / "_lib" / "libpandora_rtmo.so",
        here.parent.parent / "lib" / "libpandora_rtmo.so",
        here / "lib" / "libpandora_rtmo.so",
    ]
    for c in candidates:
        if c.is_file():
            return c
    raise OSError(f"Could not locate libpandora_rtmo.so (checked {candidates})")


def _lib() -> ctypes.CDLL:
    global _LIB
    if _LIB is not None:
        return _LIB
    with _LIB_LOCK:
        if _LIB is not None:
            return _LIB
        import pandora_runtime as _pr

        _rt_so = Path(_pr.__file__).resolve().parent / "libpandora_runtime.so.5"
        if _rt_so.is_file():
            ctypes.CDLL(str(_rt_so), mode=ctypes.RTLD_GLOBAL)
        lib = ctypes.CDLL(str(_find_library()))
        lib.prtmo_version.restype = ctypes.c_char_p
        lib.prtmo_last_error.restype = ctypes.c_char_p
        lib.prtmo_last_inference_ms.restype = ctypes.c_double
        lib.prtmo_open.argtypes = [
            ctypes.c_char_p,
            ctypes.c_char_p,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        lib.prtmo_open.restype = ctypes.c_int
        lib.prtmo_model_info.argtypes = [ctypes.c_void_p, ctypes.POINTER(_PrtmoModelInfo)]
        lib.prtmo_model_info.restype = ctypes.c_int
        lib.prtmo_keypoint_name.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        lib.prtmo_keypoint_name.restype = ctypes.c_char_p
        lib.prtmo_estimate.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(_PrtmoImage),
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_uint32,
            ctypes.POINTER(_PrtmoPoseList),
        ]
        lib.prtmo_estimate.restype = ctypes.c_int
        lib.prtmo_estimate_batch.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(_PrtmoImage),
            ctypes.c_size_t,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_uint32,
            ctypes.POINTER(_PrtmoPoseList),
        ]
        lib.prtmo_estimate_batch.restype = ctypes.c_int
        lib.prtmo_close.argtypes = [ctypes.c_void_p]
        lib.prtmo_close.restype = ctypes.c_int
        _LIB = lib
        return lib


def version() -> str:
    """Return the native SDK version string."""
    return _lib().prtmo_version().decode("utf-8")


def _check_int(name: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an int, got {type(value).__name__}")
    return value


def _check_float(name: str, value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a float, got {type(value).__name__}")
    f = float(value)
    if not math.isfinite(f):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return f


class NV12Image:
    """Zero-copy NV12 (semi-planar Y + interleaved UV 4:2:0) image container.

    Passing an ``NV12Image`` to :class:`PoseEstimationModel` routes directly to the
    native ``pandora-vision`` fused NV12 NEON preprocessing fast path without
    converting to RGB in Python.
    """

    __slots__ = ("_buf", "_width", "_height", "_y_stride", "_uv_stride", "_color_space")

    def __init__(
        self,
        data: Union[np.ndarray, bytes, memoryview],
        width: int,
        height: int,
        *,
        y_stride: Optional[int] = None,
        uv_stride: Optional[int] = None,
        color_space: str = "bt601",
    ) -> None:
        w = _check_int("width", width)
        h = _check_int("height", height)
        if w < 2 or h < 2 or w > MAX_SIDE or h > MAX_SIDE or (w & 1) != 0 or (h & 1) != 0:
            raise ValueError(f"NV12 width and height must be positive even integers in [2, {MAX_SIDE}], got ({w}, {h})")
        ys = w if y_stride is None else _check_int("y_stride", y_stride)
        uvs = ys if uv_stride is None else _check_int("uv_stride", uv_stride)
        if ys < w:
            raise ValueError(f"y_stride ({ys}) must be >= width ({w})")
        if uvs < w:
            raise ValueError(f"uv_stride ({uvs}) must be >= width ({w})")
        if not isinstance(color_space, str):
            raise TypeError(f"color_space must be str, got {type(color_space).__name__}")
        if color_space not in ("bt601", "bt709"):
            raise ValueError(f"color_space must be 'bt601' or 'bt709', got {color_space!r}")

        if isinstance(data, np.ndarray):
            if data.dtype != np.uint8:
                raise ValueError(f"NV12 ndarray dtype must be uint8, got {data.dtype}")
            if not data.flags["C_CONTIGUOUS"]:
                raise ValueError("NV12 ndarray must be C-contiguous")
            arr = data.ravel()
        elif isinstance(data, (bytes, memoryview)):
            mv = memoryview(data)
            if not mv.c_contiguous:
                raise ValueError("NV12 buffer must be C-contiguous")
            if mv.format not in ("B", "b") and mv.itemsize != 1:
                raise ValueError(f"NV12 buffer must contain uint8 bytes, got format {mv.format!r}")
            arr = np.frombuffer(mv, dtype=np.uint8)
        else:
            raise TypeError(f"NV12 data must be uint8 numpy.ndarray, bytes, or memoryview, got {type(data).__name__}")

        required = ys * h + uvs * (h // 2)
        if arr.nbytes < required:
            raise ValueError(f"NV12 buffer too small: got {arr.nbytes} bytes, need at least {required}")

        self._buf = arr
        self._width = w
        self._height = h
        self._y_stride = ys
        self._uv_stride = uvs
        self._color_space = color_space

    @property
    def data(self) -> np.ndarray:
        return self._buf

    @property
    def width(self) -> int:
        return self._width

    @property
    def height(self) -> int:
        return self._height

    @property
    def y_stride(self) -> int:
        return self._y_stride

    @property
    def uv_stride(self) -> int:
        return self._uv_stride

    @property
    def color_space(self) -> str:
        return self._color_space


ImageInput = Union[str, os.PathLike, Image.Image, np.ndarray, NV12Image]


def _make_readonly(arr: np.ndarray) -> np.ndarray:
    arr.flags.writeable = False
    return arr


class Pose:
    """Single detected person pose (read-only)."""

    __slots__ = ("_keypoints", "_scores", "_box", "_det_score", "_image_size", "_inference_ms")

    def __init__(
        self,
        *,
        keypoints: np.ndarray,
        scores: np.ndarray,
        box: Tuple[float, float, float, float],
        det_score: float,
        image_size: Tuple[int, int],
        inference_ms: float,
    ) -> None:
        self._keypoints = _make_readonly(np.array(keypoints, dtype=np.float32, copy=True))
        self._scores = _make_readonly(np.array(scores, dtype=np.float32, copy=True))
        self._box = (float(box[0]), float(box[1]), float(box[2]), float(box[3]))
        self._det_score = float(det_score)
        self._image_size = (int(image_size[0]), int(image_size[1]))
        self._inference_ms = float(inference_ms)

    @property
    def keypoints(self) -> np.ndarray:
        return self._keypoints

    @property
    def scores(self) -> np.ndarray:
        return self._scores

    @property
    def box(self) -> Tuple[float, float, float, float]:
        return self._box

    @property
    def det_score(self) -> float:
        return self._det_score

    @property
    def image_size(self) -> Tuple[int, int]:
        return self._image_size

    @property
    def inference_ms(self) -> float:
        return self._inference_ms

    def __len__(self) -> int:
        return int(self._keypoints.shape[0])

    def __repr__(self) -> str:
        return f"Pose(det_score={self._det_score:.3f}, box={tuple(round(v, 1) for v in self._box)}, num_keypoints={len(self)})"


class Poses:
    """All detected person poses for one image (independent read-only snapshot)."""

    __slots__ = (
        "_keypoints",
        "_scores",
        "_boxes",
        "_det_scores",
        "_image_size",
        "_detection_ms",
        "_pose_ms",
        "_inference_ms",
    )

    def __init__(
        self,
        *,
        keypoints: np.ndarray,
        scores: np.ndarray,
        boxes: np.ndarray,
        det_scores: np.ndarray,
        image_size: Tuple[int, int],
        detection_ms: float,
        pose_ms: float,
        inference_ms: float,
    ) -> None:
        self._keypoints = _make_readonly(np.ascontiguousarray(keypoints, dtype=np.float32))
        self._scores = _make_readonly(np.ascontiguousarray(scores, dtype=np.float32))
        self._boxes = _make_readonly(np.ascontiguousarray(boxes, dtype=np.float32))
        self._det_scores = _make_readonly(np.ascontiguousarray(det_scores, dtype=np.float32))
        self._image_size = (int(image_size[0]), int(image_size[1]))
        self._detection_ms = float(detection_ms)
        self._pose_ms = float(pose_ms)
        self._inference_ms = float(inference_ms)

    @property
    def keypoints(self) -> np.ndarray:
        return self._keypoints

    @property
    def scores(self) -> np.ndarray:
        return self._scores

    @property
    def boxes(self) -> np.ndarray:
        return self._boxes

    @property
    def det_scores(self) -> np.ndarray:
        return self._det_scores

    @property
    def image_size(self) -> Tuple[int, int]:
        return self._image_size

    @property
    def detection_ms(self) -> float:
        return self._detection_ms

    @property
    def pose_ms(self) -> float:
        return self._pose_ms

    @property
    def inference_ms(self) -> float:
        return self._inference_ms

    def __len__(self) -> int:
        return int(self._det_scores.shape[0])

    @overload
    def __getitem__(self, index: int) -> Pose: ...

    @overload
    def __getitem__(self, index: slice) -> "Poses": ...

    def __getitem__(self, index: Union[int, slice]) -> Union[Pose, "Poses"]:
        if isinstance(index, slice):
            return Poses(
                keypoints=self._keypoints[index].copy(),
                scores=self._scores[index].copy(),
                boxes=self._boxes[index].copy(),
                det_scores=self._det_scores[index].copy(),
                image_size=self._image_size,
                detection_ms=self._detection_ms,
                pose_ms=self._pose_ms,
                inference_ms=self._inference_ms,
            )
        if isinstance(index, bool) or not isinstance(index, int):
            raise TypeError(f"Poses indices must be integers or slices, not {type(index).__name__}")
        n = len(self)
        idx = index + n if index < 0 else index
        if idx < 0 or idx >= n:
            raise IndexError("Poses index out of range")
        b = self._boxes[idx]
        return Pose(
            keypoints=self._keypoints[idx],
            scores=self._scores[idx],
            box=(float(b[0]), float(b[1]), float(b[2]), float(b[3])),
            det_score=float(self._det_scores[idx]),
            image_size=self._image_size,
            inference_ms=self._inference_ms,
        )

    def __iter__(self) -> Iterator[Pose]:
        for i in range(len(self)):
            yield self[i]

    def __repr__(self) -> str:
        return f"Poses(count={len(self)}, image_size={self._image_size}, inference_ms={self._inference_ms:.2f})"


def _prepare_image(image: ImageInput) -> Tuple[object, _PrtmoImage, Tuple[int, int]]:
    if isinstance(image, NV12Image):
        buf = image.data
        w, h = image.width, image.height
        ys, uvs = image.y_stride, image.uv_stride
        base_ptr = int(buf.ctypes.data)
        uv_ptr = base_ptr + ys * h
        c_im = _PrtmoImage(
            format=_PRTMO_FORMAT_NV12,
            width=w,
            height=h,
            data=base_ptr,
            stride=ys,
            uv=uv_ptr,
            uv_stride=uvs,
            color=_PRTMO_COLOR_BT709 if image.color_space == "bt709" else _PRTMO_COLOR_BT601,
        )
        return buf, c_im, (w, h)

    if isinstance(image, (str, os.PathLike)):
        with Image.open(image) as im:
            im = ImageOps.exif_transpose(im)
            if im.mode != "RGB":
                im = im.convert("RGB")
            arr = np.ascontiguousarray(np.asarray(im, dtype=np.uint8))
    elif isinstance(image, Image.Image):
        im = image if image.mode == "RGB" else image.convert("RGB")
        arr = np.ascontiguousarray(np.asarray(im, dtype=np.uint8))
    elif isinstance(image, np.ndarray):
        if image.ndim != 3 or image.shape[2] != 3 or image.dtype != np.uint8:
            raise ValueError(f"Expected HxWx3 uint8 RGB numpy.ndarray, got shape={image.shape} dtype={image.dtype}")
        arr = image if image.flags["C_CONTIGUOUS"] else np.ascontiguousarray(image)
    else:
        raise TypeError(
            "image must be a file path, PIL.Image.Image, HxWx3 uint8 RGB numpy.ndarray, or NV12Image; "
            f"got {type(image).__name__}"
        )

    h, w, _ = arr.shape
    if w < 1 or h < 1 or w > MAX_SIDE or h > MAX_SIDE:
        raise ValueError(f"Image dimensions must be in [1, {MAX_SIDE}], got {w}x{h}")

    c_im = _PrtmoImage(
        format=_PRTMO_FORMAT_RGB,
        width=w,
        height=h,
        data=int(arr.ctypes.data),
        stride=w * 3,
        uv=None,
        uv_stride=0,
        color=_PRTMO_COLOR_BT601,
    )
    return arr, c_im, (w, h)


class PoseEstimationModel:
    """One-stage multi-person 17-keypoint COCO pose estimator (RTMO) on Qualcomm NPU."""

    def __init__(self, *args, **kwargs) -> None:
        if len(args) == 3 and not kwargs and args[0] is _CONSTRUCT_TOKEN:
            handle, runtime = args[1], args[2]
        else:
            raise TypeError("PoseEstimationModel cannot be constructed directly; use PoseEstimationModel.from_pretrained()")

        self._lib = _lib()
        self._handle: Optional[ctypes.c_void_p] = handle
        self._runtime: Optional[Runtime] = runtime
        self._pid: int = os.getpid()
        self._lock = threading.RLock()

        info = _PrtmoModelInfo()
        rc = self._lib.prtmo_model_info(handle, ctypes.byref(info))
        if rc != _PRTMO_OK:
            err = self._lib.prtmo_last_error().decode("utf-8", errors="replace")
            self._lib.prtmo_close(handle)
            self._handle = None
            raise OSError(err)

        self._input_size: Tuple[int, int] = (int(info.input_width), int(info.input_height))
        self._num_keypoints: int = int(info.num_keypoints)
        self._default_score_threshold: float = float(info.default_score_threshold)
        self._default_iou_threshold: float = float(info.default_iou_threshold)
        self._name: str = info.name.decode("utf-8")
        self._precision: str = info.precision.decode("utf-8")
        self._target: str = info.target.decode("utf-8")
        self._keypoint_names: Tuple[str, ...] = tuple(
            self._lib.prtmo_keypoint_name(handle, i).decode("utf-8")
            for i in range(self._num_keypoints)
        )

    @classmethod
    def from_pretrained(
        cls,
        model_dir: Union[str, os.PathLike],
        detector: Optional[Union[str, os.PathLike]] = None,
        *,
        precision: Optional[str] = None,
        detector_precision: Optional[str] = None,
        runtime: Optional[Runtime] = None,
    ) -> "PoseEstimationModel":
        """Load an RTMO model folder from local disk (single-stage; no detector required)."""
        if not isinstance(model_dir, (str, os.PathLike)):
            raise TypeError(f"model_dir must be a path, got {type(model_dir).__name__}")
        if detector is not None or detector_precision is not None:
            raise ValueError("RTMO is a single-stage pose model and does not use a separate detector")
        if precision is not None and not isinstance(precision, str):
            raise TypeError(f"precision must be str or None, got {type(precision).__name__}")
        if runtime is not None and not isinstance(runtime, Runtime):
            raise TypeError(f"runtime must be Runtime or None, got {type(runtime).__name__}")

        lib = _lib()
        handle = ctypes.c_void_p()
        rt_ptr = runtime._native_handle() if runtime is not None else None
        rc = lib.prtmo_open(
            os.fspath(model_dir).encode("utf-8"),
            precision.encode("utf-8") if precision is not None else None,
            rt_ptr,
            ctypes.byref(handle),
        )
        if rc != _PRTMO_OK:
            msg = lib.prtmo_last_error().decode("utf-8", errors="replace")
            if rc == _PRTMO_INVALID_ARGUMENT:
                raise ValueError(msg)
            if rc == _PRTMO_STATE_ERROR:
                raise RuntimeError(msg)
            raise OSError(msg)
        return cls(_CONSTRUCT_TOKEN, handle, runtime)

    @property
    def name(self) -> str:
        return self._name

    @property
    def precision(self) -> str:
        return self._precision

    @property
    def target(self) -> str:
        return self._target

    @property
    def input_size(self) -> Tuple[int, int]:
        return self._input_size

    @property
    def num_keypoints(self) -> int:
        return self._num_keypoints

    @property
    def keypoint_names(self) -> Tuple[str, ...]:
        return self._keypoint_names

    @property
    def max_batch(self) -> int:
        return MAX_BATCH

    @property
    def closed(self) -> bool:
        return self._handle is None

    @property
    def default_score_threshold(self) -> float:
        return self._default_score_threshold

    @property
    def default_iou_threshold(self) -> float:
        return self._default_iou_threshold

    def close(self) -> None:
        """Release native NPU resources. Safe to call multiple times."""
        with self._lock:
            if self._handle is not None:
                if os.getpid() == self._pid:
                    self._lib.prtmo_close(self._handle)
                self._handle = None
                self._runtime = None

    def __enter__(self) -> "PoseEstimationModel":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass

    def _require_open(self) -> ctypes.c_void_p:
        if os.getpid() != self._pid:
            raise RuntimeError("PoseEstimationModel cannot be used in a forked child process")
        if self._handle is None:
            raise RuntimeError("PoseEstimationModel is closed")
        return self._handle

    def _validate_params(
        self,
        score_threshold: Optional[float],
        iou_threshold: Optional[float],
        max_detections: int,
    ) -> Tuple[float, float, int]:
        if score_threshold is None:
            st = self._default_score_threshold
        else:
            st = _check_float("score_threshold", score_threshold)
            if not (0.0 < st <= 1.0):
                raise ValueError(f"score_threshold must be in (0, 1], got {st}")

        if iou_threshold is None:
            it = self._default_iou_threshold
        else:
            it = _check_float("iou_threshold", iou_threshold)
            if not (0.0 <= it <= 1.0):
                raise ValueError(f"iou_threshold must be in [0, 1], got {it}")

        md = _check_int("max_detections", max_detections)
        if not (1 <= md <= MAX_DETECTIONS_LIMIT):
            raise ValueError(f"max_detections must be in [1, {MAX_DETECTIONS_LIMIT}], got {md}")
        return st, it, md

    def __call__(
        self,
        image: ImageInput,
        *,
        score_threshold: Optional[float] = None,
        iou_threshold: Optional[float] = None,
        max_detections: int = 32,
    ) -> Poses:
        """Estimate all person poses in a single image."""
        return self.estimate_batch(
            [image],
            score_threshold=score_threshold,
            iou_threshold=iou_threshold,
            max_detections=max_detections,
        )[0]

    def estimate_batch(
        self,
        images: Sequence[ImageInput],
        *,
        score_threshold: Optional[float] = None,
        iou_threshold: Optional[float] = None,
        max_detections: int = 32,
    ) -> List[Poses]:
        """Run true batched NPU pose estimation for 1..max_batch images."""
        if isinstance(images, (str, bytes, os.PathLike, np.ndarray, Image.Image, NV12Image)):
            raise TypeError("images must be a sequence of images, not a single image")
        try:
            items = list(images)
        except TypeError as exc:
            raise TypeError("images must be a sequence of images") from exc

        m = len(items)
        if m == 0 or m > MAX_BATCH:
            raise ValueError(f"images length must be in [1, {MAX_BATCH}], got {m}")

        st, it, max_det = self._validate_params(score_threshold, iou_threshold, max_detections)

        keep_refs: List[object] = []
        img_sizes: List[Tuple[int, int]] = []
        c_imgs = (_PrtmoImage * m)()
        c_lists = (_PrtmoPoseList * m)()
        bufs: List[ctypes.Array] = []
        for i, im in enumerate(items):
            ref, c_im, sz = _prepare_image(im)
            keep_refs.append(ref)
            img_sizes.append(sz)
            c_imgs[i] = c_im
            buf = (_PrtmoPose * max_det)()
            bufs.append(buf)
            c_lists[i] = _PrtmoPoseList(poses=buf, capacity=max_det, count=0)

        with self._lock:
            handle = self._require_open()
            rc = self._lib.prtmo_estimate_batch(handle, c_imgs, m, st, it, max_det, c_lists)
            if rc != _PRTMO_OK:
                msg = self._lib.prtmo_last_error().decode("utf-8", errors="replace")
                if rc == _PRTMO_INVALID_ARGUMENT:
                    raise ValueError(msg)
                if rc == _PRTMO_STATE_ERROR:
                    raise RuntimeError(msg)
                raise RuntimeError(msg)
            batch_ms = float(self._lib.prtmo_last_inference_ms())

        per_ms = batch_ms / m
        k = self._num_keypoints
        results: List[Poses] = []
        for i in range(m):
            cnt = int(c_lists[i].count)
            if cnt == 0:
                kpts = np.empty((0, k, 2), dtype=np.float32)
                sc = np.empty((0, k), dtype=np.float32)
                boxes = np.empty((0, 4), dtype=np.float32)
                det_sc = np.empty((0,), dtype=np.float32)
            else:
                kpts = np.empty((cnt, k, 2), dtype=np.float32)
                sc = np.empty((cnt, k), dtype=np.float32)
                boxes = np.empty((cnt, 4), dtype=np.float32)
                det_sc = np.empty((cnt,), dtype=np.float32)
                buf = bufs[i]
                for j in range(cnt):
                    p = buf[j]
                    boxes[j, 0] = p.x1
                    boxes[j, 1] = p.y1
                    boxes[j, 2] = p.x2
                    boxes[j, 3] = p.y2
                    det_sc[j] = p.score
                    kpts[j] = np.ctypeslib.as_array(p.keypoints).reshape(k, 2)
                    sc[j] = np.ctypeslib.as_array(p.kpt_scores)
            results.append(
                Poses(
                    keypoints=kpts,
                    scores=sc,
                    boxes=boxes,
                    det_scores=det_sc,
                    image_size=img_sizes[i],
                    detection_ms=0.0,
                    pose_ms=per_ms,
                    inference_ms=per_ms,
                )
            )
        return results
