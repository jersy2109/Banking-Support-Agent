"""
Where the time goes, per turn.

While a turn is being timed (`with timing.collect() as records`), every `with timing.timed(label)` block
adds a record: its label, how deep it is nested, and how many seconds it took. Language model calls
add Ollama's own numbers (model load time, prompt tokens and time, output tokens and time), which show
whether the model is slow to load, slow to read the prompt, or slow to write the answer.
Outside a collect block nothing is stored, so the same code runs untimed in tests.
"""

import contextvars
import time
from contextlib import contextmanager

_records = contextvars.ContextVar("agent_timing_records", default=None)
_depth = contextvars.ContextVar("agent_timing_depth", default=0)


@contextmanager
def collect():
    """Collect timing records for everything that happens inside the block."""
    records = []
    records_token = _records.set(records)
    depth_token = _depth.set(0)
    try:
        yield records
    finally:
        _depth.reset(depth_token)
        _records.reset(records_token)


@contextmanager
def timed(label, **details):
    """Time a block. The yielded dict can be filled with extra details while the block runs."""
    records = _records.get()
    entry = {"label": label, "depth": _depth.get(), "seconds": 0.0, **details}
    if records is not None:
        records.append(entry)  # added at the start, so outer steps are listed before the steps inside them
    depth_token = _depth.set(entry["depth"] + 1)
    start = time.perf_counter()
    try:
        yield entry
    finally:
        entry["seconds"] = round(time.perf_counter() - start, 3)
        _depth.reset(depth_token)
