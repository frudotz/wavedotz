"""BS.1770-4, EBU 3342. Çok kanallı girişte standart WAV kanal sırası."""
import math

import numpy as np
from scipy.signal import firwin, sosfilt

from .wav import AudioError


def db(value: float, power: bool = False) -> float | None:
    return (10 if power else 20) * math.log10(value) if value > 0 else None


def _k_filter(sr: int) -> np.ndarray:
    if sr <= 3364:
        raise AudioError("K filtresi için örnekleme hızı çok düşük.")
    k = math.tan(math.pi * 1681.974450955533 / sr)
    q = 0.7071752369554196
    h = 10 ** (3.999843853973347 / 20)
    b = h ** 0.4996667741545416
    a = 1 + k/q + k*k
    shelf = [(h+b*k/q+k*k)/a, 2*(k*k-h)/a, (h-b*k/q+k*k)/a,
             1, 2*(k*k-1)/a, (1-k/q+k*k)/a]
    k = math.tan(math.pi * 38.13547087602444 / sr)
    q = 0.5003270373238773
    a = 1 + k/q + k*k
    return np.array([shelf, [1, -2, 1, 1, 2*(k*k-1)/a, (1-k/q+k*k)/a]])


def _levels(p: np.ndarray, sr: int, ticks: int) -> np.ndarray:
    edges = np.rint(np.arange(len(p)*10//sr + 1) * (sr/10)).astype(int)
    if len(edges) <= ticks:
        return np.array([])
    sums = np.r_[0., np.cumsum(np.add.reduceat(p, edges[:-1]) if edges[-1] == len(p)
                               else np.add.reduceat(p, edges)[:-1])]
    return (sums[ticks:] - sums[:-ticks]) / (edges[ticks:] - edges[:-ticks])


def _lufs(p: float) -> float | None:
    return -0.691 + 10 * math.log10(p) if p > 0 else None


def _summary(p: np.ndarray, sr: int) -> dict:
    m = _levels(p, sr, 4)
    s = _levels(p, sr, 30)
    absolute = 10 ** ((-70 + 0.691)/10)
    gated = m[m >= absolute]
    integrated = lra = None
    if gated.size:
        integrated = _lufs(gated[gated >= gated.mean()/10].mean())
    short = s[::10]
    short = short[short >= absolute]
    if short.size:
        levels = 10*np.log10(short[short >= short.mean()/100])
        lra = float(np.diff(np.percentile(levels, [10, 95]))[0])
    return dict(integrated_lufs=integrated, momentary_max_lufs=_lufs(m.max(initial=0)),
                short_term_max_lufs=_lufs(s.max(initial=0)), lra_lu=lra)


def measure(data: np.ndarray, sr: int) -> dict:
    x = np.asarray(data).reshape(len(data), -1) if len(data) else np.empty((0, 1))
    if not len(x):
        return _summary(np.array([]), sr)
    ch = x.shape[1]
    weights = {4: [1, 1, 1.41, 1.41], 5: [1, 1, 1, 1.41, 1.41],
               6: [1, 1, 1, 0, 1.41, 1.41], 8: [1, 1, 1, 0, 1.41, 1.41, 1.41, 1.41]}
    if ch > 3 and ch not in weights:
        raise AudioError("Kanal düzeni desteklenmiyor.")
    y = sosfilt(_k_filter(sr), x, axis=0)
    p = np.einsum("ij,ij,j->i", y, y, weights.get(ch, np.ones(ch)))
    result = _summary(p, sr)
    if ch == 2:
        # Stereo çift mono ile karşılaştır, pan yasası farkını dışla.
        mono = _summary(0.5 * (y[:, 0]+y[:, 1])**2, sr)
        result["mono_lufs"] = mono["integrated_lufs"]
    return result


# 4x interpolation, symmetric FIR. Integer phase is the original signal.
_FIR = 4 * firwin(97, 0.25, window=("kaiser", 8.0))


def true_envelope(x: np.ndarray) -> np.ndarray:
    peak = np.zeros(len(x))
    for channel in x.T:
        v = np.ascontiguousarray(channel)
        np.maximum(peak, np.abs(v), out=peak)
        for phase in range(1, 4):
            h = _FIR[phase::4]
            z = np.convolve(v, h / h.sum(), "full")[12:12+len(v)]
            np.maximum(peak, np.abs(z), out=peak)
    return peak


def peaks(data: np.ndarray) -> dict:
    sample = true = 0.
    if len(data):
        x = np.asarray(data).reshape(len(data), -1)
        sample = max(float(x.max()), -float(x.min()))
        for i in range(0, len(x), 524288):
            left = max(0, i-12)
            env = true_envelope(x[left:i+524288+12])
            true = max(true, float(env[i-left:i-left+524288].max()))
    return dict(sample_peak_dbfs=db(sample), true_peak_dbtp=db(true))
