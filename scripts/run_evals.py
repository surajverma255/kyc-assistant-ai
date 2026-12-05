"""Run the evals. Exit code is non-zero if a gate fails, so CI can block a merge.

  uv run python scripts/run_evals.py                 # pipeline evals (no LLM, free)
  uv run python scripts/run_evals.py --extraction    # also call the real LLM (Groq)
"""
import argparse
import sys
import time

from kyc_agent.evals import load_cases, run_extraction_evals, run_pipeline_evals

parser = argparse.ArgumentParser()
parser.add_argument("--extraction", action="store_true")
args = parser.parse_args()

ok = True
report = run_pipeline_evals()
print(f"PIPELINE: {sum(r.passed for r in report.results)}/{len(report.results)} correct, "
      f"{len(report.under_triaged)} under-triaged")
for r in report.failures:
    print(f"  FAIL {r.case_id}: expected {r.expected}, got {r.actual}  ({r.detail})")
ok &= report.gate_passed()

if args.extraction:
    from kyc_agent.extraction import extract_identity  # real LLM

    def paced(text):
        time.sleep(2)  # stay under the free-tier rate limit
        return extract_identity(text)

    ex = run_extraction_evals(paced, load_cases())
    print(f"EXTRACTION: overall {ex.overall:.1%}")
    for name in ex.per_field:
        print(f"  {name:15} {ex.field_accuracy(name):.1%}")
    for miss in ex.misses:
        print("  MISS", miss)
    ok &= ex.gate_passed()

print("GATE:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
