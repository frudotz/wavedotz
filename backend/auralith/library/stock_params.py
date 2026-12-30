"""FL Studio 26.2.3 stock efektlerinin ayar adları ve varsayılanları; gerçek FL'den okundu."""

STOCK_PARAMS: dict[str, dict[str, str]] = {
    "Fruity Limiter": {
        "Gain": "0.0dB", "Soft saturation threshold": "0.0dB", "Limiter ceiling": "0.0dB",
        "Limiter attack time": "2.00ms", "Limiter attack curve": "3", "Limiter release time": "85.53ms",
        "Limiter release curve": "3", "Limiter peak window": "10.00ms", "Comp threshold": "0.0dB",
        "Comp ratio": "1:1.0", "Comp knee": "0%", "Comp attack time": "0.00ms", "Comp release time": "248.22ms",
        "Comp curve": "", "Comp RMS window": "1.00ms", "Noise gain": "0.0dB", "Noise threshold": "-INFdB",
        "Noise release time": "50.01ms",
    },
    "Fruity Compressor": {
        "Threshold": "0.0 dB", "Ratio": "1.0 : 1", "Gain": "0.0 dB", "Attack": "15.0 ms", "Release": "200 ms",
        "Type": "Hard",
    },
    "Fruity Reeverb 2": {
        "Low cut": "75Hz", "High cut": "4.0kHz", "Predelay": "0ms", "Room size": "50", "Diffusion": "100",
        "Decay time": "1.5sec", "High damping": "4.0kHz", "Bass multiplier": "100%", "Crossover": "500Hz",
        "Stereo separation": "Original", "Dry level": "100%", "Early reflection level": "50%", "Wet level": "50%",
        "Mod Speed": "33%", "Mod Depth": "0%",
    },
    "Fruity Delay 3": {
        "Input wet": "100.0%", "Delay type": "Fake Stereo", "Tempo sync": "Off", "Keep pitch": "Off", "Time": "4.6ms",
        "Delay time R/L offset": "0.0%", "Time smooth": "50.0%", "Stereo spread": "100.0%",
        "Modulation rate": "1.1Hz", "Modulation time": "0.0%", "Modulation cutoff": "0.0%", "Diffusion level": "0.0%",
        "Diffusion spread": "50.0%", "Distortion type": "Limit", "Feedback level": "62.5%", "Filter mode": "LP",
        "Feedback cutoff": "1299.6Hz", "Feedback resonance": "50.0%", "Distortion": "0.0%",
        "Rate reduction": "Max Hz", "Bits reduction": "Max bits", "Output wet": "100.0%", "Output tone": "0.0%",
        "Output dry": "100.0%",
    },
    "Fruity parametric EQ 2": {
        "Band 1 level": "0.0dB", "Band 2 level": "0.0dB", "Band 3 level": "0.0dB", "Band 4 level": "0.0dB",
        "Band 5 level": "0.0dB", "Band 6 level": "0.0dB", "Band 7 level": "0.0dB", "Band 1 freq": "63Hz",
        "Band 2 freq": "136Hz", "Band 3 freq": "294Hz", "Band 4 freq": "632Hz", "Band 5 freq": "1363Hz",
        "Band 6 freq": "2936Hz", "Band 7 freq": "6324Hz", "Band 1 width": "61%", "Band 2 width": "39%",
        "Band 3 width": "39%", "Band 4 width": "39%", "Band 5 width": "39%", "Band 6 width": "39%",
        "Band 7 width": "61%", "Band 1 type": "Low shelf", "Band 2 type": "Peaking", "Band 3 type": "Peaking",
        "Band 4 type": "Peaking", "Band 5 type": "Peaking", "Band 6 type": "Peaking", "Band 7 type": "High shelf",
        "Band 1 order": "2", "Band 2 order": "2", "Band 3 order": "2", "Band 4 order": "2", "Band 5 order": "2",
        "Band 6 order": "2", "Band 7 order": "2", "Main level": "0.0dB",
    },
}
