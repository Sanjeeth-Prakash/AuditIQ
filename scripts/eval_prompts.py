"""
Prompt accuracy evaluator.

Reads batch_process results.csv (from --eval run), fetches full call details
from the API, and prints a human-readable report of where the LLM is wrong.

Usage:
  python scripts/eval_prompts.py --results data/synthetic/results.csv
  python scripts/eval_prompts.py --results data/synthetic/results.csv --fix

The --fix flag prints specific prompt edit suggestions based on failure patterns.
"""

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent.parent))
import sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")


API_BASE = "http://127.0.0.1:8000"


def fetch_call(call_id: int) -> dict:
    r = httpx.get(f"{API_BASE}/api/calls/{call_id}", timeout=15)
    r.raise_for_status()
    return r.json()


def load_results(csv_path: Path) -> list[dict]:
    with open(csv_path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def analyse_failures(results: list[dict]) -> dict:
    failures = defaultdict(list)
    total = len([r for r in results if r.get("status") == "complete"])

    for r in results:
        if r.get("status") != "complete":
            continue
        scenario = r.get("expected_scenario", "unknown")
        if r.get("ptp_in_range") == "NO":
            failures["ptp_wrong"].append({
                "scenario":  scenario,
                "expected":  r.get("expected_ptp_range"),
                "got":       float(r.get("ptp", 0)),
                "file":      r.get("file"),
                "call_id":   r.get("call_id"),
            })

    # Count scenario failure rates
    scenario_totals   = Counter(r.get("expected_scenario") for r in results if r.get("status") == "complete")
    scenario_failures = Counter(
        r.get("expected_scenario")
        for r in results
        if r.get("status") == "complete" and r.get("ptp_in_range") == "NO"
    )

    return {
        "total":             total,
        "ptp_wrong":         failures["ptp_wrong"],
        "scenario_totals":   scenario_totals,
        "scenario_failures": scenario_failures,
    }


def print_report(stats: dict, fix_mode: bool = False):
    total   = stats["total"]
    wrong   = stats["ptp_wrong"]
    correct = total - len(wrong)

    print("═" * 60)
    print("  PROMPT ACCURACY REPORT")
    print("═" * 60)
    print(f"  Calls evaluated:  {total}")
    print(f"  PTP in range:     {correct} ({100*correct//total if total else 0}%)")
    print(f"  PTP out of range: {len(wrong)}")
    print()

    if not wrong:
        print("  ✓ All PTP predictions are within expected range.")
        return

    # Per-scenario breakdown
    print("  Failure rate by scenario:")
    print("  " + "─" * 50)
    for scenario, total_count in sorted(stats["scenario_totals"].items()):
        fail_count = stats["scenario_failures"].get(scenario, 0)
        pct = 100 * fail_count // total_count if total_count else 0
        bar = "█" * (pct // 5) + "░" * (20 - pct // 5)
        flag = " ⚠" if pct >= 50 else ""
        print(f"  {scenario:<22} {bar} {pct:3d}%{flag}")
    print()

    # Individual failures
    print("  Individual failures:")
    print("  " + "─" * 50)
    for f in wrong:
        print(f"  [{f['scenario']}] expected PTP {f['expected']}, got {f['got']:.1f}")
        print(f"    file: {f['file']}")
    print()

    if fix_mode:
        print_fix_suggestions(stats)


SCENARIO_PROMPT_TIPS = {
    "ptp_made": (
        "PTP is too LOW for ptp_made scenario.\n"
        "  → In the prompt, add: 'If the customer explicitly agrees to pay, states a date,\n"
        "    or says they will pay, that is a strong PTP signal — score 7-9.'"
    ),
    "wrong_person": (
        "PTP is too HIGH for wrong_person scenario.\n"
        "  → In the prompt, add: 'If the agent clearly reached the wrong person or number,\n"
        "    propensity_to_pay must be 1 — there is no debtor on the line.'"
    ),
    "already_paid": (
        "PTP is too HIGH for already_paid scenario.\n"
        "  → In the prompt, add: 'If the customer claims to have already paid and provides\n"
        "    a reference number, score propensity_to_pay 1-2 — the debt may not exist.'"
    ),
    "dispute": (
        "PTP is off for dispute scenario.\n"
        "  → Clarify: 'If the customer disputes the amount owed, score 2-4 unless they\n"
        "    say they will pay the undisputed portion — then score 4-5.'"
    ),
    "poor_agent": (
        "Score is inconsistent for poor_agent scenario.\n"
        "  → Scoring rubric: 'mini_miranda criterion must score 0-20 if the disclosure\n"
        "    was absent or incomplete. Identity verification must score 0-30 if only one\n"
        "    factor was checked.'"
    ),
    "aggressive": (
        "PTP scoring inconsistent for aggressive calls.\n"
        "  → Clarify: 'Verbal aggression from the customer without any payment commitment\n"
        "    should result in propensity_to_pay of 2-4, not higher.'"
    ),
}


def print_fix_suggestions(stats: dict):
    print("  Suggested prompt fixes:")
    print("  " + "─" * 50)
    failing = {
        s for s, count in stats["scenario_failures"].items()
        if count > 0 and stats["scenario_totals"].get(s, 0) > 0
        and 100 * count // stats["scenario_totals"][s] >= 50
    }

    if not failing:
        print("  No scenario has >50% failure rate — prompts look reasonable.")
        print("  Consider running more calls for statistical significance.")
        return

    for scenario in failing:
        tip = SCENARIO_PROMPT_TIPS.get(scenario)
        if tip:
            print(f"\n  [{scenario}]")
            print(f"    {tip}")
        else:
            print(f"\n  [{scenario}]")
            print(f"    Manual review recommended — no automated fix suggestion.")

    print("\n  Apply fixes in: backend/services/combined.py → COMBINED_PROMPT")


def main():
    parser = argparse.ArgumentParser(description="Evaluate prompt accuracy from batch results")
    parser.add_argument("--results", required=True, help="Path to results.csv from batch_process.py")
    parser.add_argument("--fix", action="store_true", help="Print prompt fix suggestions")
    args = parser.parse_args()

    csv_path = Path(args.results)
    if not csv_path.exists():
        print(f"File not found: {csv_path}")
        sys.exit(1)

    results = load_results(csv_path)
    if not results:
        print("No rows found in CSV.")
        sys.exit(1)

    stats = analyse_failures(results)
    print_report(stats, fix_mode=args.fix)


if __name__ == "__main__":
    main()
