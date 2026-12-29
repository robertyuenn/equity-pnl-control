"""Create the synthetic data and the Excel workbook: python run_demo.py [--seed 2026]"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT / "src"))

from pnl_control.book import roll_forward, save  # noqa: E402
from pnl_control.checks import run_checks  # noqa: E402
from pnl_control.plant import make_demo  # noqa: E402
from pnl_control.workbook import (  # noqa: E402
    compare_with_python,
    find_libreoffice,
    recalculate,
    write_workbook,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=2026, help="another seed gives another month")
    seed = parser.parse_args().seed
    output = ROOT / "output"

    shared, control, desk, key = make_demo(seed)
    for name, tables in {"shared": shared, "control": control, "front_office": desk}.items():
        save(tables, output / "data" / name)
    key.to_csv(output / "answer_key.csv", index=False)  # the checks never read this

    difference = roll_forward(control, shared)["difference"].abs().max()
    if difference > 0.01:
        sys.exit(f"The control book does not roll forward: HKD {difference:,.2f}")
    register, history = run_checks(desk, control, shared)
    path = output / "daily_pnl_report.xlsx"
    source = f"python run_demo.py --seed {seed}"
    write_workbook(path, shared, control, desk, register, history, source)
    print("The control book rolls forward to zero every day.")
    print(f"{len(register)} breaks found. Workbook: {path}")

    office = find_libreoffice()
    if office is None:
        print("LibreOffice is not installed, so the formulas were not checked against Python.")
        print("Excel works them out when you open the file.")
        return
    path.write_bytes(recalculate(path, office))
    result = compare_with_python(path, shared, control, desk)
    if result["errors"] or not result["totals_agree"] or result["largest_gap"] > 0.01:
        sys.exit(f"Workbook and Python disagree: {result}")
    print(f"LibreOffice and Python agree on {result['cells']:,} results "
          f"(largest gap HKD {result['largest_gap']:.8f}).")  # fmt: skip


if __name__ == "__main__":
    main()
