"""Check the proof trees of every tactic proof in whole Lean files against Lean's tactic starts.

`lpe goals --check-tree` confirms the indentation tree of `extract.parse_proof_tree` on the
theorems of a benchmark, one Lean run per theorem. That only tests the parser on the proofs
already chosen. This module runs `lean/GoalStates.lean` once per *file*, without pretty-printing
goals (`positions` mode), and compares the tree of every tactic proof in the file with the
positions where Lean starts a tactic. Run over a few Mathlib files, it finds the proof layouts
the parser gets wrong before they reach a benchmark: every step of the tree should be a tactic
start (case alternatives and `calc` steps excepted, see `goals.unconfirmed_steps`).
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .cachefile import atomic_write_text
from .extract import Declaration, ProofNode, blank_comments, find_declaration, parse_proof_tree
from .goals import SCRIPT, ProofStates, joined_tactic_lines, parse_records, proof_first_line, unconfirmed_steps
from .heldout import NAME_RE


@dataclass
class ProofCheck:
    """The tree check of one declaration."""

    name: str
    line: int  # 1-based line of the `theorem` keyword in the file
    steps: int  # tree nodes, root excluded
    unconfirmed: list[ProofNode] = field(default_factory=list)
    parents: dict[int, ProofNode] = field(default_factory=dict)  # id(node) -> parent, for reporting
    joined: list[tuple[int, str]] = field(default_factory=list)  # (proof line, text) of tactics taken as continuations

    @property
    def ok(self) -> bool:
        return not self.unconfirmed and not self.joined


@dataclass
class FileCheck:
    file: str
    proofs: list[ProofCheck] = field(default_factory=list)
    skipped: Counter = field(default_factory=Counter)  # reason -> count
    error: str = ""

    @property
    def mismatched(self) -> list[ProofCheck]:
        return [p for p in self.proofs if not p.ok]


def declarations(path: Path) -> tuple[list[Declaration], Counter]:
    """Tactic-proved declarations of a file whose tree has more than one step, and why others were
    skipped. A short name declared twice in the file (in two namespaces) is skipped, because
    `find_declaration` would find the first one both times."""
    text = path.read_text(encoding="utf-8")
    counts = Counter(NAME_RE.findall(blank_comments(text)))
    skipped: Counter = Counter()
    out = []
    for name, n in counts.items():
        if n > 1:
            skipped["name declared twice"] += n
            continue
        try:
            decl = find_declaration(path, name)
        except ValueError:
            skipped["not a tactic block"] += 1
            continue
        if not _proof_starts_on_own_line(decl, text):
            skipped["tactics on the `by` line"] += 1
            continue
        if parse_proof_tree(decl.proof).size() <= 2:
            skipped["one step"] += 1
            continue
        out.append(decl)
    return out, skipped


def _proof_starts_on_own_line(decl: Declaration, text: str) -> bool:
    """Whether the proof's first line is where `proof_first_line` puts it in the file itself (it is
    not when tactics follow `by` on the header line; the spliced source moves them down a line,
    so Lean's positions in the original file would be off by one)."""
    lines = text.splitlines()
    first = proof_first_line(decl)
    return first <= len(lines) and lines[first - 1].strip() == decl.proof.splitlines()[0].strip()


def records_for(output: str, decl: Declaration) -> ProofStates:
    """The records of one declaration's proof, from GoalStates output for its whole file."""
    first = proof_first_line(decl)
    last = first + len(decl.proof.splitlines()) - 1
    kept = [raw for raw in output.splitlines() if raw.startswith("{") and first <= json.loads(raw)["line"] <= last]
    return ProofStates(parse_records("\n".join(kept), decl))


def check_declaration(decl: Declaration, states: ProofStates) -> ProofCheck:
    root = parse_proof_tree(decl.proof)
    parents: dict[int, ProofNode] = {}

    def index(node: ProofNode) -> None:
        for child in node.children:
            parents[id(child)] = node
            index(child)

    index(root)
    bad = unconfirmed_steps(root, states)
    lines = decl.proof.splitlines()
    joined = [(k, lines[k].strip()) for k in joined_tactic_lines(root, states, decl.proof)]
    return ProofCheck(decl.name, decl.start_line, root.size() - 1, bad, {id(n): parents[id(n)] for n in bad}, joined)


class TreeChecker:
    """Runs GoalStates.lean in `positions` mode on whole files; outputs are cached by file content."""

    def __init__(self, project_dir: Path, timeout: int = 3600, lake: str = "lake", cache_dir: Path | None = None):
        self.project_dir = Path(project_dir)
        self.timeout = timeout
        self.lake = lake
        self.cache_dir = cache_dir
        if cache_dir:
            cache_dir.mkdir(parents=True, exist_ok=True)

    def positions(self, path: Path) -> tuple[str, str]:
        """(GoalStates output, error) for the whole file."""
        text = path.read_text(encoding="utf-8")
        script = (self.project_dir / SCRIPT).read_text(encoding="utf-8")
        key = hashlib.sha256((script + "\0" + text).encode()).hexdigest()
        cached = self.cache_dir / f"{key}.jsonl" if self.cache_dir else None
        if cached and cached.exists():
            return cached.read_text(encoding="utf-8"), ""
        last = text.count("\n") + 1
        try:
            proc = subprocess.run(
                [self.lake, "env", "lean", "--run", SCRIPT, str(path.resolve()), "1", str(last), "positions"],
                cwd=self.project_dir,
                capture_output=True,
                text=True,
                timeout=self.timeout,
            )
        except subprocess.TimeoutExpired:
            return "", f"timed out after {self.timeout}s"
        # GoalStates prints Lean's error messages on stderr; Lake may print notes there too.
        if proc.returncode != 0 or re.search(r"\d: error", proc.stderr):
            return proc.stdout, (proc.stderr or f"exit code {proc.returncode}")[-2000:]
        if cached:
            atomic_write_text(cached, proc.stdout)
        return proc.stdout, ""

    def check_file(self, path: Path, label: str | None = None) -> FileCheck:
        decls, skipped = declarations(path)
        result = FileCheck(label or str(path), skipped=skipped)
        if not decls:
            return result
        output, error = self.positions(path)
        if error:
            result.error = error
            return result
        for decl in decls:
            result.proofs.append(check_declaration(decl, records_for(output, decl)))
        return result


def render(check: FileCheck, show: int = 3) -> str:
    """A short text report of one file's check."""
    head = f"{check.file}: {len(check.proofs)} proofs checked"
    if check.skipped:
        head += " (skipped: " + ", ".join(f"{n} {why}" for why, n in sorted(check.skipped.items())) + ")"
    if check.error:
        return head + f"\n  Lean failed: {_first_line(check.error)}"
    bad = check.mismatched
    head += f", {len(bad)} whose tree disagrees with Lean"
    lines = [head]
    for proof in bad:
        lines.append(
            f"  {proof.name} (line {proof.line}): {len(proof.unconfirmed)} of {proof.steps} steps are not"
            f" tactic starts, {len(proof.joined)} tactic starts were joined to the line above"
        )
        for node in proof.unconfirmed[:show]:
            parent = proof.parents[id(node)]
            under = "top level" if parent.line < 0 else f"under `{_short(parent.text)}`"
            lines.append(f"    not a tactic: proof line {node.line + 1}, {under}: `{_short(node.text)}`")
        for k, text in proof.joined[:show]:
            lines.append(f"    joined: proof line {k + 1}: `{_short(text)}`")
    return "\n".join(lines)


def _short(text: str, n: int = 70) -> str:
    text = re.sub(r"\s+", " ", text)
    return text if len(text) <= n else text[: n - 1] + "…"


def _first_line(text: str) -> str:
    return (text.strip().splitlines() or ["?"])[0]
