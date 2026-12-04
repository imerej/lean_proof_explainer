"""Corrupted claims refuted by Lean, and the `corrupted` control strategy end to end.

The Lean test runs on the core-Lean fixture and skips without `lake`."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from lpe import cli
from lpe.contrast import Contrasts, Probe, Verdict
from lpe.corrupt import (
    REFUTERS,
    Corruption,
    Corruptions,
    CorruptionRunner,
    claim_of,
    claims,
    interpret,
    mutations,
    refute_tactics,
    render,
)
from lpe.explain import corrupt_explanation, explain
from lpe.extract import ProofNode, find_declaration
from lpe.llm import LLM

from test_decoy import FakeChecker

FIXTURE = Path(__file__).parent / "fixtures" / "Toy.lean"
PROJECT = Path(__file__).resolve().parent.parent / "lean"
needs_lean = pytest.mark.skipif(shutil.which("lake") is None or not PROJECT.exists(), reason="needs lake")


def _claim(text: str, column: int = 0):
    c = claim_of(ProofNode(text, line=3, column=column))
    return (c.keyword, c.text, c.col) if c else None


def test_claims_of_the_usual_forms():
    assert _claim("have h : a ≤ b := by") == ("have", "a ≤ b", 0)
    assert _claim("have h (x : ℕ) (hx : 0 < x) : f x ≤ g x := fun x hx => foo") == ("have", "f x ≤ g x", 0)
    assert _claim("obtain ⟨k, hk⟩ : ∃ k, n = 2 * k := h") == ("obtain", "∃ k, n = 2 * k", 0)
    assert _claim("suffices h : 0 < n by") is None  # the next step proves the claim instead of using it
    assert _claim("replace h : n ≠ 0 := by omega") == ("replace", "n ≠ 0", 0)
    # A bullet: the tactic, and so Lean's position, starts after `· `.
    assert _claim("· have : 2 ≤ n := by omega", column=4) == ("have", "2 ≤ n", 6)
    # No claim stated: nothing to corrupt.
    assert _claim("have := Nat.le_add_right b c") is None
    assert _claim("rw [h]") is None
    assert _claim("haveI : Fact p.Prime := ⟨hp⟩") is None


def test_claims_of_a_proof_in_order():
    d = find_declaration(FIXTURE, "Toy.add_comm'")
    [c] = claims(d)
    assert (c.line, c.col, c.text) == (3, 2, "m + (k + 1) = (m + k) + 1")
    assert (c.probe_line, c.probe_col) == (5, 2)  # tested at `rw [h, ih]`, where `h` is a hypothesis


def test_mutations_are_near_misses_of_each_kind():
    ms = mutations("a < b ∧ 2 ≤ n - 1 ∧ x * y ≥ 0", limit=6)
    kinds = [m.kind for m in ms]
    assert kinds[:4] == ["strict", "off_by_one", "operator", "reverse"]  # every kind represented first
    assert {m.text for m in ms} >= {"a ≤ b ∧ 2 ≤ n - 1 ∧ x * y ≥ 0", "a < b ∧ 3 ≤ n - 1 ∧ x * y ≥ 0",
                                    "a ≥ b ∧ 2 ≤ n - 1 ∧ x * y ≥ 0"}
    assert len(ms) == 6 and len({m.text for m in ms}) == 6
    # Identifiers containing digits, subscripts, `:=`, `<;>`, `→` and `=>` are left alone.
    assert [m.text for m in mutations("h2.le → x₁ = y")] == ["h2.le → x₁ ≠ y"]
    assert [m.text for m in mutations("0 < n")] == ["0 ≤ n", "1 < n", "0 ≥ n"]
    assert [m.text for m in mutations("(f := g) = h")] == ["(f := g) ≠ h"]


def test_refutation_tactics_wrap_the_negation():
    tacs = refute_tactics("n < 2")
    assert len(tacs) == len(REFUTERS)
    assert tacs[0] == "have : ¬ (n < 2) := by decide"
    assert tacs[1] == "have : ¬ (n < 2) := by intro lpe_bad; omega"


def _probe(line, col, results: dict[str, str]):
    """A probe in which the refutation of each claim text has the given status."""
    verdicts = []
    for text, status in results.items():
        for i, tac in enumerate(refute_tactics(text)):
            verdicts.append(Verdict(tac, status if i == 1 else "failed"))
    return Probe(line, col, "⊢ goal", verdicts)


def test_interpret_keeps_only_refuted_variants_of_a_consistent_context():
    d = find_declaration(FIXTURE, "Toy.add_comm'")
    [c] = claims(d)
    ms = mutations(c.text)
    plan = {(c.probe_line, c.probe_col): (c, ms)}
    statuses = {c.text: "failed", ms[0].text: "progress", ms[1].text: "failed"}
    corr = interpret(plan, Contrasts([_probe(c.probe_line, c.probe_col, statuses)]), [])
    assert (corr.items[0].line, corr.items[0].col) == (c.line, c.col)  # reported at the claim
    assert [x.status for x in corr.items[:2]] == ["refuted", "open"]
    assert corr.items[0].refuted_by == "intro h; omega"
    assert corr.pick() == corr.items[0]
    # If the original claim is refuted as well, the context is contradictory: skip the claim.
    statuses[c.text] = "progress"
    corr = interpret(plan, Contrasts([_probe(c.probe_line, c.probe_col, statuses)]), [])
    assert corr.items == [] and "refuted too" in corr.skipped[0]["reason"]
    # Lean did not report the position at all.
    corr = interpret(plan, Contrasts([]), [])
    assert "no tactic" in corr.skipped[0]["reason"]


def test_pick_prefers_nearest_kind_then_proof_order():
    mk = lambda line, kind, status="refuted": Corruption(line, 0, "c", kind, "c'", "x", status)  # noqa: E731
    corr = Corruptions([mk(1, "operator"), mk(5, "off_by_one"), mk(3, "off_by_one"), mk(0, "strict", "open")])
    assert (corr.pick().line, corr.pick().kind) == (3, "off_by_one")
    assert Corruptions.from_json(corr.to_json()) == corr
    assert Corruptions([mk(0, "strict", "open")]).pick() is None


@needs_lean
def test_lean_refutes_near_misses_on_the_fixture(tmp_path):
    runner = CorruptionRunner(PROJECT, cache_dir=tmp_path)
    corr = runner.corruptions(find_declaration(FIXTURE, "Toy.add_comm'"))
    assert corr.error == ""
    got = {x.corrupted: x.status for x in corr.items}
    assert got["m + (k + 2) = (m + k) + 1"] == "refuted"
    # True when k = 0: a variant that is not always false is never counted as a corruption.
    assert got["m + (k + 1) = (m - k) + 1"] == "open"
    assert corr.pick().corrupted == "m + (k + 2) = (m + k) + 1"
    # `b < b + c` is false only when c = 0, so it is not refuted under the theorem's hypotheses;
    # `b > b + c` contradicts the claim and is.
    other = runner.corruptions(find_declaration(FIXTURE, "Toy.le_add_of_le"))
    got = {x.corrupted: x.status for x in other.items}
    assert got["b < b + c"] == "open" and got["b > b + c"] == "refuted"
    assert other.pick().kind == "reverse"
    assert "not refuted" in render(other)
    # Cached: a second call reads the result back.
    assert runner.corruptions(find_declaration(FIXTURE, "Toy.add_comm'")) == corr


# ------------------------------------------------------------ the corrupted strategy


CORRUPTION = Corruption(3, 2, "m + (k + 1) = (m + k) + 1", "off_by_one", "m + (k + 2) = (m + k) + 1", "1 → 2",
                        "refuted", "intro h; omega")  # fmt: skip


def _explainer(system, messages):
    user = messages[0]["content"]
    if "false variant" in system:
        return "EXPLAINS-ADD-COMM with k + 2" if "k + 2" in user else "unchanged"
    return "EXPLAINS-ADD-COMM" if "add_comm'" in user else "EXPLAINS-LE-ADD"


def _rebuilder(system, messages):
    """Follows the explanation: rebuilds only from a correct one."""
    user = messages[0]["content"]
    for name, marker in (("add_comm'", "EXPLAINS-ADD-COMM"), ("le_add_of_le", "EXPLAINS-LE-ADD")):
        if f"theorem {name}" in user and marker in user and "k + 2" not in user:
            return f"```lean\n{find_declaration(FIXTURE, f'Toy.{name}').proof}\n```"
    return "```lean\nrfl\n```"


def test_corrupt_explanation_edits_the_flat_one():
    d = find_declaration(FIXTURE, "Toy.add_comm'")
    llm = LLM("mock:x", cache_dir=None)
    llm.set_mock(_explainer)
    ex = corrupt_explanation(d, explain(d, "flat", llm), CORRUPTION, llm)
    assert ex.strategy == "corrupted" and ex.text == "EXPLAINS-ADD-COMM with k + 2" and ex.calls == 2
    assert ex.trace[0]["corrupted"] == CORRUPTION.corrupted and ex.trace[0]["changed"] is True
    assert ex.trace[0]["base"] == "flat"


class FakeCorrupter:
    def __init__(self, *args, **kwargs):
        pass

    def corruptions(self, decl):
        return Corruptions([CORRUPTION]) if "add_comm'" in decl.name else Corruptions()  # none for the other


def test_run_report_and_export_with_corrupted(tmp_path, monkeypatch, capsys):
    project = tmp_path / "lean"
    mathlib = project / ".lake" / "packages" / "mathlib"
    mathlib.mkdir(parents=True)
    shutil.copy(FIXTURE, mathlib / "Toy.lean")
    bench = tmp_path / "bench.toml"
    bench.write_text(
        '[[theorem]]\nname = "Toy.add_comm\'"\nfile = "Toy.lean"\n\n'
        '[[theorem]]\nname = "Toy.le_add_of_le"\nfile = "Toy.lean"\n',
        encoding="utf-8",
    )
    real_llm = cli.LLM

    def fake_llm(spec, cache_dir=None):
        llm = real_llm(spec, cache_dir=None)
        llm.set_mock(_explainer if spec == "mock:explainer" else _rebuilder)
        return llm

    monkeypatch.setattr(cli, "LLM", fake_llm)
    monkeypatch.setattr(cli, "LeanChecker", FakeChecker)
    monkeypatch.setattr(cli, "CorruptionRunner", FakeCorrupter)
    out = tmp_path / "results.jsonl"
    cli.main([
        "--project", str(project), "run", str(bench),
        "--explainer", "mock:explainer", "--reconstructor", "mock:rebuilder",
        "--strategies", "none,flat,corrupted", "--mask", "off", "--feedback", "0",
        "--out", str(out),
    ])  # fmt: skip
    printed = capsys.readouterr().out
    assert "Toy.le_add_of_le" in printed and "no claim of the proof has a variant Lean refutes" in printed
    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    got = {(r["theorem"], r["strategy"]): r for r in rows}
    assert ("Toy.le_add_of_le", "corrupted") not in got
    bad = got[("Toy.add_comm'", "corrupted")]
    assert bad["explanation"] == "EXPLAINS-ADD-COMM with k + 2" and not bad["success"]
    assert bad["trace"][0]["claim"] == CORRUPTION.claim
    assert got[("Toy.add_comm'", "flat")]["success"]

    cli.main(["report", str(out)])
    report = capsys.readouterr().out
    assert "Corrupted-step control" in report
    assert "| no | 1 | 0 | 1 | 0 | 0 | +100% |" in report

    # A corrupted explanation is a control, never a training target.
    records = tmp_path / "records.jsonl"
    cli.main(["export", str(out), "--out", str(records)])
    exported = [json.loads(line) for line in records.read_text(encoding="utf-8").splitlines()]
    assert exported and all("k + 2" not in json.dumps(r) for r in exported)

    # Hard negatives: the flat explanation preferred over its corrupted edit, whatever either rebuilt.
    pairs_out = tmp_path / "pairs.jsonl"
    cli.main(["export", str(out), "--out", str(pairs_out), "--format", "pairs", "--hard-negatives"])
    pairs = [json.loads(line) for line in pairs_out.read_text(encoding="utf-8").splitlines()]
    hard = [x for x in pairs if x["meta"].get("kind") == "corrupted"]
    assert len(hard) == 1
    assert hard[0]["chosen"] == "EXPLAINS-ADD-COMM" and hard[0]["rejected"] == "EXPLAINS-ADD-COMM with k + 2"
    assert hard[0]["meta"]["corrupted"] == CORRUPTION.corrupted and hard[0]["meta"]["rejected_rebuilt"] is False
    cli.main(["export", str(out), "--out", str(pairs_out), "--format", "pairs"])
    assert "k + 2" not in pairs_out.read_text(encoding="utf-8")
