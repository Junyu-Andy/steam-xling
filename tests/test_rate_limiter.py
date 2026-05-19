from __future__ import annotations

from steam_xling.scrape.rate_limiter import TokenBucket


def test_budget_under_limit_no_sleep() -> None:
    sleeps: list[float] = []
    clock = [0.0]
    bucket = TokenBucket(
        budget=3,
        window_seconds=10,
        clock=lambda: clock[0],
        sleep=lambda s: sleeps.append(s),
    )
    for _ in range(3):
        bucket.acquire()
    assert sleeps == []


def test_blocks_when_budget_exhausted() -> None:
    sleeps: list[float] = []
    clock = [0.0]

    def fake_sleep(s: float) -> None:
        sleeps.append(s)
        clock[0] += s

    bucket = TokenBucket(
        budget=2,
        window_seconds=10,
        clock=lambda: clock[0],
        sleep=fake_sleep,
    )
    bucket.acquire()
    bucket.acquire()
    bucket.acquire()  # third call must sleep ~10s for oldest call to age out
    assert sleeps and sleeps[0] >= 9.9


def test_rolling_window_releases_slots() -> None:
    sleeps: list[float] = []
    clock = [0.0]

    def fake_sleep(s: float) -> None:
        sleeps.append(s)
        clock[0] += s

    bucket = TokenBucket(
        budget=2,
        window_seconds=10,
        clock=lambda: clock[0],
        sleep=fake_sleep,
    )
    bucket.acquire()  # t=0
    clock[0] = 5.0
    bucket.acquire()  # t=5
    clock[0] = 11.0
    # First call (t=0) is now out of window; should not sleep.
    bucket.acquire()
    assert sleeps == []
