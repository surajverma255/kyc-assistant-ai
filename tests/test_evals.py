"""The eval harness is itself code, so it gets tests: including proof that it can FAIL."""
from kyc_agent import graph as graph_module
from kyc_agent.evals import (STRICTNESS, load_cases, run_extraction_evals, run_pipeline_case,
                             run_pipeline_evals)
from kyc_agent.schemas import ExtractedIdentity


def test_golden_set_is_big_enough_and_covers_every_outcome():
    cases = load_cases()
    assert len(cases) >= 20
    assert {c["expected_status"] for c in cases} == set(STRICTNESS)
    assert len({c["id"] for c in cases}) == len(cases)  # ids are unique


def test_pipeline_gate_all_golden_cases_route_correctly():
    report = run_pipeline_evals()
    assert report.under_triaged == []
    assert report.failures == [], [(r.case_id, r.expected, r.actual) for r in report.failures]


def test_eval_flags_an_unsafe_approval_as_under_triage():
    case = {**load_cases()[0], "expected_status": "rejected"}  # clean case, but we demand reject
    result = run_pipeline_case(case)
    assert result.actual == "auto_approved" and result.under_triaged and not result.passed


def test_eval_catches_a_regression_in_the_rules(monkeypatch):
    """Break the rules engine on purpose; the golden set must notice."""
    monkeypatch.setattr(graph_module, "validate_identity", lambda identity: [])
    report = run_pipeline_evals()
    broken = {r.case_id for r in report.failures}
    assert {"expired_document", "underage_applicant", "future_dob"} <= broken
    assert report.under_triaged and not report.gate_passed()


def test_stubs_are_restored_after_a_run():
    before = graph_module.extract_identity
    run_pipeline_case(load_cases()[0])
    assert graph_module.extract_identity is before


def _perfect(cases):
    by_text = {c["ocr_text"]: ExtractedIdentity.model_validate(c["expected_identity"]) for c in cases}
    return lambda text: by_text[text]


def test_extraction_scorer_gives_full_marks_to_a_perfect_extractor():
    cases = load_cases()
    report = run_extraction_evals(_perfect(cases), cases)
    assert report.overall == 1.0 and report.gate_passed() and report.misses == []


def test_one_wrong_id_number_fails_the_gate_even_if_overall_accuracy_is_high():
    cases = load_cases()
    perfect = _perfect(cases)

    target = next(c["ocr_text"] for c in cases if c["id"] == "clean_low_risk")

    def one_bad_id(text):  # swaps two digits in exactly one case
        out = perfect(text)
        if text == target:
            return out.model_copy(update={"id_number": "K7654312"})
        return out

    report = run_extraction_evals(one_bad_id, cases)
    assert report.overall >= 0.95          # looks fine on average...
    assert not report.gate_passed()        # ...but a wrong ID is unacceptable
    assert any("id_number" in m for m in report.misses)
