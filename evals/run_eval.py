"""Evaluation harness for OpsDesk triage.

Runs the full multi-agent triage over the labeled dataset and reports quality
metrics, including a simple confidence-calibration error. Requires Ollama and
the MCP servers (npx) to be available.

Usage:
    cd opsdesk-ai
    PYTHONPATH=backend/src python evals/run_eval.py --limit 3
"""

import argparse
import asyncio
import json
from pathlib import Path

from opsdesk.db import list_tickets, seed_db
from opsdesk.service import triage_ticket

DATASET = Path(__file__).with_name("dataset.json")


def load_dataset() -> dict[str, dict]:
    return json.loads(DATASET.read_text())["tickets"]


async def run(tickets: list[int]) -> list[dict]:
    results = []
    for tid in tickets:
        print(f"-> triaging ticket {tid} ...")
        out = await triage_ticket(tid)
        results.append(out)
        print(
            f"   severity={out['report']['severity']} "
            f"confidence={out['report']['confidence']:.2f} qa.ok={out['qa']['ok']}"
        )
    return results


def score(results: list[dict], dataset: dict[str, dict]) -> dict:
    total = len(results)
    if total == 0:
        return {}

    qa_pass = sum(1 for r in results if r["qa"]["ok"])
    with_evidence = sum(1 for r in results if r["report"]["evidence"])
    avg_conf = sum(r["report"]["confidence"] for r in results) / total

    severity_hits = 0
    citation_hits = 0
    calibration = 0.0
    comparable = 0

    for r in results:
        tid = str(r["report"]["ticket_id"])
        expected = dataset.get(tid)
        if not expected:
            continue
        comparable += 1
        expected_sev = expected.get("severity")
        correct = r["report"]["severity"] == expected_sev
        severity_hits += int(correct)
        calibration += abs(r["report"]["confidence"] - (1.0 if correct else 0.0))

        runbook = expected.get("runbook")
        if runbook:
            sources = [e["source"] for e in r["report"]["evidence"]]
            citation_hits += int(any(runbook in s for s in sources))

    by_sev: dict[str, int] = {}
    for r in results:
        sev = r["report"]["severity"]
        by_sev[sev] = by_sev.get(sev, 0) + 1

    return {
        "tickets": total,
        "qa_pass_rate": round(qa_pass / total, 3),
        "evidence_coverage": round(with_evidence / total, 3),
        "avg_confidence": round(avg_conf, 3),
        "severity_distribution": by_sev,
        "severity_accuracy": round(severity_hits / comparable, 3) if comparable else None,
        "citation_accuracy": round(citation_hits / comparable, 3) if comparable else None,
        "confidence_calibration_error": round(calibration / comparable, 3) if comparable else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=3)
    parser.add_argument("--out", default="evals/eval_results.json")
    args = parser.parse_args()

    seed_db()
    dataset = load_dataset()
    existing = {str(t["id"]) for t in list_tickets()}
    ticket_ids = [int(tid) for tid in dataset if tid in existing][: args.limit]
    print(f"Evaluating {len(ticket_ids)} ticket(s): {ticket_ids}")

    results = asyncio.run(run(ticket_ids))
    summary = score(results, dataset)

    print("\n=== SUMMARY ===")
    print(json.dumps(summary, indent=2))

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"summary": summary, "results": results}, indent=2))
    print(f"\nSaved detailed results to {out}")


if __name__ == "__main__":
    main()
