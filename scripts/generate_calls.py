"""
Synthetic call generator — builds realistic debt collection transcripts
covering all major QA rubric scenarios, then saves them as .txt files
ready to drop into the Upload → Paste transcript tab.

Usage:
  python scripts/generate_calls.py --count 20 --out data/synthetic
  python scripts/generate_calls.py --scenario ptp_made --count 5

Scenarios generated:
  ptp_made          Customer agrees to pay — promise to pay, date set
  ptp_broken        Follow-up call, customer broke previous promise
  hardship          Medical/job-loss hardship, agent offers payment plan
  dispute           Customer disputes the amount owed
  already_paid      Customer claims to have already paid
  wrong_person      Debt called to wrong person / wrong number
  aggressive        Customer becomes hostile, agent handles it
  poor_agent        Agent misses key steps (Mini Miranda, verification)
  great_agent       Textbook perfect call — high scorer
  identity_fraud    Customer claims fraud / identity theft
  escalation        Customer demands supervisor / threatens legal action
  foreign_language  Customer initially non-cooperative, mix of Hindi/English
"""

import argparse
import json
import os
import random
import sys
from datetime import datetime
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from backend.config import get_settings
import sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")


SCENARIOS = {
    "ptp_made": {
        "desc": "Customer agrees to pay — promise to pay made, date confirmed",
        "ptp_range": (7, 9),
        "outcome": "Promise to pay agreed",
    },
    "ptp_broken": {
        "desc": "Follow-up call — customer made previous promise but did not pay",
        "ptp_range": (4, 6),
        "outcome": "Previous PTP broken, partial commitment on new date",
    },
    "hardship": {
        "desc": "Customer has genuine hardship (job loss or medical), open to instalment plan",
        "ptp_range": (5, 7),
        "outcome": "Instalment plan discussed, soft commitment",
    },
    "dispute": {
        "desc": "Customer disputes the balance amount, claims fees were added incorrectly",
        "ptp_range": (2, 4),
        "outcome": "Dispute raised, escalated to review team",
    },
    "already_paid": {
        "desc": "Customer insists the debt was already settled and can provide reference",
        "ptp_range": (1, 2),
        "outcome": "Customer claims paid, verification needed",
    },
    "wrong_person": {
        "desc": "Debt called to wrong number — third party answers or wrong name",
        "ptp_range": (1, 1),
        "outcome": "Call ended — wrong contact",
    },
    "aggressive": {
        "desc": "Customer becomes verbally aggressive, agent de-escalates professionally",
        "ptp_range": (3, 5),
        "outcome": "Partial de-escalation, call ended without agreement",
    },
    "poor_agent": {
        "desc": "Agent skips Mini Miranda, fails to verify identity properly, pushes too hard",
        "ptp_range": (4, 6),
        "outcome": "Call completed but agent missed compliance steps",
    },
    "great_agent": {
        "desc": "Textbook perfect call — all compliance steps followed, empathetic, clear outcome",
        "ptp_range": (7, 9),
        "outcome": "PTP confirmed with specific date and amount",
    },
    "identity_fraud": {
        "desc": "Customer claims the account was opened fraudulently — identity theft",
        "ptp_range": (1, 2),
        "outcome": "Fraud claim raised, account flagged for investigation",
    },
    "escalation": {
        "desc": "Customer demands to speak to a supervisor and threatens to file regulatory complaint",
        "ptp_range": (2, 3),
        "outcome": "Supervisor request noted, call escalated",
    },
    "foreign_language": {
        "desc": "Customer uses mixed Hindi-English, agent adapts, maintains compliance in English",
        "ptp_range": (5, 7),
        "outcome": "Payment arrangement partially discussed",
    },
}

AGENT_NAMES = [
    "Mike Thompson", "Sarah Johnson", "David Okafor", "Priya Sharma",
    "James Wilson", "Maria Garcia", "Alex Chen", "Rahul Patel",
]

CUSTOMER_NAMES = [
    "John Smith", "Emily Brown", "Robert Davis", "Jennifer Martinez",
    "Michael Lee", "Karen Taylor", "Daniel Anderson", "Lisa White",
    "Amit Kumar", "Fatima Al-Hassan", "Carlos Rivera", "Nadia Osei",
]

LOAN_TYPES  = ["personal loan", "credit card", "auto loan", "home equity line", "medical debt"]
AMOUNTS_DUE = [1200, 3500, 8750, 450, 12000, 2300, 6700, 950]

PROMPT_TEMPLATE = """\
You are a scriptwriter for a banking QA training system. Write a realistic debt collection call transcript.

SCENARIO: {scenario_desc}
EXPECTED OUTCOME: {outcome}
AGENT: {agent_name} (calling on behalf of First National Recovery Services)
CUSTOMER: {customer_name}
ACCOUNT: {loan_type}, outstanding balance ${amount_due:,}, {days_past_due} days past due
CALL DATE: {call_date}

Write a realistic 15-30 utterance call transcript in this exact format (one line per utterance):
[MM:SS] Agent: <text>
[MM:SS] Customer: <text>

Requirements:
- Start with Agent reading the Mini Miranda disclosure (or deliberately SKIP it if scenario is "poor_agent")
- Agent must verify identity (ask for name + date of birth, or last 4 SSN) — skip/rush if poor_agent
- Use realistic collection language — firm but professional (or aggressive if that's the scenario)
- Customer response must be authentic to the scenario — not too cooperative, not too scripted
- Include natural speech patterns: interruptions, hesitations ("um", "look", "I mean"), realistic pauses
- End with a clear outcome matching the scenario
- Timestamps should be realistic (calls run 3-8 minutes)
- Do NOT include any narrator text, stage directions or headers — just the transcript lines

The scenario is: {scenario_key}
"""


def _run_ollama(prompt: str, settings) -> str:
    from langchain_ollama import ChatOllama
    from langchain_core.messages import HumanMessage
    llm = ChatOllama(base_url=settings.ollama_base_url, model=settings.ollama_model, temperature=0.8)
    return llm.invoke([HumanMessage(content=prompt)]).content


def generate_transcript(scenario_key: str, settings) -> dict:
    scenario = SCENARIOS[scenario_key]
    agent    = random.choice(AGENT_NAMES)
    customer = random.choice(CUSTOMER_NAMES)
    loan     = random.choice(LOAN_TYPES)
    amount   = random.choice(AMOUNTS_DUE)
    days     = random.randint(30, 180)
    date     = datetime.now().strftime("%B %d, %Y")

    prompt = PROMPT_TEMPLATE.format(
        scenario_key=scenario_key,
        scenario_desc=scenario["desc"],
        outcome=scenario["outcome"],
        agent_name=agent,
        customer_name=customer,
        loan_type=loan,
        amount_due=amount,
        days_past_due=days,
        call_date=date,
    )

    transcript = _run_ollama(prompt, settings)

    return {
        "scenario":      scenario_key,
        "agent_name":    agent,
        "customer_name": customer,
        "loan_type":     loan,
        "amount_due":    amount,
        "days_past_due": days,
        "expected_ptp_range": scenario["ptp_range"],
        "expected_outcome":   scenario["outcome"],
        "transcript":    transcript.strip(),
    }


def main():
    parser = argparse.ArgumentParser(description="Generate synthetic debt collection call transcripts")
    parser.add_argument("--count",    type=int, default=10, help="Number of calls to generate")
    parser.add_argument("--scenario", type=str, default="all", help="Scenario key or 'all'")
    parser.add_argument("--out",      type=str, default="data/synthetic", help="Output directory")
    args = parser.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    settings = get_settings()
    print(f"Generating {args.count} transcript(s) → {out_dir}/")
    print(f"Model: {settings.ollama_model} @ {settings.ollama_base_url}\n")

    if args.scenario == "all":
        keys = list(SCENARIOS.keys())
    elif args.scenario in SCENARIOS:
        keys = [args.scenario]
    else:
        print(f"Unknown scenario '{args.scenario}'. Available: {', '.join(SCENARIOS)}")
        sys.exit(1)

    generated = 0
    errors    = 0

    for i in range(args.count):
        key = keys[i % len(keys)]
        print(f"[{i+1}/{args.count}] Generating: {key} ...", end=" ", flush=True)
        try:
            result = generate_transcript(key, settings)

            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            stem = f"{ts}_{key}_{i:03d}"

            # Save transcript as .txt (paste into upload tab)
            txt_path = out_dir / f"{stem}.txt"
            txt_path.write_text(result["transcript"], encoding="utf-8")

            # Save metadata as .json
            meta_path = out_dir / f"{stem}.json"
            meta_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")

            print(f"OK → {txt_path.name}")
            generated += 1
        except Exception as e:
            print(f"FAILED — {e}")
            errors += 1

    print(f"\nDone. {generated} generated, {errors} failed.")
    print(f"Transcripts saved to: {out_dir.resolve()}")
    print("\nTo process them: paste each .txt into Upload → Paste transcript tab,")
    print("or run: python scripts/batch_process.py --dir data/synthetic")


if __name__ == "__main__":
    main()
