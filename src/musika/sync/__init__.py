"""Device sync support: hashing, selection and manifest building.

The package is deliberately free of GTK imports. Server, pairing, manager and
merge modules build on these primitives and must never run on the main loop.
"""

from __future__ import annotations


class SyncCancelled(Exception):
    """Raised when a sync operation is cancelled by its caller.

    Cancellation is cooperative: callers pass a ``threading.Event`` down and
    the hashing and manifest helpers check it between files and chunks. A
    cancelled hash is never written to the cache.
    """


__all__ = ["SyncCancelled"]
