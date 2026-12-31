"""Turns single clock-ins and clock-outs into shifts. No database and no clock in here, so it is easy to test."""

from dataclasses import dataclass

LONGEST = 14 * 3600  # an open shift older than this means that someone forgot to clock out


@dataclass
class Shift:
    start: int | None
    end: int | None
    state: str  # done, working, no_out or no_in

    @property
    def day_of(self) -> int:
        """A night shift belongs to the day on which it began."""
        return self.start if self.start is not None else self.end

    def minutes(self, now: int) -> int:
        if self.start is None or self.state == "no_out":
            return 0  # never guessed: a person has to add the missing time
        return max(0, ((self.end or now) - self.start) // 60)


def pair(punches: list[tuple[str, int]], now: int) -> list[Shift]:
    """punches: ("in" or "out", time in seconds). They may arrive in any order."""
    shifts, start = [], None
    for kind, at in sorted(punches, key=lambda p: (p[1], p[0] == "in")):
        if kind == "in":
            if start is not None:
                shifts.append(Shift(start, None, "no_out"))
            start = at
        elif start is None:
            shifts.append(Shift(None, at, "no_in"))
        elif at - start > LONGEST:
            shifts += [Shift(start, None, "no_out"), Shift(None, at, "no_in")]
            start = None
        else:
            shifts.append(Shift(start, at, "done"))
            start = None
    if start is not None:
        shifts.append(Shift(start, None, "working" if now - start <= LONGEST else "no_out"))
    return shifts
