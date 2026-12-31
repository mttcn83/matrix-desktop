"""Matrix runtime for the low-memory Pico Scribe Song CPU export."""

import hashlib
import os
from functools import lru_cache
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "dist/song"
PACKED = "song-fast.json"
SR = 16000
HOP = 320


def sha(path):
    with Path(path).open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


@lru_cache(maxsize=1)
def _vnni_available():
    # Older x86 implementations may saturate signed 16-bit intermediate
    # sums. Only use signed weights if every visible CPU supports VNNI.
    try:
        with open("/proc/cpuinfo", encoding="ascii", errors="replace") as info:
            flags = [set(line.split()) for line in info if line.startswith("flags")]
    except OSError:
        return False
    return bool(flags) and all(f & {"avx_vnni", "avx512_vnni"} for f in flags)


def session(graph, threads=None):
    import onnxruntime as ort
    from .stages import Staged

    if threads is None:
        # Reserve CPU capacity for playback and other applications.
        available = (
            len(os.sched_getaffinity(0))
            if hasattr(os, "sched_getaffinity")
            else os.cpu_count() or 1
        )
        threads = min(8, max(1, available // 2))
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = threads
    opts.inter_op_num_threads = 1
    # Each of the three stages releases its own arena before the next.
    opts.enable_cpu_mem_arena = True
    opts.enable_mem_pattern = False
    opts.add_session_config_entry("session.disable_prepacking", "1")
    opts.add_session_config_entry("session.force_spinning_stop", "1")
    opts.add_session_config_entry("session.intra_op.spin_duration_us", "1000")
    opts.add_session_config_entry("session.intra_op.spin_backoff_max", "8")
    return Staged(graph, opts)


def normalize(x):
    x = np.asarray(x, dtype=np.float32)
    return ((x - x.mean()) / np.sqrt(x.var() + 1e-7))[None, :]
