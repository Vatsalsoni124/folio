import os
import time
from collections import defaultdict, deque
from threading import Lock

from fastapi import HTTPException
from redis import Redis
from redis.exceptions import RedisError

windows: dict[str, deque] = defaultdict(deque)
lock = Lock()


def limit(owner: str, operation: str, maximum: int, seconds: int = 60) -> None:
    redis_url = os.environ.get("REDIS_URL")
    if redis_url:
        key = f"folio:limit:{operation}:{owner}:{int(time.time()) // seconds}"
        try:
            with Redis.from_url(redis_url, socket_timeout=3) as redis:
                count = redis.eval(
                    "local n = redis.call('INCR', KEYS[1]); "
                    "if n == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]); end; return n",
                    1, key, seconds,
                )
        except RedisError as exc:
            raise HTTPException(503, "Request limiting is temporarily unavailable.") from exc
        allowed = count <= maximum
    else:
        with lock:
            if len(windows) > 5000:
                for key in tuple(windows):
                    if not windows[key] or windows[key][-1] < time.monotonic() - 3600:
                        del windows[key]
            window = windows[f"{operation}:{owner}"]
            now = time.monotonic()
            while window and window[0] <= now - seconds:
                window.popleft()
            allowed = len(window) < maximum
            if allowed:
                window.append(now)
    if not allowed:
        raise HTTPException(429, "Too many requests. Give the page a moment and try again.",
                            headers={"Retry-After": str(seconds)})
