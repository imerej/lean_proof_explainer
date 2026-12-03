"""Goal-state extraction and the `grounded` strategy. Lean-dependent tests skip without `lake`."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from lpe.explain import explain
from lpe.extract import find_declaration, parse_proof_tree
from lpe.goals import GoalExtractor, ProofStates, TacticState, annotate, parse_records, proof_first_line, render_goals
from lpe.llm import LLM

FIXTURE = Path(__file__).parent / "fixtures" / "Toy.lean"
PROJECT = Path(__file__).resolve().parent.parent / "lean"
needs_lean = pytest.mark.skipif(shutil.which("lake") is None or not PROJECT.exists(), reason="needs lake")


def _record(line, col, kind, before, after, end_line=None, end_col=0):
    return json.dumps(
        {"line": line, "col": col, "endLine": end_line or line, "endCol": end_col, "kind": kind,
         "before": before, "after": after}
    )


def test_proof_first_line_points_into_spliced_source():
    d = find_declaration(FIXTURE, "Toy.le_add_of_le")
    lines = d.original_source.splitlines()
    assert lines[proof_first_line(d) - 1].strip() == d.proof.splitlines()[0]


def test_parse_records_converts_to_proof_coordinates():
    d = find_declaration(FIXTURE, "Toy.le_add_of_le")
    first = proof_first_line(d)
    out = "\n".join(
        [
            _record(first - 1, 58, "by", ["G"], []),  # header line: dropped
            _record(first, d.proof_indent, "Lean.Parser.Tactic.tacticSeq", ["G"], []),
            _record(first, d.proof_indent, "Lean.Parser.Tactic.tacticHave__", ["G"], ["G'"]),
            "some stray line",
            _record(first + 1, d.proof_indent, "Lean.Parser.Tactic.exact", ["G'"], []),
        ]
    )
    recs = parse_records(out, d)
    assert [(r.line, r.col, r.kind.split(".")[-1]) for r in recs] == [
        (0, 0, "tacticSeq"),
        (0, 0, "tacticHave__"),
        (1, 0, "exact"),
    ]
    states = ProofStates(recs)
    assert states.initial == ["G"]
    assert states.at(0).kind.endswith("tacticHave__")  # wrappers lose to the real tactic
    assert states.to_json() and ProofStates.from_json(states.to_json()).tactics == recs


def test_render_goals_shortens_long_states():
    assert render_goals([]) == "no goals remain"
    hyps = "\n".join(f"h{i} : x{i} = {i}" for i in range(200))
    text = render_goals([f"case pos\n{hyps}\n⊢ P"], limit=300)
    assert "case pos" in text and "⊢ P" in text and "h5 :" not in text and "omitted" in text
    wrapped = render_goals([f"{hyps}\n⊢ a * b =\n    b * a"], limit=300)
    assert wrapped.startswith("⊢ a * b =\n    b * a")  # a target spanning two lines is kept whole


def test_annotate_shows_case_goals_and_step_results():
    d = find_declaration(FIXTURE, "Toy.add_comm'")
    root = parse_proof_tree(d.proof)
    induction = root.children[0]
    zero, succ = induction.children
    states = ProofStates(
        [
            TacticState(induction.line, induction.column, 6, 0, "Lean.Parser.Tactic.induction", ["⊢ m + n = n + m"], []),
            TacticState(zero.line, zero.column, zero.line, 9, "null", ["case zero\n⊢ m + 0 = 0 + m"], []),
            TacticState(succ.line, succ.column, succ.line, 9, "null", ["case succ\n⊢ S"], []),
        ]
    )
    text = annotate(induction, states)
    assert "Goal before this part" in text and "m + n = n + m" in text
    assert "goal of `| zero => simp`" in text and "m + 0 = 0 + m" in text  # case goal, not "no goals"
    assert annotate(root, states).startswith("Goal before this part")  # root falls back to the initial goal


def test_bullet_shows_only_the_goal_it_focuses_on():
    proof = "cases h\n· simp\n  exact a\n· exact b"
    root = parse_proof_tree(proof)
    cases, first, second = root.children
    both = ["case inl\n⊢ P", "case inr\n⊢ Q"]
    states = ProofStates(
        [
            TacticState(cases.line, cases.column, 0, 7, "Lean.Parser.Tactic.cases", ["⊢ P ∨ Q → R"], both),
            TacticState(first.line, first.column, 2, 9, "Lean.cdot", both, ["case inr\n⊢ Q"]),
            TacticState(first.children[0].line, 2, 2, 9, "Lean.Parser.Tactic.exact", ["case inl\n⊢ P'"], []),
            TacticState(second.line, second.column, 3, 9, "Lean.cdot", ["case inr\n⊢ Q"], []),
        ]
    )
    part = annotate(first, states)
    assert "case inl" in part and "case inr" not in part.split("Goals along")[0]  # Lean listed both
    whole = annotate(root, states)
    assert whole.count("case inr") == 2  # after `cases`, and as the goal of the second bullet only
    assert "goal of `· simp`:\n```\ncase inl\n⊢ P\n```" in whole


def test_grounded_strategy_puts_goal_states_in_prompts():
    d = find_declaration(FIXTURE, "Toy.le_add_of_le")
    root = parse_proof_tree(d.proof)
    have, exact = root.children
    states = ProofStates(
        [
            TacticState(have.line, have.column, have.line, 40, "Lean.Parser.Tactic.tacticHave__", ["h : a ≤ b\n⊢ a ≤ b + c"],
                        ["h : a ≤ b\nhb : b ≤ b + c\n⊢ a ≤ b + c"]),
            TacticState(exact.line, exact.column, exact.line, 20, "Lean.Parser.Tactic.exact", ["…"], []),
        ]
    )
    llm = LLM("mock:x", cache_dir=None)
    prompts: list[str] = []
    llm.set_mock(lambda system, messages: prompts.append(messages[0]["content"]) or "expl")
    ex = explain(d, "grounded", llm, states=states)
    assert ex.strategy == "grounded" and ex.calls == 1  # two leaves under the root: one call
    assert "hb : b ≤ b + c" in prompts[0] and "Goal before this part" in prompts[0]

    plain: list[str] = []
    llm.set_mock(lambda system, messages: plain.append(messages[0]["content"]) or "expl")
    explain(d, "recursive", llm)
    assert "Goal before" not in plain[0]  # the plain recursive pass is unchanged


def test_grounded_without_states_is_an_error():
    d = find_declaration(FIXTURE, "Toy.le_add_of_le")
    llm = LLM("mock:x", cache_dir=None)
    llm.set_mock(lambda s, m: "x")
    with pytest.raises(ValueError, match="goal states"):
        explain(d, "grounded", llm)
    with pytest.raises(ValueError, match="boom"):
        explain(d, "grounded", llm, states=ProofStates(error="boom"))


@needs_lean
def test_extractor_reads_real_goal_states(tmp_path):
    d = find_declaration(FIXTURE, "Toy.add_comm'")
    extractor = GoalExtractor(PROJECT, timeout=300, cache_dir=tmp_path)
    states = extractor.states(d)
    assert not states.error, states.error
    assert states.initial == ["m n : Nat\n⊢ m + n = n + m"]
    root = parse_proof_tree(d.proof)
    succ = root.children[0].children[1]
    have, rw, omega = succ.children
    assert "case succ" in states.for_node(succ).before[0]
    assert "h : m + (k + 1) = m + k + 1" in states.for_node(have).after[0]
    assert states.for_node(rw).after[0].endswith("⊢ k + m + 1 = k + 1 + m")
    assert states.for_node(omega).after == []
    assert list(tmp_path.glob("*.json"))  # cached
    assert extractor.states(d).tactics == states.tactics


# ------------------------------------------------------------ end to end, no Lean, no API


def test_run_with_grounded_strategy_offline(tmp_path, monkeypatch, capsys):
    from lpe import cli
    from lpe.lean_check import CheckResult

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

    class FakeChecker:
        def __init__(self, *args, **kwargs):
            pass

        def check(self, decl, proof):
            ok = proof.split() == decl.proof.split()
            return CheckResult(ok, "ok" if ok else "error", "" if ok else "error: type mismatch")

    class FakeExtractor:
        """States for add_comm' only; le_add_of_le simulates a failed extraction."""

        def __init__(self, *args, **kwargs):
            pass

        def states(self, decl):
            if "add_comm'" not in decl.name:
                return ProofStates(error="elaboration failed")
            return ProofStates([TacticState(0, 0, 6, 9, "Lean.Parser.Tactic.induction", ["GOAL-MARKER"], [])])

    def explainer(system, messages):
        return "GROUNDED" if "GOAL-MARKER" in messages[0]["content"] else "PLAIN"

    def rebuilder(system, messages):
        user = messages[0]["content"]
        if "GROUNDED" in user:
            return f"```lean\n{find_declaration(FIXTURE, 'Toy.add_comm' + chr(39)).proof}\n```"
        return "```lean\nrfl\n```"

    real_llm = cli.LLM

    def fake_llm(spec, cache_dir=None):
        llm = real_llm(spec, cache_dir=None)
        llm.set_mock(explainer if spec == "mock:explainer" else rebuilder)
        return llm

    monkeypatch.setattr(cli, "LLM", fake_llm)
    monkeypatch.setattr(cli, "LeanChecker", FakeChecker)
    monkeypatch.setattr(cli, "GoalExtractor", FakeExtractor)
    out = tmp_path / "results.jsonl"
    cli.main([
        "--project", str(project), "run", str(bench),
        "--explainer", "mock:explainer", "--reconstructor", "mock:rebuilder",
        "--strategies", "recursive,grounded", "--mask", "off", "--feedback", "0",
        "--out", str(out), "--cache", str(tmp_path / "cache" / "llm"),
    ])  # fmt: skip
    printed = capsys.readouterr().out
    assert "grounded   skipped, no goal states: elaboration failed" in printed
    rows = {(r["theorem"], r["strategy"]): r for r in map(json.loads, out.read_text(encoding="utf-8").splitlines())}
    assert set(rows) == {("Toy.add_comm'", "recursive"), ("Toy.le_add_of_le", "recursive"), ("Toy.add_comm'", "grounded")}
    assert rows[("Toy.add_comm'", "grounded")]["success"]
    assert not rows[("Toy.add_comm'", "recursive")]["success"]

    cli.main(["report", str(out)])
    assert "| grounded | no | 1 | 1 | 100% |" in capsys.readouterr().out

    cli.main(["--project", str(project), "goals", str(bench), "--theorem", "Toy.add_comm'"])
    shown = capsys.readouterr().out
    assert "GOAL-MARKER" in shown and "induction n with" in shown


def test_term_argument_on_following_lines_is_not_a_substep():
    proof = (
        "rw [foo]\n"
        "apply\n"
        "  bar_baz\n"
        "    (qux_one (h.trans\n"
        "      h'))\n"
        "    (quux _ _)\n"
        "refine\n"
        "  ⟨fun n => ?_, rfl⟩\n"
        "exact fun x => by\n"
        "  simp\n"
        "· exact h\n"
        "  done"
    )
    root = parse_proof_tree(proof)
    texts = [c.text for c in root.children]
    assert texts == [
        "rw [foo]",
        "apply bar_baz (qux_one (h.trans h')) (quux _ _)",
        "refine ⟨fun n => ?_, rfl⟩",
        "exact fun x => by",
        "· exact h",
    ]
    assert [c.text for c in root.children[3].children] == ["simp"]  # `by` opens a tactic block
    assert [c.text for c in root.children[4].children] == ["done"]  # a bullet's tactics stay steps


def test_claims_calc_steps_and_using_terms_continue_on_deeper_lines():
    proof = (
        "have dj : Disjoint {i | p i}\n"
        "    {i | q i} := by\n"
        "  simp\n"
        "have : a\n"
        "    = b := by\n"
        "  ring\n"
        "simpa using foo\n"
        "  (f := g) (bar baz)\n"
        "induction n using Nat.strong_induction_on with\n"
        "  | h n ih => simp\n"
        "have h : p := by\n"
        "  exact x\n"
        "  <;> simp"
    )
    root = parse_proof_tree(proof)
    assert [c.text for c in root.children] == [
        "have dj : Disjoint {i | p i} {i | q i} := by",
        "have : a = b := by",
        "simpa using foo (f := g) (bar baz)",
        "induction n using Nat.strong_induction_on with",
        "have h : p := by",
    ]
    assert [c.text for c in root.children[0].children] == ["simp"]
    assert [c.text for c in root.children[1].children] == ["ring"]
    assert [c.text for c in root.children[3].children] == ["| h n ih => simp"]  # `with` opens alternatives
    assert [c.text for c in root.children[4].children] == ["exact x", "<;> simp"]


def test_bullet_and_alternative_tactics_continue_past_their_own_column():
    proof = (
        "constructor\n"
        "· exact foo\n"
        "    (bar baz)\n"
        "· refine ⟨?_, ?_⟩\n"
        "  · simp\n"
        "  · apply qux\n"
        "      h\n"
        "cases h with\n"
        "| inl a => exact\n"
        "    a.trans b\n"
        "| inr b =>\n"
        "  exact b\n"
        "case h => simpa using\n"
        "    hx\n"
        "· convert!\n"
        "  foo bar\n"
        "    (baz qux)\n"
        "  · simp"
    )
    root = parse_proof_tree(proof)
    assert [c.text for c in root.children] == [
        "constructor",
        "· exact foo (bar baz)",
        "· refine ⟨?_, ?_⟩",
        "cases h with",
        "case h => simpa using hx",
        "· convert! foo bar (baz qux)",  # a bare term tactic takes the next line as its term
    ]
    assert [c.text for c in root.children[5].children] == ["· simp"]
    assert root.children[1].is_leaf
    assert [c.text for c in root.children[2].children] == ["· simp", "· apply qux h"]  # steps at the tactic's column
    alts = root.children[3].children
    assert [a.text for a in alts] == ["| inl a => exact a.trans b", "| inr b =>"]
    assert [c.text for c in alts[1].children] == ["exact b"]


def test_layouts_found_by_treecheck_in_mathlib():
    # Each block is a layout `lpe treecheck` found split into fake steps in Mathlib files.
    proof = (
        "obtain ⟨x, rfl⟩ : n ∣ a := cop.dvd_of_dvd_mul_right\n"  # a claim's proof term, continued
        "  ((foo bar).mpr baz)\n"
        "simpa [maxPrimeFac]\n"  # `using` / `at` on the next line
        "  using prime_of_mem _\n"
        "simp only [preimage_sdiff,\n"
        "  subset_def]\n"
        "  at hf\n"
        "suffices 0 < k from\n"  # `from` is followed by a term
        "  ⟨k - 1, this⟩\n"
        "/- a block comment\n"  # comment lines inside a proof
        "   over two lines -/\n"
        "have : ∀ p, q p := fun p =>\n"  # a term resuming after a nested `by` block
        "  have := foo fun e => by\n"
        "      subst e\n"
        "  bar this\n"
        "calc a ≤ b := le_of_foo\n"  # a calc step's term continued, then the next step
        "    (baz _)\n"
        "  _ = c := by simp\n"
        "  _ = d := by rw [x]\n"
        "obtain ⟨p⟩ :=\n"  # a term-mode `let … := by tac` does not open a block for the lines below
        "  let f := fun i => by convert h\n"
        "  let g : q := by\n"
        "    simp\n"
        "  foo f g"
    )
    root = parse_proof_tree(proof)
    assert [c.text for c in root.children] == [
        "obtain ⟨x, rfl⟩ : n ∣ a := cop.dvd_of_dvd_mul_right ((foo bar).mpr baz)",
        "simpa [maxPrimeFac] using prime_of_mem _",
        "simp only [preimage_sdiff, subset_def] at hf",
        "suffices 0 < k from ⟨k - 1, this⟩",
        "have : ∀ p, q p := fun p => have := foo fun e => by bar this",
        "calc a ≤ b := le_of_foo (baz _)",
        "obtain ⟨p⟩ := let f := fun i => by convert h let g : q := by foo f g",
    ]
    assert [c.text for c in root.children[4].children] == ["subst e"]
    assert [c.text for c in root.children[5].children] == ["_ = c := by simp", "_ = d := by rw [x]"]
    assert [c.text for c in root.children[6].children] == ["simp"]


def test_declarations_inside_comments_are_not_found(tmp_path):
    from lpe.extract import blank_comments
    from lpe.heldout import declared_names

    text = (
        "/- old code\n/- nested -/\ntheorem gone : True := by\n  trivial\n-/\n"
        "-- theorem also_gone : True := by trivial\n"
        'def s := "-- not a comment"\n'
        "theorem kept : True := by\n  trivial\n"
    )
    assert blank_comments(text).count("\n") == text.count("\n")
    assert "-- not a comment" in blank_comments(text)
    assert declared_names(text) == ["kept"]
    f = tmp_path / "C.lean"
    f.write_text(text.replace("kept", "gone"), encoding="utf-8")
    assert find_declaration(f, "gone").start_line == 8  # the real one, not the commented-out one


def test_where_proofs_are_rejected(tmp_path):
    f = tmp_path / "W.lean"
    f.write_text("theorem foo : p ↔ q where\n  mp h := by\n    exact h\n  mpr h := by\n    exact h\n", encoding="utf-8")
    with pytest.raises(ValueError, match="where"):
        find_declaration(f, "foo")


def test_unconfirmed_steps_flags_steps_lean_does_not_start():
    from lpe.goals import unconfirmed_steps

    proof = "have h : p := by\n  exact\n    foo bar\n  baz\ncases h with\n  | inl a => simp\ncalc a = b := by simp\n  _ = c := rfl"
    root = parse_proof_tree(proof)
    # Lean records tactics at: the `have` (0,0), `exact` (1,2), `cases` (4,0), `simp` (5,14), `calc` (6,0)
    recs = [TacticState(l, c, l, c + 1, "k", ["G"], []) for l, c in [(0, 0), (1, 2), (4, 0), (5, 14), (6, 0)]]
    bad = unconfirmed_steps(root, ProofStates(recs))
    assert [n.text for n in bad] == ["baz"]  # alternatives and calc steps are not tactics


_MATHLIB = PROJECT / ".lake" / "packages" / "mathlib"


def _bench(name: str = "pilot"):
    import tomllib

    bench = Path(__file__).resolve().parent.parent / "benchmarks" / f"{name}.toml"
    return tomllib.loads(bench.read_text(encoding="utf-8"))["theorem"]


def _built(name: str) -> bool:
    if shutil.which("lake") is None:
        return False
    lib = _MATHLIB / ".lake" / "build" / "lib" / "lean"
    return all((lib / Path(t["file"]).with_suffix(".olean")).exists() for t in _bench(name))


@pytest.mark.parametrize("bench", ["pilot", "heldout"])
def test_benchmark_trees_match_lean_tactic_starts(bench, tmp_path):
    if not _built(bench):
        pytest.skip(f"needs the {bench} benchmark's Mathlib modules built")
    from lpe.goals import unconfirmed_steps

    extractor = GoalExtractor(PROJECT, cache_dir=tmp_path)
    for t in _bench(bench):
        d = find_declaration(_MATHLIB / t["file"], t["name"])
        states = extractor.states(d)
        assert not states.error, t["name"]
        bad = unconfirmed_steps(parse_proof_tree(d.proof), states)
        assert not bad, (t["name"], [(n.line, n.text) for n in bad])
