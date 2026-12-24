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
            tenor, rate = row["tenor"].strip().upper(), float(row["rate"])
            if not -0.05 < rate < 0.25:
                raise ValueError(f"{tenor}: rate {rate} is not a decimal (2.5% is 0.025)")
            if tenor in quotes:
                raise ValueError(f"{tenor}: quoted twice")
            quotes[tenor] = rate
    return quotes
