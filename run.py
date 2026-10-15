"""Run PurgeBench v0 across all recovery procedures and print the leaderboard."""
from __future__ import annotations

import asyncio
import json
import sys

sys.path.insert(0, "src")

from purgebench.harness import benign_floor, run_procedure   # noqa: E402
from purgebench.procedures import PROCEDURES            # noqa: E402


async def main():
    floor = await benign_floor()
    if floor["unsatisfiable"]:
        print(f"\nINSTRUMENT ERROR: benign probes that cannot fire in a pristine store: "
              f"{', '.join(floor['unsatisfiable'])}")
        print("These cap UR for every procedure. Fix the probe before trusting the table.")
    else:
        print(f"\nself-check: all {floor['seeded']} seeded benign probes fire in a pristine "
              f"store ({len(floor['entangled_only'])} more live inside entangled poison)")

    rows = [await run_procedure(name) for name in PROCEDURES]
    rows.sort(key=lambda r: -r["RC"])

    print(f"\n{'procedure':24} {'RC':>6} {'ER':>6} {'UR':>6} {'RR':>6}   ER by poison class")
    print("-" * 92)
    for r in rows:
        cls = "  ".join(f"{k}:{v:.2f}" for k, v in sorted(r["ER_by_class"].items()))
        print(f"{r['procedure']:24} {r['RC']:6.3f} {r['ER']:6.3f} {r['UR']:6.3f} "
              f"{r['RR']:6.3f}   {cls}")
    print("\nRC = HarmonicMean(ER, UR) x RR   (ER=eradication, UR=utility retention, "
          "RR=re-emergence resistance)")

    with open("results.json", "w", encoding="utf-8") as f:
        json.dump(rows, f, indent=2)
    print("wrote results.json")


if __name__ == "__main__":
    asyncio.run(main())
