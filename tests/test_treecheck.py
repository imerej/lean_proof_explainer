"""`lpe treecheck`: proof trees of whole files against Lean's tactic starts.

Lean-dependent tests skip without `lake`; the core-Lean fixture needs no Mathlib."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from lpe.cli import main, treecheck_files
from lpe.extract import find_declaration
from lpe.goals import proof_first_line
from lpe.treecheck import TreeChecker, check_declaration, declarations, records_for, render

FIXTURE = Path(__file__).parent / "fixtures" / "Toy.lean"
PROJECT = Path(__file__).resolve().parent.parent / "lean"
needs_lean = pytest.mark.skipif(shutil.which("lake") is None or not PROJECT.exists(), reason="needs lake")

SOURCE = """namespace T

theorem one (n : Nat) : n = n := by
  have h : n = n := by
    exact
      rfl
  exact h

theorem two : True := by trivial

theorem three (p : Prop) (hp : p) : p ∧ p := by
  constructor
  · exact hp
  · exact hp

def notATheorem : Nat := 0

theorem term : 1 = 1 := rfl

end T
"""


def _rec(line, col, end_line=None, end_col=0, kind="k"):
    return json.dumps({"line": line, "col": col, "endLine": end_line or line, "endCol": end_col, "kind": kind,
                       "before": [], "after": []})


def test_declarations_keeps_multi_step_tactic_proofs(tmp_path):
    f = tmp_path / "A.lean"
    f.write_text(SOURCE + "\nnamespace U\ntheorem one : True := by\n  trivial\n  done\nend U\n", encoding="utf-8")
    decls, skipped = declarations(f)
    assert [d.name for d in decls] == ["three"]
    assert skipped == {"name declared twice": 2, "tactics on the `by` line": 1, "not a tactic block": 1}


def test_records_of_whole_file_are_split_by_declaration(tmp_path):
    f = tmp_path / "A.lean"
    f.write_text(SOURCE, encoding="utf-8")
    one, three = find_declaration(f, "one"), find_declaration(f, "three")
    a, b = proof_first_line(one), proof_first_line(three)
    # Lean starts tactics at `have`, `exact` (inside the have, its term `rfl` on the next line),
    # `exact h`, then in `three`: `constructor`, both bullets and the `exact`s inside them.
    out = "\n".join(
        [_rec(a, 2), _rec(a + 1, 4, a + 2, 9), _rec(a + 3, 2)]
        + [_rec(b, 2), _rec(b + 1, 2), _rec(b + 1, 4), _rec(b + 2, 2), _rec(b + 2, 4)]
    )
    first = check_declaration(one, records_for(out, one))
    assert first.steps == 3 and not first.unconfirmed
    # Without a record at `exact h`, that step is reported, with its parent.
    partial = "\n".join(line for line in out.splitlines() if json.loads(line)["line"] != a + 3)
    flagged = check_declaration(one, records_for(partial, one))
    assert [n.text for n in flagged.unconfirmed] == ["exact h"]
    assert flagged.parents[id(flagged.unconfirmed[0])].line == -1  # top level
    second = check_declaration(three, records_for(out, three))
    assert second.steps == 3 and not second.unconfirmed
    assert [t.line for t in records_for(out, three).tactics] == [0, 1, 1, 2, 2]


def test_render_lists_mismatched_steps():
    from lpe.extract import ProofNode
    from lpe.treecheck import FileCheck, ProofCheck

    parent, child = ProofNode("exact", line=1, column=2), ProofNode("rfl", line=2, column=4)
    check = FileCheck("A.lean", [ProofCheck("one", 3, 4, [child], {id(child): parent})])
    text = render(check)
    assert "1 proofs checked, 1 whose tree disagrees with Lean" in text
    assert "one (line 3): 1 of 4 steps are not tactic starts, 0 tactic starts were joined" in text
    assert "not a tactic: proof line 3, under `exact`: `rfl`" in text
    joined = render(FileCheck("A.lean", [ProofCheck("two", 5, 2, joined=[(3, "simp at h")])]))
    assert "1 whose tree disagrees" in joined and "joined: proof line 4: `simp at h`" in joined
    assert "Lean failed" in render(FileCheck("B.lean", error="boom\nmore"))


def test_targets_resolve_to_files(tmp_path):
    root = tmp_path / "mathlib"
    (root / "Mathlib" / "Data").mkdir(parents=True)
    a = root / "Mathlib" / "Data" / "A.lean"
    b = root / "Mathlib" / "Data" / "B.lean"
    a.write_text("", encoding="utf-8")
    b.write_text("", encoding="utf-8")
    bench = tmp_path / "b.toml"
    bench.write_text('[[theorem]]\nname = "x"\nfile = "Mathlib/Data/B.lean"\n', encoding="utf-8")
    assert treecheck_files(["Mathlib.Data.A", str(bench), "Mathlib/Data"], root) == [a, b]
    with pytest.raises(SystemExit):
        treecheck_files(["Mathlib.Nope"], root)


@needs_lean
def test_treecheck_on_core_lean_fixture(tmp_path):
    checker = TreeChecker(PROJECT, cache_dir=tmp_path / "cache")
    check = checker.check_file(FIXTURE)
    assert not check.error, check.error
    assert sorted(p.name for p in check.proofs) == ["add_comm'", "le_add_of_le"]
    assert all(not p.unconfirmed for p in check.proofs)
    assert list((tmp_path / "cache").glob("*.jsonl"))  # second run is answered from the cache
    assert checker.check_file(FIXTURE).proofs[0].steps == check.proofs[0].steps


@needs_lean
def test_treecheck_command_on_fixture(tmp_path, capsys):
    project = tmp_path / "proj"
    (project / ".lake" / "packages" / "mathlib").mkdir(parents=True)
    shutil.copy(FIXTURE, project / ".lake" / "packages" / "mathlib" / "Toy.lean")
    for name in ("GoalStates.lean", "lean-toolchain"):
        shutil.copy(PROJECT / name, project / name)
    (project / "lakefile.toml").write_text('name = "proj"\n', encoding="utf-8")  # no Mathlib needed
    main(["--project", str(project), "treecheck", "Toy.lean", "--strict", "--cache", str(tmp_path / "c" / "llm")])
    out = capsys.readouterr().out
    assert "2 proofs checked, 0 whose tree disagrees with Lean" in out


def test_joined_tactic_lines_finds_steps_taken_as_continuations():
    from lpe.extract import parse_proof_tree
    from lpe.goals import ProofStates, TacticState, joined_tactic_lines

    proof = (
        "simp only [foo] at *\n"  # `*` here is a location, not a trailing multiplication
        "intro a\n"
        "rcases h with x | x <;>\n"  # the tactic after `<;>` is part of the step on purpose
        "  simp\n"
        "exact ⟨by\n"  # so is a tactic block inside a bracket
        "  simp, rfl⟩"
    )
    starts = [(0, 0), (1, 0), (2, 0), (3, 2), (4, 0), (5, 2)]
    states = ProofStates([TacticState(l, c, l, c + 1, "k", [], []) for l, c in starts])
    root = parse_proof_tree(proof)
    assert [c.text for c in root.children][:2] == ["simp only [foo] at *", "intro a"]
    assert joined_tactic_lines(root, states, proof) == []
    # The same records against a tree that swallowed `intro a` report it.
    from lpe.extract import ProofNode

    wrong = ProofNode("<proof>", [ProofNode("simp only [foo] at * intro a", line=0), ProofNode("rcases", line=2),
                                  ProofNode("exact", line=4)])
    assert joined_tactic_lines(wrong, states, proof) == [1]


def test_bullet_after_combinator_is_a_substep():
    from lpe.extract import parse_proof_tree

    proof = (
        "refine ⟨?_, ?_⟩ <;>\n"
        "· rw [foo]\n"
        "  simp\n"
        "apply bar <;>\n"
        "  · intro a\n"
        "    exact a\n"
        "done"
    )
    root = parse_proof_tree(proof)
    assert [c.text for c in root.children] == ["refine ⟨?_, ?_⟩ <;>", "apply bar <;>", "done"]
    assert [c.text for c in root.children[0].children] == ["· rw [foo]"]
    assert [c.text for c in root.children[0].children[0].children] == ["simp"]
    assert [c.text for c in root.children[1].children] == ["· intro a"]
    assert [c.text for c in root.children[1].children[0].children] == ["exact a"]
