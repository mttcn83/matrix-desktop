"""Bounded CPU inference for the VNNI export of the supplied-lyrics model."""

import ctypes
import json
from pathlib import Path
from types import SimpleNamespace

from .features import PACKED, _vnni_available, sha

# Keep file names fixed. Metadata contains digests, never paths to load.
NAMES = ("fast4", "firstfast", "secondfast")
SUFFIXES = (".ext.onnx", ".weights")
BATCH = 4
_trim = getattr(ctypes.CDLL(None), "malloc_trim", None)


def verify(path):
    """Check each optimized graph and its matching external tensors."""
    if path.name != PACKED:
        raise ValueError("Expected the Pico Scribe Song CPU manifest")
    pairs = json.loads(path.read_bytes())
    for name, pair in zip(NAMES, pairs, strict=True):
        for suffix, digest in zip(SUFFIXES, pair, strict=True):
            if sha(path.with_name(name + suffix)) != digest:
                raise ValueError(f"Song stage checksum mismatch for {name}{suffix}")


class Staged:
    batch_size = BATCH

    def __init__(self, path, opts):
        import onnxruntime as ort

        self.path = Path(path)
        if not _vnni_available():
            raise RuntimeError("This Song CPU build requires Linux x86 with VNNI")
        verify(self.path)
        # Graphs were optimized once at export. Keep prepacking disabled so
        # the final floating-point projections retain their reduction order.
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
        self.opts = opts

    def get_inputs(self):
        return [SimpleNamespace(name=x) for x in ("input_values", "frame_stride")]

    def get_outputs(self):
        return [SimpleNamespace(name=x) for x in ("logits", "vocals")]

    def run(self, outputs, inputs):
        return self.batch([inputs], outputs)[0]

    def batch(self, items, outputs):
        """Reuse each stage's CPU arena for a bounded set of input windows."""
        import onnxruntime as ort

        if not 1 <= len(items) <= BATCH:
            raise ValueError("Unexpected Song batch length")
        layer = list(items)
        for i, name in enumerate(NAMES):
            sess = ort.InferenceSession(
                str(self.path.with_name(name + ".ext.onnx")),
                self.opts,
                providers=["CPUExecutionProvider"],
            )
            key = sess.get_inputs()[0].name
            requested = outputs if i == len(NAMES) - 1 else None
            for k, prev in enumerate(layer):
                feeds = prev if i == 0 else {key: prev[0]}
                # A view here pins the entire outgoing allocator. Keep just
                # the boundary activations when the session is destroyed.
                layer[k] = [a.copy() for a in sess.run(requested, feeds)]
                del feeds, prev
            del sess
            if _trim is not None:
                _trim(0)
        return layer
