"""
Model benchmarking runner.

Tests one or more Ollama models against the synthetic call dataset and records
accuracy, inference time, and score consistency into benchmarks/results.json.

Usage:
  python scripts/benchmark_models.py --model qwen2.5:7b
  python scripts/benchmark_models.py --model phi3.5 --model mistral
  python scripts/benchmark_models.py --all        # all models installed in Ollama
  python scripts/benchmark_models.py --compare    # print comparison table from saved results

Each run appends one entry per model to benchmarks/results.json.
The frontend/benchmarks.html page reads that file via /api/benchmarks.
"""

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

API_BASE      = "http://127.0.0.1:8000"
RESULTS_FILE  = Path(__file__).parent.parent / "benchmarks" / "results.json"
SYNTHETIC_DIR = Path(__file__).parent.parent / "data" / "synthetic"

SCENARIO_ORDER = [
    "ptp_made", "ptp_broken", "hardship", "dispute", "already_paid",
    "wrong_person", "aggressive", "poor_agent", "great_agent",
    "identity_fraud", "escalation", "foreign_language",
]

EXPECTED_RANGES = {
    "ptp_made":        (7, 9),
    "ptp_broken":      (4, 6),
    "hardship":        (5, 7),
    "dispute":         (2, 4),
    "already_paid":    (1, 2),
    "wrong_person":    (1, 1),
    "aggressive":      (3, 5),
    "poor_agent":      (4, 6),
    "great_agent":     (7, 9),
    "identity_fraud":  (1, 2),
    "escalation":      (2, 3),
    "foreign_language":(5, 7),
}


# ── Helpers ───────────────────────────────────────────────────────────────────

def load_results() -> dict:
    return json.loads(RESULTS_FILE.read_text(encoding="utf-8"))


def save_results(data: dict):
    RESULTS_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def list_ollama_models() -> list[str]:
    try:
        r = subprocess.run(["ollama", "list"], capture_output=True, text=True, timeout=10)
        lines = r.stdout.strip().splitlines()[1:]  # skip header
        return [line.split()[0] for line in lines if line.strip()]
    except Exception as e:
        print(f"Could not list Ollama models: {e}")
        return []


def set_backend_model(model: str):
    """Temporarily update the .env OLLAMA_MODEL and restart the backend in-process."""
    env_path = Path(__file__).parent.parent / ".env"
    lines = env_path.read_text(encoding="utf-8").splitlines()
    new_lines = []
    for line in lines:
        if line.startswith("OLLAMA_MODEL="):
            new_lines.append(f"OLLAMA_MODEL={model}")
        else:
            new_lines.append(line)
    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def wait_for_call(call_id: int, timeout: int = 600) -> dict:
    start = time.time()
    while time.time() - start < timeout:
        r = httpx.get(f"{API_BASE}/api/calls/{call_id}", timeout=15)
        d = r.json()
        if d["status"] in ("complete", "failed"):
            return d
        time.sleep(8)
    return {"status": "timeout", "id": call_id}


def upload_transcript(text: str, agent_name: str = "") -> dict:
    r = httpx.post(
        f"{API_BASE}/api/upload/transcript",
        data={"transcript": text, "agent_name": agent_name or "Unknown"},
        timeout=30,
    )
    r.raise_for_status()
    return r.json()


# ── Core benchmark ────────────────────────────────────────────────────────────

def run_benchmark(model: str, note: str = "") -> dict:
    txt_files = sorted(SYNTHETIC_DIR.glob("*.txt"))
    if not txt_files:
        print(f"No .txt files in {SYNTHETIC_DIR} — run generate_calls.py first")
        sys.exit(1)

    print(f"\n{'='*60}")
    print(f"  Benchmarking: {model}")
    print(f"  {len(txt_files)} synthetic calls")
    print(f"{'='*60}\n")

    # Switch backend to this model
    set_backend_model(model)
    print(f"  .env updated -> OLLAMA_MODEL={model}")
    print(f"  Restart the backend server now, then press ENTER to continue...")
    input()

    scenario_results = []
    total_inference_ms = 0

    for i, fpath in enumerate(txt_files):
        scenario = SCENARIO_ORDER[i] if i < len(SCENARIO_ORDER) else "unknown"
        lo, hi   = EXPECTED_RANGES.get(scenario, (0, 10))

        meta_path = fpath.with_suffix(".json")
        agent = ""
        if meta_path.exists():
            meta  = json.loads(meta_path.read_text(encoding="utf-8"))
            agent = meta.get("agent_name", "")

        text = fpath.read_text(encoding="utf-8")
        print(f"  [{i+1}/{len(txt_files)}] {scenario:<20}", end=" ", flush=True)

        try:
            t0 = time.time()
            resp = upload_transcript(text, agent)
            call_id = resp.get("call_id")
            if not call_id:
                print("FAILED — no call_id")
                continue

            result = wait_for_call(call_id)
            elapsed_ms = int((time.time() - t0) * 1000)
            total_inference_ms += elapsed_ms

            if result["status"] == "complete":
                analysis = result.get("analysis") or {}
                ptp      = analysis.get("propensity_to_pay", 0) or 0
                score    = result.get("overall_score", 0) or 0
                in_range = lo <= ptp <= hi

                print(f"ptp={ptp:.1f} expected={lo}-{hi} {'OK' if in_range else 'FAIL'}  score={score:.1f}  {elapsed_ms//1000}s")
                scenario_results.append({
                    "scenario":          scenario,
                    "call_id":           call_id,
                    "ptp":               round(ptp, 1),
                    "expected_lo":       lo,
                    "expected_hi":       hi,
                    "ptp_in_range":      in_range,
                    "overall_score":     round(score, 1),
                    "inference_time_ms": elapsed_ms,
                    "non_payment_reason": analysis.get("non_payment_reason", ""),
                })
            elif result["status"] == "timeout":
                print("TIMEOUT")
                scenario_results.append({"scenario": scenario, "status": "timeout"})
            else:
                print(f"FAILED — {result.get('error_message','?')[:60]}")
                scenario_results.append({"scenario": scenario, "status": "failed"})

        except Exception as e:
            print(f"ERROR — {e}")
            scenario_results.append({"scenario": scenario, "status": "error", "error": str(e)[:80]})

    # Compute summary
    complete = [r for r in scenario_results if r.get("ptp_in_range") is not None]
    n_ok     = sum(1 for r in complete if r["ptp_in_range"])
    accuracy = round(100 * n_ok / len(complete), 1) if complete else 0
    avg_time = round(total_inference_ms / len(complete) / 1000, 1) if complete else 0
    avg_score = round(sum(r["overall_score"] for r in complete) / len(complete), 1) if complete else 0

    run_entry = {
        "model":        model,
        "note":         note,
        "timestamp":    datetime.now(timezone.utc).isoformat(),
        "n_calls":      len(txt_files),
        "n_complete":   len(complete),
        "ptp_accuracy": accuracy,
        "avg_score":    avg_score,
        "avg_time_s":   avg_time,
        "per_scenario": scenario_results,
    }

    print(f"\n{'─'*60}")
    print(f"  Model:        {model}")
    print(f"  PTP accuracy: {n_ok}/{len(complete)} ({accuracy}%)")
    print(f"  Avg QA score: {avg_score}")
    print(f"  Avg time:     {avg_time}s / call")
    print(f"{'─'*60}\n")

    return run_entry


# ── Save + compare ────────────────────────────────────────────────────────────

def save_run(run: dict):
    data = load_results()
    data["runs"].append(run)
    save_results(data)
    print(f"Saved to {RESULTS_FILE}")


def print_comparison():
    data = load_results()
    runs = data.get("runs", [])
    if not runs:
        print("No benchmark runs yet.")
        return

    print(f"\n{'Model':<28} {'PTP%':>6} {'AvgScore':>9} {'AvgTime':>9} {'Date':<12}")
    print("─" * 70)
    for r in runs:
        date = r["timestamp"][:10]
        print(f"  {r['model']:<26} {r['ptp_accuracy']:>5}%  {r['avg_score']:>8}  {r['avg_time_s']:>7}s  {date}")


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Benchmark Ollama models on synthetic calls")
    parser.add_argument("--model",   action="append", default=[], help="Model to benchmark (repeatable)")
    parser.add_argument("--all",     action="store_true",          help="Benchmark all installed Ollama models")
    parser.add_argument("--compare", action="store_true",          help="Print comparison table and exit")
    parser.add_argument("--note",    default="",                    help="Optional note for this run")
    args = parser.parse_args()

    if args.compare:
        print_comparison()
        return

    models = args.model
    if args.all:
        models = list_ollama_models()
        if not models:
            print("No Ollama models found.")
            sys.exit(1)
        print(f"Found models: {', '.join(models)}")

    if not models:
        print("Specify --model <name> or --all")
        parser.print_help()
        sys.exit(1)

    # Quick API health check
    try:
        httpx.get(f"{API_BASE}/api/stats", timeout=5)
    except Exception:
        print(f"Cannot reach API at {API_BASE}. Start the backend first.")
        sys.exit(1)

    for model in models:
        run = run_benchmark(model, note=args.note)
        save_run(run)

    if len(models) > 1:
        print_comparison()


if __name__ == "__main__":
    main()
