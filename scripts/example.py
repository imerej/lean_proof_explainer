"""Regenerate a worked example: every stage of the pipeline on one theorem, written to files.

    python3 scripts/example.py examples/add_factorial            # everything that is possible
    python3 scripts/example.py examples/add_factorial --no-model # Lean-derived stages only

The example directory holds `bench.toml` (one theorem), `README.in.md` (the walkthrough, with
`{{file:PATH}}` placeholders) and optionally `handwritten/explanation.md` + `handwritten/proof.lean`.
The script writes `out/` and renders `README.md` from `README.in.md` with the files inlined, so the
text never drifts from what the commands print.

Stages
  1  out/1_theorem.lean          statement and original proof, with file, line and Mathlib revision
  2  out/2_tree.txt              the proof tree `lpe` builds, with the explainer calls it will make
  3  out/3_goals.txt             `python3 -m lpe goals ...`      (needs the Mathlib build)
     out/3_contrast.txt          `python3 -m lpe contrast ...`   (needs the Mathlib build)
     out/3_corrupt.txt           `python3 -m lpe corrupt ...`    (needs the Mathlib build)
  4  out/4_prompts/<strategy>/   the exact prompts of each explainer call, node by node, recorded
                                 with a stand-in model whose replies are placeholders; plus the
                                 rebuilder's prompt for the `none` baseline
  5  out/5_model/                only when a model is available (ANTHROPIC_API_KEY, or --explainer
                                 and --reconstructor): `lpe explain` per strategy, `lpe run`,
                                 `lpe report`, `lpe export --format records`
     out/5_handwritten.txt       Lean's verdict on handwritten/proof.lean, leakage of
                                 handwritten/explanation.md, and the rebuilder prompt it would give

Lean results are recomputed in a fresh cache directory unless `--cache` is given, so a rerun
really asks Lean again. Model calls in stage 5 use `.cache/llm` (the default of the CLI).
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lpe import cli  # noqa: E402
from lpe.contrast import ContrastRunner, DEFAULT_ALTERNATIVES  # noqa: E402
from lpe.explain import explain, leakage  # noqa: E402
from lpe.extract import Declaration, ProofNode, find_declaration, parse_proof_tree  # noqa: E402
from lpe.goals import GoalExtractor  # noqa: E402
from lpe.lean_check import LeanChecker  # noqa: E402
from lpe.llm import LLM  # noqa: E402
from lpe.reconstruct import SYSTEM as REBUILD_SYSTEM, build_prompt  # noqa: E402

PROJECT = ROOT / "lean"
MATHLIB = PROJECT / ".lake" / "packages" / "mathlib"
STRATEGIES = ("flat", "recursive", "grounded", "contrastive")
# A one-theorem benchmark has no second theorem to borrow a decoy explanation from.
RUN_STRATEGIES = "none,flat,recursive,grounded,contrastive,corrupted"
DEFAULT_EXPLAINER = "anthropic:claude-opus-5-5"
DEFAULT_RECONSTRUCTOR = "anthropic:claude-haiku-5-5"


def mathlib_revision() -> str:
    manifest = json.loads((PROJECT / "lake-manifest.json").read_text(encoding="utf-8"))
    pkg = next(p for p in manifest["packages"] if p["name"] == "mathlib")
    return f"{pkg.get('inputRev', '?')} (commit {pkg['rev'][:12]})"


def module_built(entry: dict) -> bool:
    olean = MATHLIB / ".lake" / "build" / "lib" / "lean" / Path(entry["file"]).with_suffix(".olean")
    return olean.exists() and shutil.which("lake") is not None


# ---------------------------------------------------------------- stage 1 and 2


def stage_theorem(decl: Declaration, entry: dict) -> str:
    return (
        f"-- {entry['file']}, line {decl.start_line}, Mathlib {mathlib_revision()}\n"
        f"-- `lpe` splits the declaration into the statement (as the rebuilder sees it, with the\n"
        f"-- `namespace`/`open`/`variable` lines still in scope) and the tactic proof.\n\n"
        f"-- statement_in_context:\n{decl.statement_in_context}\n\n"
        f"-- proof (dedented):\n{decl.proof}\n"
    )


def explained_nodes(root: ProofNode, min_children: int = 1) -> dict[int, str]:
    """id(node) -> "step k" / "root", numbered in the order the recursive pass explains them."""
    labels: dict[int, str] = {}
    counter = [0]

    def visit(node: ProofNode) -> None:
        for child in node.children:
            visit(child)
        if node is root:
            labels[id(node)] = "root"
        elif len(node.children) >= min_children:
            counter[0] += 1
            labels[id(node)] = f"step {counter[0]}"

    visit(root)
    return labels


def stage_tree(decl: Declaration) -> str:
    root = parse_proof_tree(decl.proof)
    labels = explained_nodes(root)
    out = [
        "Proof tree built by lpe.extract.parse_proof_tree (from indentation).",
        "Line numbers are 0-based lines of the dedented proof. Nodes marked with ⟦…⟧ get their own",
        "explainer call in the recursive/grounded/contrastive passes (they have at least one",
        "sub-step); the calls are made bottom-up in the order of the step numbers, root last.",
        "",
        "[root: whole proof]                                  ⟦root⟧",
    ]

    def show(node: ProofNode, depth: int) -> None:
        for child in node.children:
            first = child.text.splitlines()[0]
            more = f"  (+{len(child.text.splitlines()) - 1} continuation line)" if "\n" in child.text else ""
            label = labels.get(id(child))
            mark = f"⟦{label}⟧" if label else ""
            left = f"{'  ' * (depth + 1)}L{child.line:<2} {first}{more}"
            out.append(f"{left:<52} {mark}".rstrip())
            show(child, depth + 1)

    show(root, 0)
    calls = len(labels)
    out += ["", f"{calls} explainer calls per recursive pass ({calls - 1} steps + root); flat makes 1."]
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- stage 3


def run_cli(args: list[str]) -> str:
    """Run `python3 -m lpe <args>` in this process (from the repository root) and return its stdout."""
    buf = io.StringIO()
    cwd = os.getcwd()
    try:
        os.chdir(ROOT)
        with contextlib.redirect_stdout(buf):
            cli.main(args)
    except SystemExit as e:
        if e.code:
            raise RuntimeError(f"`lpe {' '.join(args)}` exited with {e.code}:\n{buf.getvalue()[-3000:]}") from None
    finally:
        os.chdir(cwd)
    return buf.getvalue()


# ---------------------------------------------------------------- stage 4


class Recorder:
    """Stand-in explainer: records each (system, user) prompt and replies with a placeholder.

    The prompts of a parent node quote its children's explanations; with this recorder those
    quotes are the placeholders, marking where the real model's text would go."""

    def __init__(self):
        self.calls: list[tuple[str, str]] = []

    def __call__(self, system: str, messages: list[dict]) -> str:
        self.calls.append((system, messages[-1]["content"]))
        return f"⟨reply of the explainer to call {len(self.calls)}⟩"


def stage_prompts(decl: Declaration, states, contrasts, out: Path) -> list[Path]:
    written = []
    for strategy in STRATEGIES:
        if strategy in ("grounded", "contrastive") and states is None:
            continue
        if strategy == "contrastive" and contrasts is None:
            continue
        rec = Recorder()
        llm = LLM("mock:recorder", cache_dir=None)
        llm.set_mock(rec)
        ex = explain(
            decl,
            strategy,
            llm,
            states=states if strategy in ("grounded", "contrastive") else None,
            contrasts=contrasts if strategy == "contrastive" else None,
        )
        nodes = [t["node"] for t in ex.trace] if ex.trace else ["whole proof"]
        d = out / strategy
        d.mkdir(parents=True, exist_ok=True)
        for i, ((system, user), node) in enumerate(zip(rec.calls, nodes), 1):
            name = f"{i:02d}_{node.replace(' ', '_')}.txt"
            path = d / name
            path.write_text(
                f"# {strategy}, explainer call {i} of {len(rec.calls)}: {node}\n\n"
                f"===== system =====\n{system}\n\n===== user =====\n{user}\n",
                encoding="utf-8",
            )
            written.append(path)
    path = out / "rebuild_none.txt"
    path.write_text(
        "# The rebuilder's prompt for the `none` baseline (no explanation). For the other strategies\n"
        "# the last paragraph is replaced by 'Informal explanation of a proof:' and the explanation.\n\n"
        f"===== system =====\n{REBUILD_SYSTEM}\n\n===== user =====\n{build_prompt(decl, '')}\n",
        encoding="utf-8",
    )
    written.append(path)
    return written


# ---------------------------------------------------------------- stage 5


def stage_handwritten(decl: Declaration, example: Path) -> str | None:
    hw = example / "handwritten"
    if not (hw / "explanation.md").exists() or not (hw / "proof.lean").exists():
        return None
    text = (hw / "explanation.md").read_text(encoding="utf-8")
    proof = (hw / "proof.lean").read_text(encoding="utf-8").strip("\n")
    leak = leakage(decl, text)
    res = LeanChecker(PROJECT, cache_dir=None).check(decl, proof)
    verdict = "accepted" if res.ok else f"rejected ({res.reason})"
    lines = [
        "Hand-written by the maintainer, NOT tool output: handwritten/explanation.md and a proof",
        "written to follow it, handwritten/proof.lean. Checked by the same checker `lpe run` uses",
        "(the proof is spliced into a copy of the Mathlib file truncated after the theorem, then",
        "compiled, with `#print axioms` and the sorry/admit/native_decide ban).",
        "",
        f"Lean's verdict on handwritten/proof.lean: {verdict}",
    ]
    if not res.ok:
        lines += ["", res.errors[:3000]]
    lines += [
        f"Leakage of the explanation: {leak.identifiers_leaked}/{leak.identifiers_total} of the original "
        f"proof's lemma names appear verbatim ({leak.rate:.0%}), {leak.identifiers_leaked_loose} counting "
        f"spelled-out forms such as `add assoc` ({leak.rate_loose:.0%}); code blocks: {leak.code_blocks}; "
        f"Lean-only notation: {', '.join(leak.notation) or 'none'}",
        "",
        "The rebuilder's prompt for this explanation (what `lpe run` would send):",
        "",
        "===== user =====",
        build_prompt(decl, text),
    ]
    return "\n".join(lines) + "\n"


def model_specs(args) -> tuple[str, str] | None:
    explainer = args.explainer or os.environ.get("LPE_EXPLAINER")
    rebuilder = args.reconstructor or os.environ.get("LPE_RECONSTRUCTOR")
    if not explainer and not rebuilder and os.environ.get("ANTHROPIC_API_KEY"):
        return DEFAULT_EXPLAINER, DEFAULT_RECONSTRUCTOR
    if explainer and rebuilder:
        return explainer, rebuilder
    return None


def stage_model(bench: Path, name: str, out: Path, explainer: str, rebuilder: str, cache: Path | None = None) -> None:
    """Stage 5 through the CLI. Model calls, goal states, verdicts and Lean checks are cached under
    `cache` (default: the CLI's `.cache/llm` and its siblings)."""
    out.mkdir(parents=True, exist_ok=True)
    rel = os.path.relpath(bench, ROOT)
    cache_arg = ["--cache", str(cache)] if cache else []
    for strategy in STRATEGIES:
        text = run_cli(
            ["explain", rel, "--theorem", name, "--strategy", strategy, "--explainer", explainer, *cache_arg]
        )
        (out / f"explain_{strategy}.md").write_text(text, encoding="utf-8")
    results = out / "run.jsonl"
    log = run_cli(
        ["run", rel, "--explainer", explainer, "--reconstructor", rebuilder, "--strategies", RUN_STRATEGIES,
         "--mask", "both", "--samples", "1", "--feedback", "1", "--overwrite", "--out", os.path.relpath(results, ROOT),
         *cache_arg]
    )
    (out / "run_log.txt").write_text(log, encoding="utf-8")
    (out / "report.txt").write_text(run_cli(["report", os.path.relpath(results, ROOT)]), encoding="utf-8")
    run_cli(["export", os.path.relpath(results, ROOT), "--format", "records",
             "--out", os.path.relpath(out / "export_records.jsonl", ROOT)])
    (out / "STATUS.txt").write_text(
        f"Run with a real model: explainer `{explainer}`, rebuilder `{rebuilder}`, strategies "
        f"`{RUN_STRATEGIES}`, both mask settings, 1 sample, 1 repair round.\n",
        encoding="utf-8",
    )


# ---------------------------------------------------------------- README


def render_readme(example: Path, out: Path, dest: Path) -> None:
    """Render `<example>/README.in.md` into `dest`; `{{file:out/...}}` paths are read from `out`."""
    template = example / "README.in.md"
    if not template.exists():
        return

    def include(m: re.Match) -> str:
        rel = m.group(1)
        path = out / rel[len("out/"):] if rel.startswith("out/") else example / rel
        if not path.exists():
            return m.group(2) if m.group(2) is not None else f"(not generated yet: {rel})"
        return path.read_text(encoding="utf-8").rstrip("\n")

    # {{file:PATH}} or {{file:PATH|text used while PATH does not exist}}
    text = re.sub(r"\{\{file:([^}|]+)(?:\|([^}]*))?\}\}", include, template.read_text(encoding="utf-8"))
    dest.write_text(
        "<!-- Generated by scripts/example.py from README.in.md; edit that file instead. -->\n" + text,
        encoding="utf-8",
    )


# ---------------------------------------------------------------- main


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("example", type=Path, help="example directory with bench.toml")
    p.add_argument("--out", type=Path, help="output directory (default: <example>/out)")
    p.add_argument("--no-model", action="store_true", help="skip stage 5's model runs even if a key is set")
    p.add_argument("--readme", type=Path, help="where to render the README (default: <example>/README.md)")
    p.add_argument("--no-readme", action="store_true", help="do not render the README")
    p.add_argument("--explainer", help=f"default with ANTHROPIC_API_KEY: {DEFAULT_EXPLAINER}")
    p.add_argument("--reconstructor", help=f"default with ANTHROPIC_API_KEY: {DEFAULT_RECONSTRUCTOR}")
    p.add_argument("--cache", type=Path, help="cache directory for goal states and verdicts (default: fresh)")
    args = p.parse_args(argv)

    example = args.example.resolve()
    out = (args.out or example / "out").resolve()
    bench = example / "bench.toml"
    entry = tomllib.loads(bench.read_text(encoding="utf-8"))["theorem"][0]
    name = entry["name"]
    decl = find_declaration(MATHLIB / entry["file"], name)
    out.mkdir(parents=True, exist_ok=True)

    (out / "1_theorem.lean").write_text(stage_theorem(decl, entry), encoding="utf-8")
    (out / "2_tree.txt").write_text(stage_tree(decl), encoding="utf-8")
    print(f"stages 1-2 written to {out}")

    states = contrasts = None
    if module_built(entry):
        with tempfile.TemporaryDirectory() as tmp:
            cache = args.cache or Path(tmp) / "llm"
            rel = os.path.relpath(bench, ROOT)
            cache_arg = ["--cache", str(cache)]
            (out / "3_goals.txt").write_text(run_cli(["goals", rel, "--theorem", name, *cache_arg]), encoding="utf-8")
            (out / "3_contrast.txt").write_text(
                run_cli(["contrast", rel, "--theorem", name, *cache_arg]), encoding="utf-8"
            )
            (out / "3_corrupt.txt").write_text(
                run_cli(["corrupt", rel, "--theorem", name, *cache_arg]), encoding="utf-8"
            )
            states = GoalExtractor(PROJECT, cache_dir=cache.parent / "goals").states(decl)
            runner = ContrastRunner(PROJECT, alternatives=list(DEFAULT_ALTERNATIVES), cache_dir=cache.parent / "contrast")
            contrasts = runner.contrasts(decl, states)
            if states.error:
                raise RuntimeError(f"goal extraction failed: {states.error}")
            hw = stage_handwritten(decl, example)
            if hw is not None:
                (out / "5_handwritten.txt").write_text(hw, encoding="utf-8")
        print("stage 3 written (goal states, contrasts, corruptions)")
    else:
        print(f"stage 3 skipped: {entry['file']} is not built (see scripts/setup_lean.sh)")

    stage_prompts(decl, states, contrasts, out / "4_prompts")
    print("stage 4 written (prompts)")

    specs = None if args.no_model else model_specs(args)
    if specs is None:
        print("stage 5 (model runs) skipped: no model; set ANTHROPIC_API_KEY or pass --explainer/--reconstructor")
    elif states is None:
        print("stage 5 (model runs) skipped: needs the Mathlib build for checking")
    else:
        stage_model(bench, name, out / "5_model", *specs)
        print(f"stage 5 written (explainer {specs[0]}, rebuilder {specs[1]})")

    if not args.no_readme:
        render_readme(example, out, (args.readme or example / "README.md").resolve())
    return 0


if __name__ == "__main__":
    sys.exit(main())
