import time
from collections import defaultdict, deque


class SlidingWindowLimiter:
    """In-memory limiter: at most `limit` hits per `window_s` seconds per key.

    Fine for ONE process (our free-tier demo). With several instances you would move
    the counters to Redis, otherwise each instance enforces its own limit.
    """

    def __init__(self, limit: int, window_s: float, clock=time.monotonic):
        self.limit, self.window_s, self.clock = limit, window_s, clock
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str = "*") -> bool:
        now = self.clock()
        hits = self._hits[key]
        while hits and now - hits[0] >= self.window_s:
            hits.popleft()
        if len(hits) >= self.limit:
            return False
        hits.append(now)
        return True

    def retry_after(self, key: str = "*") -> int:
        hits = self._hits[key]
        return max(1, int(self.window_s - (self.clock() - hits[0]))) if hits else 1


def client_ip(request) -> str:
    """Behind a proxy the real client is the first X-Forwarded-For hop. That header is
    spoofable when NOT behind a trusted proxy, so global caps must exist as well."""
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return forwarded or (request.client.host if request.client else "unknown")
