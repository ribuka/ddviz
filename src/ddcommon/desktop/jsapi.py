"""What runs after a call from a page's JS API has been answered (Issues #589, #609).

pywebview runs a call from a page's JS API in a thread of its own and,
after the call returns, hands its result to the page in that thread with
`evaluate_js`. A page loaded before that gets the result in place of the
page that called, which has no callback for it: pywebview's thread raises a
`JavascriptException`, which the run's log writes as CRITICAL.
"""

from __future__ import annotations

import threading
from collections.abc import Callable


def after_this_thread(action: Callable[[], None], name: str) -> None:
    """Run `action` in a thread of its own, named `name`, once the calling thread has ended.

    Called in the thread of a call from a page's JS API, what leaves the page
    waits for that thread, so the page that called is still there to receive
    the result.
    """
    caller = threading.current_thread()

    def run() -> None:
        caller.join()
        action()

    threading.Thread(target=run, name=name, daemon=True).start()
