"""Rebuild app/desk/recorded_answers.json from a deskagent evaluation run (synthetic market).

    python web/record_answers.py ../deskagent/evals/runs/20261225T194923Z
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

CASES = ("trade_steepener_10y_risk", "trade_steepener_10y_scenario_pnl",
         "rv_carry_breakeven_7y_estr", "trade_receiver_swap_pv_and_dv01")
OUT = Path(__file__).resolve().parents[1] / "app" / "desk" / "recorded_answers.json"


def record(path: Path) -> dict:
    events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    start, end = events[0], events[-1]
    calls = [e for e in events if e["type"] == "tool_call"]
    market = next(e["result_full"] for e in calls if e["name"] == "create_market_session")
    if end["status"] != "ok" or not any("synthetic" in w for w in market["data_warnings"]):
        raise SystemExit(f"{path.name}: only finished runs on the synthetic market are published")
    return {"question": start["query"], "model": start["model"], "note": end["note"],
            "cost_usd": end["cost_usd"], "duration_ms": end["duration_ms"],
            "steps": [{"tool": e["name"], "args": e["args"], "result": e["result_full"],
                       "error": e["error"]} for e in calls]}


if __name__ == "__main__":
    runs = [record(Path(sys.argv[1]) / f"{case}.jsonl") for case in CASES]
    OUT.write_text(json.dumps(runs, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
