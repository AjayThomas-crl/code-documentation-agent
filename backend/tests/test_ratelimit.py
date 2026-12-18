import asyncio
import time

import pytest

from app.retrieval.ratelimit import (
    SlidingWindowLimiter,
    batch_by_tokens,
    estimate_tokens,
)


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_estimate_tokens_is_conservative_for_code() -> None:
    # Gemini counted 37,652 tokens for 111,507 characters of TSX (2.96 chars/token).
    assert estimate_tokens("x" * 111_507) >= 37_652
    assert estimate_tokens("") == 1


def test_batches_respect_token_and_item_limits() -> None:
    texts = ["a" * 28] * 10  # 10 tokens each

    batches = batch_by_tokens(texts, lambda t: t, max_tokens=35, max_items=100)
    assert [len(b) for b in batches] == [3, 3, 3, 1]

    batches = batch_by_tokens(texts, lambda t: t, max_tokens=1000, max_items=4)
    assert [len(b) for b in batches] == [4, 4, 2]


def test_oversized_item_gets_its_own_batch() -> None:
    texts = ["small", "x" * 10_000, "small"]

    batches = batch_by_tokens(texts, lambda t: t, max_tokens=100, max_items=100)

    assert batches == [["small"], ["x" * 10_000], ["small"]]
    assert batch_by_tokens([], lambda t: t, max_tokens=10, max_items=10) == []


def test_limiter_token_budget() -> None:
    clock = FakeClock()
    lim = SlidingWindowLimiter(max_tokens=100, max_requests=50, clock=clock)

    assert lim.wait_time(60) == 0
    lim.record(60)
    clock.now += 10
    assert lim.wait_time(40) == 0
    lim.record(40)
    # Window is full; the first 60 tokens free up 60s after they were sent (50s from now).
    assert lim.wait_time(10) == pytest.approx(50)
    clock.now += 50
    assert lim.wait_time(10) == 0


def test_limiter_waits_for_enough_tokens_to_expire() -> None:
    clock = FakeClock()
    lim = SlidingWindowLimiter(max_tokens=100, max_requests=50, clock=clock)
    lim.record(30)
    clock.now += 5
    lim.record(30)
    clock.now += 5
    lim.record(40)

    # Needs 50 tokens: the first two records (60 tokens) must expire, the second at t+5+60.
    assert lim.wait_time(50) == pytest.approx(55)


def test_limiter_request_budget() -> None:
    clock = FakeClock()
    lim = SlidingWindowLimiter(max_tokens=10_000, max_requests=2, clock=clock)
    lim.record(1)
    lim.record(1)

    assert lim.wait_time(1) == pytest.approx(60)


def test_limiter_caps_oversized_requests_to_an_empty_window() -> None:
    clock = FakeClock()
    lim = SlidingWindowLimiter(max_tokens=100, max_requests=50, clock=clock)

    assert lim.wait_time(500) == 0  # fits once the window is empty
    lim.record(500)
    assert lim.wait_time(1) == pytest.approx(60)


def test_limiter_block_for_after_429() -> None:
    clock = FakeClock()
    lim = SlidingWindowLimiter(max_tokens=100, max_requests=50, clock=clock)

    lim.block_for(30)

    assert lim.wait_time(1) == pytest.approx(30)
    clock.now += 31
    assert lim.wait_time(1) == 0


def test_limiter_rejects_bad_limits() -> None:
    with pytest.raises(ValueError):
        SlidingWindowLimiter(max_tokens=0, max_requests=1)


def test_acquire_paces_requests_in_real_time() -> None:
    lim = SlidingWindowLimiter(max_tokens=10, max_requests=100, window_s=0.2)
    waits: list[float] = []

    async def run() -> float:
        start = time.monotonic()
        for _ in range(3):
            await lim.acquire(10, on_wait=waits.append)
        return time.monotonic() - start

    elapsed = asyncio.run(run())

    assert len(waits) == 2  # 2nd and 3rd requests each waited for the window to clear
    assert elapsed >= 0.35
