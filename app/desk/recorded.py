"""Answers of the agent saved from an evaluation run, for whoever has no API key.

`recorded_answers.json` holds four runs of 25 December 2026 on the synthetic market, copied as they
came out (web/record_answers.py). No real market level in them."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

RECORDED = Path(__file__).with_name("recorded_answers.json")


def load_recorded() -> list[dict]:
    """Entries shaped like those of the assistant history. Args and results stay plain dicts."""
    entries = []
    for run in json.loads(RECORDED.read_text(encoding="utf-8")):
        note = SimpleNamespace(**{
            **run["note"], "key_numbers": [SimpleNamespace(**c) for c in run["note"]["key_numbers"]]})
        result = SimpleNamespace(status="ok", note=note, error=None, cost_usd=run["cost_usd"])
        answer = SimpleNamespace(result=result, duration_ms=run["duration_ms"],
                                 steps=[SimpleNamespace(**s) for s in run["steps"]])
        entries.append({"question": run["question"], "answer": answer, "key": "recorded",
                        "label": "marché synthétique"})
    return entries
