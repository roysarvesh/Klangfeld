"""Token-efficient AI harnessing: LLM bypass routing, compact prompt compilation, prefix caching, and bounded context."""

from __future__ import annotations

import hashlib
import math
import re
from collections import OrderedDict
from dataclasses import asdict, dataclass
from typing import Any

from .config import DEFAULT_STYLES, KlangfeldConfig

NEED_AI_RE = re.compile(
    r"\b(actually|i mean|no wait|scratch that|rather)\b|\b(one|first)\b.*\b(two|second)\b",
    re.IGNORECASE,
)


def estimate_tokens(text: str) -> int:
    """Fast deterministic token estimator (~4 chars/token)."""
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 4))


def truncate_to_token_budget(text: str, max_tokens: int) -> str:
    if max_tokens <= 0:
        return ""
    max_chars = max_tokens * 4
    if len(text) <= max_chars:
        return text
    return text[: max(0, max_chars - 3)].rstrip() + "..."


@dataclass
class HarnessTelemetry:
    llm_calls: int = 0
    llm_bypassed: int = 0
    cache_hits: int = 0
    cache_misses: int = 0
    tokens_saved_est: int = 0

    def to_dict(self) -> dict[str, int]:
        return asdict(self)


class PromptPrefixCache:
    """Bounded LRU cache for repeated style + dictionary system prefixes."""

    def __init__(self, max_entries: int = 32) -> None:
        self.max_entries = max_entries
        self._cache: OrderedDict[str, str] = OrderedDict()

    def get_or_build(self, key: str, builder: Any) -> tuple[str, bool]:
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key], True
        val = builder()
        self._cache[key] = val
        if len(self._cache) > self.max_entries:
            self._cache.popitem(last=False)
        return val, False


class TokenEfficientHarness:
    """
    Routes dictations around LLM cleanup when deterministic cleanup suffices,
    compresses style/dictionary instructions, caches repeated prefixes, and enforces
    strict token budgets.
    """

    def __init__(self) -> None:
        self.cache = PromptPrefixCache(max_entries=32)
        self.telemetry = HarnessTelemetry()

    def should_bypass_llm(
        self,
        text: str,
        mode: str,
        ai_clean: bool,
        bypass_max_words: int = 7,
    ) -> bool:
        if mode == "raw" or not ai_clean:
            return True
        words = len(re.findall(r"\S+", text.strip()))
        if mode == "clean" and words < bypass_max_words and not NEED_AI_RE.search(text):
            return True
        return False

    def record_bypass(self, text: str) -> None:
        self.telemetry.llm_bypassed += 1
        # Typical full cleanup prompt + response would cost ~140 tokens + text tokens
        self.telemetry.tokens_saved_est += 140 + estimate_tokens(text)

    def build_cleanup_messages(
        self,
        cfg: KlangfeldConfig,
        text: str,
        mode: str,
    ) -> list[dict[str, str]]:
        style_rule = (
            cfg.custom_style if mode == "custom"
            else DEFAULT_STYLES.get(mode, DEFAULT_STYLES["clean"])
        )
        terms = [d.get("to", "").strip() for d in cfg.dictionary if d.get("to")]
        terms_str = ",".join(terms[:25])
        raw_key = f"{mode}|{style_rule}|{terms_str}"
        cache_key = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:16]

        def _compile_prefix() -> str:
            parts = [
                f"Style:{style_rule}",
                "Rules:keep correction on 'actually/no wait/scratch that'; numbered list for 'one..two'; preserve [[NL]],[[NP]],URLs; output ONLY final text.",
            ]
            if terms_str:
                parts.append(f"Terms:{terms_str}")
            prefix = " ".join(parts)
            return truncate_to_token_budget(prefix, max(80, cfg.max_prompt_tokens // 2))

        sys_prompt, hit = self.cache.get_or_build(cache_key, _compile_prefix)
        if hit:
            self.telemetry.cache_hits += 1
        else:
            self.telemetry.cache_misses += 1

        sys_tokens = estimate_tokens(sys_prompt)
        user_budget = max(40, cfg.max_prompt_tokens - sys_tokens)
        bounded_text = truncate_to_token_budget(text, user_budget)
        self.telemetry.llm_calls += 1

        return [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": bounded_text},
        ]

    def build_command_messages(
        self,
        instruction: str,
        selection: str = "",
        max_selection_chars: int = 2400,
    ) -> list[dict[str, str]]:
        self.telemetry.llm_calls += 1
        if selection:
            bounded_sel = selection[:max_selection_chars]
            return [
                {
                    "role": "system",
                    "content": "Apply spoken instruction to selection. Return ONLY rewritten text.",
                },
                {
                    "role": "user",
                    "content": f"Instruction: {instruction}\nSelection:\n{bounded_sel}",
                },
            ]
        return [
            {
                "role": "system",
                "content": "Execute spoken writing instruction. Return ONLY text to insert.",
            },
            {"role": "user", "content": instruction},
        ]
