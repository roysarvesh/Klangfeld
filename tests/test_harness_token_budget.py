from klangfeld.config import KlangfeldConfig
from klangfeld.harness import TokenEfficientHarness, estimate_tokens


def test_llm_bypass_routing_saves_tokens():
    h = TokenEfficientHarness()
    assert h.should_bypass_llm("send it now", mode="clean", ai_clean=True, bypass_max_words=7) is True
    assert h.should_bypass_llm("send it at 2 actually 3", mode="clean", ai_clean=True, bypass_max_words=7) is False
    assert h.should_bypass_llm("hello world", mode="raw", ai_clean=True) is True
    h.record_bypass("send it now")
    assert h.telemetry.llm_bypassed == 1
    assert h.telemetry.tokens_saved_est > 100


def test_prefix_cache_and_token_budget_enforcement():
    cfg = KlangfeldConfig(max_prompt_tokens=160, max_selection_chars=200)
    h = TokenEfficientHarness()

    long_dictation = "word " * 500
    m1 = h.build_cleanup_messages(cfg, long_dictation, mode="email")
    m2 = h.build_cleanup_messages(cfg, "another short dictation", mode="email")

    assert h.telemetry.cache_misses == 1
    assert h.telemetry.cache_hits == 1
    total_tokens = estimate_tokens(m1[0]["content"]) + estimate_tokens(m1[1]["content"])
    assert total_tokens <= cfg.max_prompt_tokens + 4  # allow rounding margin

    cmd_msgs = h.build_command_messages("summarize", selection="x" * 1000, max_selection_chars=cfg.max_selection_chars)
    assert len(cmd_msgs[1]["content"]) < 260
