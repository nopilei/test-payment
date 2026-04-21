class ExponentialBackoff:
    """Iterator that yields exponentially growing delays for retry logic.

    Each call to next() returns the delay (in seconds) to wait before the
    next attempt. The number of iterations equals ``retries``, so the caller
    makes exactly that many attempts.

    Example::

        for delay in ExponentialBackoff(retries=3, initial_delay=1.0):
            try:
                result = await do_something()
                return result
            except Exception:
                await asyncio.sleep(delay)
        raise MaxRetriesExceeded()

    With retries=3 and initial_delay=1.0 the delays are: 1.0s, 2.0s, 4.0s.
    """

    def __init__(self, retries: int, initial_delay: float) -> None:
        self._retries = retries
        self._initial_delay = initial_delay
        self._attempt = 0

    def __iter__(self) -> "ExponentialBackoff":
        return self

    def __next__(self) -> float:
        if self._attempt >= self._retries:
            raise StopIteration
        delay = self._initial_delay * (2 ** self._attempt)
        self._attempt += 1
        return delay
