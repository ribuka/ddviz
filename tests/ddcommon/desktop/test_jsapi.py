"""Tests of what runs after a call from a page's JS API has been answered (`ddcommon.desktop.jsapi`)."""

from __future__ import annotations

import threading

from ddcommon.desktop.jsapi import after_this_thread


def test_the_action_runs_in_its_thread_once_the_calling_thread_has_ended() -> None:
    """The call's thread can still hand its result to the page: the action starts only once that thread has ended."""
    ran = threading.Event()
    seen: list[tuple[bool, str]] = []

    def action() -> None:
        seen.append((call.is_alive(), threading.current_thread().name))
        ran.set()

    def answer() -> None:
        after_this_thread(action, "show")

    call = threading.Thread(target=answer)
    call.start()
    call.join()
    assert ran.wait(10)
    assert seen == [(False, "show")]
