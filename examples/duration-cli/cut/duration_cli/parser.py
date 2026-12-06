"""Parse a duration string into seconds."""

import re

UNIT_SECONDS = {"h": 3600, "m": 60, "s": 1}
SINGLE = re.compile(r"^(\d+)([hms])$")


def parse_duration(text):
    """Return the number of seconds in a single-unit duration like '2h'."""
    match = SINGLE.match(text)
    if not match:
        raise ValueError(f"invalid duration: {text}")
    number, unit = match.groups()
    return int(number) * UNIT_SECONDS[unit]
