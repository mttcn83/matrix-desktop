"""Matrix runtime for the packed Pico Scribe Song acoustic model."""

import ctypes
import hashlib
import json
import mmap
import os
from functools import lru_cache
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "dist/song"
PACKED = "song-v1.zst"
SR = 16000
HOP = 320
_trim = getattr(ctypes.CDLL(None), "malloc_trim", None)


def release_scratch():
    """Return free glibc pages between bursts of inference, where supported."""
    if _trim is not None:
        _trim(ctypes.c_size_t(0))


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


def _apply_layout(path, out, digest):
    """Convert unsigned matrix weights and zero points together, in memory."""
    sidecar = Path(path).with_suffix(".layout.json")
    if not sidecar.is_file() or not _vnni_available():
        return
    layout = json.loads(sidecar.read_bytes())
    if (digest or sha(path)) != layout["packed_sha256"]:
        raise ValueError("Mismatched model and CPU layout")
    with mmap.mmap(out.fileno(), 0) as buf:
        for start, size, mask in layout["xor"]:
            if mask not in (1, 128) or start < 0 or size < 1 or start + size > len(buf):
                raise ValueError("Invalid CPU layout")
            if size == 1:
                buf[start] ^= mask
            else:
                # raw_data is unsigned bytes. Flipping the sign bit is a
                # change of origin by 128, with no rounding or weight loss.
                view = np.frombuffer(buf, dtype=np.uint8, count=size, offset=start)
                view ^= np.uint8(mask)
                del view
        if hashlib.sha256(buf).hexdigest() != layout["signed_sha256"]:
            raise ValueError("Converted model checksum mismatch")


def _packed_session(path, load, digest=None):
    """Unpack into a transient file descriptor on Linux. Never write a disk cache."""
    import zstandard as zstd

    limit = 100_000_000
    with Path(path).open("rb") as src:
        expanded = zstd.frame_content_size(src.read(18))
        if not 0 < expanded <= limit:
            raise ValueError("Unexpected alignment model size")
        src.seek(0)
        decoder = zstd.ZstdDecompressor(max_window_size=limit)
        if hasattr(os, "memfd_create") and Path("/proc/self/fd").is_dir():
            with os.fdopen(os.memfd_create("pico-song"), "w+b") as out:
                with decoder.stream_reader(src) as reader:
                    while block := reader.read(1024**2):
                        if out.tell() + len(block) > expanded:
                            raise ValueError("Invalid packed model")
                        out.write(block)
                if out.tell() != expanded:
                    raise ValueError("Truncated packed model")
                del reader, decoder
                out.seek(0)
                _apply_layout(path, out, digest)
                return load(f"/proc/self/fd/{out.fileno()}")
        return load(
            decoder.decompress(
                src.read(), max_output_size=limit, allow_extra_data=False
            )
        )


def session(graph, threads=None, *, digest=None):
    import onnxruntime as ort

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
    # A live session waits between short blocks. Keep the weights resident
    # without keeping a high-water allocation for all intermediate tensors.
    opts.enable_cpu_mem_arena = False
    opts.enable_mem_pattern = False
    opts.add_session_config_entry("session.disable_prepacking", "1")
    opts.add_session_config_entry("session.force_spinning_stop", "1")
    opts.add_session_config_entry("session.intra_op.spin_duration_us", "1000")
    opts.add_session_config_entry("session.intra_op.spin_backoff_max", "8")

    def load(model):
        return ort.InferenceSession(model, opts, providers=["CPUExecutionProvider"])

    if isinstance(graph, (Path, str)) and Path(graph).suffix == ".zst":
        model = _packed_session(graph, load, digest)
    else:
        model = load(graph)
    release_scratch()
    return model


def normalize(x):
    x = np.asarray(x, dtype=np.float32)
    return ((x - x.mean()) / np.sqrt(x.var() + 1e-7))[None, :]
