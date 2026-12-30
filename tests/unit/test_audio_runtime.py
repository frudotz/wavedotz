import time

import numpy as np

from auralith.audio.analysis import analyze
from auralith.audio.wav import write_wav


def test_audio_runtime(tmp_path):
    path = tmp_path / "long.wav"
    write_wav(path, np.random.default_rng(3).normal(0, .1, (44100*240, 2)), 44100)
    start = time.perf_counter()
    result = analyze(path)
    print(f"analyze 240 s stereo 44100 Hz: {time.perf_counter()-start:.3f} s")
    assert result["duration"] == 240
