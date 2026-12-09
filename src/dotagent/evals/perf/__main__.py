"""``python -m dotagent.evals.perf RESULTS.jsonl``: print the table of a results file (item 3031)."""

import sys
from pathlib import Path

from dotagent.evals.perf.report import read, render


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        sys.stderr.write("usage: python -m dotagent.evals.perf RESULTS.jsonl\n")
        return 2
    sys.stdout.write(render(read(Path(argv[1]))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
