"""Find theorems that entered Mathlib after a given date (held-out theorems).

A model whose training data ends before that date cannot have seen these proofs,
so a rebuild from an explanation cannot be a recollection of the original proof.

A theorem counts as added after the cutoff only if all of these hold:

* its file changed after the cutoff commit (the last Mathlib commit before the date);
* its name is declared in that file now but not in the file at the cutoff;
* its name occurs nowhere in Mathlib at the cutoff (so it was not moved from another
  file, and no other declaration with the same last component existed);
* no deprecated old name points to it now (``alias old := name`` or
  ``@[deprecated name] theorem old``, the traces a rename leaves);
* no distinctive line of its proof (``DISTINCTIVE`` characters or longer) occurs anywhere
  in Mathlib at the cutoff (catches a rename or move that left no alias behind).

The checks are conservative: a genuinely new theorem whose short name happens to
exist elsewhere (``foo`` in another namespace) is dropped rather than risked.
Everything runs through ``git`` on the Mathlib checkout that ``lake update`` made,
which has full history. The Mathlib sources at the cutoff are read once (``git archive``)
and kept in memory, so each check is a lookup rather than a ``git grep``.
"""

from __future__ import annotations

import io
import re
import subprocess
import tarfile
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

DISTINCTIVE = 40

NAME_RE = re.compile(
    r"^(?:@\[[^\]\n]*\]\s*)?(?:(?:private|protected|nonrec)\s+)*(?:theorem|lemma)\s+([^\s:({\[]+)", re.M
)


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=check
    )


_TOKEN = re.compile(r"[A-Za-z_\u0080-\uffff][\w'!?\u0080-\uffff]*")


def declared_names(text: str) -> list[str]:
    """Names of `theorem`/`lemma` declarations at the start of a line, in file order (not those
    inside comments)."""
    from .extract import blank_comments

    return list(dict.fromkeys(NAME_RE.findall(blank_comments(text))))


def qualified_name(context: str, written: str) -> str:
    """Full name of a declaration written as `written` under the scopes in `context`
    (`Declaration.context`, in which closed namespaces are already dropped)."""
    if written.startswith("_root_."):
        return written.removeprefix("_root_.")
    spaces = []
    for line in context.splitlines():
        m = re.match(r"\s*namespace\s+(\S+)", line)
        if m:
            spaces.extend(m.group(1).split("."))
    return ".".join(spaces + [written])


@dataclass
class Cutoff:
    repo: Path
    date: str  # YYYY-MM-DD as given
    commit: str  # last commit before the date
    commit_date: str  # its committer date (YYYY-MM-DD)
    under: str = field(default="Mathlib")  # tree compared against (moves from elsewhere are caught here)

    @classmethod
    def at(cls, repo: Path, date: str) -> "Cutoff":
        commit = _git(repo, "rev-list", "-1", f"--before={date}T00:00:00Z", "HEAD").stdout.strip()
        if not commit:
            raise ValueError(f"no commit before {date} in {repo} (shallow clone?)")
        when = _git(repo, "log", "-1", "--format=%cs", commit).stdout.strip()
        return cls(Path(repo), date, commit, when)

    def changed_files(self, under: str = "Mathlib") -> list[str]:
        """Lean files added or modified between the cutoff and HEAD."""
        out = _git(
            self.repo, "diff", "--name-only", "--diff-filter=AM", self.commit, "HEAD", "--", under or "."
        ).stdout
        return sorted(f for f in out.splitlines() if f.endswith(".lean"))

    def old_text(self, file: str) -> str:
        res = _git(self.repo, "show", f"{self.commit}:{file}", check=False)
        return res.stdout if res.returncode == 0 else ""

    @cached_property
    def _snapshot(self) -> str:
        """All Lean sources under `under` at the cutoff, concatenated."""
        raw = subprocess.run(
            ["git", "-C", str(self.repo), "archive", "--format=tar", self.commit, "--", self.under],
            capture_output=True,
            check=True,
        ).stdout
        parts = []
        with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
            for member in tar:
                if member.isfile() and member.name.endswith(".lean"):
                    parts.append(tar.extractfile(member).read().decode("utf-8", "replace"))
        return "\n".join(parts)

    @cached_property
    def _tokens(self) -> set[str]:
        """Identifier components (split at dots) occurring anywhere at the cutoff."""
        return set(_TOKEN.findall(self._snapshot))

    @cached_property
    def _alias_targets(self) -> set[str]:
        """Last components of names that a deprecated old name points to at HEAD:
        `alias old := new` and `@[deprecated new (since := …)] theorem old …`."""
        out: set[str] = set()
        pats = [re.compile(r"\balias\s+\S+\s*:=\s*([^\s()]+)"), re.compile(r"@\[deprecated\s+([^\s()\]]+)")]
        for f in (self.repo / self.under).rglob("*.lean"):
            text = f.read_text(encoding="utf-8", errors="replace")
            if "alias" in text or "deprecated" in text:
                for pat in pats:
                    out.update(m.group(1).split(".")[-1] for m in pat.finditer(text))
        return out

    def occurs_at_cutoff(self, text: str, word: bool = True) -> bool:
        """Is `text` in Mathlib at the cutoff? With `word`, `text` is one identifier component."""
        return text in self._tokens if word else text in self._snapshot

    def new_names(self, file: str) -> list[str]:
        """Names declared in `file` at HEAD that pass every check in the module docstring
        except the proof-text check (which needs the parsed proof, see `proof_seen`)."""
        now = (self.repo / file).read_text(encoding="utf-8")
        before = set(declared_names(self.old_text(file)))
        out = []
        for name in declared_names(now):
            if name in before:
                continue
            short = name.split(".")[-1]
            if self.occurs_at_cutoff(short):
                continue
            if self.renamed_to(short):
                continue
            out.append(name)
        return out

    def renamed_to(self, short: str) -> bool:
        """True if a deprecated old name points to `short` at HEAD (the trace a rename leaves)."""
        return short in self._alias_targets

    def proof_seen(self, proof: str) -> bool:
        """True if a distinctive line of `proof` already occurs in Mathlib at the cutoff."""
        for line in proof.splitlines():
            s = line.strip()
            if len(s) >= DISTINCTIVE and self.occurs_at_cutoff(s, word=False):
                return True
        return False

    @cached_property
    def _history(self) -> list[str]:
        """First-parent commits after the cutoff, oldest first (Mathlib's history is linear)."""
        out = _git(self.repo, "rev-list", "--first-parent", "--reverse", f"{self.commit}..HEAD").stdout
        return out.split()

    def added_in(self, file: str, name: str) -> tuple[str, str]:
        """(short hash, date) of the first commit after the cutoff whose version of `file` declares `name`.

        Binary search over the history (a path-limited `git log` is slow on a fresh Lake
        checkout); assumes the declaration, once added, stays."""
        decl = re.compile(r"^.*\b(?:theorem|lemma)\s+" + re.escape(name) + r"(?![\w'.!?])", re.M)

        def has(commit: str) -> bool:
            res = _git(self.repo, "show", f"{commit}:{file}", check=False)
            return res.returncode == 0 and bool(decl.search(res.stdout))

        history = self._history
        lo, hi = 0, len(history) - 1
        if hi < 0 or not has(history[hi]):
            return "?", "?"
        while lo < hi:
            mid = (lo + hi) // 2
            if has(history[mid]):
                hi = mid
            else:
                lo = mid + 1
        commit, date = _git(self.repo, "log", "-1", "--format=%h %cs", history[lo]).stdout.split()
        return commit, date

    def head(self) -> tuple[str, str]:
        out = _git(self.repo, "log", "-1", "--format=%h %cs", "HEAD").stdout.split()
        return out[0], out[1]
