"""CLI: python -m data_pipeline.generation --seed 42 --scale 1.0 [--end-date 2026-12-14] --out data/generated"""

from __future__ import annotations

import argparse
import logging
import time
from datetime import date
from pathlib import Path

from data_pipeline.generation.synthetic import GeneratorConfig, SyntheticEnterpriseGenerator, write_dataset

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate the synthetic enterprise dataset")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--scale", type=float, default=1.0)
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "generated")
    parser.add_argument("--end-date", type=date.fromisoformat, default=None,
                        help="last day of the history (YYYY-MM-DD); default: today")
    parser.add_argument("--history-years", type=int, default=4)
    parser.add_argument("--no-quality-issues", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    started = time.perf_counter()
    cfg = GeneratorConfig.for_reference_date(
        args.end_date or date.today(),
        args.history_years,
        seed=args.seed,
        scale=args.scale,
        inject_quality_issues=not args.no_quality_issues,
        holidays_csv=ROOT / "data" / "seeds" / "public_holidays.csv",
    )
    result = SyntheticEnterpriseGenerator(cfg).generate()
    write_dataset(result, args.out)
    for name, count in result.manifest["row_counts"].items():
        print(f"{name:24s} {count:>10,d}")
    print(f"Written to {args.out} in {time.perf_counter() - started:.1f}s")


if __name__ == "__main__":
    main()
