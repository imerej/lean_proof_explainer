"""Corrupted claims that Lean refutes, for the corrupted-step control (ROADMAP item 3).

If a rebuilder succeeds just as often when the explanation states a false intermediate claim, it is
not following the explanation. To test that, we need false claims that are close to the real ones
("nearby negatives": a strict inequality for a weak one, a bound off by one), and we need to know
they are false: a capable formalizer silently corrects a wrong step, so a "corruption" that happens
to be true (or merely unprovable) would make the control meaningless (FaithformBench, Cornish et
al. 2026; see docs/literature.md).

This module

1. finds the claims a proof states (`have h : P`, `obtain ⟨…⟩ : P`, `replace h : P`),
2. writes syntactic near-misses of each claim (`mutations`), and
3. asks Lean, at the step right after the claim, where the claim (proved by the original proof) is a
   hypothesis next to everything else in scope, to prove the *negation* of each variant with a
   routine tactic (`refute_tactics`). Only variants whose negation Lean proves count as corruptions:
   they contradict the claim or the hypotheses. The original claim is put through the same test: if
   its negation is provable too, the context is contradictory and the claim is skipped.

Tested at the claim's own step instead (without the claim as a hypothesis), almost nothing is
refuted: on the pilot benchmark none of 15 variants was, because a near miss of a true claim is
usually contingent (`2 < p` for a prime `p`) rather than false, and refuting it would mean re-proving
the claim with a routine tactic. `suffices` claims are not used: after `suffices h : P`, the next step
proves P rather than having it.

The Lean side is `lean/TryTactics.lean` with per-position tactics: each refutation attempt is
`have : ¬ (P') := by …`, and a "progress" verdict (the `have` succeeded, the goal gained a
hypothesis) means the attempt proved ¬P'.

The result also serves training: a verified-false explanation is a hard negative for preference
data, one whose reward must not depend on whether the rebuilder happened to correct it.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .cachefile import atomic_write_text
from .contrast import ContrastRunner, Contrasts
from .extract import Declaration, ProofNode, parse_proof_tree

CLAIM_KEYWORDS = ("have", "obtain", "replace")

# Mutation kinds, in the order the corrupted strategy prefers them (nearest misses first).
KINDS = ("strict", "off_by_one", "operator", "reverse")

# Routine refutations. Each is tried separately: the core ones work in any file, the Mathlib ones
# are reported "unavailable" by TryTactics where Mathlib is not imported. `{h}` is the name the
# corrupted claim gets as a hypothesis when the tactic needs it.
REFUTERS = (
    "decide",
    "intro {h}; omega",
    "intro {h}; simp_all",
    "intro {h}; norm_num at {h}",
    "intro {h}; linarith",
    "intro {h}; nlinarith [{h}]",
)
HYP = "lpe_bad"


@dataclass
class Claim:
    """A claim stated at a proof step: its line and the column of its keyword (after any bullet),
    in proof coordinates; and the position of the next step of the same block, where it is tested."""

    line: int
    col: int
    keyword: str
    text: str
    probe_line: int = -1
    probe_col: int = 0


@dataclass
class Mutation:
    kind: str
    text: str
    change: str  # e.g. "≤ → <" or "1 → 2"


@dataclass
class Corruption:
    """One tested variant of a claim. `status`: refuted | open (Lean could not refute it)."""

    line: int
    col: int
    claim: str
    kind: str
    corrupted: str
    change: str
    status: str
    refuted_by: str = ""


@dataclass
class Corruptions:
    items: list[Corruption] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)  # claims not tested, with the reason
    error: str = ""

    @property
    def refuted(self) -> list[Corruption]:
        return [c for c in self.items if c.status == "refuted"]

    def pick(self) -> Corruption | None:
        """The corruption the control uses: the first refuted one in proof order, nearest kind
        first. Deterministic, so reruns corrupt the same claim."""
        found = sorted(self.refuted, key=lambda c: (KINDS.index(c.kind), c.line, c.col))
        return found[0] if found else None

    def to_json(self) -> str:
        return json.dumps(
            {"items": [asdict(c) for c in self.items], "skipped": self.skipped, "error": self.error},
            ensure_ascii=False,
        )

    @classmethod
    def from_json(cls, text: str) -> "Corruptions":
        data = json.loads(text)
        return cls([Corruption(**c) for c in data["items"]], data.get("skipped", []), data.get("error", ""))


# ---------------------------------------------------------------- claims


def _scan_claim(text: str) -> str | None:
    """The claim after the keyword: from the first top-level `:` (not `:=`) to the top-level
    `:=`, or to a trailing ` by`/` from` (`suffices h : P by`)."""
    depth = 0
    start = None
    i = 0
    opens, closes = "([{⟨", ")]}⟩"
    while i < len(text):
        ch = text[i]
        if ch in opens:
            depth += 1
        elif ch in closes:
            depth -= 1
        elif depth == 0 and ch == ":":
            if text.startswith(":=", i):
                return text[start:i].strip() if start is not None else None
            if start is None:
                start = i + 1
        i += 1
    if start is None:
        return None
    rest = text[start:].strip()
    rest = re.sub(r"\s+(by|from)$", "", rest)
    return rest or None


def claim_of(node: ProofNode) -> Claim | None:
    raw = node.text.lstrip()
    col = node.column + len(node.text) - len(raw)
    m = re.match(r"·\s+", raw)
    if m:  # `· have h : P := …`: the tactic starts after the bullet
        col += m.end()
        raw = raw[m.end() :]
    text = " ".join(raw.split())
    m = re.match(r"(" + "|".join(CLAIM_KEYWORDS) + r")\b", text)
    if not m:
        return None
    claim = _scan_claim(text[m.end() :])
    if not claim:
        return None
    return Claim(node.line, col, m.group(1), claim)


def claims(decl: Declaration) -> list[Claim]:
    """Claims followed by another step of the same block (where they can be tested)."""
    out: list[Claim] = []

    def walk(node: ProofNode) -> None:
        for child, after in zip(node.children, node.children[1:] + [None]):
            c = claim_of(child)
            if c and after is not None:
                c.probe_line, c.probe_col = after.line, after.column
                out.append(c)
            walk(child)

    walk(parse_proof_tree(decl.proof))
    return out


# ---------------------------------------------------------------- mutations

_REL = re.compile(r"≤|≥|(?<![<=:-])<(?![=;|-])|(?<![=-])>(?![=])")
_STRICT = {"≤": "<", "<": "≤", "≥": ">", ">": "≥"}
_EQ = re.compile(r"(?<![:=<>!≠])=(?![=>])")
_REVERSE = {"≤": ">", "<": "≥", "≥": "<", ">": "≤", "=": "≠"}
_NUM = re.compile(r"(?<![\w.'])\d+(?![\w.])")
_OP = re.compile(r"(?<=\s)([+*-])(?=\s)")
_OP_SWAP = {"+": "-", "-": "+", "*": "+"}


def mutations(claim: str, limit: int = 8) -> list[Mutation]:
    """Near-miss variants of `claim`, one change each, nearest kinds first, at most `limit`.

    strict      a weak inequality made strict or a strict one weak (`≤` ↔ `<`, `≥` ↔ `>`)
    off_by_one  a numeral n replaced by n + 1 or n − 1
    operator    `+` ↔ `-`, `*` → `+` (only binary operators written with spaces around them)
    reverse     one relation negated (`≤` → `>`, `<` → `≥`, `=` → `≠`, ...): the bluntest kind, a
                claim that contradicts the original wherever the rest of the formula agrees
    """
    out: list[Mutation] = []
    seen = {claim}

    def add(kind: str, start: int, end: int, new: str) -> None:
        text = claim[:start] + new + claim[end:]
        if text not in seen:
            seen.add(text)
            out.append(Mutation(kind, text, f"{claim[start:end]} → {new}"))

    for m in _REL.finditer(claim):
        add("strict", m.start(), m.end(), _STRICT[m.group()])
    for m in _NUM.finditer(claim):
        n = int(m.group())
        add("off_by_one", m.start(), m.end(), str(n + 1))
        if n > 0:
            add("off_by_one", m.start(), m.end(), str(n - 1))
    for m in _OP.finditer(claim):
        add("operator", m.start(), m.end(), _OP_SWAP[m.group(1)])
    for m in sorted([*_REL.finditer(claim), *_EQ.finditer(claim)], key=lambda m: m.start()):
        add("reverse", m.start(), m.end(), _REVERSE[m.group()])
    # Keep every kind represented: take them in turns, nearest kinds first.
    by_kind = [[m for m in out if m.kind == k] for k in KINDS]
    picked: list[Mutation] = []
    while len(picked) < limit and any(by_kind):
        for group in by_kind:
            if group and len(picked) < limit:
                picked.append(group.pop(0))
    return picked


def refute_tactics(claim: str) -> list[str]:
    return [f"have : ¬ ({claim}) := by " + r.format(h=HYP) for r in REFUTERS]


# ---------------------------------------------------------------- Lean


class CorruptionRunner:
    """Tests the mutations of every claim of a declaration with Lean; results cached on disk."""

    def __init__(self, project_dir: Path, heartbeats: int = 20000, timeout: int = 1800, lake: str = "lake",
                 cache_dir: Path | None = None, per_claim: int = 8):
        self.project_dir = Path(project_dir)
        self.heartbeats = heartbeats
        self.per_claim = per_claim
        self.runner = ContrastRunner(project_dir, alternatives=(), heartbeats=heartbeats, timeout=timeout, lake=lake)
        self.cache_dir = cache_dir
        if cache_dir:
            cache_dir.mkdir(parents=True, exist_ok=True)

    def corruptions(self, decl: Declaration) -> Corruptions:
        found = claims(decl)
        plan = {(c.probe_line, c.probe_col): (c, mutations(c.text, self.per_claim)) for c in found}
        skipped = [{"line": c.line, "claim": c.text, "reason": "no mutation applies"} for c, ms in plan.values() if not ms]
        plan = {k: v for k, v in plan.items() if v[1]}
        if not plan:
            return Corruptions(skipped=skipped)
        extra = []
        for (line, col), (c, ms) in sorted(plan.items()):
            tactics = refute_tactics(c.text) + [t for m in ms for t in refute_tactics(m.text)]
            extra.append({"line": line, "col": col, "tactics": tactics})
        source = decl.original_source
        script_path = self.project_dir / "TryTactics.lean"
        script = script_path.read_text(encoding="utf-8") if script_path.exists() else ""
        key = hashlib.sha256(
            (source + decl.name + json.dumps([extra, self.heartbeats], sort_keys=True) + script).encode()
        ).hexdigest()
        path = self.cache_dir / f"{key}.json" if self.cache_dir else None
        if path and path.exists():
            return Corruptions.from_json(path.read_text(encoding="utf-8"))
        contrasts = self.runner.run_extra(decl, source, extra)
        result = interpret(plan, contrasts, skipped)
        if path and not result.error:
            atomic_write_text(path, result.to_json())
        return result


def interpret(plan: dict, contrasts: Contrasts, skipped: list[dict]) -> Corruptions:
    """Turn TryTactics verdicts into corruptions. A variant is refuted when one of its refutation
    tactics made progress (proved ¬P' and added it as a hypothesis)."""
    if contrasts.error and not contrasts.probes:
        return Corruptions(skipped=skipped, error=contrasts.error)
    out = Corruptions(skipped=list(skipped))
    for (line, col), (claim, ms) in sorted(plan.items()):
        probe = contrasts.at(line, col)
        if probe is None:
            out.skipped.append({"line": claim.line, "claim": claim.text, "reason": "Lean reported no tactic after it"})
            continue
        verdicts = {v.tactic: v for v in probe.verdicts}

        def refuter(text: str) -> str:
            for tac, r in zip(refute_tactics(text), REFUTERS):
                v = verdicts.get(tac)
                if v is not None and v.status == "progress":
                    return r.format(h="h")
            return ""

        if refuter(claim.text):
            out.skipped.append({"line": claim.line, "claim": claim.text, "reason": "the original claim is refuted too"})
            continue
        for m in ms:
            by = refuter(m.text)
            out.items.append(
                Corruption(claim.line, claim.col, claim.text, m.kind, m.text, m.change, "refuted" if by else "open", by)
            )
    return out


def render(corr: Corruptions) -> str:
    """A table of the tested variants, for `lpe corrupt` and the worked example."""
    if corr.error:
        return f"error: {corr.error}"
    lines = []
    for c in corr.items:
        mark = f"refuted by `{c.refuted_by}`" if c.status == "refuted" else "not refuted"
        lines.append(f"- line {c.line + 1}: `{c.claim}` — {c.kind} ({c.change}): `{c.corrupted}` — {mark}")
    for s in corr.skipped:
        lines.append(f"- line {s['line'] + 1}: `{s['claim']}` — skipped: {s['reason']}")
    return "\n".join(lines) or "(no claims in this proof)"
