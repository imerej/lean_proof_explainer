"""Command-line entry point: `python -m lpe <command> ...` (or `lpe` once installed)."""

from __future__ import annotations

import argparse
import json
import random
import sys
import threading
import time
import tomllib
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import dataset, results
from .contrast import DEFAULT_ALTERNATIVES, ContrastRunner, probe_targets, render_verdicts, verdict_summary
from .corrupt import CorruptionRunner, render
from .explain import corrupt_explanation, decoy_explanation, explain, leakage, mask_identifiers, pick_donor
from .extract import find_declaration, parse_proof_tree
from .heldout import declared_names, qualified_name
from .goals import GoalExtractor, render_goals, step_view, unconfirmed_steps
from .lean_check import LeanChecker
from .llm import LLM
from .reconstruct import reconstruct
from .stats import (
    holm,
    mcnemar_exact,
    paired_bootstrap_ci,
    row_pass_at_k,
    wilson_interval,
)

DEFAULT_PROJECT = Path(__file__).resolve().parent.parent / "lean"


def mathlib_root(project: Path) -> Path:
    return project / ".lake" / "packages" / "mathlib"


def load_bench(path: Path, project: Path):
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    root = mathlib_root(project)
    for entry in data["theorem"]:
        yield entry, find_declaration(root / entry["file"], entry["name"])


# ------------------------------------------------------------------ select


def cmd_select(args) -> None:
    """Sample tactic-proved theorems of a given proof length from Mathlib.

    With `--added-after DATE`, only theorems that entered Mathlib after DATE (see
    `lpe/heldout.py` for the checks) are eligible, and each entry records when it was added."""
    root = mathlib_root(args.project)
    cutoff = None
    if args.added_after:
        from .heldout import Cutoff

        cutoff = Cutoff.at(root, args.added_after)
        files = [root / f for f in cutoff.changed_files(args.under or "Mathlib")]
        print(f"cutoff {cutoff.commit[:10]} ({cutoff.commit_date}); {len(files)} files changed since")
    else:
        files = sorted((root / "Mathlib").rglob("*.lean"))
        if args.under:
            files = [f for f in files if str(f.relative_to(root)).startswith(args.under)]
    if args.max_imports:
        from .imports import ImportGraph, module_of

        graph = ImportGraph(root.parent)
        files = [f for f in files if len(graph.closure(module_of(str(f.relative_to(root))))) <= args.max_imports]
        print(f"{len(files)} files have at most {args.max_imports} package modules in their import closure")
    rng = random.Random(args.seed)
    rng.shuffle(files)
    picked = []
    for f in files:
        rel = str(f.relative_to(root))
        names = cutoff.new_names(rel) if cutoff else declared_names(f.read_text(encoding="utf-8"))
        for name in names:
            try:
                decl = find_declaration(f, name)
            except ValueError:
                continue
            if not args.min_lines <= decl.line_count <= args.max_lines:
                continue
            extra = {}
            if cutoff:
                if cutoff.proof_seen(decl.proof):
                    continue
                commit, date = cutoff.added_in(rel, name)
                extra = {"added": date, "added_in": commit}
            picked.append((rel, qualified_name(decl.context, name), decl.line_count, extra))
            break  # at most one per file, for variety
        if len(picked) >= args.n:
            break
    head = f"# {len(picked)} theorems sampled by `lpe select` (seed {args.seed}, {args.min_lines}-{args.max_lines} proof lines"
    if cutoff:
        commit, date = cutoff.head()
        head += (
            f",\n# added to Mathlib after {args.added_after}: absent at {cutoff.commit[:10]} ({cutoff.commit_date}),"
            f" present at {commit} ({date})"
        )
    lines = [head + ")\n"]
    for file, name, n, extra in picked:
        entry = f'[[theorem]]\nname = "{name}"\nfile = "{file}"\nproof_lines = {n}\n'
        entry += "".join(f'{k} = "{v}"\n' for k, v in extra.items())
        lines.append(entry)
    Path(args.out).write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {len(picked)} theorems to {args.out}")


# ------------------------------------------------------------------ sanity


def cmd_sanity(args) -> None:
    """Check that each original proof compiles through the same splice-and-check path.

    Never uses the check cache: the point is to test the Lean build as it is now."""
    checker = LeanChecker(args.project, timeout=args.timeout)
    bench = list(load_bench(Path(args.bench), args.project))
    verdicts = _for_each(bench, lambda item: checker.check(item[1], item[1].proof), args.jobs)
    bad = 0
    for (entry, decl), res in zip(bench, verdicts):
        status = "ok " if res.ok else "BAD"
        bad += not res.ok
        print(f"{status} {res.seconds:6.1f}s  {entry['name']}  ({decl.line_count} lines)  {res.reason}")
        if not res.ok and args.verbose:
            print(res.errors[:2000])
    sys.exit(1 if bad else 0)


# ------------------------------------------------------------------ explain


def cmd_explain(args) -> None:
    llm = LLM(args.explainer, cache_dir=Path(args.cache))
    goals = _goal_extractor(args) if args.strategy in ("grounded", "contrastive") else None
    runner = _contrast_runner(args) if args.strategy == "contrastive" else None
    for entry, decl in load_bench(Path(args.bench), args.project):
        if args.theorem and entry["name"] != args.theorem:
            continue
        states = goals.states(decl) if goals else None
        contrasts = runner.contrasts(decl, states, args.min_children) if runner else None
        ex = explain(decl, args.strategy, llm, min_children=args.min_children, states=states, contrasts=contrasts)
        leak = leakage(decl, ex.text)
        print(f"## {entry['name']}  [{args.strategy}, {ex.calls} calls, leakage {leak.rate:.0%}]\n")
        print(ex.text, "\n")


# ------------------------------------------------------------------ goals


def _goal_extractor(args) -> GoalExtractor:
    return GoalExtractor(args.project, timeout=args.timeout, cache_dir=Path(args.cache).parent / "goals")


def _contrast_runner(args) -> ContrastRunner:
    alternatives = [t.strip() for t in args.alternatives.split(",") if t.strip()]
    return ContrastRunner(
        args.project,
        alternatives=alternatives,
        heartbeats=args.heartbeats,
        timeout=args.timeout,
        cache_dir=Path(args.cache).parent / "contrast",
    )


def _corruption_runner(args) -> CorruptionRunner:
    return CorruptionRunner(
        args.project,
        heartbeats=args.refute_heartbeats,
        timeout=args.timeout,
        cache_dir=Path(args.cache).parent / "corrupt",
    )


def cmd_corrupt(args) -> None:
    """Print each claim of each proof with its near-miss variants and whether Lean refutes them."""
    runner = _corruption_runner(args)
    total = refuted = 0
    for entry, decl in load_bench(Path(args.bench), args.project):
        if args.theorem and entry["name"] != args.theorem:
            continue
        corr = runner.corruptions(decl)
        print(f"## {entry['name']}\n")
        print(render(corr))
        pick = corr.pick()
        if pick:
            print(f"\ncorrupted strategy uses: `{pick.claim}` → `{pick.corrupted}` (line {pick.line + 1})")
        print()
        total += len(corr.items)
        refuted += len(corr.refuted)
    print(f"{refuted} of {total} variants refuted by Lean")


def cmd_contrast(args) -> None:
    """Print, for each explained part of each proof, what routine alternatives do on its goal."""
    extractor = _goal_extractor(args)
    runner = _contrast_runner(args)
    for entry, decl in load_bench(Path(args.bench), args.project):
        if args.theorem and entry["name"] != args.theorem:
            continue
        states = extractor.states(decl)
        contrasts = runner.contrasts(decl, states, args.min_children)
        print(f"## {entry['name']}\n")
        if contrasts.error:
            print(f"failed:\n{contrasts.error}\n")
            continue
        targets = probe_targets(decl, states, args.min_children)
        lines = decl.proof.splitlines()
        for (line, _col), target in sorted(targets.items()):
            probe = contrasts.at(*target)
            where = "whole proof" if line < 0 else lines[line].strip()
            if probe is None:
                print(f"{where}\n  (no probe)\n")
                continue
            print(f"{where}\n  [{verdict_summary(probe)}]")
            for row in render_verdicts(probe).splitlines():
                print(f"  {row}")
            missing = [v.tactic for v in probe.verdicts if v.status == "unavailable"]
            if missing:
                print(f"  (not available in this file: {', '.join(missing)})")
            print()


def cmd_goals(args) -> None:
    """Print each proof step with Lean's goal state after it (what `grounded` shows the explainer)."""
    extractor = _goal_extractor(args)
    bad = 0
    for entry, decl in load_bench(Path(args.bench), args.project):
        if args.theorem and entry["name"] != args.theorem:
            continue
        states = extractor.states(decl)
        print(f"## {entry['name']}  ({len(states.tactics)} tactic states)\n")
        if states.error:
            print(f"goal extraction failed:\n{states.error}\n")
            continue
        print(render_goals(states.initial, limit=10**9), "\n")
        root = parse_proof_tree(decl.proof)
        unconfirmed = {id(n) for n in unconfirmed_steps(root, states)}

        def show(node, depth=0):
            for child in node.children:
                view = step_view(child, states)
                pad = "  " * depth
                print(pad + child.text)
                if id(child) in unconfirmed:
                    print(pad + "  │ ! Lean starts no tactic here: probably a continuation line, not a step")
                if view is None:
                    print(pad + "  │ (no state found)")
                else:
                    label, shown = view
                    print(f"{pad}  │ [{label}]")
                    for line in render_goals(shown, limit=args.limit).splitlines():
                        print(f"{pad}  │ {line}")
                show(child, depth + 1)

        show(root)
        if unconfirmed:
            print(f"tree check: {len(unconfirmed)} step(s) of the indentation tree are not tactic starts in Lean")
            bad += 1
        print()
    if bad and args.check_tree:
        raise SystemExit(f"{bad} theorem(s) whose proof tree does not match Lean's tactic structure")


# ------------------------------------------------------------------ treecheck


def treecheck_files(targets: list[str], root: Path) -> list[Path]:
    """Lean files named by `targets`: Mathlib-relative paths, directories, module names
    (`Mathlib.Data.Nat.Choose.Sum`) or benchmark files (`*.toml`, meaning the files of their theorems)."""
    out: list[Path] = []
    for t in targets:
        p = Path(t)
        if t.endswith(".toml") and p.exists():
            out += [root / e["file"] for e in tomllib.loads(p.read_text(encoding="utf-8"))["theorem"]]
        elif (root / t).is_dir():
            out += sorted((root / t).rglob("*.lean"))
        elif (root / t).is_file():
            out.append(root / t)
        elif (root / (t.replace(".", "/") + ".lean")).is_file():
            out.append(root / (t.replace(".", "/") + ".lean"))
        else:
            raise SystemExit(f"treecheck: {t}: not a file, directory, module or benchmark under {root}")
    return list(dict.fromkeys(out))


def cmd_treecheck(args) -> None:
    """Compare the proof tree of every tactic proof in whole files with Lean's tactic starts."""
    from .treecheck import TreeChecker, render

    root = mathlib_root(args.project)
    files = treecheck_files(args.targets, root)
    checker = TreeChecker(args.project, timeout=args.timeout, cache_dir=Path(args.cache).parent / "treecheck")
    checks = _for_each(files, lambda f: checker.check_file(f, str(f.relative_to(root))), args.jobs)
    proofs = mismatched = failed = 0
    for check in checks:
        print(render(check, show=args.show))
        proofs += len(check.proofs)
        mismatched += len(check.mismatched)
        failed += bool(check.error)
    print(
        f"\n{len(files)} files, {proofs} proofs checked, {mismatched} whose tree disagrees with Lean"
        + (f", {failed} files Lean could not elaborate" if failed else "")
    )
    if args.strict and (mismatched or failed):
        raise SystemExit(1)


# ------------------------------------------------------------------ run


def _check_cache(args) -> Path | None:
    return None if args.no_check_cache else Path(args.cache).parent / "check"


def _print_check_stats(checker) -> None:
    stats = getattr(checker, "stats", None)
    if stats is not None:
        print(
            f"checker: {stats.lean_runs} Lean runs ({stats.lean_seconds:.0f}s), "
            f"{stats.cache_hits} candidates answered from the check cache"
        )


def _explanation_for(i: int, strategy: str, bench, files, explainer, goals, runner, args, corrupter=None):
    """The explanation of theorem `i` under `strategy`, or a one-line reason why it cannot be made
    (no goal states or no verdicts for `grounded`/`contrastive`, no refuted corruption for
    `corrupted`). `explainer` may be a sampled view (`LLM.sampled`)."""
    decl = bench[i][1]
    if strategy == "decoy":
        return decoy_explanation(bench[pick_donor(files, i)][1], explainer), None
    if strategy == "corrupted":
        corr = corrupter.corruptions(decl)
        if corr.error:
            return None, "no corruptions: " + _first_line(corr.error)
        pick = corr.pick()
        if pick is None:
            return None, "no claim of the proof has a variant Lean refutes"
        # The same sample of `flat` (a cache hit when `flat` ran first), edited at one claim.
        return corrupt_explanation(decl, explain(decl, "flat", explainer), pick, explainer), None
    if strategy not in ("grounded", "contrastive"):
        return explain(decl, strategy, explainer, min_children=args.min_children), None
    states = goals.states(decl)
    if states.error:
        return None, "no goal states: " + _first_line(states.error)
    contrasts = None
    if strategy == "contrastive":
        contrasts = runner.contrasts(decl, states, args.min_children)
        if contrasts.error:
            return None, "no verdicts: " + _first_line(contrasts.error)
    ex = explain(decl, strategy, explainer, min_children=args.min_children, states=states, contrasts=contrasts)
    return ex, None


def _first_line(text: str) -> str:
    return (text.strip().splitlines() or ["?"])[0]


def cmd_run(args) -> None:
    project = args.project
    checker = LeanChecker(project, timeout=args.timeout, cache_dir=_check_cache(args))
    explainer = LLM(args.explainer, cache_dir=Path(args.cache)) if args.explainer else None
    rebuilder = LLM(args.reconstructor, cache_dir=Path(args.cache))
    strategies = args.strategies.split(",")
    goals = _goal_extractor(args) if {"grounded", "contrastive"} & set(strategies) else None
    runner = _contrast_runner(args) if "contrastive" in strategies else None
    corrupter = _corruption_runner(args) if "corrupted" in strategies else None
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if out.exists() and not args.overwrite:
        repaired = results.repair_tail(out)
        if repaired:
            print(f"{out}: {repaired}", flush=True)
        done = {results.row_key(r) for r in results.read_rows(out)}

    bench = list(load_bench(Path(args.bench), project))
    files = [entry["file"] for entry, _ in bench]
    lock = threading.Lock()
    if args.explanations < 1:
        raise SystemExit("--explanations must be at least 1")
    temperature = args.explainer_temperature
    if temperature is None:
        temperature = 0.0 if args.explanations == 1 else 1.0
    if args.explanations > 1 and temperature == 0.0:
        print("note: --explanations > 1 at temperature 0 may give identical explanations", flush=True)

    masks = [False, True] if args.mask == "both" else [args.mask == "on"]

    def run_theorem(i: int, fh) -> None:
        """All strategies for one theorem, in order. Workers own whole theorems, so the goal-state
        and verdict extraction for a theorem is never started twice at once."""
        entry, decl = bench[i]
        for strategy in strategies:
            # Several explanation samples only for strategies that write about this theorem.
            n_expl = args.explanations if strategy not in ("none", "decoy") else 1
            for k, masked in [(k, m) for k in range(n_expl) for m in masks]:
                # Masking removes the theorem's own lemma names; it is meaningless for the
                # baseline and for a decoy explanation written about another theorem.
                if strategy in ("none", "decoy") and masked:
                    continue
                if (entry["name"], strategy, masked, k) in done:
                    continue
                t0 = time.monotonic()
                view = explainer.sampled(temperature, k) if explainer else None
                ex, skipped = _explanation_for(i, strategy, bench, files, view, goals, runner, args, corrupter)
                if ex is None:
                    print(f"! {entry['name']:<40} {strategy:<10} skipped, {skipped}", flush=True)
                    continue
                text = mask_identifiers(decl, ex.text) if masked else ex.text
                leak = leakage(decl, text)
                rec = reconstruct(
                    decl,
                    text,
                    rebuilder,
                    checker,
                    samples=args.samples,
                    feedback_rounds=args.feedback,
                    all_samples=args.all_samples,
                )
                row = results.make_row(
                    entry,
                    decl,
                    strategy,
                    masked,
                    ex,
                    text,
                    leak,
                    rec,
                    explainer=args.explainer,
                    reconstructor=args.reconstructor,
                    samples=args.samples,
                    feedback=args.feedback,
                    all_samples=args.all_samples,
                    seconds=time.monotonic() - t0,
                    explanation_sample=k,
                    explainer_temperature=temperature,
                )
                mark = "✓" if rec.success else "✗"
                with lock:
                    fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                    fh.flush()
                    print(
                        f"{mark} {entry['name']:<40} {strategy:<10}{f' #{k}' if n_expl > 1 else ''} masked={masked!s:<5} "
                        f"leak={leak.rate:.0%}/{leak.rate_loose:.0%} attempts={len(rec.attempts)}",
                        flush=True,
                    )

    with out.open("w" if args.overwrite else "a", encoding="utf-8") as fh:
        _for_each(range(len(bench)), lambda i: run_theorem(i, fh), args.jobs)
    print(f"explainer usage: {explainer.usage if explainer else '-'}")
    print(f"reconstructor usage: {rebuilder.usage}")
    _print_check_stats(checker)


def _for_each(items, fn, jobs: int) -> list:
    """`fn` over `items`, on `jobs` threads; results in input order. The work is waiting on Lean
    processes and model APIs, so threads are enough. The first exception is re-raised."""
    items = list(items)
    if jobs <= 1 or len(items) <= 1:
        return [fn(x) for x in items]
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        return list(pool.map(fn, items))


# ------------------------------------------------------------------ report


STRATEGY_ORDER = {"none": 0, "decoy": 1, "flat": 2, "recursive": 3, "grounded": 4, "contrastive": 5, "corrupted": 6}


def _label(key: tuple) -> str:
    return f"{key[0]}{' (masked)' if key[1] else ''}"


def cmd_report(args) -> None:
    all_rows = results.read_all(args.results)
    # Every section but the last compares strategies on one explanation per theorem: the first sample.
    rows = [r for r in all_rows if r.get("explanation_sample", 0) == 0]
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        groups[(r["strategy"], r["masked"])].append(r)
    ordered = sorted(groups.items(), key=lambda kv: (STRATEGY_ORDER.get(kv[0][0], 9), kv[0][1]))
    print(
        "| strategy | masked | n | rebuilt | success | 95% CI | mean leak | loose leak | mean chars | explainer calls "
        "| Lean notation |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for (strategy, masked), rs in ordered:
        n = len(rs)
        ok = sum(r["success"] for r in rs)
        lo, hi = wilson_interval(ok, n)
        print(
            f"| {strategy} | {'yes' if masked else 'no'} | {n} | {ok} | {ok / n:.0%} | {lo:.0%}–{hi:.0%} | "
            f"{sum(r['leak_rate'] for r in rs) / n:.0%} | {_mean_pct(rs, 'leak_rate_loose')} | "
            f"{sum(r['explanation_chars'] for r in rs) / n:.0f} | "
            f"{sum(r['explainer_calls'] for r in rs) / n:.1f} | "
            f"{sum(bool(r.get('lean_notation')) for r in rs) / n:.0%} |"
        )
    print(
        "\n95% CI: Wilson score interval over theorems. Leak: share of the proof's lemma names in the text the"
        " rebuilder saw, verbatim (lower bound) and loose, i.e. also spelled out as `add pow`, `AddPow`, ..."
        " (upper bound; – for rows written before it was recorded)."
    )
    _report_masking(rows)

    # pass@k, when some rows drew more than one sample.
    max_k = max((len(r.get("sample_success") or [None]) for r in rows), default=1)
    if max_k > 1:
        ks = [k for k in (1, 2, 4, 8, 16, 32, 64) if k <= max_k]
        if max_k not in ks:
            ks.append(max_k)
        print("\npass@k (mean over theorems; n = theorems with enough samples for that k):\n")
        print("| strategy | masked | " + " | ".join(f"pass@{k}" for k in ks) + " |")
        print("|---|---|" + "---|" * len(ks))
        for (strategy, masked), rs in ordered:
            cells = []
            for k in ks:
                vals = [v for v in (row_pass_at_k(r, k) for r in rs) if v is not None]
                cells.append(f"{sum(vals) / len(vals):.0%} (n={len(vals)})" if vals else "–")
            print(f"| {strategy} | {'yes' if masked else 'no'} | " + " | ".join(cells) + " |")
        if not all(r.get("all_samples") for r in rows if r.get("sample_success")):
            print(
                "\nSome rows stopped at the first success; their pass@k is the indicator of a success within the"
                " first k samples (unbiased, but noisier than drawing all samples with `--all-samples`)."
            )

    # Paired view: which theorems does each strategy rebuild that the baseline does not?
    by_thm: dict[str, dict] = defaultdict(dict)
    for r in rows:
        by_thm[r["theorem"]][(r["strategy"], r["masked"])] = r["success"]
    baselines = [
        (("none", False), "Gain over the no-explanation baseline (theorems rebuilt only with an explanation):"),
        (("decoy", False), "Gain over the decoy control (an explanation of a different theorem):"),
    ]
    printed = False
    for base, title in baselines:
        if not any(base in v for v in by_thm.values()):
            continue
        print(f"\n{title}")
        keys = sorted(
            {k for v in by_thm.values() for k in v if k != base and k[0] != "none"},
            key=lambda k: (STRATEGY_ORDER.get(k[0], 9), k[1]),
        )
        comparisons = []
        for key in keys:
            # Only theorems that have both rows are compared.
            pairs = [(v[key], v[base]) for v in by_thm.values() if key in v and base in v]
            gained = sum(1 for a, b in pairs if a and not b)
            lost = sum(1 for a, b in pairs if b and not a)
            comparisons.append((key, pairs, gained, lost, mcnemar_exact(gained, lost)))
        adjusted = holm([c[4] for c in comparisons])
        for (key, pairs, gained, lost, p), p_holm in zip(comparisons, adjusted):
            lo, hi = paired_bootstrap_ci(pairs)
            diff = sum(int(a) - int(b) for a, b in pairs) / len(pairs) if pairs else 0.0
            print(
                f"- {_label(key)}: +{gained} / -{lost}  (n={len(pairs)})  "
                f"Δ={diff:+.0%} [{lo:+.0%}, {hi:+.0%}]  p={p:.3g}  p_Holm={p_holm:.3g}"
            )
        printed = True
    if printed:
        print(
            "\nΔ: difference in success rate on the paired theorems, with a 95% paired bootstrap interval over"
            " theorems. p: exact McNemar test on the theorems where the two disagree; p_Holm: Holm-adjusted"
            " within each section. With few theorems the bootstrap interval is too narrow; trust p. A result"
            " that is not significant is unresolved, not evidence of no effect."
        )
    _report_corruption(rows)
    _report_explanation_samples(all_rows)


def _report_corruption(rows: list[dict]) -> None:
    """Corrupted-step control: the flat explanation against the same explanation with one claim
    replaced by a false variant. A rebuilder that follows the explanation should fail more often
    with the false claim; a rebuild that succeeds anyway corrected (or ignored) it."""
    pairs: dict[bool, list[tuple[bool, bool]]] = defaultdict(list)
    by: dict[tuple, dict] = defaultdict(dict)
    unchanged = 0
    for r in rows:
        if r["strategy"] in ("flat", "corrupted"):
            by[(r["theorem"], bool(r["masked"]))][r["strategy"]] = r
    for (_thm, masked), v in sorted(by.items()):
        if len(v) < 2:
            continue
        trace = (v["corrupted"].get("trace") or [{}])[0]
        if trace.get("changed") is False:
            unchanged += 1
            continue
        pairs[masked].append((bool(v["flat"]["success"]), bool(v["corrupted"]["success"])))
    if not pairs:
        return
    print("\nCorrupted-step control (flat explanation vs. the same with one claim replaced by a variant Lean refutes):\n")
    print("| masked | n | both | real only | corrupted only | neither | Δ real − corrupted | p | rebuilt despite the false claim |")
    print("|---|---|---|---|---|---|---|---|---|")
    for masked in sorted(pairs):
        ps = pairs[masked]
        n = len(ps)
        both = sum(a and b for a, b in ps)
        real = sum(a and not b for a, b in ps)
        corr = sum(b and not a for a, b in ps)
        print(
            f"| {'yes' if masked else 'no'} | {n} | {both} | {real} | {corr} | {n - both - real - corr} | "
            f"{(real - corr) / n:+.0%} | {mcnemar_exact(real, corr):.3g} | {(both + corr) / n:.0%} |"
        )
    note = f" {unchanged} pair(s) where the edit left the text unchanged are left out." if unchanged else ""
    print(
        "\nA rebuilder that follows the explanation rebuilds less often from the corrupted one (Δ > 0). The last"
        " column is the share of corrupted explanations rebuilt anyway: the false claim was corrected or"
        f" ignored.{note}"
    )


def _report_explanation_samples(rows: list[dict]) -> None:
    """With `run --explanations N`: how much choosing among several explanations could help."""
    if not any(r.get("explanation_sample", 0) for r in rows):
        return
    groups: dict[tuple, dict[str, list[bool]]] = defaultdict(lambda: defaultdict(list))
    for r in rows:
        if r["strategy"] not in ("none", "decoy"):
            groups[(r["strategy"], r["masked"])][r["theorem"]].append(bool(r["success"]))
    print("\nSeveral explanations per theorem (all samples, not only the first):\n")
    print("| strategy | masked | theorems | explanations | rebuilt per explanation | some explanation rebuilt |")
    print("|---|---|---|---|---|---|")
    for (strategy, masked), by_thm in sorted(groups.items(), key=lambda kv: (STRATEGY_ORDER.get(kv[0][0], 9), kv[0][1])):
        outcomes = [o for v in by_thm.values() for o in v]
        some = sum(any(v) for v in by_thm.values())
        print(
            f"| {strategy} | {'yes' if masked else 'no'} | {len(by_thm)} | {len(outcomes)} | "
            f"{sum(outcomes) / len(outcomes):.0%} | {some}/{len(by_thm)} ({some / len(by_thm):.0%}) |"
        )
    print(
        "\nsome explanation rebuilt: an oracle upper bound for best-of-n selection; choosing the explanation"
        " without knowing the rebuild outcome (for training, `lpe export --format sft`) can only do worse."
    )


def _mean_pct(rows: list[dict], key: str) -> str:
    vals = [r[key] for r in rows if r.get(key) is not None]
    return f"{sum(vals) / len(vals):.0%}" if vals else "–"


def _report_masking(rows: list[dict]) -> None:
    """Per strategy, how often an explanation rebuilds with and without its lemma names. An
    explanation that rebuilds only unmasked was carried by the names it quotes."""
    pairs: dict[str, dict[str, dict[bool, bool]]] = defaultdict(lambda: defaultdict(dict))
    for r in rows:
        if r["strategy"] not in ("none", "decoy"):
            pairs[r["strategy"]][r["theorem"]][bool(r["masked"])] = bool(r["success"])
    lines = []
    for strategy in sorted(pairs, key=lambda k: STRATEGY_ORDER.get(k, 9)):
        both = [v for v in pairs[strategy].values() if len(v) == 2]
        if not both:
            continue
        count = Counter((v[False], v[True]) for v in both)
        lines.append(
            f"| {strategy} | {len(both)} | {count[(True, True)]} | {count[(True, False)]} | "
            f"{count[(False, True)]} | {count[(False, False)]} |"
        )
    if not lines:
        return
    print("\nMasking (theorems with both a masked and an unmasked row of the strategy):\n")
    print("| strategy | n | both | unmasked only | masked only | neither |")
    print("|---|---|---|---|---|---|")
    print("\n".join(lines))
    print(
        "\nunmasked only: the explanation rebuilt while it named the proof's lemmas but not with the names"
        " replaced by [lemma]; the names, not the explanation, may have carried the rebuild."
    )


# ------------------------------------------------------------------ export


def cmd_export(args) -> None:
    """Turn result rows into training data: scored candidates, best-of-n SFT examples or
    preference pairs (see `lpe/dataset.py`)."""
    rows = results.read_all(args.results)
    lookup = None
    if args.bench:
        decls = {entry["name"]: decl for entry, decl in load_bench(Path(args.bench), args.project)}

        def lookup(theorem: str, _file: str) -> tuple[str, str]:
            if theorem not in decls:
                raise ValueError(f"{theorem} is not in {args.bench}")
            return decls[theorem].statement_in_context, decls[theorem].proof

    if args.include_masked and args.success != "unmasked":
        raise SystemExit("--include-masked turns masked rows into candidates of their own; it needs --success unmasked")
    cfg = dataset.RewardConfig(
        lam=args.lam,
        notation_penalty=args.notation_penalty,
        leak_gate=args.leak_gate,
        success=args.success,
        loose_leak=args.loose_leak,
    )
    cands = dataset.candidates(rows, cfg, include_masked=args.include_masked, lookup=lookup)
    if args.format == "records":
        records = [c.record() for c in cands]
    elif args.format == "sft":
        records = [dataset.sft_example(c) for c in dataset.best_of_n(cands, args.min_reward, args.skip_easy)]
    else:
        records = [dataset.pair_example(a, b) for a, b in dataset.preference_pairs(cands, args.min_margin, args.skip_easy)]
        if args.hard_negatives:
            records += dataset.corruption_pairs(rows, cands, args.skip_easy)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    theorems = {c.theorem for c in cands}
    easy = {c.theorem for c in cands if c.baseline}
    print(
        f"{len(rows)} rows -> {len(cands)} candidate explanations of {len(theorems)} theorems"
        f" ({len(easy)} rebuilt without an explanation); wrote {len(records)} {args.format} lines to {out}"
    )


# ------------------------------------------------------------------ main


def _contrast_args(s: argparse.ArgumentParser) -> None:
    s.add_argument(
        "--alternatives",
        default=",".join(DEFAULT_ALTERNATIVES),
        help="comma-separated tactics tried on each part's goal (contrastive strategy)",
    )
    s.add_argument("--heartbeats", type=int, default=50000, help="per alternative, in thousands (contrastive)")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="lpe", description=__doc__)
    p.add_argument("--project", type=Path, default=DEFAULT_PROJECT, help="Lean project with Mathlib (default: ./lean)")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("select", help="sample theorems from Mathlib into a benchmark file")
    s.add_argument("--out", required=True)
    s.add_argument("--n", type=int, default=20)
    s.add_argument("--min-lines", type=int, default=12)
    s.add_argument("--max-lines", type=int, default=40)
    s.add_argument("--under", default="", help="only files under this path, e.g. Mathlib/NumberTheory")
    s.add_argument("--seed", type=int, default=0)
    s.add_argument(
        "--max-imports", type=int, default=0, help="only files whose import closure has at most this many modules"
    )
    s.add_argument(
        "--added-after",
        metavar="DATE",
        help="only theorems added to Mathlib after DATE (YYYY-MM-DD), e.g. a model's training cut-off",
    )
    s.set_defaults(fn=cmd_select)

    s = sub.add_parser("sanity", help="check original proofs compile through the checker")
    s.add_argument("bench")
    s.add_argument("--timeout", type=int, default=900)
    s.add_argument("-v", "--verbose", action="store_true")
    s.add_argument("--jobs", type=int, default=1, help="theorems checked in parallel (each runs its own Lean)")
    s.set_defaults(fn=cmd_sanity)

    s = sub.add_parser("explain", help="print explanations without reconstructing")
    s.add_argument("bench")
    s.add_argument("--theorem")
    s.add_argument("--strategy", default="recursive", choices=["flat", "recursive", "grounded", "contrastive"])
    s.add_argument("--explainer", required=True, help="e.g. anthropic:claude-opus-5-5")
    s.add_argument("--min-children", type=int, default=1)
    s.add_argument("--timeout", type=int, default=900, help="for goal-state extraction (grounded, contrastive)")
    s.add_argument("--cache", default=".cache/llm")
    _contrast_args(s)
    s.set_defaults(fn=cmd_explain)

    s = sub.add_parser("contrast", help="print what routine tactics do on the goal of each explained part")
    s.add_argument("bench")
    s.add_argument("--theorem")
    s.add_argument("--min-children", type=int, default=1)
    s.add_argument("--timeout", type=int, default=1800)
    s.add_argument("--cache", default=".cache/llm", help="results are cached next to it, in <parent>/contrast")
    _contrast_args(s)
    s.set_defaults(fn=cmd_contrast)

    s = sub.add_parser("corrupt", help="print variants (near misses, negations) of each claim in a proof and whether Lean refutes them")
    s.add_argument("bench")
    s.add_argument("--theorem")
    s.add_argument("--timeout", type=int, default=1800)
    s.add_argument("--cache", default=".cache/llm", help="results are cached next to it, in <parent>/corrupt")
    s.add_argument("--refute-heartbeats", type=int, default=20000, help="per refutation attempt, in thousands")
    s.set_defaults(fn=cmd_corrupt)

    s = sub.add_parser("goals", help="print Lean's goal state after each proof step")
    s.add_argument("bench")
    s.add_argument("--theorem")
    s.add_argument("--limit", type=int, default=1500, help="shorten states longer than this many characters")
    s.add_argument("--timeout", type=int, default=900)
    s.add_argument("--cache", default=".cache/llm", help="goal states are cached next to it, in <parent>/goals")
    s.add_argument(
        "--check-tree",
        action="store_true",
        help="exit with an error if a step of the indentation tree is not a tactic start in Lean",
    )
    s.set_defaults(fn=cmd_goals)

    s = sub.add_parser(
        "treecheck", help="check the proof trees of every tactic proof in whole files against Lean's tactic starts"
    )
    s.add_argument(
        "targets", nargs="+", help="Mathlib-relative files or directories, module names, or benchmark .toml files"
    )
    s.add_argument("--show", type=int, default=3, help="mismatched steps printed per proof")
    s.add_argument("--timeout", type=int, default=3600, help="per file")
    s.add_argument("--jobs", type=int, default=1, help="files elaborated in parallel")
    s.add_argument("--cache", default=".cache/llm", help="Lean's output is cached next to it, in <parent>/treecheck")
    s.add_argument("--strict", action="store_true", help="exit with an error if any proof mismatches")
    s.set_defaults(fn=cmd_treecheck)

    s = sub.add_parser("run", help="explain, reconstruct, and check")
    s.add_argument("bench")
    s.add_argument(
        "--strategies",
        default="none,flat,recursive",
        help="comma-separated: none, decoy, flat, recursive, grounded, contrastive, corrupted "
        "(decoy = another theorem's flat explanation; grounded = recursive + Lean goal states; "
        "contrastive = grounded + Lean's verdict on routine alternative tactics; "
        "corrupted = flat with one claim replaced by a variant Lean refutes)",
    )
    s.add_argument("--explainer", help="model for explanations, e.g. anthropic:claude-opus-5-5")
    s.add_argument("--reconstructor", required=True, help="model that rebuilds proofs")
    s.add_argument("--mask", choices=["off", "on", "both"], default="both", help="mask Lean identifiers in explanations")
    s.add_argument("--samples", type=int, default=1)
    s.add_argument("--feedback", type=int, default=1, help="repair rounds per sample using Lean's errors")
    s.add_argument(
        "--all-samples",
        action="store_true",
        help="draw every sample even after one succeeds (costlier; gives unbiased pass@k in the report)",
    )
    s.add_argument(
        "--explanations",
        type=int,
        default=1,
        help="explanations drawn per theorem and strategy (distinct samples, each rebuilt; for best-of-n export)",
    )
    s.add_argument(
        "--explainer-temperature",
        type=float,
        default=None,
        help="explainer sampling temperature (default 0 with one explanation, 1 with several)",
    )
    s.add_argument("--min-children", type=int, default=1)
    s.add_argument("--timeout", type=int, default=900)
    s.add_argument("--cache", default=".cache/llm")
    s.add_argument("--out", default="results/run.jsonl")
    s.add_argument(
        "--jobs",
        type=int,
        default=1,
        help="theorems processed in parallel; each runs its own Lean, so mind memory (rows are written as they finish)",
    )
    s.add_argument(
        "--no-check-cache",
        action="store_true",
        help="always run Lean, instead of reusing verdicts on identical candidates from <cache parent>/check",
    )
    _contrast_args(s)
    s.add_argument("--refute-heartbeats", type=int, default=20000, help="per refutation attempt (corrupted strategy)")
    s.add_argument("--overwrite", action="store_true", help="replace the output file instead of resuming it")
    s.set_defaults(fn=cmd_run)

    s = sub.add_parser("report", help="summarise result files")
    s.add_argument("results", nargs="+")
    s.set_defaults(fn=cmd_report)

    s = sub.add_parser("export", help="write training data (rewarded explanations, best-of-n, preference pairs)")
    s.add_argument("results", nargs="+")
    s.add_argument("--out", required=True)
    s.add_argument(
        "--format",
        choices=["records", "sft", "pairs"],
        default="records",
        help="records: every candidate with its reward; sft: best explanation per theorem as a chat example "
        "with the flat prompt; pairs: (chosen, rejected) explanations of the same theorem",
    )
    s.add_argument("--lam", type=float, default=0.5, help="reward = success - LAM * leak_rate - ...")
    s.add_argument("--notation-penalty", type=float, default=0.0, help="subtracted when Lean-only notation appears")
    s.add_argument(
        "--leak-gate", type=float, default=None, help="leak rate above which a rebuild earns no success credit"
    )
    s.add_argument(
        "--success",
        choices=dataset.SUCCESS_MODES,
        default="unmasked",
        help="which rebuilds the reward credits: unmasked, masked (the explanation with its lemma names replaced "
        "by [lemma]; needs runs with --mask both or on), or min of the two",
    )
    s.add_argument(
        "--loose-leak",
        action="store_true",
        help="penalise the loose leak rate (names also spelled out as `add pow`, `AddPow`) instead of the verbatim one",
    )
    s.add_argument("--min-reward", type=float, default=0.5, help="sft: keep a theorem's best only if it reaches this")
    s.add_argument("--min-margin", type=float, default=0.5, help="pairs: minimum reward difference")
    s.add_argument("--skip-easy", action="store_true", help="sft/pairs: drop theorems rebuilt with no explanation")
    s.add_argument("--include-masked", action="store_true", help="also use masked rows (text with [lemma] holes)")
    s.add_argument(
        "--hard-negatives",
        action="store_true",
        help="pairs: also prefer each flat explanation over its corrupted edit (rows of the corrupted strategy)",
    )
    s.add_argument("--bench", help="benchmark file, for rows written before rows carried statement and proof")
    s.set_defaults(fn=cmd_export)

    args = p.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
