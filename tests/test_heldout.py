"""Held-out selection (`lpe select --added-after`) on a small git repository."""

from __future__ import annotations

import os
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

from lpe import cli
from lpe.heldout import Cutoff, declared_names, qualified_name

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")

OLD_PROOF = """  have h : n + 0 = n := by
    simp
  exact Nat.le_of_eq (Eq.trans h.symm (Nat.add_zero n)) |>.trans le_rfl
  done"""

NEW_PROOF = """  have h₁ : a ≤ a + b := by
    exact Nat.le_add_right a b
  have h₂ : a + b ≤ a + b + c := by
    exact Nat.le_add_right (a + b) c
  exact Nat.le_trans h₁ h₂"""


def _commit(repo: Path, date: str, files: dict[str, str]) -> None:
    for rel, text in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    env = dict(os.environ, GIT_AUTHOR_DATE=f"{date}T12:00:00Z", GIT_COMMITTER_DATE=f"{date}T12:00:00Z")
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", date],
        check=True,
        env=env,
    )


def _decl(name: str, stmt: str, proof: str) -> str:
    return f"theorem {name} {stmt} := by\n{proof}\n\n"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Mathlib-like history: a file before the cutoff, then new, moved and renamed theorems after it."""
    root = tmp_path / "mathlib"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    _commit(
        root,
        "2026-05-01",
        {
            "Mathlib/A.lean": "namespace Nat\n\n" + _decl("old_thm", "(n : ℕ) : n ≤ n", OLD_PROOF) + "end Nat\n",
            "Mathlib/B.lean": _decl("moved_thm", "(n : ℕ) : n ≤ n", "  exact le_rfl"),
            "Mathlib/C.lean": _decl("renamed_old", "(n m : ℕ) : n ≤ n + m", "  exact Nat.le_add_right n m"),
            "Mathlib/D.lean": _decl("old_style", "(n : ℕ) : 0 ≤ n", "  exact Nat.zero_le n"),
        },
    )
    _commit(root, "2026-06-15", {"Mathlib/Untouched.lean": _decl("untouched", ": True", "  trivial")})
    a_new = (
        "namespace Nat\n\n"
        + _decl("old_thm", "(n : ℕ) : n ≤ n", OLD_PROOF)
        + _decl("brand_new", "(a b c : ℕ) : a ≤ a + b + c", NEW_PROOF)
        + _decl("moved_thm", "(n : ℕ) : n ≤ n", "  exact le_rfl")
        + _decl("old_proof_new_name", "(n : ℕ) : n ≤ n", OLD_PROOF)
        + "end Nat\n"
    )
    _commit(
        root,
        "2026-08-01",
        {
            "Mathlib/A.lean": a_new,
            "Mathlib/B.lean": "-- moved to A\n",
            "Mathlib/C.lean": _decl("renamed_new", "(n m : ℕ) : n ≤ n + m", "  exact Nat.le_add_right n m")
            + '@[deprecated (since := "2026-08-01")] alias renamed_old := renamed_new\n',
            # a rename with a changed proof, deprecated by attribute rather than alias
            "Mathlib/D.lean": _decl("newStyle", "(n : ℕ) : 0 ≤ n", "  omega")
            + '@[deprecated newStyle (since := "2026-08-01")]\n'
            + _decl("old_style", "(n : ℕ) : 0 ≤ n", "  newStyle n"),
        },
    )
    _commit(root, "2026-09-01", {"Mathlib/A.lean": a_new + "-- touched again\n"})
    return root


def test_declared_names():
    text = "theorem a : True := trivial\n@[simp] lemma b.c : True := trivial\n  theorem nested : True\nprivate theorem d' : True"
    assert declared_names(text) == ["a", "b.c", "d'"]


def test_qualified_name():
    ctx = "namespace Nat\nsection\nvariable (n : ℕ)\nnamespace Prime"
    assert qualified_name(ctx, "foo") == "Nat.Prime.foo"
    assert qualified_name(ctx, "_root_.bar") == "bar"
    assert qualified_name("", "Set.baz") == "Set.baz"


def test_cutoff_checks(repo: Path):
    cut = Cutoff.at(repo, "2026-07-01")
    assert cut.commit_date == "2026-06-15"
    assert cut.changed_files() == ["Mathlib/A.lean", "Mathlib/B.lean", "Mathlib/C.lean", "Mathlib/D.lean"]
    assert cut.new_names("Mathlib/B.lean") == []
    # old_thm existed in the file; moved_thm existed elsewhere; renamed_new has an alias pointing to it
    assert cut.new_names("Mathlib/A.lean") == ["brand_new", "old_proof_new_name"]
    assert cut.new_names("Mathlib/C.lean") == []
    assert cut.new_names("Mathlib/D.lean") == []
    assert cut.proof_seen(OLD_PROOF)  # a renamed copy of an old proof without an alias
    assert not cut.proof_seen(NEW_PROOF)
    assert cut.added_in("Mathlib/A.lean", "brand_new")[1] == "2026-08-01"  # first commit, not the last
    with pytest.raises(ValueError):
        Cutoff.at(repo, "2020-01-01")


def test_select_added_after(repo: Path, tmp_path: Path, monkeypatch):
    project = tmp_path / "lean"
    monkeypatch.setattr(cli, "mathlib_root", lambda _project: repo)
    out = tmp_path / "heldout.toml"
    cli.main(
        ["--project", str(project), "select", "--out", str(out), "--min-lines", "3", "--max-lines", "30",
         "--added-after", "2026-07-01"]
    )  # fmt: skip
    data = tomllib.loads(out.read_text(encoding="utf-8"))
    assert [(t["name"], t["file"], t["added"]) for t in data["theorem"]] == [
        ("Nat.brand_new", "Mathlib/A.lean", "2026-08-01")
    ]
    assert "added to Mathlib after 2026-07-01" in out.read_text(encoding="utf-8")
