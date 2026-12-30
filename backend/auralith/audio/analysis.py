"""Yerel ölçümler. Süreler saniye, enerji oranları doğrusaldır."""
from pathlib import Path

import numpy as np
from scipy.fft import rfft
from scipy.signal import correlate, find_peaks

from .loudness import db, measure, peaks
from .wav import AudioError, _read

ALGORITHM_VERSION = "1.0.0"
BANDS = {"sub": (0, 60), "low": (60, 250), "low-mid": (250, 500),
         "mid": (500, 2000), "high-mid": (2000, 6000), "high": (6000, None)}


def spectrum(x: np.ndarray, sr: int) -> tuple[np.ndarray, np.ndarray]:
    n = max(1024, 2 ** round(np.log2(sr/10)))
    window = np.hanning(n)
    power = np.zeros(n//2+1)
    # Half-window overlap keeps impulses on frame boundaries visible.
    x = np.pad(x, ((n//2, n//2), (0, 0)))
    for start in range(0, len(x)-n+1, n*64):
        chunk = x[start:start+n*64+n//2]
        frames = np.lib.stride_tricks.sliding_window_view(chunk, n, axis=0)[::n//2].transpose(0, 2, 1)
        power += (abs(rfft(frames * window[None, :, None], axis=1))**2).sum(axis=(0, 2))
    return np.fft.rfftfreq(n, 1/sr), power


def bands(freq: np.ndarray, power: np.ndarray, sr: int) -> dict:
    total = power.sum()
    result = {}
    for name, (lo, hi) in BANDS.items():
        mask = freq >= lo
        if hi:
            mask &= freq < hi
        result[name] = dict(low_hz=min(lo, sr/2), high_hz=min(hi or sr/2, sr/2),
                            ratio=float(power[mask].sum()/total) if total else None)
    return result


def _estimate(value: str | float | None = None, confidence: float = 0.) -> dict:
    return dict(value=value, confidence=float(np.clip(confidence, 0, 1)))


def _key(freq: np.ndarray, power: np.ndarray) -> dict:
    idx = find_peaks(power, height=power.max()*0.003)[0]
    idx = idx[(freq[idx] >= 80) & (freq[idx] <= 2500)]
    left, center, right = (power[idx+i] for i in (-1, 0, 1))
    curvature = 2*center-left-right
    offset = np.divide(.5*(right-left), curvature, out=np.zeros_like(center), where=curvature > 0)
    pitch = np.rint(69 + 12*np.log2((freq[idx]+offset*freq[1])/440)).astype(int)%12
    chroma = np.bincount(pitch, weights=np.sqrt(left+center+right), minlength=12)
    if (chroma > chroma.max()*0.1).sum() < 3 or chroma.std() == 0:
        return _estimate()
    profiles = {"maj": [6.35,2.23,3.48,2.33,4.38,4.09,2.52,5.19,2.39,3.66,2.29,2.88],
                "min": [6.33,2.68,3.52,5.38,2.60,3.53,2.54,4.75,3.98,2.69,3.34,3.17]}
    scores = sorted((np.corrcoef(chroma, np.roll(profile, i))[0, 1], note+" "+mode)
                    for mode, profile in profiles.items()
                    for i, note in enumerate("C C# D D# E F F# G G# A A# B".split()))
    score, key = scores[-1]
    confidence = score * min(1., (score-scores[-2][0])*8)
    return _estimate(key if confidence >= .45 else None, confidence)


def _tempo(x: np.ndarray, sr: int) -> dict:
    hop = round(sr/100)
    if len(x) < 4*sr:
        return _estimate()
    frames = x[:len(x)//hop*hop].reshape(-1, hop*x.shape[1])
    e = np.sqrt(np.einsum("ij,ij->i", frames, frames))
    onset = np.maximum(0, np.diff(e))
    if not onset.any() or onset.max() < .1*e.max() or np.median(e) > .8*e.max():
        return _estimate()
    ac = correlate(onset, onset)[len(onset)-1:]
    lag = int(np.argmax(ac[30:101])+30)
    score = ac[lag]/ac[0]
    return _estimate(60*sr/(hop*lag) if score >= .4 else None, score)


def analyze(path: str | Path) -> dict:
    x, sr, depth = _read(path)
    n, ch = x.shape
    if not n:
        raise AudioError("WAV dosyası boş.")
    loud = measure(x, sr)
    peak = peaks(x)
    rms = db(float(np.einsum("ij,ij->", x, x)/x.size), power=True)
    active = np.any(abs(x) > 1e-4, axis=1)
    lead = int(active.argmax()) if active.any() else n
    tail = int(active[::-1].argmax()) if lead != n else n
    dc = x.mean(axis=0)
    corr = ratio = loss = None
    if ch == 2:
        l, r = x.T
        mid, side = (l+r)/2, (l-r)/2
        side_power = np.einsum("i,i->", side, side)
        if side_power:
            ratio = float(np.einsum("i,i->", mid, mid)/side_power)
        del mid, side
        a, b = l-dc[0], r-dc[1]
        norm = np.sqrt(np.einsum("i,i->", a, a)*np.einsum("i,i->", b, b))
        if norm and np.ptp(l) and np.ptp(r):
            corr = float(np.clip(np.einsum("i,i->", a, b)/norm, -1, 1))
        del a, b
        if loud["mono_lufs"] is not None and loud["integrated_lufs"] is not None:
            loss = loud["integrated_lufs"] - loud["mono_lufs"]
    freq, power = spectrum(x, sr)
    upper = 1-2.**(1-depth) if isinstance(depth, int) else 1
    return dict(algorithm_version=ALGORITHM_VERSION, duration=n/sr, sample_rate=sr,
                channels=ch, bit_depth=depth, loudness=loud, peaks=peak, rms_dbfs=rms,
                crest_factor_db=peak["sample_peak_dbfs"]-rms if rms is not None else None,
                bands=bands(freq, power, sr), mid_side_energy_ratio=ratio,
                stereo_correlation=corr, mono_sum_loss_lu=loss,
                clipped_samples=int(np.count_nonzero((x >= upper) | (x <= -1))),
                dc_offset=dc.tolist(), leading_silence=lead/sr, trailing_silence=tail/sr,
                tempo=_tempo(x, sr), key=_key(freq, power))


def problems(metrics: dict) -> list[dict]:
    m = metrics
    out = []
    def add(code: str, severity: str, message: str, **evidence: object) -> None:
        out.append(dict(code=code, severity=severity, message=message, evidence=evidence))

    if m["rms_dbfs"] is None:
        add("silence", "error", "Ses bulunamadı.", duration=m["duration"])
    if m["clipped_samples"]:
        add("clipping", "warn", "Tam ölçekli örnekler var, kırpılmayı dinleyin.",
            count=m["clipped_samples"])
    tp = m["peaks"]["true_peak_dbtp"]
    if tp is not None and tp > 0:
        add("true_peak", "warn", "Örnek arası tepe taşabilir.", dbtp=tp)
    if m["stereo_correlation"] is not None and m["stereo_correlation"] < .1:
        add("correlation", "info", "Mono uyumunu dinleyerek kontrol edin.",
            correlation=m["stereo_correlation"], mono_loss_lu=m["mono_sum_loss_lu"])
    if max(map(abs, m["dc_offset"])) > .01:
        add("dc_offset", "warn", "DC kayması olabilir.", offset=m["dc_offset"])
    return out
