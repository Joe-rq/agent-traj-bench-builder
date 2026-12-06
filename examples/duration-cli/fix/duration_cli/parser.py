"""Parse a duration string into seconds."""

import re

UNIT_SECONDS = {"h": 3600, "m": 60, "s": 1}
PART = re.compile(r"(\d+)([hms])")


def parse_duration(text):
    """Return the number of seconds in a duration like '2h' or '1h30m'."""
    if not text:
        raise ValueError("invalid duration: empty")
    pos, total = 0, 0
    for match in PART.finditer(text):
        if match.start() != pos:
            raise ValueError(f"invalid duration: {text}")
        number, unit = match.groups()
        total += int(number) * UNIT_SECONDS[unit]
        pos = match.end()
    if pos != len(text):
        raise ValueError(f"invalid duration: {text}")
    return total
