"""Aynı başlangıca hizalanmış stem'lerde yarım saniyelik bant çakışmaları."""
from itertools import combinations
from pathlib import Path

import numpy as np

from .analysis import bands, spectrum
from .wav import read_wav


def masking_candidates(stems: dict[str, str | Path]) -> list[dict]:
    levels = {}
    for name, path in stems.items():
        x, sr = read_wav(path)
        windows = []
        for i in range(0, len(x), sr//2):
            segment = x[i:i+sr//2]
            energy = float(np.mean(segment**2))
            ratios = bands(*spectrum(segment, sr), sr)
            windows.append({k: energy*(v["ratio"] or 0) for k, v in ratios.items()})
        levels[name] = windows
    results = []
    for a, b in combinations(levels, 2):
        for i, (u, v) in enumerate(zip(levels[a], levels[b])):
            for band, p in u.items():
                q = v[band]
                if min(p, q) < 1e-6 or min(p, q) < max(p, q)*.063:
                    continue
                results.append(dict(stems=[a, b], band=band, start=i*.5, end=(i+1)*.5,
                                    score=min(p, q)**2/max(p, q),
                                    evidence={"band_dbfs": [float(10*np.log10(z)) for z in (p, q)]}))
    return sorted(results, key=lambda c: -c["score"])
