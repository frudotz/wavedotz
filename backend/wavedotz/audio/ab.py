def match_gains(metrics_a: dict, metrics_b: dict) -> dict:
    a, b = (m["loudness"]["integrated_lufs"] for m in (metrics_a, metrics_b))
    if a is None or b is None:
        return dict(a_gain_db=0., b_gain_db=0., target_lufs=None)
    target = min(a, b)
    return dict(a_gain_db=target-a, b_gain_db=target-b, target_lufs=target)
