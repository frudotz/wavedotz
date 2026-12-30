"""Yerel RIFF/WAVE okuma ve atomik yazma."""
import os
import struct
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np


class AudioError(ValueError):
    pass


def _read(path: str | Path) -> tuple[np.ndarray, int, int | str]:
    try:
        with open(path, "rb") as f:
            riff, size, wave = struct.unpack("<4sI4s", f.read(12))
            end = size + 8
            if riff != b"RIFF" or wave != b"WAVE" or end > os.fstat(f.fileno()).st_size:
                raise AudioError("WAV başlığı bozuk veya dosya eksik.")
            fmt = b""
            offset = length = 0
            while f.tell() < end:
                tag, n = struct.unpack("<4sI", f.read(8))
                pos = f.tell()
                if pos + n > end:
                    raise AudioError("WAV veri bloğu eksik.")
                if tag == b"fmt ":
                    fmt = f.read(min(n, 40))
                elif tag == b"data":
                    offset, length = pos, n
                f.seek(pos + n + (n % 2))
            kind, ch, sr, rate, align, bits = struct.unpack_from("<HHIIHH", fmt)
            valid = bits
            if kind == 65534:
                ext, valid, _, kind = struct.unpack_from("<HHII", fmt, 16)
                if ext < 22 or fmt[28:] != bytes.fromhex("00001000800000aa00389b71"):
                    raise AudioError("Geçersiz genişletilmiş WAV biçimi.")
                valid = valid or bits
            if (kind, bits) not in {(1, 16), (1, 24), (1, 32), (3, 32), (3, 64)}:
                raise AudioError("Desteklenmeyen WAV biçimi.")
            if (not offset or not ch or not sr or align != ch * bits // 8 or
                    rate != sr * align or length % align or valid > bits):
                raise AudioError("WAV kanal veya örnek bilgisi bozuk.")
            f.seek(offset)
            dtype = "u1" if bits == 24 else ("<f" if kind == 3 else "<i") + str(bits // 8)
            raw = np.fromfile(f, dtype=dtype, count=length // np.dtype(dtype).itemsize)
            if raw.nbytes != length:
                raise AudioError("WAV örnekleri eksik.")
    except (OSError, struct.error) as exc:
        raise AudioError("WAV okunamadı veya dosya eksik.") from exc
    if bits == 24:
        b = raw.reshape(-1, 3)
        raw = (b[:, 2].view("i1").astype("i4") << 16) | (b[:, 1].astype("i4") << 8) | b[:, 0]
    x = raw.astype("f8", copy=False).reshape(-1, ch)
    if kind == 1:
        x /= 2 ** (bits - 1)
    elif not np.isfinite(x).all():
        raise AudioError("WAV içinde geçersiz örnek var.")
    return x, sr, valid if kind == 1 else f"{bits}f"


def read_wav(path: str | Path) -> tuple[np.ndarray, int]:
    x, sr, _ = _read(path)
    return np.clip(x, -1, 1, out=x), sr


def write_wav(path: str | Path, data: np.ndarray, sr: int, bit_depth: int | str = 16,
              dither: bool = False, *, overwrite: bool = False) -> None:
    dst = Path(path)
    if not overwrite and os.path.lexists(dst):
        raise FileExistsError(dst)
    x = np.asarray(data, dtype="f8")
    if x.ndim == 1:
        x = x[:, None]
    if (x.ndim != 2 or not x.shape[1] or not np.isfinite(x).all() or
            bit_depth not in (16, 24, "32f") or not isinstance(sr, int) or sr <= 0):
        raise AudioError("Geçersiz WAV verisi veya biçimi.")
    floating = bit_depth == "32f"
    bits = 32 if floating else int(bit_depth)
    ch = x.shape[1]
    align = ch * bits // 8
    size = len(x) * align
    fact = struct.pack("<4sII", b"fact", 4, len(x)) if floating else b""
    header = struct.pack("<4sI4s4sIHHIIHH", b"RIFF", 36 + len(fact) + size + size % 2,
                         b"WAVE", b"fmt ", 16, 3 if floating else 1, ch, sr, sr * align, align, bits)
    rng = np.random.default_rng(0)
    with NamedTemporaryFile(dir=dst.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(header + fact + struct.pack("<4sI", b"data", size))
            for i in range(0, len(x), 262144):
                y = np.clip(x[i:i+262144], -1, 1)
                if floating:
                    y.astype("<f4").tofile(f)
                    continue
                scale = 1 << (bits - 1)
                y *= scale
                if dither:
                    y += rng.random(y.shape) - rng.random(y.shape)
                q = np.clip(np.rint(y), -scale, scale-1)
                if bits == 24:
                    q = q.astype("<i4").view("u1").reshape(-1, 4)[:, :3].copy()
                else:
                    q = q.astype("<i2")
                q.tofile(f)
            if size % 2:
                f.write(b"\0")
            f.close()
            if overwrite or os.name == "nt":
                # Windows rename refuses existing destinations.
                (os.replace if overwrite else os.rename)(tmp, dst)
            else:
                os.link(tmp, dst)
        finally:
            f.close()
            tmp.unlink(missing_ok=True)
