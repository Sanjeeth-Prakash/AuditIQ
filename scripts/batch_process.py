"""
Batch process a directory of .txt transcripts or audio files through the QA pipeline.
Outputs a CSV summary and flags where the prompt scoring seems off.

Usage:
  python scripts/batch_process.py --dir data/synthetic
  python scripts/batch_process.py --dir data/real_calls --audio
  python scripts/batch_process.py --dir data/synthetic --eval   # compare vs expected
"""

import argparse
import csv
import json
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent.parent))
import sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")


API_BASE = "http://127.0.0.1:8000"


def upload_transcript(text: str, agent_name: str = "") -> dict:
    r = httpx.post(
        f"{API_BASE}/api/upload/transcript",
        data={"transcript": text, "agent_name": agent_name or "Unknown"},
        timeout=30,
    )
    r.raise_for_status()
    return r.json()


def upload_audio(filepath: Path, agent_name: str = "") -> dict:
    with open(filepath, "rb") as f:
        r = httpx.post(
            f"{API_BASE}/api/upload/audio",
            files={"file": (filepath.name, f, "audio/webm")},
            data={"agent_name": agent_name or "Unknown"},
            timeout=60,
        )
    r.raise_for_status()
    return r.json()


def wait_for_call(call_id: int, timeout: int = 600) -> dict:
    """Poll the calls API until status is complete or failed."""
    start = time.time()
    while time.time() - start < timeout:
        r = httpx.get(f"{API_BASE}/api/calls/{call_id}", timeout=15)
        r.raise_for_status()
        data = r.json()
        if data["status"] in ("complete", "failed"):
            return data
        time.sleep(5)
    return {"status": "timeout", "id": call_id}


AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".ogg", ".flac", ".webm"}

def process_dir(directory: Path, audio_mode: bool = False, eval_mode: bool = False, agent_name: str = "") -> list[dict]:
    if audio_mode:
        files = sorted(f for f in directory.iterdir() if f.suffix.lower() in AUDIO_EXTS)
    else:
        files = sorted(directory.glob("*.txt"))
    if not files:
        print(f"No {'audio' if audio_mode else '.txt'} files found in {directory}")
        return []

    print(f"Found {len(files)} {'audio' if audio_mode else '.txt'} files in {directory}\n")
    results = []

    for i, fpath in enumerate(files, 1):
        print(f"[{i}/{len(files)}] {fpath.name}", end=" ... ", flush=True)

        # Load expected metadata if eval mode
        expected = {}
        if eval_mode:
            meta_path = fpath.with_suffix(".json")
            if meta_path.exists():
                expected = json.loads(meta_path.read_text())

        agent = agent_name or expected.get("agent_name", "")

        try:
            if audio_mode:
                upload_resp = upload_audio(fpath, agent)
            else:
                text = fpath.read_text(encoding="utf-8")
                upload_resp = upload_transcript(text, agent)

            call_id = upload_resp.get("call_id") or upload_resp.get("calls", [{}])[0].get("call_id")
            if not call_id:
                print(f"FAILED — no call_id in response")
                continue

            # Scale timeout: 4× realtime + 120s base (CPU transcription + LLM inference)
            # Falls back to 600s when duration is unknown (e.g. older API without normalizer)
            duration_s = upload_resp.get("duration_seconds") or 0.0
            timeout = max(300, int(duration_s * 4) + 120) if duration_s > 0 else 600
            call_data = wait_for_call(call_id, timeout=timeout)

            if call_data["status"] == "complete":
                analysis = call_data.get("analysis") or {}
                score = call_data.get("overall_score", 0)
                ptp   = analysis.get("propensity_to_pay", 0)
                reason = analysis.get("non_payment_reason", "")
                print(f"score={score:.1f} ptp={ptp:.1f} reason={reason}")

                row = {
                    "file":          fpath.name,
                    "call_id":       call_id,
                    "status":        "complete",
                    "overall_score": score,
                    "ptp":           ptp,
                    "non_payment_reason": reason,
                    "csat":          call_data.get("csat_prediction", 0),
                    "summary":       (analysis.get("summary") or "")[:120],
                }

                if eval_mode and expected:
                    lo, hi = expected.get("expected_ptp_range", (0, 10))
                    row["expected_scenario"]  = expected.get("scenario", "")
                    row["expected_ptp_range"] = f"{lo}-{hi}"
                    row["ptp_in_range"]       = "YES" if lo <= ptp <= hi else "NO"
                    if row["ptp_in_range"] == "NO":
                        print(f"  ⚠ PTP out of expected range {lo}-{hi}, got {ptp:.1f}")

                results.append(row)

            elif call_data["status"] == "timeout":
                print("TIMEOUT")
                results.append({"file": fpath.name, "status": "timeout"})
            else:
                err = call_data.get("error_message", "unknown")
                print(f"FAILED — {err[:60]}")
                results.append({"file": fpath.name, "status": "failed", "error": err[:60]})

        except Exception as e:
            print(f"ERROR — {e}")
            results.append({"file": fpath.name, "status": "error", "error": str(e)[:60]})

    return results


def main():
    parser = argparse.ArgumentParser(description="Batch process calls through QA pipeline")
    parser.add_argument("--dir",   required=True, help="Directory of .txt or audio files")
    parser.add_argument("--audio", action="store_true", help="Process audio files (mp3/wav/webm/etc) instead of txt")
    parser.add_argument("--agent", default="", help="Agent name to tag all calls with")
    parser.add_argument("--eval",  action="store_true", help="Compare results vs expected (synthetic)")
    parser.add_argument("--out",   default=None, help="CSV output path (default: <dir>/results.csv)")
    args = parser.parse_args()

    directory = Path(args.dir)
    if not directory.exists():
        print(f"Directory not found: {directory}")
        sys.exit(1)

    # Quick API health check
    try:
        httpx.get(f"{API_BASE}/api/stats", timeout=5)
    except Exception:
        print(f"Cannot reach API at {API_BASE}. Is the server running?")
        print("  Run: uvicorn backend.main:app --reload")
        sys.exit(1)

    results = process_dir(directory, audio_mode=args.audio, eval_mode=args.eval, agent_name=args.agent)

    if not results:
        print("No results to save.")
        return

    csv_path = Path(args.out) if args.out else directory / "results.csv"
    fieldnames = list({k for r in results for k in r})
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=sorted(fieldnames))
        writer.writeheader()
        writer.writerows(results)

    print(f"\nResults saved to: {csv_path}")

    # Summary stats
    complete = [r for r in results if r.get("status") == "complete"]
    if complete:
        scores = [r["overall_score"] for r in complete if "overall_score" in r]
        ptps   = [r["ptp"] for r in complete if "ptp" in r]
        print(f"\n── Summary ───────────────────────────────")
        print(f"  Processed: {len(complete)}/{len(results)} calls")
        if scores:
            print(f"  Avg QA score: {sum(scores)/len(scores):.1f}")
            print(f"  Score range:  {min(scores):.1f} – {max(scores):.1f}")
        if ptps:
            print(f"  Avg PTP:      {sum(ptps)/len(ptps):.1f}/10")

        if args.eval:
            in_range = [r for r in complete if r.get("ptp_in_range") == "YES"]
            print(f"  PTP in range: {len(in_range)}/{len(complete)} ({100*len(in_range)//len(complete)}%)")
            print(f"\n  Low accuracy scenarios (PTP out of range):")
            for r in complete:
                if r.get("ptp_in_range") == "NO":
                    print(f"    {r['file']} — expected {r['expected_ptp_range']}, got {r['ptp']:.1f} [{r['expected_scenario']}]")


if __name__ == "__main__":
    main()
