"""Side-by-side evaluation as a regression guard (AI_OPPORTUNITIES_PLAN.md §2.1, §2.2).

Runs offline with the mock provider. The numbers themselves are reported by
``make ai-eval``; here we only pin the properties that must never regress."""

from __future__ import annotations

from app.ai.evaluation.side_by_side import evaluate, render
from app.ai.providers.mock import MockLLMProvider


def test_new_approaches_never_suggest_a_wrong_line_or_vendor() -> None:
    results = evaluate(MockLLMProvider())
    for tallies in results.values():
        for t in tallies:
            assert t.wrong == 0, (t.approach, t.misses)


def test_new_approaches_beat_todays_rules_on_every_set() -> None:
    results = evaluate(MockLLMProvider())
    for section, tallies in results.items():
        today, *new = tallies
        assert all(t.correct > today.correct for t in new), section
    held_out = results["line_matching_held_out_set"]
    assert held_out[2].correct >= held_out[1].correct  # AI tier adds on top of rules
    assert held_out[1].ai_calls == 0  # the rules tier never calls a model


def test_report_renders() -> None:
    text = render(evaluate(MockLLMProvider()))
    assert "| today (exact wording) |" in text and "held out" in text.lower()
