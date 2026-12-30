"""İlk kurulumda Obsidian kasasına yazılan başlangıç notları ve prodüktör kimliği."""
from __future__ import annotations

import json
import os
from pathlib import Path

from ..core.contracts import MemoryHit
from .index import readable
from .vault import Vault, digest, parse

SEEDS = Path(__file__).parents[1] / "seeds"
IDENTITY = "00-Identity/Produktor.md"
GUIDE = """> Bu notu Obsidian'da istediğin gibi doldur; Auralith her istekte okur.
> Örnek: sevdiğin türler, referans sanatçılar, sevmediğin sesler, çalışma alışkanlıkların.
"""


def seed(vault: Vault, state: Path) -> None:
    """Depodaki önerileri kasaya yazar. Kullanıcının değiştirdiği nota dokunmaz, sildiğini geri getirmez."""
    try:
        vaults: dict[str, dict[str, str]] = json.loads(state.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        vaults = {}
    wrote = vaults.setdefault(os.path.normcase(vault.root.resolve()), {})  # her kasanın silinen notları kendine
    before = dict(wrote)
    for src in sorted(SEEDS.glob("*.md")):
        meta, body = parse(src.read_bytes())
        target = f"04-Playbooks/{src.stem}.md"
        path = vault.path(target)
        now = digest(path.read_bytes()) if path.is_file() else None
        if now != wrote.get(src.stem):  # elle değişmiş, silinmiş ya da kullanıcının aynı adlı notu
            continue
        wrote[src.stem] = vault.write_note(target, meta, body, now).content_hash
    if wrote != before:
        state.write_text(json.dumps(vaults), encoding="utf-8")


def set_name(vault: Vault, name: str) -> None:
    path = vault.path(IDENTITY)
    data = path.read_bytes() if path.is_file() else None
    meta, body = parse(data) if data is not None else ({"kind": "identity", "status": "note"}, GUIDE)
    vault.write_note(IDENTITY, {**meta, "title": name or "Prodüktör", "name": name}, body,
                     digest(data) if data is not None else None)


def identity(vault: Vault) -> MemoryHit | None:
    path = vault.path(IDENTITY)
    if not path.is_file():
        return None
    meta, body = parse(path.read_bytes())
    if not readable(meta):
        return None
    own = " ".join(x.strip() for x in body.splitlines() if x.strip() and not x.lstrip().startswith(">"))
    said = " ".join(x for x in (f"Prodüktörün adı: {meta['name']}." if meta.get("name") else "", own) if x)
    return MemoryHit(note_id="produktor", version=1, kind="identity", status="note", snippet=said[:1500], score=1,
                     path=IDENTITY) if said else None
