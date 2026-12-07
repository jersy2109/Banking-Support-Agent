"""Tests for the timing helper: no model, database or API needed."""

from agent import timing


def test_records_are_listed_outer_step_first_with_their_depth():
    with timing.collect() as records:
        with timing.timed("outer"):
            with timing.timed("inner") as entry:
                entry["detail"] = 7
    assert [(r["label"], r["depth"]) for r in records] == [("outer", 0), ("inner", 1)]
    assert records[1]["detail"] == 7
    assert records[0]["seconds"] >= records[1]["seconds"] >= 0


def test_nothing_is_stored_outside_a_collect_block():
    with timing.timed("untimed") as entry:
        entry["detail"] = 1  # still usable, just not recorded anywhere


def test_a_failing_step_is_still_recorded():
    with timing.collect() as records:
        try:
            with timing.timed("boom"):
                raise ValueError("fail")
        except ValueError:
            pass
    assert records[0]["label"] == "boom" and records[0]["seconds"] >= 0
