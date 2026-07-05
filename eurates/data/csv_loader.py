"""Load market quotes from a local CSV (columns: tenor,rate — rate in decimal).

Keep real (licensed) data in ``data/private/`` which is gitignored:
you can check levels on a terminal at the desk, but licensed exports must
never be committed to a public repository.
"""
from __future__ import annotations

import csv
from pathlib import Path


def load_quotes(path: str | Path) -> dict[str, float]:
    quotes: dict[str, float] = {}
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            quotes[row["tenor"].strip().upper()] = float(row["rate"])
    return quotes
