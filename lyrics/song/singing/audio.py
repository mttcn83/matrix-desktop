"""Matrix local audio decoding and bounded-context acoustic inference."""

from itertools import islice
from pathlib import Path

import numpy as np
import soundfile as sf
import soxr

from .features import HOP, SR, normalize


def read_audio(source):
    path = Path(source).expanduser().resolve(strict=True)
    if not path.is_file():
        raise ValueError("Select a local audio file")
    with sf.SoundFile(path) as track:
        rate = track.samplerate
        if not 0 < len(track) <= rate * 1800 or not 1 <= track.channels <= 8:
            raise ValueError("Expected up to 30 minutes of nonempty audio with 1–8 channels.")
        # Retain only the 16 kHz mono signal. A three-minute stereo recording
        # at 48 kHz otherwise needs 99 MiB for the input and downmix alone.
        pcm = np.empty((len(track) * SR + rate - 1) // rate, dtype=np.float32)
        frames = _decode(track, pcm)
        return pcm[:frames]


def _decode(track, pcm, channel=None):
    rate = track.samplerate
    resampler = soxr.ResampleStream(rate, SR, 1) if rate != SR else None
    check_phase = track.channels == 2 and channel is None
    energy = np.zeros(2)
    mixed = 0.0
    consumed = written = 0
    for block in track.blocks(blocksize=min(rate, 65536), dtype="float32", always_2d=True):
        consumed += len(block)
        if channel is not None or track.channels == 1:
            mono = block[:, channel or 0]
        else:
            mono = block.mean(axis=1)
        if check_phase:
            energy += np.einsum("ij,ij->j", block, block, dtype="d")
            mixed += float(np.dot(mono, mono))
        if resampler:
            mono = resampler.resample_chunk(mono, last=consumed == len(track))
        pcm[written:written + len(mono)] = mono
        written += len(mono)
    if consumed != len(track):
        raise ValueError("Incomplete recording")
    # Opposite-phase stereo can cancel the voice. Replay just the stronger
    # channel in this uncommon case instead of holding both channels in RAM.
    if check_phase and mixed * 40 < energy.sum():
        track.seek(0)
        return _decode(track, pcm, int(np.argmax(energy)))
    return written


def _regions(active):
    """Keep two frames of context at either end of each connected region."""
    cuts = np.flatnonzero(np.diff(active) > 5) + 1
    for run in np.split(active, cuts):
        yield int(run[0]), int(run[-1] + 1)


def _mean_window(values, radius):
    padded = np.pad(values, radius, mode="symmetric")
    sums = np.cumsum(np.r_[0.0, padded], dtype=np.float64)
    n = 2 * radius + 1
    return (sums[n:] - sums[:-n]) / n


def _backing_penalty(activity, hop):
    """Discount isolated letter spikes in likely instrumental regions."""
    # Require two seconds of weak context. Nearby evidence of singing
    # protects entrances, fast syllables and brief inter-word pauses.
    rate = SR // hop
    smoothed = _mean_window(activity, round(rate * 0.12))
    radius = round(rate * 0.25)
    nearby = np.lib.stride_tricks.sliding_window_view(
        np.pad(smoothed, radius, mode="symmetric"), 2 * radius + 1
    ).max(axis=1)
    background = np.clip(-_mean_window(activity, rate), 0, 5)
    return 3 * background * np.clip(3 - nearby, 0, 1)


def emissions(model, x, *, hop=HOP):
    # Exact receptive fields, on the original recording's clock. Digital
    # silence can score better than a quiet consonant in the forced CTC path.
    if len(x) < 400:
        raise ValueError("Audio is too short")
    frames = np.lib.stride_tricks.sliding_window_view(x, 400)[::hop]
    power = np.einsum("ij,ij->i", frames, frames, dtype=np.float64) / 400
    active = np.flatnonzero(power > 1e-14)
    if not len(active):
        raise ValueError("The recording is silent")
    total = len(power)
    result = np.full((total, 32), -np.inf, dtype="f")
    result[:, 0] = 0
    result[:, 4] = 0  # A pause may carry a word boundary, never a letter.
    detect = any(o.name == "vocals" for o in model.get_outputs())
    if detect:
        activity = np.full(total, -10.0, dtype="f")
    core, halo = 6 * SR // hop, SR // hop
    adjustable = any(i.name == "frame_stride" for i in model.get_inputs())
    if hop not in (160, 320) or (hop == 160 and not adjustable):
        raise ValueError("Unsupported frame stride for this checkpoint")
    options = (
        {"frame_stride": np.array([hop // 160], dtype=np.int64)} if adjustable else {}
    )

    def windows():
        for start, stop in _regions(active):
            # Normalize each passage separately so that a loud passage cannot
            # drown out an adjacent one. Crop overlapping context exactly once.
            for first in range(start, stop, core):
                last = min(first + core, stop)
                left = max(0, start - 2, first - halo)
                right = min(total, stop + 2, last + halo)
                yield first, last, left, right

    pending = windows()
    names = ["logits", "vocals"] if detect else ["logits"]
    batch = getattr(model, "batch", None)
    size = model.batch_size if batch else 1
    while group := list(islice(pending, size)):
        jobs = [
            {
                "input_values": normalize(x[left * hop : (right - 1) * hop + 400]),
                **options,
            }
            for _, _, left, right in group
        ]
        values = batch(jobs, names) if batch else [model.run(names, jobs[0])]
        del jobs
        for (first, last, left, _), outputs in zip(group, values, strict=True):
            region = slice(first - left, last - left)
            crop = outputs[0][0, region]
            if crop.shape != (last - first, 32) or not np.isfinite(crop).all():
                raise ValueError("Unexpected acoustic model output")
            mask = power[first:last] > 1e-14
            result[first:last][mask] = crop[mask]
            if detect:
                v = outputs[1][0, region, 0]
                if len(v) != last - first or not np.isfinite(v).all():
                    raise ValueError("Invalid vocal activity output")
                activity[first:last][mask] = v[mask].clip(-10, 10)
    if detect:
        result[:, 5:] -= _backing_penalty(activity, hop)[:, None]
    return result
