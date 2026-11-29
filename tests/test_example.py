"""The worked example in examples/add_factorial is reproduced by scripts/example.py.

The first test needs only the Mathlib sources (`lake update`); the second needs the Lean toolchain
and the built Mathlib module, and asks Lean again with a fresh cache. Both skip cleanly otherwise.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples" / "add_factorial"
MATHLIB = ROOT / "lean" / ".lake" / "packages" / "mathlib"
ENTRY = tomllib.loads((EXAMPLE / "bench.toml").read_text(encoding="utf-8"))["theorem"][0]
OLEAN = MATHLIB / ".lake" / "build" / "lib" / "lean" / Path(ENTRY["file"]).with_suffix(".olean")

needs_sources = pytest.mark.skipif(not (MATHLIB / ENTRY["file"]).exists(), reason="needs the Mathlib sources")
needs_build = pytest.mark.skipif(
    shutil.which("lake") is None or not OLEAN.exists(), reason="needs lake and the built Mathlib module"
)

# Stages that come from the source file alone: statement, tree, and the prompts without goal states.
SOURCE_ONLY = ["1_theorem.lean", "2_tree.txt", "4_prompts/flat", "4_prompts/recursive", "4_prompts/rebuild_none.txt"]


def _generate(tmp_path: Path) -> Path:
    out = tmp_path / "out"
    readme = tmp_path / "README.md"
    proc = subprocess.run(
        [sys.executable, "scripts/example.py", str(EXAMPLE), "--out", str(out), "--readme", str(readme), "--no-model"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=1800,
    )
    assert proc.returncode == 0, proc.stderr[-3000:]
    return out


def _files(base: Path, rels: list[str]) -> dict[str, str]:
    found = {}
    for rel in rels:
        p = base / rel
        for f in sorted(p.rglob("*")) if p.is_dir() else [p]:
            if f.is_file():
                found[str(f.relative_to(base))] = f.read_text(encoding="utf-8")
    return found


@needs_sources
def test_source_stages_are_reproduced(tmp_path):
    out = _generate(tmp_path)
    committed = _files(EXAMPLE / "out", SOURCE_ONLY)
    assert committed and _files(out, SOURCE_ONLY) == committed


@needs_build
def test_lean_stages_and_readme_are_reproduced(tmp_path):
    out = _generate(tmp_path)
    committed_out = [p.name for p in (EXAMPLE / "out").iterdir() if p.name != "5_model"]
    committed = _files(EXAMPLE / "out", committed_out)
    assert "3_goals.txt" in committed and "3_contrast.txt" in committed and "5_handwritten.txt" in committed
    assert _files(out, committed_out) == committed
    assert "Lean's verdict on handwritten/proof.lean: accepted" in committed["5_handwritten.txt"]
    if not (EXAMPLE / "out" / "5_model").exists():  # with model outputs committed, the README includes them
        assert (tmp_path / "README.md").read_text(encoding="utf-8") == (EXAMPLE / "README.md").read_text(encoding="utf-8")


@needs_build
def test_model_stage_runs_end_to_end_with_a_stand_in_model(tmp_path, monkeypatch):
    """Stage 5 with a stand-in for the API (the rebuilder returns the original proof). Checks the
    plumbing only: explain, run, report and export write their files, and Lean accepts the rebuilds."""
    sys.path.insert(0, str(ROOT / "scripts"))
    import example  # noqa: E402

    from lpe.extract import find_declaration
    from lpe.llm import LLM

    proof = find_declaration(MATHLIB / ENTRY["file"], ENTRY["name"]).proof

    def fake_call(self, system, messages, temperature):
        reply = f"```lean\n{proof}\n```" if "You write Lean 4 proofs" in system else "an explanation"
        return reply, 0, 0

    monkeypatch.setattr(LLM, "_call", fake_call)
    out = tmp_path / "5_model"
    example.stage_model(EXAMPLE / "bench.toml", ENTRY["name"], out, "fake:explainer", "fake:rebuilder", tmp_path / "llm")
    for name in ["explain_flat.md", "explain_contrastive.md", "run_log.txt", "report.txt", "export_records.jsonl", "STATUS.txt"]:
        assert (out / name).read_text(encoding="utf-8").strip(), name
    rows = [line for line in (out / "run.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(rows) == 9  # none + 4 strategies x (unmasked, masked)
    assert '"success": true' in rows[0]
