"""One page's last result, kept in memory only (stale-while-revalidate).

A page gets the last result at once, and a refresh runs behind it when that is older than FRESH
seconds. After a write (`changed`) the old result is never shown again: the page waits for a read
that began after the write. Writes themselves never look here."""

import threading
import time
from collections.abc import Callable, Hashable
from concurrent.futures import Future

FRESH = 10  # seconds a result needs no refresh; also the pause after a failed one


class Kept:
    def __init__(self, build: Callable[[], dict], now: Callable[[], float] = time.time) -> None:
        self.build, self.now = build, now
        self._cond = threading.Condition()
        self._value: dict | None = None
        self._at = 0.0  # when the value was read
        self._tried = 0.0  # when a read last ended, well or not
        self._failed = False
        self._error: BaseException | None = None
        self._running = False
        self._clock = 0  # counts reads and changes, so "which came first" never depends on the time
        self._value_began = self._read_began = self._ended = 0
        self._changed = self._due = 0

    @property
    def first(self) -> bool:
        return self._value is None

    def changed(self) -> None:
        """Something was written: results read before now are wrong."""
        with self._cond:
            self._clock += 1
            self._changed = self._due = self._clock

    def due(self) -> None:
        """There is news: the result may still be shown, but refresh it."""
        with self._cond:
            self._clock += 1
            self._due = self._clock

    def get(self, fresh: bool = False) -> dict:
        with self._cond:
            self._clock += 1
            self._wait(self._clock if fresh else 0)
            if not self._running and self._wants_refresh():
                self._start()
            age = max(0.0, self.now() - self._at)  # WSL's clock can step back
            return {**self._value, "read": {"age": age, "refreshing": self._running, "failed": self._failed}}

    def _wants_refresh(self) -> bool:
        if self._value_began < self._due and self._ended < self._due:
            return True
        return abs(self.now() - self._tried) > FRESH

    def _wait(self, asked: int) -> None:
        """Until there is a result that began after the last write (also one made while waiting) and
        after `asked`. Raises the read's error if it failed."""
        while self._value is None or self._value_began < max(asked, self._changed):
            if not self._running:
                self._start()
            self._cond.wait()
            if not self._running and self._error is not None and self._ended >= max(asked, self._changed):
                raise self._error

    def _start(self) -> None:
        self._running = True
        self._clock += 1
        self._read_began = self._clock
        threading.Thread(target=self._read, args=(self._clock,), daemon=True).start()

    def _read(self, began: int) -> None:
        value, error = None, None
        try:
            value = self.build()
        except BaseException as e:
            error = e
        with self._cond:
            self._running, self._error, self._failed = False, error, error is not None
            self._ended, self._tried = began, self.now()
            if error is None:
                self._value, self._value_began, self._at = value, began, self._tried
            self._cond.notify_all()
        if error is not None:
            import traceback

            traceback.print_exception(error)  # goes to ~/.wellkept/log.txt


class Shared:
    """The same question at the same time is worked out once (single flight), so several open tabs don't slow
    each other down. Nothing is kept: what must not be mixed up, such as before and after a write, goes
    into the key."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._busy: dict[Hashable, Future] = {}

    def get(self, key: Hashable, build: Callable[[], dict]) -> dict:
        with self._lock:
            answer = self._busy.get(key)
            if mine := answer is None:
                answer = self._busy[key] = Future()
        if not mine:
            return answer.result()
        value, error = None, None
        try:
            value = build()
        except BaseException as e:
            error = e
        with self._lock:  # first: whoever asks from now on gets a new answer
            del self._busy[key]
        if error is not None:
            answer.set_exception(error)
            raise error
        answer.set_result(value)
        return value
