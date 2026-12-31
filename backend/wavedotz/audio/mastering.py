import math
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import Field
from scipy.ndimage import maximum_filter1d, uniform_filter1d
from scipy.signal import resample_poly

from wavedotz.core.contracts import Strict

from .analysis import analyze
from .loudness import measure, peaks, true_envelope
from .wav import AudioError, _read, write_wav


class DeliveryProfile(Strict):
    name: str = Field(min_length=1)
    target_lufs: float | None = None
    ceiling_dbtp: float = Field(default=-1, ge=-60, le=0)
    sample_rate: int = Field(ge=8000, le=384000)
    bit_depth: Literal[16, 24, "32f"]
    max_gain_reduction_db: float = Field(default=4, ge=0, le=60)


PROFILES = {
    "archive": DeliveryProfile(name="Arşiv", sample_rate=48000, bit_depth="32f"),
    "cd": DeliveryProfile(name="CD", sample_rate=44100, bit_depth=16),
    "broadcast": DeliveryProfile(name="Yayın", target_lufs=-23, sample_rate=48000, bit_depth=24),
}


def evaluate(metrics: dict, profile: DeliveryProfile) -> list[dict]:
    checks = []
    def check(name: str, ok: bool, value: object, target: object) -> None:
        checks.append(dict(name=name, ok=ok, value=value, target=target))

    for key in ("sample_rate", "bit_depth"):
        target = getattr(profile, key)
        check(key, metrics[key] == target, metrics[key], target)
    tp = metrics["peaks"]["true_peak_dbtp"]
    check("true_peak", tp is not None and tp <= profile.ceiling_dbtp, tp, profile.ceiling_dbtp)
    if profile.target_lufs is not None:
        lu = metrics["loudness"]["integrated_lufs"]
        check("loudness", lu is not None and abs(lu-profile.target_lufs) <= .5,
              lu, profile.target_lufs)
    return checks


def master(src: str | Path, dst: str | Path, profile: DeliveryProfile) -> dict:
    if Path(dst).exists() or Path(src).resolve() == Path(dst).resolve():
        raise FileExistsError(dst)
    x, sr, depth = _read(src)
    if not len(x):
        raise AudioError("WAV dosyası boş.")
    new_sr = profile.sample_rate
    if sr != new_sr:
        g = math.gcd(sr, new_sr)
        x = resample_poly(x, new_sr//g, sr//g, axis=0)
    lu = measure(x, new_sr)["integrated_lufs"]
    env = true_envelope(x)
    tp = float(env.max())
    desired = profile.target_lufs-lu if profile.target_lufs is not None and lu is not None else 0.
    # Leave quantization/interpolation margin before encoding.
    ceiling = profile.ceiling_dbtp - .05
    headroom = ceiling-20*math.log10(tp) if tp else 0.
    budget = profile.max_gain_reduction_db if desired > 0 else 0.
    gain = min(desired, headroom + budget)
    reduction = max(0., gain-headroom)
    x *= 10**(gain/20)
    if reduction > 0:
        # Linked channels. The wider maximum keeps the whole smoothing
        # window below the required gain, including the 5 ms look-ahead.
        span = round(.005*new_sr)
        future = maximum_filter1d(env, 2*span+1, mode="nearest")
        curve = 1/np.maximum(1, future * 10**((gain-ceiling)/20))
        x *= uniform_filter1d(curve, span, mode="nearest")[:, None]
        actual = peaks(x)["true_peak_dbtp"]
        if actual is not None and actual > ceiling:
            gain -= actual-ceiling
            x *= 10**((ceiling-actual)/20)
    dither = isinstance(profile.bit_depth, int) and (
        not isinstance(depth, int) or depth > profile.bit_depth or sr != new_sr or gain != 0
        or reduction > 0)
    write_wav(dst, x, new_sr, profile.bit_depth, dither=dither)
    del x, env
    metrics = analyze(dst)
    checks = evaluate(metrics, profile)
    met = next((c["ok"] for c in checks if c["name"] == "loudness"), None)
    return dict(ok=all(c["ok"] for c in checks), checks=checks, metrics=metrics,
                gain_db=gain, gain_reduction_db=reduction, target_met=met, dither=dither,
                message="Sınırlama bütçesi içinde hedefe ulaşılamadı." if met is False else "")
