"""Client-side pacing for rate-limited embedding APIs.

Gemini's free tier caps embeddings at 30,000 input tokens per minute per project (and a request
count per minute). Waiting *before* a request that would exceed the cap is much better than
sending it and backing off after a 429: no wasted request, and progress can say exactly why it's
waiting.
"""

import asyncio
import math
import time
from collections import deque
from collections.abc import Callable, Sequence

# Code tokenizes densely: TSX measured ~2.96 chars/token with Gemini's tokenizer. Underestimating
# means 429s, so assume slightly fewer characters per token than measured.
CHARS_PER_TOKEN = 2.8


def estimate_tokens(text: str) -> int:
    return max(1, math.ceil(len(text) / CHARS_PER_TOKEN))


def batch_by_tokens[T](
    items: Sequence[T], text_of: Callable[[T], str], *, max_tokens: int, max_items: int
) -> list[list[T]]:
    """Split items into batches of at most `max_items` and (estimated) `max_tokens` each.

    An item bigger than `max_tokens` on its own gets a batch to itself.
    """
    batches: list[list[T]] = []
    current: list[T] = []
    used = 0
    for item in items:
        cost = estimate_tokens(text_of(item))
        if current and (used + cost > max_tokens or len(current) >= max_items):
            batches.append(current)
            current, used = [], 0
        current.append(item)
        used += cost
    if current:
        batches.append(current)
    return batches


class SlidingWindowLimiter:
    """Allows at most `max_tokens` and `max_requests` within any `window_s` seconds.

    Shared by every indexing job in the process, because the provider's quota is per project.
    """

    def __init__(
        self,
        max_tokens: int,
        max_requests: int,
        *,
        window_s: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_tokens <= 0 or max_requests <= 0:
            raise ValueError("limits must be positive")
        self.max_tokens = max_tokens
        self.max_requests = max_requests
        self.window_s = window_s
        self._clock = clock
        self._events: deque[tuple[float, int]] = deque()
        self._blocked_until = 0.0
        self._lock = asyncio.Lock()

    def _prune(self, now: float) -> None:
        while self._events and self._events[0][0] <= now - self.window_s:
            self._events.popleft()

    def wait_time(self, tokens: int) -> float:
        """Seconds until a request costing `tokens` fits in the window (0 if it fits now)."""
        now = self._clock()
        self._prune(now)
        tokens = min(tokens, self.max_tokens)  # an oversized request waits for an empty window
        wait = max(0.0, self._blocked_until - now)

        used = sum(t for _, t in self._events)
        count = len(self._events)
        for ts, t in self._events:
            if used + tokens <= self.max_tokens and count + 1 <= self.max_requests:
                break
            used -= t
            count -= 1
            wait = max(wait, ts + self.window_s - now)
        return wait

    def record(self, tokens: int) -> None:
        self._events.append((self._clock(), min(tokens, self.max_tokens)))

    def block_for(self, seconds: float) -> None:
        """After a 429, hold every request for at least `seconds`."""
        self._blocked_until = max(self._blocked_until, self._clock() + seconds)

    async def acquire(self, tokens: int, on_wait: Callable[[float], None] | None = None) -> None:
        """Wait until `tokens` fit, then record them. Calls `on_wait(seconds)` before sleeping."""
        async with self._lock:
            while (wait := self.wait_time(tokens)) > 0:
                if on_wait is not None:
                    on_wait(wait)
                await asyncio.sleep(wait)
            self.record(tokens)
