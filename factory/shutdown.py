"""Cooperative stop handling shared by foreground factory commands."""

import signal
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from .policy import Blocked

STOP_POLL_SECONDS = 0.5


class StopRequested(Blocked):
    """The operator requested a stop at the next safe boundary."""


class ShutdownEvent(threading.Event):
    def __init__(self, *, deadline: float | None = None):
        super().__init__()
        self.interrupted = False
        self.deadline = deadline

    def is_set(self) -> bool:
        if self.deadline is not None and time.time() >= self.deadline:
            self.set()
        return self.interrupted or super().is_set()

    def limit_seconds(self, timeout: float) -> float:
        if self.deadline is None:
            return timeout
        return min(timeout, self.deadline - time.time())


def stopping(cancelled: threading.Event, marker: Path) -> bool:
    return cancelled.is_set() or marker.exists()


def wait_for_stop(cancelled: threading.Event, marker: Path, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while not stopping(cancelled, marker):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        cancelled.wait(min(STOP_POLL_SECONDS, remaining))
    return True


@contextmanager
def console_shutdown(cancelled: ShutdownEvent):
    """Turn console interrupts into the same stop signal as the marker file."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def request_stop(_signum, _frame):
        # The main thread can receive a signal while inside Event.wait().
        # Setting a flag avoids acquiring the event's lock in the handler.
        cancelled.interrupted = True

    signals = [signal.SIGINT]
    if hasattr(signal, "SIGBREAK"):
        signals.append(signal.SIGBREAK)
    previous = {}
    try:
        for signum in signals:
            previous[signum] = signal.signal(signum, request_stop)
        yield
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)
