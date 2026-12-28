"""Optional, prebuilt CTC recurrence. Missing library keeps the NumPy path."""

import ctypes as ct
import sys
from pathlib import Path

import numpy as np


def _load():
    suffix = {"win32": ".dll", "darwin": ".dylib"}.get(sys.platform, ".so")
    path = Path(__file__).resolve().parents[1] / "dist/song" / ("pico_ctc" + suffix)
    try:
        fn = ct.CDLL(str(path)).pico_ctc_advance_v1
    except (AttributeError, OSError):
        return None
    fn.argtypes = [ct.c_void_p] * 5 + [ct.c_ssize_t] * 3
    fn.restype = ct.c_int
    return fn


_kernel = _load()


def advance(rows, states, skip, score, trace):
    if _kernel is None or rows.dtype != np.float32:
        return False
    n = len(states)
    if (
        rows.ndim != 2
        or states.shape != (n,)
        or states.dtype != np.intp
        or skip.shape != (n,)
        or skip.dtype != np.float64
        or score.shape != (n + 2,)
        or score.dtype != np.float64
        or not score.flags.writeable
    ):
        return False
    if not all(
        a.flags.c_contiguous and a.flags.aligned for a in (rows, states, skip, score)
    ):
        return False
    if trace is not None and (
        trace.shape != (len(rows), n)
        or trace.dtype != np.uint8
        or not trace.flags.c_contiguous
        or not trace.flags.writeable
    ):
        return False
    return bool(
        _kernel(
            rows.ctypes.data,
            states.ctypes.data,
            skip.ctypes.data,
            score.ctypes.data,
            None if trace is None else trace.ctypes.data,
            len(rows),
            n,
            rows.shape[1],
        )
    )
