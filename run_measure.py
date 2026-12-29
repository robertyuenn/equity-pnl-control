"""Plant errors on 200 unseen seeds and write the detection tables: python run_measure.py"""

import sys
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT / "src"))

from pnl_control.measure import REPORTED_SEEDS, measure  # noqa: E402

if __name__ == "__main__":
    table, missed, moves = measure()
    output = ROOT / "output"
    output.mkdir(exist_ok=True)
    table.to_csv(output / "detection.csv", index=False)
    missed.to_csv(output / "missed_errors.csv", index=False)
    moves.to_csv(output / "clean_unexplained.csv", index=False)
    print(f"{len(REPORTED_SEEDS)} seeds: {REPORTED_SEEDS[0]} to {REPORTED_SEEDS[-1]}")
    print(table.to_string(index=False))
    print("\nUnexplained P&L on option lines in clean months:")
    print(moves.to_string(index=False))
