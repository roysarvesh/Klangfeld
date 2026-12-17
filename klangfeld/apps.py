"""Cross-platform installed application discovery, voice-action intent parsing, and safe launching."""

from __future__ import annotations

import asyncio
import os
import re
import shlex
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

from .config import current_os

FIELD_CODES_RE = re.compile(r"\s*%[fFuUdDnNickvm]")

PROSE_PREFIXES = (
    "a ",
    "an ",
    "the ticket",
    "the door",
    "the window",
    "the box",
    "the file",
    "the conversation",
    "up ",
    "out ",
    "into ",
    "onto ",
    "with ",
    "for ",
)

WEB_SHORTCUTS: list[dict[str, Any]] = [
    {
        "id": "web.whatsapp",
        "name": "WhatsApp Web",
        "exec_cmd": ["https://web.whatsapp.com"],
        "aliases": ["whatsapp", "whatsapp web", "whats app"],
    },
    {
        "id": "web.gmail",
        "name": "Gmail",
        "exec_cmd": ["https://mail.google.com"],
        "aliases": ["gmail", "google mail"],
    },
    {
        "id": "web.calendar",
        "name": "Google Calendar",
        "exec_cmd": ["https://calendar.google.com"],
        "aliases": ["calendar", "google calendar"],
    },
    {
        "id": "web.spotify",
        "name": "Spotify Web",
        "exec_cmd": ["https://open.spotify.com"],
        "aliases": ["spotify", "spotify web"],
    },
    {
        "id": "web.slack",
        "name": "Slack Web",
        "exec_cmd": ["https://app.slack.com"],
        "aliases": ["slack", "slack web"],
    },
]


@dataclass
class InstalledApp:
    id: str
    name: str
    exec_cmd: list[str]
    kind: str = "desktop"  # "desktop" | "web" | "shortcut"
    aliases: list[str] = field(default_factory=list)
    source: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def _parse_desktop_file(path: Path) -> InstalledApp | None:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None

    in_entry = False
    kv: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            in_entry = line == "[Desktop Entry]"
            continue
        if not in_entry or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        if k not in kv:
            kv[k] = v.strip()

    if kv.get("Type", "Application") != "Application":
        return None
    if kv.get("NoDisplay", "").lower() == "true" or kv.get("Hidden", "").lower() == "true":
        return None

    name = kv.get("Name", "").strip()
    exec_raw = kv.get("Exec", "").strip()
    if not name or not exec_raw:
        return None

    cleaned_exec = FIELD_CODES_RE.sub("", exec_raw).strip()
    try:
        argv = shlex.split(cleaned_exec)
    except ValueError:
        argv = cleaned_exec.split()
    if not argv:
        return None

    desktop_id = path.stem
    aliases = {name.lower(), _norm(name), _norm(desktop_id)}
    for extra in (kv.get("GenericName", ""), kv.get("StartupWMClass", "")):
        if extra.strip():
            aliases.add(extra.strip().lower())
            aliases.add(_norm(extra))
    # Helpful short alias from desktop id e.g. com.whatsapp.WhatsApp -> whatsapp
    if "." in desktop_id:
        tail = desktop_id.rsplit(".", 1)[-1]
        if tail:
            aliases.add(_norm(tail))

    return InstalledApp(
        id=desktop_id,
        name=name,
        exec_cmd=argv,
        kind="desktop",
        aliases=sorted(a for a in aliases if a),
        source=str(path),
    )


class AppDiscovery:
    """Discovers installed desktop applications plus safe opt-in web app fallbacks."""

    def __init__(
        self,
        os_name: str | None = None,
        desktop_dirs: list[Path] | None = None,
        macos_dirs: list[Path] | None = None,
        windows_dirs: list[Path] | None = None,
        include_web_fallbacks: bool = True,
    ) -> None:
        self.os_name = os_name or current_os()
        self.desktop_dirs = desktop_dirs
        self.macos_dirs = macos_dirs
        self.windows_dirs = windows_dirs
        self.include_web_fallbacks = include_web_fallbacks

    def discover(self) -> list[InstalledApp]:
        apps: list[InstalledApp] = []
        seen_ids: set[str] = set()

        if self.os_name == "linux":
            dirs = self.desktop_dirs or [
                Path("/usr/share/applications"),
                Path("/usr/local/share/applications"),
                Path.home() / ".local" / "share" / "applications",
                Path("/var/lib/flatpak/exports/share/applications"),
                Path("/var/lib/snapd/desktop/applications"),
            ]
            for d in dirs:
                if not d.exists() or not d.is_dir():
                    continue
                for entry in sorted(d.glob("*.desktop")):
                    app = _parse_desktop_file(entry)
                    if app and app.id not in seen_ids:
                        seen_ids.add(app.id)
                        apps.append(app)

        elif self.os_name == "macos":
            dirs = self.macos_dirs or [Path("/Applications"), Path.home() / "Applications"]
            for d in dirs:
                if not d.exists() or not d.is_dir():
                    continue
                for entry in sorted(d.glob("*.app")):
                    name = entry.stem
                    app_id = f"macos.{_norm(name).replace(' ', '-')}"
                    if app_id not in seen_ids:
                        seen_ids.add(app_id)
                        apps.append(
                            InstalledApp(
                                id=app_id,
                                name=name,
                                exec_cmd=[str(entry)],
                                kind="desktop",
                                aliases=[name.lower(), _norm(name)],
                                source=str(entry),
                            )
                        )

        elif self.os_name == "windows":
            dirs = self.windows_dirs or [
                Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
                Path(os.environ.get("ProgramData", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
            ]
            for d in dirs:
                if not str(d) or not d.exists() or not d.is_dir():
                    continue
                for entry in sorted(d.rglob("*.lnk")):
                    name = entry.stem
                    app_id = f"win.{_norm(name).replace(' ', '-')}"
                    if app_id not in seen_ids:
                        seen_ids.add(app_id)
                        apps.append(
                            InstalledApp(
                                id=app_id,
                                name=name,
                                exec_cmd=[str(entry)],
                                kind="shortcut",
                                aliases=[name.lower(), _norm(name)],
                                source=str(entry),
                            )
                        )

        if self.include_web_fallbacks:
            existing_names = {_norm(a.name) for a in apps}
            for a in apps:
                existing_names.update(_norm(al) for al in a.aliases)

            for w in WEB_SHORTCUTS:
                primary_alias = _norm(w["aliases"][0])
                if primary_alias in existing_names:
                    continue
                apps.append(
                    InstalledApp(
                        id=w["id"],
                        name=w["name"],
                        exec_cmd=list(w["exec_cmd"]),
                        kind="web",
                        aliases=list(w["aliases"]),
                        source="curated-web",
                    )
                )

        return apps


def parse_app_intent(text: str, wake_word: str = "Klangfeld") -> str | None:
    """
    Parse natural voice app-launch intents like 'open WhatsApp' or 'Hey Klangfeld, launch Firefox'.
    Rejects ordinary prose like 'we should open a ticket' or 'open a window'.
    """
    s = text.strip()
    if not s:
        return None
    safe_wake = re.sub(r"[^\w]", "", wake_word) or "Klangfeld"
    wake_re = re.compile(rf"^(?:hey|ok|okay)[,]?\s+(?:{safe_wake}|voxa)[,.!]?\s*", re.IGNORECASE)
    wake_prefixed = bool(wake_re.match(s))
    body = wake_re.sub("", s, count=1).strip()

    m = re.match(
        r"^(?:please\s+|can you\s+)?(?:open|launch|start|switch to)\s+(.+?)[.!?]*$",
        body,
        flags=re.IGNORECASE,
    )
    if not m:
        return None

    target = m.group(1).strip()
    if not target:
        return None
    words = target.split()
    if len(words) > 5:
        return None

    low = target.lower()
    if not wake_prefixed and any(low.startswith(p) for p in PROSE_PREFIXES):
        return None
    if wake_prefixed and (low.startswith("a ") or low.startswith("an ")):
        return None
    return target


def match_app(query: str, apps: list[InstalledApp]) -> InstalledApp | None:
    """Match a spoken app name against discovered InstalledApp entries."""
    q = _norm(query)
    if not q:
        return None

    # 1. Exact match on id, name, or alias (prefer desktop over web)
    exact_matches: list[InstalledApp] = []
    for app in apps:
        candidates = {_norm(app.id), _norm(app.name), *(_norm(a) for a in app.aliases)}
        if q in candidates:
            exact_matches.append(app)
    if exact_matches:
        exact_matches.sort(key=lambda a: 0 if a.kind != "web" else 1)
        return exact_matches[0]

    # 2. Prefix match
    prefix_matches: list[InstalledApp] = []
    for app in apps:
        candidates = [_norm(app.name), *(_norm(a) for a in app.aliases)]
        if any(c.startswith(q) for c in candidates if c):
            prefix_matches.append(app)
    if prefix_matches:
        prefix_matches.sort(key=lambda a: 0 if a.kind != "web" else 1)
        return prefix_matches[0]

    # 3. Word/substring match
    sub_matches: list[InstalledApp] = []
    for app in apps:
        candidates = [_norm(app.name), *(_norm(a) for a in app.aliases)]
        if any(q in c for c in candidates if c):
            sub_matches.append(app)
    if sub_matches:
        sub_matches.sort(key=lambda a: 0 if a.kind != "web" else 1)
        return sub_matches[0]

    return None


async def _default_spawn_runner(argv: list[str]) -> tuple[bool, str]:
    proc = await asyncio.create_subprocess_exec(
        *argv,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
        start_new_session=True,
    )
    return True, f"launched pid={proc.pid}"


def build_launch_argv(app: InstalledApp, os_name: str | None = None) -> list[str]:
    o = os_name or current_os()
    if app.kind == "web":
        url = app.exec_cmd[0]
        if o == "macos":
            return ["open", url]
        if o == "windows":
            return ["cmd", "/c", "start", "", url]
        return ["xdg-open", url]

    if o == "macos":
        target = app.exec_cmd[0] if app.exec_cmd else app.name
        return ["open", "-a", target]
    if o == "windows":
        target = app.exec_cmd[0] if app.exec_cmd else app.name
        return ["cmd", "/c", "start", "", target]
    if app.exec_cmd:
        return list(app.exec_cmd)
    if shutil.which("gtk-launch"):
        return ["gtk-launch", app.id]
    return [app.id]


async def launch_app(
    app: InstalledApp,
    os_name: str | None = None,
    runner: Callable[[list[str]], Awaitable[tuple[bool, str]]] | None = None,
) -> tuple[bool, str]:
    """Launch an approved app safely via argv subprocess execution (never shell=True)."""
    argv = build_launch_argv(app, os_name=os_name)
    run = runner or _default_spawn_runner
    try:
        return await run(argv)
    except Exception as exc:
        return False, str(exc)
