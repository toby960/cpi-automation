"""Side-by-side evaluation: today's rules vs the new rules tier vs rules + AI.

    make ai-eval                      # mock provider (offline, deterministic)
    LLM_PROVIDER=openai make ai-eval  # a real model, if configured (costs tokens)

No database. Uses the same functions as the product (similarity ranking, the AI
shortlist, candidate-id validation) on the fictional labelled cases in ``dataset.py``.
For each approach it counts: correct, wrong (a suggestion that is not the right line),
and no suggestion (left for a person). Wrong is what matters most: an unmatched line
costs a few minutes; a wrong suggestion a person trusts costs money.
"""

from __future__ import annotations

import json
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

from app.ai.evaluation.dataset import (
    HOLDOUT_LINE_CASES,
    LINE_CASES,
    VENDOR_CASES,
    VENDORS,
    LineCase,
)
from app.ai.providers.base import LLMProvider, ProviderError, TaskRequest
from app.ai.tasks import LineMatchOut
from app.modules.ai_assist import validation
from app.modules.ai_assist.lines import ai_shortlist
from app.modules.invoices.service import _norm_vendor
from app.modules.matching import similarity
from app.modules.matching.engine import normalize_text


@dataclass
class Tally:
    approach: str
    correct: int = 0
    wrong: int = 0
    none: int = 0
    ai_calls: int = 0
    ms: float = 0.0
    misses: list[str] = field(default_factory=list)

    @property
    def total(self) -> int:
        return self.correct + self.wrong + self.none

    def add(self, case_name: str, got: int | str | None, expected: int | str | None) -> None:
        if got is None:
            if expected is None:
                self.correct += 1  # correctly left alone
            else:
                self.none += 1
                self.misses.append(f"{case_name}: no suggestion")
        elif got == expected:
            self.correct += 1
        else:
            self.wrong += 1
            self.misses.append(f"{case_name}: suggested {got!r}, expected {expected!r}")


# --- Line matching -----------------------------------------------------------------------


def baseline_line(case: LineCase) -> int | None:
    """Today's engine (_map_lines): identical normalized description, else unmatched.
    (The single-line and same-material rules do not apply to multi-line POs.)"""
    hits = [
        i
        for i, c in enumerate(case.candidates)
        if normalize_text(c) == normalize_text(case.wording)
    ]
    return hits[0] if len(hits) == 1 else None


def rules_line(case: LineCase) -> int | None:
    ranked = similarity.rank(case.wording, [(str(i), c) for i, c in enumerate(case.candidates)])
    best = similarity.confident(ranked)
    return int(best.id) if best else None


def ai_line(provider: LLMProvider, tally: Tally) -> Callable[[LineCase], int | None]:
    def run(case: LineCase) -> int | None:
        rules = rules_line(case)
        if rules is not None:
            return rules
        ranked = similarity.rank(case.wording, [(str(i), c) for i, c in enumerate(case.candidates)])
        shortlist = ai_shortlist(ranked)
        if not shortlist:
            return None
        tally.ai_calls += 1
        try:
            raw = provider.run_task(
                TaskRequest(
                    "line_match",
                    {
                        "line": {"description": case.wording, "unit": None},
                        "candidates": [
                            {"id": cid, "description": case.candidates[int(cid)], "unit": None}
                            for cid in shortlist
                        ],
                    },
                )
            ).raw
            out = LineMatchOut.model_validate(raw)
        except (ProviderError, ValueError):
            return None
        choice = validation.choice_in(out.choice_id, shortlist)
        return int(choice) if choice is not None else None

    return run


# --- Vendors -------------------------------------------------------------------------------------


def baseline_vendor(printed: str) -> str | None:
    """Today's resolve_vendor: exact match after removing company suffixes."""
    hits = [v for v in VENDORS if _norm_vendor(v) == _norm_vendor(printed)]
    return hits[0] if len(hits) == 1 else None


def rules_vendor(printed: str) -> str | None:
    """New: best-scoring active vendor above the suggestion threshold (top-1 shown first)."""
    from app.modules.ai_assist.candidates import MIN_VENDOR_SCORE

    scored = sorted(((similarity.vendor_score(printed, v), v) for v in VENDORS), reverse=True)
    return scored[0][1] if scored and scored[0][0] >= MIN_VENDOR_SCORE else None


# --- Runner --------------------------------------------------------------------------------------


def _score_lines(
    tally: Tally, cases: tuple[LineCase, ...], picker: Callable[[LineCase], int | None]
) -> Tally:
    start = time.perf_counter()
    for c in cases:
        tally.add(c.name, picker(c), c.expected)
    tally.ms = round((time.perf_counter() - start) * 1000, 1)
    return tally


def _line_section(provider: LLMProvider, cases: tuple[LineCase, ...]) -> list[Tally]:
    t_ai = Tally(f"new: rules + AI ({provider.name})")
    return [
        _score_lines(Tally("today (exact wording)"), cases, baseline_line),
        _score_lines(Tally("new: rules tier"), cases, rules_line),
        _score_lines(t_ai, cases, ai_line(provider, t_ai)),
    ]


def _score_vendors(tally: Tally, picker: Callable[[str], str | None]) -> Tally:
    start = time.perf_counter()
    for c in VENDOR_CASES:
        tally.add(c.name, picker(c.printed), c.expected)
    tally.ms = round((time.perf_counter() - start) * 1000, 1)
    return tally


def evaluate(provider: LLMProvider) -> dict[str, list[Tally]]:
    return {
        "line_matching_tuning_set": _line_section(provider, LINE_CASES),
        "line_matching_held_out_set": _line_section(provider, HOLDOUT_LINE_CASES),
        "vendor_resolution": [
            _score_vendors(Tally("today (exact name)"), baseline_vendor),
            _score_vendors(Tally("new: similarity"), rules_vendor),
        ],
    }


def render(results: dict[str, list[Tally]]) -> str:
    out = []
    for section, tallies in results.items():
        n = tallies[0].total
        out.append(f"\n## {section.replace('_', ' ').title()} ({n} labelled cases)\n")
        out.append("| Approach | Correct | Wrong | No suggestion | AI calls | Time (ms) |")
        out.append("|---|---:|---:|---:|---:|---:|")
        for t in tallies:
            out.append(
                f"| {t.approach} | {t.correct} ({round(100 * t.correct / n)}%) | {t.wrong} "
                f"| {t.none} | {t.ai_calls} | {t.ms} |"
            )
        for t in tallies:
            if t.misses:
                out.append(
                    f"\n<details><summary>{t.approach}: {len(t.misses)} miss(es)</summary>\n"
                )
                out.extend(f"- {m}" for m in t.misses)
                out.append("\n</details>")
    return "\n".join(out)


def main() -> int:
    from app.ai.providers.factory import get_llm_provider

    results = evaluate(get_llm_provider())
    if "--json" in sys.argv:
        print(json.dumps({k: [asdict(t) for t in v] for k, v in results.items()}, indent=2))
    else:
        print("# AI assistance: side-by-side evaluation (fictional cases)")
        print(render(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
