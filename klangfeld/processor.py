"""Text processing pipeline: dictionary, dynamic macros, voice commands, backtrack, profiles, Command Mode."""

from __future__ import annotations

import datetime
import os
import re
import subprocess
from dataclasses import dataclass
from typing import Any

from .config import KlangfeldConfig
from .platform.base import FocusedApp

FILLERS_RE = re.compile(
    r"\b(um+|uh+|erm|uhm|you know|i mean|sort of|kind of)\b[,.]?\s*",
    re.IGNORECASE,
)


@dataclass
class EffectiveProfile:
    profile_name: str
    mode: str
    auto_paste: bool
    paste_shortcut: str
    ai_clean: bool
    matched_app: str


def resolve_profile(cfg: KlangfeldConfig, focused: FocusedApp) -> EffectiveProfile:
    if cfg.app_profiles_enabled and (focused.app_id or focused.title):
        target = f"{focused.app_id} {focused.title}".strip()
        for prof in cfg.profiles:
            pattern = prof.get("match_app", "")
            if not pattern:
                continue
            try:
                if re.search(pattern, target):
                    return EffectiveProfile(
                        profile_name=str(prof.get("name", "Matched")),
                        mode=str(prof.get("mode", cfg.mode)),
                        auto_paste=bool(prof.get("auto_paste", cfg.auto_paste)),
                        paste_shortcut=str(prof.get("paste_shortcut", "auto")),
                        ai_clean=bool(prof.get("ai_clean", cfg.ai_clean)),
                        matched_app=focused.app_id or focused.title,
                    )
            except re.error:
                continue
    return EffectiveProfile(
        profile_name="Default",
        mode=cfg.mode,
        auto_paste=cfg.auto_paste,
        paste_shortcut="auto",
        ai_clean=cfg.ai_clean,
        matched_app=focused.app_id or "",
    )


def word_count(s: str) -> int:
    return len(re.findall(r"\S+", s.strip()))


def apply_dictionary(text: str, dictionary: list[dict[str, str]]) -> str:
    out = text
    for entry in dictionary:
        src = (entry.get("from") or "").strip()
        dst = entry.get("to") or ""
        if not src:
            continue
        out = re.sub(r"\b" + re.escape(src) + r"\b", lambda _: dst, out, flags=re.IGNORECASE)
    return out


def expand_macro_template(
    template: str,
    clipboard_text: str = "",
    allow_shell: bool = False,
    now: datetime.datetime | None = None,
) -> str:
    dt = now or datetime.datetime.now()
    out = template.replace("{{date}}", dt.strftime("%Y-%m-%d"))
    out = out.replace("{{time}}", dt.strftime("%H:%M"))
    out = out.replace("{{datetime}}", dt.strftime("%Y-%m-%d %H:%M"))
    out = out.replace("{{clipboard}}", clipboard_text)
    out = re.sub(r"\{\{env:([^}]+)\}\}", lambda m: os.environ.get(m.group(1).strip(), ""), out)
    if allow_shell:
        def _shell_sub(m: re.Match[str]) -> str:
            try:
                r = subprocess.run(m.group(1).strip(), shell=True, capture_output=True, text=True, timeout=3, check=False)
                return r.stdout.strip()
            except Exception:
                return ""
        out = re.sub(r"\{\{shell:([^}]+)\}\}", _shell_sub, out)
    return out


def apply_snippets(
    text: str,
    snippets: list[dict[str, Any]],
    clipboard_text: str = "",
    allow_shell: bool = False,
) -> tuple[str, bool]:
    out = text
    press_enter = False
    for snip in snippets:
        trig = (snip.get("trigger") or "").strip()
        if not trig:
            continue
        pattern = re.compile(r"\b" + re.escape(trig) + r"\b[.!]?", re.IGNORECASE)
        if pattern.search(out):
            expanded = expand_macro_template(str(snip.get("text") or ""), clipboard_text=clipboard_text, allow_shell=allow_shell)
            out = pattern.sub(lambda _: expanded, out)
            if snip.get("press_enter"):
                press_enter = True
    return out, press_enter


def extract_voice_commands(text: str) -> tuple[str, bool]:
    enter = False
    def _on_enter(_m: re.Match[str]) -> str:
        nonlocal enter
        enter = True
        return ""
    s = re.sub(r"[\s,.]*\b(press|hit)\s+enter\b[\s.!]*$", _on_enter, text, flags=re.IGNORECASE)
    s = re.sub(r"[\s,.]*\bnew\s+paragraph\b[\s,.]*", " [[NP]] ", s, flags=re.IGNORECASE)
    s = re.sub(r"[\s,.]*\b(new\s+line|next\s+line)\b[\s,.]*", " [[NL]] ", s, flags=re.IGNORECASE)
    return s.strip(), enter


def fix_tokens(text: str) -> str:
    s = re.sub(r"\s*\[\[NP\]\]\s*", "\n\n", text)
    s = re.sub(r"\s*\[\[NL\]\]\s*", "\n", s)
    s = re.sub(r"(\n)([a-z])", lambda m: m.group(1) + m.group(2).upper(), s)
    return s.strip()


def basic_cleanup(text: str) -> str:
    s = FILLERS_RE.sub("", text)
    s = re.sub(r"\b\d+(?:\.\d+)?\s*,?\s*\b(?:actually|no wait|i mean|scratch that)\b\s+", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+([,.!?])", r"\1", s)
    s = re.sub(r"\s{2,}", " ", s).strip()
    if not s:
        return s
    s = s[0].upper() + s[1:]
    if s[-1] not in ".!?":
        s += "."
    return s


def detect_command_mode(raw_text: str, wake_word: str = "Klangfeld") -> str | None:
    safe_wake = re.sub(r"[^\w]", "", wake_word) or "Klangfeld"
    pattern = re.compile(rf"^\s*(?:hey|ok|okay)[,]?\s+(?:{safe_wake}|voxa)[,.!]?\s*(.+)$", re.IGNORECASE | re.DOTALL)
    m = pattern.match(raw_text.strip())
    return m.group(1).strip() if m else None
