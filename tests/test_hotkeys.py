import asyncio
from voxalinux.hotkeys import TalkKeyStateMachine


def test_hold_to_talk_release():
    events = []
    t = [0.0]

    async def on_start():
        events.append("start")

    async def on_stop():
        events.append("stop")

    sm = TalkKeyStateMachine(
        hands_free=True,
        on_start=on_start,
        on_stop=on_stop,
        clock_ms=lambda: t[0],
    )

    async def run():
        assert await sm.press() == "started"
        t[0] = 600.0
        assert await sm.release() == "stopped"

    asyncio.run(run())
    assert events == ["start", "stop"]


def test_double_tap_hands_free_lock():
    events = []
    t = [1000.0]

    async def on_start():
        events.append("start")

    async def on_stop():
        events.append("stop")

    sm = TalkKeyStateMachine(
        hands_free=True,
        tap_threshold_ms=300,
        double_tap_ms=700,
        on_start=on_start,
        on_stop=on_stop,
        clock_ms=lambda: t[0],
    )

    async def run():
        # Tap 1
        assert await sm.press() == "started"
        t[0] += 100
        assert await sm.release() == "stopped"
        # Tap 2 within 700ms -> locks
        t[0] += 150
        assert await sm.press() == "started"
        t[0] += 100
        assert await sm.release() == "locked"
        assert sm.locked is True
        # Tap 3 -> stops locked recording
        t[0] += 2000
        assert await sm.press() == "stop_armed"
        t[0] += 80
        assert await sm.release() == "stopped_locked"
        assert sm.locked is False

    asyncio.run(run())
    assert events == ["start", "stop", "start", "stop"]
