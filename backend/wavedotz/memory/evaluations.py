"""Günlük değerlendirme kayıtları ve sonraki kullanıcı yorumları."""
import re
from datetime import datetime

from ..storage.store import Store
from .vault import Vault


def clean(text: str) -> str:
    return re.sub(r"(?:[A-Za-z]:[\\/]|\\\\)[^\r\n]*[\\/]", "", text)


def _line(text: str) -> str:
    return " ".join(clean(text).split())[:1500].replace("`", "'")


def append(vault: Vault, run: dict, section: str) -> None:
    date = datetime.fromisoformat(run["end_at"]).astimezone()
    with vault.lock:
        path = vault.path(f"09-Evaluations/{date:%Y-%m-%d}.md")
        with path.open("ab") as stream:
            if not stream.tell():
                stream.write(b"---\nkind: evaluation\n---\n")
            stream.write(f"\n## {date:%H:%M} · {run['id']}\n\n{section}\n".encode())


def evaluate(vault: Vault, store: Store, run: dict) -> None:
    events = store.events(run["id"])
    actions = {"audio.capture", "project.saved", "operation.applied", "restore.completed", "project.undone"}
    if run["status"] == "done" and not run["plan"] and not any(e.type in actions for e in events):
        return
    models = dict.fromkeys(f"{e.data['provider']} / {e.data.get('model') or 'varsayılan'}"
                           for e in events if e.type == "task.started")
    status = {"done": "Tamamlandı", "cancelled": "İptal edildi", "failed": "Başarısız",
              "awaiting_human": "Kullanıcı bekleniyor"}[run["status"]]
    lines = [("İstek", run["prompt"])]
    if run["plan"]:
        lines.append(("Plan", run["plan"]["proposal"]["summary"]))
    message = run["summary"] or run["error"] or events[-1].data.get("message", "—")
    lines += [("Sonuç", f"{status} · {message}"),
              ("Modeller", ", ".join(models) or "—")]
    lines.extend(("Dinleme", e.data["comment"]) for e in events
                 if e.type in {"beat.heard", "audio.heard"} and e.data.get("comment"))
    append(vault, run, "\n".join(f"- {key}: `{_line(value)}`" for key, value in lines))


def comment(vault: Vault, run: dict, text: str) -> None:
    append(vault, run, f"- Kullanıcı yorumu: `{_line(text)}`")
