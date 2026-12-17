import datetime
from voxalinux.processor import (
    apply_dictionary,
    apply_snippets,
    basic_cleanup,
    detect_command_mode,
    expand_macro_template,
    extract_voice_commands,
    fix_tokens,
)


def test_dictionary_and_voice_commands():
    s = "claude code new line sounds good press enter"
    s, enter = extract_voice_commands(s)
    assert enter is True
    s = apply_dictionary(s, [{"from": "claude code", "to": "Claude Code"}])
    assert fix_tokens(s) == "Claude Code\nSounds good"


def test_dynamic_macros():
    now = datetime.datetime(2026, 12, 17, 7, 30)
    out = expand_macro_template("Date: {{date}} {{time}} Clip: {{clipboard}}", clipboard_text="abc", now=now)
    assert out == "Date: 2026-12-17 07:30 Clip: abc"

    text, enter = apply_snippets(
        "insert my signoff",
        [{"trigger": "my signoff", "text": "Best, {{date}}", "press_enter": True}],
    )
    assert "Best, " in text
    assert enter is True


def test_basic_cleanup_and_backtrack():
    assert basic_cleanup("um uh send it tomorrow") == "Send it tomorrow."
    assert basic_cleanup("coffee at 2, actually 3") == "Coffee at 3."


def test_command_mode_detection():
    assert detect_command_mode("Hey Voxa, make this formal", "Voxa") == "make this formal"
    assert detect_command_mode("Okay Voxa summarize this", "Voxa") == "summarize this"
    assert detect_command_mode("just normal dictation", "Voxa") is None
