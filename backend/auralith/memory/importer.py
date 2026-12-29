import hashlib
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .vault import Vault, WriteResult, linked


@dataclass(frozen=True)
class Entry:
    path: Path
    sha256: str
    size: int
    kind: str


def _files(root: Path) -> Iterator[Path]:
    if root.is_file():
        yield root
    else:
        for folder, dirs, files in root.walk():
            dirs[:] = sorted(d for d in dirs if not linked(folder / d))
            for name in sorted(files):
                yield folder / name


def scan(roots: Iterable[Path], allowed_roots: Iterable[Path],
         max_bytes: int = 2 * 1024**3) -> list[Entry]:
    allowed = [Path(p).resolve() for p in allowed_roots if not linked(Path(p)) and Path(p).is_dir()]
    found: dict[str, Entry] = {}
    for root in map(Path, roots):
        if linked(root) or not any(root.resolve().is_relative_to(a) for a in allowed):
            continue
        for path in _files(root):
            kind = path.suffix.lower().lstrip(".")
            if kind not in {"flp", "wav", "mid", "midi"} or linked(path):
                continue
            try:
                source = path.resolve(strict=True)
                if not any(source.is_relative_to(a) for a in allowed) or not source.is_file():
                    continue
                size = source.stat().st_size
                if not 0 < size <= max_bytes:
                    continue
                sha = hashlib.sha256()
                with source.open("rb") as stream:
                    remaining = size
                    while remaining and (chunk := stream.read(min(1024**2, remaining))):
                        sha.update(chunk)
                        remaining -= len(chunk)
                    if remaining or stream.read(1):
                        continue
                key = sha.hexdigest()
                found.setdefault(key, Entry(source, key, size, kind))
            except OSError:
                continue
    return list(found.values())


def create_project_card(vault: Vault, entry: Entry, answers: dict[str, Any]) -> WriteResult:
    id = f"project-{entry.sha256[:20]}"
    genre = answers.get("genre") or []
    meta = dict(id=id, schema_version=1, kind="reference", sha256=entry.sha256,
                format=entry.kind, genre=[genre] if isinstance(genre, str) else genre,
                status=answers.get("status", "draft"), rights=answers.get("rights", "unknown"),
                cloud_audio="deny", bpm=answers.get("bpm") or None, key=answers.get("key") or None,
                render_id=answers.get("render_id"), source_revision=answers.get("source_revision"),
                analysis_ids=answers.get("analysis_ids", []), feedback_ids=answers.get("feedback_ids", []))
    sections = [("Özet", "brief"), ("Teknik özet", "technical"), ("Kullanıcı yorumu", "comment"),
                ("Korunacak kararlar", "decisions"), ("Karşı örnekler", "counterexamples"),
                ("Belirsizlikler", "uncertainties"), ("İlgili notlar", "related")]
    body = "\n\n".join(f"## {title}\n{answers.get(key) or '—'}" for title, key in sections)
    return vault.write_note(f"01-ReferenceProjects/{id}.md", meta, body)
