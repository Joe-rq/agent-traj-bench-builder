import sys

from .parser import parse_duration


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2 or argv[0] != "parse":
        print("usage: python3 -m duration_cli parse <duration>", file=sys.stderr)
        return 2
    try:
        print(parse_duration(argv[1]))
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0
