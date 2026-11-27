"""Bounded lossless image encoding with copied inputs and explicit draining."""

from __future__ import annotations

import time
from concurrent.futures import Future, ThreadPoolExecutor, wait
from contextvars import copy_context
from threading import BoundedSemaphore, Lock


class PngPipeline:
    """Encode every submitted frame; report background failures when draining.

    The encoder owns the codec. This queue only copies input pixels, bounds
    queued/in-flight work, and carries the caller's context into its threads.
    Returned futures retain encoded bytes until their consumer releases them.
    """

    def __init__(self, encoder, *, workers=2, max_pending=4):
        if type(workers) is not int or type(max_pending) is not int:
            raise ValueError("PNG workers and max_pending must be integers")
        if not 1 <= workers <= max_pending:
            raise ValueError("PNG workers must fit within max_pending")
        if not callable(encoder):
            raise TypeError("PNG encoder must be callable")
        self._encoder = encoder
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="png")
        self._slots = BoundedSemaphore(max_pending)
        self._lock = Lock()
        self._pending: set[Future] = set()
        self._closed = False
        self._error: BaseException | None = None
        self.stats = dict(submitted=0, completed=0, failed=0, peak_pending=0, encode_seconds=0.0)

    def _encode(self, image):
        started = time.monotonic()
        try:
            result = self._encoder(image)
            if not isinstance(result, bytes):
                raise TypeError("PNG encoder must return bytes")
            return result
        finally:
            with self._lock:
                self.stats["encode_seconds"] += time.monotonic() - started

    def _finished(self, future):
        try:
            error = future.exception()
        except BaseException as exc:
            error = exc
        with self._lock:
            self._pending.remove(future)
            self.stats["failed" if error is not None else "completed"] += 1
            if error is not None and self._error is None:
                self._error = error
        self._slots.release()

    def submit_many(self, images):
        import numpy as np

        futures = {}
        try:
            for name, image in images.items():
                self._slots.acquire()
                try:
                    pixels = np.array(image, copy=True, order="C")
                    context = copy_context()
                    with self._lock:
                        if self._closed:
                            raise RuntimeError("PNG pipeline is closed")
                        future = self._pool.submit(context.run, self._encode, pixels)
                        self._pending.add(future)
                        self.stats["submitted"] += 1
                        self.stats["peak_pending"] = max(
                            self.stats["peak_pending"], len(self._pending)
                        )
                except BaseException:
                    self._slots.release()
                    raise
                futures[name] = future
                # A completed future invokes its callback immediately. Register
                # outside the lock so even a trivial encoder cannot deadlock.
                future.add_done_callback(self._finished)
        except BaseException:
            wait(futures.values())
            raise
        return futures

    def finish(self, futures):
        wait(futures.values())
        for future in futures.values():
            future.result()

    def drain(self):
        with self._lock:
            pending = tuple(self._pending)
        wait(pending)
        for future in pending:
            future.result()
        with self._lock:
            error = self._error
        if error is not None:
            raise error

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
        self._pool.shutdown(wait=True)
        self.drain()
