"""Resmi CLI'ları kullanıcının kendi aboneliğiyle metin üreticisi olarak çalıştırır (Codex ve Claude araçsız).

Kaynak: FL-AI-Chat `helper/providers.py` (izinle uyarlandı). Fark: CLI artık FL MCP'yi
görmez. İstem stdin'den gider, giriş bilgisi hiç okunmaz.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path

from .base import Completion, ProviderBusy, ProviderCancelled, ProviderError

WINDOWS = os.name == "nt"
BUSY = re.compile(r"\b429\b|rate.?limit|overloaded|too many requests|\b503\b|resource.?exhausted|quota", re.I)
MAX_OUTPUT = 4_000_000


def _flags() -> dict:
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if WINDOWS else {"start_new_session": True}


def kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if WINDOWS:
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=15, **_flags())
    else:
        import signal
        os.killpg(proc.pid, signal.SIGKILL)


class CliProvider:
    id = label = ""
    cloud = True
    status_args: tuple[str, ...] = ()
    login_args: tuple[str, ...] = ()
    drop_env: tuple[str, ...] = ()  # abonelik girişi kullanılsın; ortamdaki anahtar ücret yazmasın

    def __init__(self, home: Path):
        self.home = home

    def exe(self) -> str | None:
        hit = shutil.which(self.id)
        if hit:
            return hit
        local = Path(os.environ.get("LOCALAPPDATA", Path.home()))
        ext = ".exe" if WINDOWS else ""
        for c in (Path.home() / ".local/bin" / (self.id + ext), local / self.id / "bin" / (self.id + ext),
                  local / "Microsoft/WinGet/Links" / (self.id + ext)):
            if c.is_file():
                return str(c)
        return None

    def workdir(self) -> Path:
        """Boş klasör: CLI'lar proje dosyası ya da talimat bulmasın."""
        d = self.home / "work" / self.id
        d.mkdir(parents=True, exist_ok=True)
        return d.resolve()  # Microsoft Store Python'u AppData'yı yönlendirir; CLI yalnız gerçek yolu görür

    def env(self) -> dict[str, str]:
        return {k: v for k, v in os.environ.items() if k not in self.drop_env}

    def status(self) -> dict:
        exe = self.exe()
        r = {"id": self.id, "label": self.label, "installed": bool(exe), "signed_in": False}
        if exe:
            try:
                r["signed_in"] = subprocess.run(
                    [exe, *self.status_args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, timeout=30, env=self.env(), **_flags()).returncode == 0
            except (OSError, subprocess.TimeoutExpired):
                r["signed_in"] = None
        return r

    def open_login(self) -> None:
        exe = self.exe()
        if not exe:
            raise ProviderError(f"{self.label} bu bilgisayarda kurulu değil.")
        if not WINDOWS:
            raise ProviderError(f"Terminalde çalıştır: {self.id} {' '.join(self.login_args)}")
        cmd = ["cmd.exe", "/k", exe] if exe.lower().endswith((".cmd", ".bat")) else [exe]
        subprocess.Popen([*cmd, *self.login_args], creationflags=subprocess.CREATE_NEW_CONSOLE)

    def command(self, exe: str, model: str) -> list[str]:
        raise NotImplementedError

    def stdin(self, prompt: str) -> str:
        return prompt

    def parse(self, d: dict) -> Iterator[tuple[str, object]]:
        """('text', str) son metin, ('error', str), ('usage', (girdi, çıktı))."""
        raise NotImplementedError

    def complete(self, prompt: str, model: str, timeout: float, cancel: threading.Event) -> Completion:
        exe = self.exe()
        if not exe:
            raise ProviderError(f"{self.label} bu bilgisayarda kurulu değil.")
        return self._run(self.command(exe, model), self.workdir(), prompt, timeout, cancel)

    def _run(self, cmd: list[str], cwd: Path, prompt: str, timeout: float, cancel: threading.Event) -> Completion:
        try:
            proc = subprocess.Popen(cmd, cwd=cwd, env=self.env(),
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **_flags())
        except OSError as e:
            raise ProviderError(f"{self.label} başlatılamadı: {e}") from e
        out: list[bytes] = []
        err: list[bytes] = []

        def feed():
            try:
                proc.stdin.write(self.stdin(prompt).encode("utf-8"))
                proc.stdin.close()
            except OSError:
                pass  # erken kapandı; neden stderr'de

        def drain(pipe, into):
            size = 0
            for line in pipe:
                size += len(line)
                if size <= MAX_OUTPUT:
                    into.append(line)
        threads = [threading.Thread(target=feed, daemon=True),
                   threading.Thread(target=drain, args=(proc.stdout, out), daemon=True),
                   threading.Thread(target=drain, args=(proc.stderr, err), daemon=True)]
        for t in threads:
            t.start()
        deadline = time.monotonic() + timeout
        while proc.poll() is None:
            if cancel.wait(0.1):
                kill_tree(proc)
                raise ProviderCancelled("Durduruldu.")
            if time.monotonic() > deadline:
                kill_tree(proc)
                raise ProviderBusy(f"{self.label} {timeout:.0f} saniyede yanıt vermedi.")
        for t in threads:
            t.join(5)
        text, error, usage = "", "", (None, None)
        for raw in out:
            try:
                d = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                continue
            for kind, value in self.parse(d) if isinstance(d, dict) else ():
                if kind == "text":
                    text = str(value)
                elif kind == "error":
                    error = str(value)
                elif kind == "usage":
                    usage = value
        if error or proc.returncode or not text.strip():
            detail = error or b"".join(err).decode("utf-8", "replace").strip()[-600:] or "boş yanıt"
            raise (ProviderBusy if BUSY.search(detail) else ProviderError)(f"{self.label}: {detail}")
        return Completion(text, *usage)


class Agy(CliProvider):
    id, label = "agy", "Antigravity"
    status_args, login_args = ("login", "--status"), ("login",)

    def command(self, exe, model):
        # Sahibinin kararı: turbo, araç izni sorulmaz. FL'ye yazma yine yalnız doğrulanan öneriyle, Gateway'den.
        cmd = [exe, "--no-server", "--disable-slash-commands", "--dangerously-skip-permissions",
               "--input-format", "stream-json", "--output-format", "stream-json"]
        return cmd + (["--model", model] if model else []) + ["-p", ""]

    def listen(self, folder: Path, prompt: str, model: str, timeout: float, cancel: threading.Event) -> Completion:
        """`folder` içindeki mix.wav'ı dinletir."""
        exe = self.exe()
        if not exe:
            raise ProviderError(f"{self.label} bu bilgisayarda kurulu değil.")
        return self._run(self.command(exe, model), folder, prompt, timeout, cancel)

    def stdin(self, prompt):
        return json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False) + "\n"

    def parse(self, d):
        if d.get("event") == "result":
            r = d.get("result") or {}
            if r.get("status") != "SUCCESS":
                yield "error", r.get("error") or r.get("status") or "hata"
            yield "text", r.get("response") or ""
            u = r.get("usage") or {}
            yield "usage", (u.get("input_tokens"), u.get("output_tokens"))


class Codex(CliProvider):
    id, label = "codex", "Codex"
    status_args, login_args = ("login", "status"), ("login",)
    drop_env = ("OPENAI_API_KEY", "CODEX_API_KEY")

    def command(self, exe, model):
        cmd = [exe, "exec", "--json", "--skip-git-repo-check", "--ignore-user-config", "--ignore-rules",
               "--ephemeral", "--sandbox", "read-only", "-C", str(self.workdir())]
        for c in ("approval_policy='never'", "web_search='disabled'", "features.shell_tool=false",
                  "features.unified_exec=false"):
            cmd += ["-c", c]
        return cmd + (["-m", model] if model else []) + ["-"]

    def parse(self, d):
        item = d.get("item") or {}
        if d.get("type") == "item.completed" and item.get("type") == "agent_message":
            yield "text", item.get("text", "")
        elif d.get("type") == "turn.failed":
            yield "error", (d.get("error") or {}).get("message") or "tur başarısız"
        elif d.get("type") == "turn.completed":
            u = d.get("usage") or {}
            yield "usage", (u.get("input_tokens"), u.get("output_tokens"))


class Claude(CliProvider):
    id, label = "claude", "Claude Code"
    status_args, login_args = ("auth", "status"), ("auth", "login")
    drop_env = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")

    def command(self, exe, model):
        cmd = [exe, "-p", "--output-format", "stream-json", "--verbose", "--strict-mcp-config",
               "--setting-sources=", "--tools=", "--permission-mode=dontAsk", "--no-session-persistence",
               "--disable-slash-commands"]
        return cmd + ([f"--model={model}"] if model else [])

    def parse(self, d):
        if d.get("type") == "result":
            if d.get("is_error"):
                yield "error", d.get("result") or d.get("subtype") or "hata"
            else:
                yield "text", d.get("result") or ""
            u = d.get("usage") or {}
            cached = (u.get("cache_read_input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0)
            yield "usage", ((u.get("input_tokens") or 0) + cached, u.get("output_tokens"))


def cli_providers(home: Path) -> dict[str, CliProvider]:
    return {p.id: p for p in (Agy(home), Codex(home), Claude(home))}
