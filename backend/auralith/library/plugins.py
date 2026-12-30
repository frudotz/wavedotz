"""FL Plugin Manager'ın veritabanından kurulu plugin envanteri ve işlev sınıfı.

Plugin çalıştırılmaz; yalnız FL'nin yazdığı .nfo metinleri ve dosya adları okunur. İşlev sırası:
kullanıcının düzeltmesi, bilinen ürün adı, addaki genel sözcük, FL kategorisi. Hiçbiri yoksa "unknown".
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

ROLES = {
    "eq": "EQ", "compressor": "Kompresör", "multiband": "Çok bantlı dinamik", "limiter": "Limiter",
    "transient": "Transient", "gate": "Gate / expander", "deesser": "De-esser", "clipper": "Clipper",
    "saturation": "Saturasyon", "distortion": "Distortion", "reverb": "Reverb", "delay": "Delay",
    "modulation": "Modülasyon", "filter": "Filtre", "stereo": "Stereo", "pitch": "Pitch / vokal düzeltme",
    "vocoder": "Vocoder", "lofi": "Lo-fi", "creative": "Yaratıcı efekt", "sidechain": "Sidechain / hacim şekli",
    "resonance": "Rezonans denetimi", "restoration": "Ses onarımı", "channel_strip": "Kanal şeridi",
    "mastering": "Mastering", "amp": "Amfi / kabin", "meter": "Ölçüm", "utility": "Yardımcı",
    "synth": "Synth", "sampler": "Sampler", "drums": "Davul", "bass": "Bas", "keys": "Piyano / tuşlu",
    "guitar": "Gitar", "orchestral": "Orkestral", "unknown": "Bilinmiyor",
}
GENERATOR_ROLES = {"synth", "sampler", "drums", "bass", "keys", "guitar", "orchestral", "unknown"}

# Yaygın ürünler. Ad, işlevi söylemiyorsa buradadır; söylüyorsa aşağıdaki genel sözcükler yeter.
_KNOWN_FX = [
    ("eq", r"pro.?q\b|kirchhoff|slick ?eq|nova\b|pultec|eqp|maag|ozone.*equalizer|parametric eq|equo|bass boost|hitsville eq|"
           r"claro|crave eq|frequency splitter"),
    ("multiband", r"pro.?mb|\bott\b|maximus|multiband comp|multipass|linmb|c4\b|c6\b|xfer ott"),
    ("limiter", r"pro.?l\b|\bl[123]\b|l1.?limiter|l2.?limiter|ultramaximizer|limitless|elephant|loudmax|invisible limiter|"
                r"maximizer"),
    ("transient", r"transient|spiff|smack ?attack|punctuate"),
    ("gate", r"pro.?g\b|gate\b|expander"),
    ("deesser", r"de.?ess|pro.?ds|sibilance"),
    ("clipper", r"clipper|kclip|standardclip|gold ?clip"),
    ("compressor", r"pro.?c\b|cla.?(?:2a|3a|76)|la.?[23]a|1176|\brcomp|renaissance comp|\bssl.*(?:bus|comp)|"
                   r"kotelnikov|novatron|presswerk|glue\b|dbx|rvox|squeeze|the glue"),
    ("resonance", r"soothe|gullfoss|smooth operator|dseq|reso\b"),
    ("restoration", r"\brx ?\d*\b|clarity vx|denoise|de.?noise|declick|dehum|accusonus|era ?\d"),
    ("saturation", r"saturn|decapitator|saturation|saturator|satin|\bj37\b|kramer|studer|tape|radiator|"
                   r"softube.*knob|black box|hg.?2|spectre|thermal|exciter|aphex|sausage"),
    ("distortion", r"distort|overdrive|trash|distructor|hardcore|fast dist|wave ?shaper|devil.?loc|camelcrusher|"
                   r"rift\b|fuzz|bitcrush"),
    ("vocoder", r"vocod"),
    ("pitch", r"auto.?tune|melodyne|pitch|waves tune|little ?alterboy|newtone|metatune|graillon"),
    ("reverb", r"verb|valhalla ?(?:room|plate|vintage|supermassive|shimmer)|\bpro.?r\b|blackhole|seventh heaven|"
               r"rc.?(?:24|48)|raum|lexicon|\bspace\b|convolver|altiverb|plate\b|\bhall\b|little plate"),
    ("delay", r"delay|echo|timeless|replika|h3000|valhalla freq|tal.?dub"),
    ("sidechain", r"kickstart|lfo ?tool|volume ?shaper|duck|sidechain|shaperbox|trackspacer"),
    ("lofi", r"rc.?20|lo.?fi|vinyl|sketch ?cassette|cassette|decimort"),
    ("modulation", r"chorus|flang|phaser|tremolo|rotary|ensemble|vibrato|microshift|dimension"),
    ("stereo", r"stereo|imager|wider|widener|\bs1\b|spreader|panomatic|ozone imager|center\b"),
    ("filter", r"filter|volcano|philter|fast lp|frequency shifter|low lifter"),
    ("channel_strip", r"channel|console|strip|cla vocals|cla drums|cla bass|scheps omni|\bssl ?[eg]\b|nectar"),
    ("mastering", r"ozone|mastering|bx.?master|t.?racks|lurssen|soundgoodizer"),
    ("amp", r"\bamp|amplitube|guitar rig|cab\b|bias fx|neural dsp|archetype|helix native|bass rack"),
    ("creative", r"gross ?beat|effectrix|halftime|portal|glitch|stutter|turnado|infiltrator|movement|transporter|"
                 r"granul|scratcher|effector|cableguys|looperator|beatmasher|newtime"),
    ("meter", r"insight|levels\b|youlean|span\b|meter|analy[sz]er|spectro|wave candy|tuner|scope|expose|loudness"),
    ("utility", r"patcher|utility|gain\b|send\b|balance|trim\b|edison|vfx|control|notebook|clock|chroma|zgame|lsd"),
    ("compressor", r"compress|\bcomp\b|leveler|leveling"), ("eq", r"equali[sz]er|\beq\b|eq\d"), ("limiter", r"limit"),
]
_KNOWN_GEN = [
    ("drums", r"battery|superior drummer|addictive drums|ez ?drummer|drum|kick|\bfpc\b|\bogun|slicex|slicer|\bxo\b|atlas|"
              r"punchbox|geist|maschine"),
    ("bass", r"bass(?!oon)|trilian|modo bass|subboom|sublab"),
    ("keys", r"piano|keyscape|\bkeys\b|pianoteq|noire|grandeur|rhodes|organ|b.?3\b|addictive keys|lounge lizard|"
             r"wurli|clav"),
    ("guitar", r"guitar|slayer|strum|shreddage|ample"),
    ("orchestral", r"orchestr|string|brass|symphon|bbc|spitfire|labs|choir|cello|violin|woodwind"),
    ("sampler", r"kontakt|sampler|directwave|soundfont|falcon|serato sample|tx16|uvi workstation|granuliz|decent"),
    ("synth", r"serum|vital|massive|sylenth|omnisphere|nexus|spire|diva|pigments|phase ?plant|avenger|electra|"
              r"purity|analog lab|zebra|hive|repro|arcade|flex\b|synth|harmor|sytrus|harmless|kepler|3x osc|gms|"
              r"sakura|morphine|poizone|sawer|toxic|dx.?\d|juno|jup.?8|prophet|mini|cs.?80|portal"),
]
_CATEGORY = {"delay reverb": "reverb", "distortion": "distortion", "dynamics": "compressor", "filter": "filter",
             "flanger": "modulation", "gain": "utility", "misc": "creative", "patcher": "utility",
             "visual": "meter", "controller": "utility", "drum": "drums", "sampler": "sampler",
             "synth classic": "synth", "synth special": "synth"}
_FX = [(k, re.compile(p)) for k, p in _KNOWN_FX]
_GEN = [(k, re.compile(p)) for k, p in _KNOWN_GEN]
_SKIP = re.compile(r"^(?:FL Studio VSTi|Fruity Wrapper)", re.I)


@dataclass(frozen=True, slots=True)
class Plugin:
    name: str
    kind: str  # effect | generator
    external: bool
    vendor: str
    role: str
    source: str  # user | name | fl | unknown
    preset: Path


def classify(name: str, kind: str, category: str = "") -> tuple[str, str]:
    text = re.sub(r"[_\-]+", " ", name).lower()
    for role, rule in _FX if kind == "effect" else _GEN:
        if rule.search(text) or rule.search(name.lower()):
            return role, "name"
    role = _CATEGORY.get(category.lower())
    if kind == "generator" and role not in GENERATOR_ROLES:
        role = None
    return (role, "fl") if role else ("unknown", "unknown")


def _nfo(path: Path) -> dict[str, str]:
    try:
        with open(path, "rb") as f:
            raw = f.read(20_000)
    except OSError:
        return {}
    text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8", "replace")
    return {k.strip(): v.strip() for k, _, v in (line.partition("=") for line in text.splitlines()) if v}


def vendor_of(preset: Path) -> str:
    return _nfo(preset.with_suffix(".nfo")).get("ps_file_vendorname_0", "")


def inventory(database: Path, overrides: dict[str, str] | None = None) -> list[Plugin]:
    chosen = {k.casefold(): v for k, v in (overrides or {}).items()}
    out: dict[tuple[str, str], Plugin] = {}
    for folder, kind in (("Effects", "effect"), ("Generators", "generator")):
        curated = {f.stem.casefold(): f.parent.name for f in sorted((database / folder).glob("*/*.fst"))
                   if f.parent.name != "New"}
        installed = sorted((database / "Installed" / folder).glob("*/*.fst"), key=lambda f: (f.parent.name == "New", f))
        for f in installed:
            name = re.sub(r"(?:[ _]x64|\s*\(x64\))$", "", f.stem, flags=re.I).strip()
            key = (kind, name.casefold())
            if key in out or _SKIP.match(name):
                continue
            info = _nfo(f.with_suffix(".nfo"))
            binary, vendor = info.get("ps_file_filename_0", ""), info.get("ps_file_vendorname_0", "")
            external = ("%flpath%" not in binary.lower() if binary else f.parent.name not in ("Fruity", "New")) \
                and vendor != "Image-Line"
            role, source = classify(name, kind, curated.get(f.stem.casefold(), ""))
            pick = chosen.get(name.casefold())
            if pick in ROLES and (pick == "unknown" or (pick in GENERATOR_ROLES) == (kind == "generator")):
                role, source = pick, "user"
            out[key] = Plugin(name, kind, external, vendor, role, source, f)
    return sorted(out.values(), key=lambda p: (p.kind, not p.external, p.role, p.name.casefold()))
