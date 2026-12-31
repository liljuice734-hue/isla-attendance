import random

from app.shifts import LONGEST, pair

H = 3600


def states(punches, now=100 * H):
    return [(s.start, s.end, s.state) for s in pair(punches, now)]


def test_a_normal_day_with_a_break():
    got = pair([("in", 8 * H), ("out", 12 * H), ("in", 13 * H), ("out", 17 * H)], 20 * H)
    assert [s.state for s in got] == ["done", "done"] and sum(s.minutes(20 * H) for s in got) == 480


def test_the_order_of_arrival_does_not_matter():
    right = [("in", 8 * H), ("out", 12 * H), ("in", 13 * H), ("out", 17 * H)]
    for _ in range(20):
        mixed = random.sample(right, 4)
        assert states(mixed) == states(right)


def test_someone_still_at_work():
    s = pair([("in", 8 * H)], 10 * H)[0]
    assert s.state == "working" and s.minutes(10 * H) == 120


def test_forgotten_times_add_no_hours():
    assert states([("in", 8 * H), ("in", 32 * H), ("out", 40 * H)]) == [(8 * H, None, "no_out"), (32 * H, 40 * H, "done")]
    assert states([("out", 17 * H)]) == [(None, 17 * H, "no_in")]
    late = pair([("in", 8 * H), ("out", 8 * H + LONGEST + 1)], 100 * H)
    assert [s.state for s in late] == ["no_out", "no_in"] and all(s.minutes(100 * H) == 0 for s in late)
    assert pair([("in", 0)], LONGEST + 1)[0].minutes(LONGEST + 1) == 0
