import hashlib
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from threading import RLock
from typing import Any

import yaml

from wavedotz.core.errors import Invalid

FOLDERS = (
    "00-Identity", "01-ReferenceProjects", "02-MusicKnowledge", "03-SoundLibrary",
    "04-Playbooks", "05-Projects", "06-Feedback", "07-Preferences/Candidates",
    "07-Preferences/Confirmed", "07-Preferences/Deprecated", "08-Experiments",
    "09-Evaluations", "10-AgentProfiles", "11-LearningReports",
)
_RESERVED = re.compile(r"^(?:con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[0-9¹²³])$", re.I)


@dataclass(frozen=True)
class WriteResult:
    path: Path
    content_hash: str
    conflict: bool = False


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def encode(meta: dict[str, Any], body: str) -> bytes:
    header = yaml.safe_dump(meta, allow_unicode=True, sort_keys=True)
    return f"---\n{header}---\n{body}".encode()


def parse(data: bytes) -> tuple[dict[str, Any], str]:
    text = data.decode("utf-8-sig").replace("\r\n", "\n")
    first, _, rest = text.partition("\n")
    if first.rstrip() != "---":
        return {}, text
    end = re.search(r"(?m)^---[ \t]*(?:\n|$)", rest)
    if not end:
        raise ValueError("Eksik not başlığı")
    meta = yaml.safe_load(rest[:end.start()])
    if not isinstance(meta, dict):
        raise ValueError("Geçersiz not başlığı")
    return meta, rest[end.end():]


def linked(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


class Vault:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.lock = RLock()
        self.root.mkdir(parents=True, exist_ok=True)
        for folder in FOLDERS:
            self.path(folder).mkdir(parents=True, exist_ok=True)

    def path(self, relative_path: str | Path) -> Path:
        rel = PureWindowsPath(relative_path)
        if rel.anchor or not rel.parts:
            raise Invalid("Göreli yol gerekli")
        path = self.root
        for part in rel.parts:
            if (part.endswith((" ", ".")) or _RESERVED.fullmatch(part.split(".")[0].rstrip())
                    or re.search(r'[<>:"|?*\x00-\x1f]', part)):
                raise Invalid("Geçersiz not yolu")
            path /= part
            if linked(path):
                raise Invalid("Bağlantı kullanılamaz")
        if not path.resolve().is_relative_to(self.root):
            raise Invalid("Kasa dışına çıkılamaz")
        return path

    def write_note(self, relative_path: str | Path, frontmatter: dict[str, Any],
                   body: str, expected_hash: str | None = None) -> WriteResult:
        data = encode(frontmatter, body)
        sha = digest(data)
        with self.lock:
            path = self.path(relative_path)
            if path.suffix.lower() != ".md":
                raise Invalid("Yalnız Markdown notları yazılabilir")
            path.parent.mkdir(parents=True, exist_ok=True)
            current = digest(path.read_bytes()) if path.exists() else None
            if current == sha:
                return WriteResult(path, sha)
            temp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
            try:
                with temp:
                    temp.write(data)
                current = digest(path.read_bytes()) if path.exists() else None
                conflict = current != expected_hash
                if conflict:
                    for i in range(1000):
                        sibling = path.with_name(f"{path.stem}.conflict-{sha[:12]}-{i}.md")
                        sibling = self.path(sibling.relative_to(self.root))
                        if not sibling.exists():
                            path = sibling
                            break
                        if digest(sibling.read_bytes()) == sha:
                            return WriteResult(sibling, sha, True)
                    else:
                        raise Invalid("Çakışma sınırı aşıldı")
                if conflict or current is None:
                    # Yeni dosyada eşzamanlı oluşturulan insan notunu ezme.
                    if os.name == "nt":
                        os.rename(temp.name, path)
                    else:
                        os.link(temp.name, path)
                else:
                    os.replace(temp.name, path)
                return WriteResult(path, sha, conflict)
            finally:
                Path(temp.name).unlink(missing_ok=True)
