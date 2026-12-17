"""Text processing pipeline: dictionary, dynamic macros/snippets, voice commands, backtrack, styles, Command Mode."""

from __future__ import annotations

import datetime
import os
import re
import subprocess
from dataclasses import dataclass
from typing import Any, Callable

from .config import DEFAULT_STYLES, VoxaConfig

FILLERS_RE = re.compile(
    r"\b(um+|uh+|erm|uhm|you know|i mean|sort of|kind of)\b[,.]?\s*",
    re.IGNORECASE,
)

NEED_AI_RE = re.compile(
    r"\b(actually|i mean|no wait|scratch that|rather)\b|\b(one|first)\b.*\b(two|second)\b",
    re.IGNORECASE,
)

SMART_INSTRUCTIONS = (
    'Also: if the speaker corrects themselves ("actually", "I mean", "no wait", "scratch that"), '
    "keep only the corrected version. If they list things with number or sequence words "
    '("one … two …", "first … second …"), format them as a numbered list with one item per line. '
    "Keep the tokens [[NL]] and [[NP]] exactly as written."
)


@dataclass
class ProcessedText:
    text: str
    press_enter: bool = False
    is_command_mode: bool = False
    command_instruction: str = ""
    used_ai: bool = False


def word_count(s: str) -> int:
    return len(re.findall(r"\S+", s.strip()))


def apply_dictionary(text: str, dictionary: list[dict[str, str]]) -> str:
    out = text
    for entry in dictionary:
        src = (entry.get("from") or "").strip()
        dst = entry.get("to") or ""
        if not src:
            continue
        pattern = re.compile(r"\b" + re.escape(src) + r"\b", re.IGNORECASE)
        out = pattern.sub(lambda _: dst, out)
    return out


def expand_macro_template(
    template: str,
    clipboard_text: str = "",
    allow_shell: bool = False,
    now: datetime.datetime | None = None,
) -> str:
    """
    Expand dynamic snippet/macro placeholders:
    - {{date}} -> YYYY-MM-DD
    - {{time}} -> HH:MM
    - {{datetime}} -> YYYY-MM-DD HH:MM
    - {{clipboard}} -> current clipboard text
    - {{env:VAR}} -> environment variable VAR
    - {{shell:CMD}} -> stdout of CMD (only if allow_shell=True)
    """
    dt = now or datetime.datetime.now()
    out = template.replace("{{date}}", dt.strftime("%Y-%m-%d"))
    out = out.replace("{{time}}", dt.strftime("%H:%M"))
    out = out.replace("{{datetime}}", dt.strftime("%Y-%m-%d %H:%M"))
    out = out.replace("{{clipboard}}", clipboard_text)

    def _env_sub(m: re.Match[str]) -> str:
        return os.environ.get(m.group(1).strip(), "")

    out = re.sub(r"\{\{env:([^}]+)\}\}", _env_sub, out)

    if allow_shell:
        def _shell_sub(m: re.Match[str]) -> str:
            cmd = m.group(1).strip()
            try:
                r = subprocess.run(
                    cmd,
                    shell=True,
                    capture_output=True,
                    text=True,
                    timeout=3,
                    check=False,
                )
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
    """Apply static and dynamic macro snippets. Returns (expanded_text, press_enter)."""
    out = text
    press_enter = False
    for snip in snippets:
        trig = (snip.get("trigger") or "").strip()
        if not trig:
            continue
        pattern = re.compile(r"\b" + re.escape(trig) + r"\b[.!]?", re.IGNORECASE)
        if pattern.search(out):
            expanded = expand_macro_template(
                str(snip.get("text") or ""),
                clipboard_text=clipboard_text,
                allow_shell=allow_shell,
            )
            out = pattern.sub(lambda _: expanded, out)
            if snip.get("press_enter"):
                press_enter = True
    return out, press_enter


def extract_voice_commands(text: str) -> tuple[str, bool]:
    """Port Voxa's voice commands: trailing 'press/hit enter', 'new line', 'new paragraph'."""
    enter = False
    s = text

    def _on_enter(_m: re.Match[str]) -> str:
        nonlocal enter
        enter = True
        return ""

    s = re.sub(r"[\s,.]*\b(press|hit)\s+enter\b[\s.!]*$", _on_enter, s, flags=re.IGNORECASE)
    s = re.sub(r"[\s,.]*\bnew\s+paragraph\b[\s,.]*", " [[NP]] ", s, flags=re.IGNORECASE)
    s = re.sub(r"[\s,.]*\b(new\s+line|next\s+line)\b[\s,.]*", " [[NL]] ", s, flags=re.IGNORECASE)
    return s.strip(), enter


def fix_tokens(text: str) -> str:
    s = re.sub(r"\s*\[\[NP\]\]\s*", "\n\n", text)
    s = re.sub(r"\s*\[\[NL\]\]\s*", "\n", s)
    s = re.sub(r"(\n)([a-z])", lambda m: m.group(1) + m.group(2).upper(), s)
    return s.strip()


def basic_cleanup(text: str) -> str:
    """Deterministic local cleanup: filler removal, backtrack heuristic, spacing, capitalization."""
    s = FILLERS_RE.sub("", text)
    # Deterministic backtrack heuristic: "<clause>, actually <correction>"
    s = re.sub(
        r"\b\d+(?:\.\d+)?\s*,?\s*\b(?:actually|no wait|i mean|scratch that)\b\s+",
        "",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(r"\s+([,.!?])", r"\1", s)
    s = re.sub(r"\s{2,}", " ", s).strip()
    if not s:
        return s
    s = s[0].upper() + s[1:]
    if s[-1] not in ".!?":
        s += "."
    return s


def detect_command_mode(raw_text: str, wake_word: str = "Voxa") -> str | None:
    """If transcript begins with 'Hey/OK <wake_word>, <instruction>', return instruction."""
    safe_wake = re.sub(r"[^\w]", "", wake_word) or "Voxa"
    pattern = re.compile(
        rf"^\s*(?:hey|ok|okay)[,]?\s+{safe_wake}[,.!]?\s*(.+)$",
        re.IGNORECASE | re.DOTALL,
    )
    m = pattern.match(raw_text.strip())
    return m.group(1).strip() if m else None


def build_cleanup_prompt(cfg: VoxaConfig, text: str, mode: str) -> str:
    instr = cfg.custom_style if mode == "custom" else DEFAULT_STYLES.get(mode, DEFAULT_STYLES["clean"])
    terms = ", ".join(d.get("to", "") for d in cfg.dictionary if d.get("to")) or "(none)"
    return (
        f"{instr}\n"
        f"Spell these terms exactly: {terms}.\n"
        f"Keep any URLs or snippet text exactly as written. {SMART_INSTRUCTIONS}\n"
        f"Return ONLY the final text with no preamble, quotes or explanation.\n"
        f'Dictated text:\n"""{text}"""'
    )


def build_command_mode_prompt(instruction: str, selection: str = "") -> str:
    if selection:
        return (
            "You are a writing assistant inside a dictation app. Apply this spoken instruction "
            "to the selected text and return ONLY the rewritten text, nothing else.\n"
            f"Instruction: {instruction}\n"
            f'Selected text:\n"""{selection}"""'
        )
    return (
        "You are a writing assistant inside a dictation app. Do what this spoken instruction asks "
        "and return ONLY the text to insert at the cursor, nothing else (no preamble, no quotes).\n"
        f"Instruction: {instruction}"
    )
