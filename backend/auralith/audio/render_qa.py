from pathlib import Path

import numpy as np

from .wav import AudioError, _read


def check_render(path: str | Path, expected_duration: float | None = None,
                 expected_sample_rate: int | None = None, tolerance: float = .05,
                 expected_channels: int | None = None) -> dict:
    checks = []
    def check(name: str, ok: bool, detail: str) -> bool:
        checks.append(dict(name=name, ok=ok, detail=detail))
        return ok

    p = Path(path)
    failed = dict(ok=False, checks=checks)
    if not check("exists", p.is_file(), "WAV dosyası"):
        return failed
    if not check("nonempty", p.stat().st_size > 0, f"{p.stat().st_size} bayt"):
        return failed
    try:
        x, sr, _ = _read(p)
    except AudioError as exc:
        check("integrity", False, str(exc))
        return failed
    if not check("frames", len(x) > 0, f"{len(x)} örnek"):
        return failed
    check("integrity", True, "WAV okundu.")
    check("signal", bool(np.any(np.abs(x) > 1e-6)), "Eşik −120 dBFS")
    ch = x.shape[1]
    check("channels", ch in (1, 2) if expected_channels is None else ch == expected_channels,
          f"{ch} kanal")
    if expected_duration is not None:
        check("duration", abs(len(x)/sr-expected_duration) <= tolerance, f"{len(x)/sr:.4f} sn")
    if expected_sample_rate is not None:
        check("sample_rate", sr == expected_sample_rate, f"{sr} Hz")
    return dict(ok=all(c["ok"] for c in checks), checks=checks)
