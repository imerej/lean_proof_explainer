# Log

One entry per working session, newest last. Dates are Korea time.

## 2026-11-23 (Mon) — literature, setup script, decoy control

**Changed**

- `scripts/setup_lean.sh`: one command from a fresh machine to a checker that works on the pilot set.
  It installs elan, fetches the pinned toolchain from the GitHub release assets (for networks where
  `releases.lean-lang.org` and `cache.mathlib.org` are blocked), links it into elan, runs `lake update`,
  and builds only the import closure of the benchmark (`python3 -m lpe.modules`). On this machine the
  pilot closure was 2,669 build jobs and finished without errors.
- New `decoy` strategy: the rebuilder gets the `flat` explanation of a *different* benchmark theorem
  (the next one from another file, deterministic, so it reuses the cached flat explanation).
  `lpe report` now has a paired "gain over the decoy control" section next to the gain over `none`,
  and paired counts only use theorems that have both rows.
  Why: robustness studies of proof autoformalization find that models often prove the original
  problem instead of following the informal text they are given (Gui et al. 2026), and "it compiles"
  overstates faithfulness once Lean feedback is in the loop (Zhang et al. 2026). Comparing against
  `none` alone cannot tell content from form (longer prompt, confident tone, generic advice); an
  explanation strategy that does not beat `decoy` conveys nothing about the proof.
- `docs/literature.md` started with six papers read tonight (chess explanation via iterative search
  distillation; round-trip verification with stage diagnosis; faithfulness beyond compilation;
  robustness of proof autoformalization; Lean-probe faithfulness certification; Herald's
  dependency-ordered informalization of Mathlib; LeanSide's step-level checking of student proofs).
- `docs/ROADMAP.md` with ten prioritised items derived from them, replacing the short list in the
  README (which now links to it).

**Verified**

- `python3 -m pytest -q`: 16 passed (the two Lean tests run now that Lean is installed). New tests
  cover donor selection, the decoy explanation, and an offline `run` + `report` end to end with a fake
  checker and mock models.
- `python3 -m lpe sanity benchmarks/pilot.toml`: all 12 ok.
- Smoke run against the real Lean checker on the first two pilot theorems with mock models (the
  rebuilder writes the original proof only when shown that theorem's own explanation): `flat` 2/2,
  `decoy` 0/2, `none` 0/2, and the report shows +2 for `flat` over `decoy`. This tests the plumbing
  only; it is not an experimental result.
- No model API key was available, so no real explain/rebuild numbers exist yet.

**Next**

- Tuesday focus is proof-state grounding (ROADMAP item 2): extract goals before/after each tactic
  and feed them to the recursive explainer. The Lean setup above now makes that testable here.
- When an API key is available: run the pilot with `none,decoy,flat,recursive` (ROADMAP item 1).
- Follow up the unread references at the end of `docs/literature.md`.

## 2026-11-24 (Tue) — goal states from Lean's info trees, `grounded` strategy

**Changed**

- `lean/GoalStates.lean`: a ~70-line Lean program that elaborates a file with info trees enabled and
  prints, for every tactic in a line range, its position, syntax kind, and the pretty-printed goals
  before and after it (one JSON object per line). It runs with `lake env lean --run`, so it needs no
  extra build step and no dependency beyond the Mathlib already used by the checker.
- `lpe/goals.py`: runs it on the theorem's own file truncated after the theorem (the same source the
  checker compiles), converts positions to proof coordinates, and attaches states to the
  indentation-based proof tree: a node gets the outermost tactic starting where its line starts.
  Case alternatives, bullets and `calc` steps show the goal they start from; other steps show what is
  left after them. Long states keep only case tags and targets. Results are cached in `.cache/goals/`.
- New `grounded` strategy: the recursive pass unchanged, except that every explainer call also gets the
  goal before that part and the goal along each of its sub-steps. Because the tree and prompts are
  otherwise identical to `recursive`, the pair isolates the effect of the states (ROADMAP item 2).
  Motivation: Herald (Gao et al. 2025) and Hattori et al. 2025 both informalize tactic by tactic from
  proof states, the latter with a recursive summary over the `have` tree very close to ours; neither
  tests whether the result lets anyone rebuild the proof.
- `lpe goals bench.toml [--theorem X]` prints each step with its state, for inspecting what the
  explainer sees. `lpe run` skips (with a message) `grounded` rows whose states could not be extracted.
- `docs/literature.md`: three new entries (Hattori et al. 2025 step-wise informalization with recursive
  summarization; Wang et al. 2025 chain of states; Pantograph). `docs/ROADMAP.md`: item 2 is now
  "measure grounding"; new items 11 (waypoint agreement between explanation claims and the real goal
  chain) and 12 (template descriptions of stereotyped leaves).

**Verified**

- `python3 -m pytest -q`: 24 passed (new: record parsing and coordinate conversion, node lookup,
  state shortening, prompt contents of `grounded` vs. `recursive`, an offline `run`/`report`/`goals`
  end to end, and a test that reads real goal states from the core-Lean fixture).
- `python3 -m lpe sanity benchmarks/pilot.toml`: all 12 ok, after rebuilding the pilot closure from a
  fresh checkout with `scripts/setup_lean.sh` (2,669 jobs, under an hour on 2 cores).
- Goal extraction on all 12 pilot theorems: no failures, about 5 s per theorem; 174 of 183 proof-tree
  nodes get a state. The 9 without one are term-mode `calc` steps and continuation lines of term
  arguments, which contain no tactic.
- Smoke run with the real checker and the real goal extractor on the first two pilot theorems, with
  mock models (the rebuilder writes the original proof only if the explanation came from a prompt that
  contained goal states): `grounded` 2/2 masked and unmasked, `recursive` 0/2, `none` 0/2. This tests
  the plumbing only; it is not an experimental result.
- No model API key was available, so there are still no real explain/rebuild numbers.

**Next**

- Wednesday (explanation strategies): with goal states in hand, contrastive "why" at a node is now
  feasible: try one or two alternative tactics on the node's goal and give the explainer Lean's verdict.
- Goal states may carry Lean notation into explanations; extend `leakage` with notation markers
  (`⊢`, `↑`, `h₁`-style names) before the first real `grounded` run (ROADMAP item 2).
- When an API key is available: run the pilot with `none,decoy,flat,recursive,grounded`.

## 2026-11-25 (Wed) — contrastive "why" from Lean's verdicts, notation leakage

**Changed**

- `lean/TryTactics.lean`: elaborates the theorem's file (truncated after the theorem, as the checker
  sees it) with info trees enabled and, at requested positions, runs a list of alternative tactics on
  the goal *before* the tactic there, each in a fresh copy of the proof state and under a heartbeat
  limit. Each try is reported as `closed`, `progress` (with the remaining goals), `unchanged`,
  `failed` (with Lean's error), or `unavailable` (the tactic does not exist in this file's imports;
  the rebuilder could not use it either, so it is not shown to the explainer). Successes that only
  come from error recovery (an error message or a `sorry` in the term) count as failures.
- `lpe/contrast.py`: chooses, for each part the recursive pass explains, the goal the part starts
  from (the claim of a `have … := by`, the goal of a case or `calc` step, the theorem for the whole
  proof), matching the goal text that `goals.py` attaches, runs the Lean program once per theorem,
  and renders the verdicts for prompts. Cached in `.cache/contrast/`, keyed by the source, the probe
  list and the Lean program itself.
- New `contrastive` strategy: the `grounded` pass plus, in every explainer call, Lean's verdict on the
  routine alternatives (default `simp, omega, linarith, nlinarith, norm_num, ring, positivity, aesop`)
  at the start of that part, and an instruction to use it to say why the part is needed, or that it is
  routine. Prompts are otherwise identical to `grounded`, so the pair isolates the verdicts (tested).
  Trace rows record a `contrast` summary per node ("routine: closed directly by …" / "non-routine").
  Motivation: chess explanations are contrastive (best move vs. an alternative), and the strongest
  recent work decides the contrast with the engine rather than the explainer (Press & Golubev 2026;
  claims checked with engine tools in Hebbar et al. 2026).
- `lpe contrast bench.toml [--theorem X]` prints the verdict table per part; `run`/`explain` accept
  `--alternatives` and `--heartbeats`.
- Leakage: every result row now has `lean_notation`, the kinds of Lean-only notation found in the
  explanation (turnstile, coercion arrows, subscripted hypothesis names, `.succ`-style projections),
  and `lpe report` has a "Lean notation" column (share of rows with any). Goal states and verdicts put
  this notation in front of the explainer; lemma-name matching did not catch it (ROADMAP item 2).
- `docs/literature.md`: three new entries (BinProp contrastive chess/Go explanations; ACT-Eval
  tool-verified chess commentary; a causal test of "why not the rival" reasons). `docs/ROADMAP.md`:
  new items 13 (measure contrast, with a "why not" deletion ablation), 14 (verdict faithfulness),
  15 (richer contrasts: drop a premise, skip a case split); near-miss corruptions added to item 3.

**Verified**

- `python3 -m pytest -q`: 35 passed (new: choice of the starting goal per part, output parsing and
  grouping, rendering, prompt contents of `contrastive` vs. `grounded`, unavailable tactics, offline
  `run`/`report`/`contrast` end to end, and a test that runs alternatives in real Lean on the
  core-Lean fixture).
- `python3 -m lpe sanity benchmarks/pilot.toml`: all 12 ok, after rebuilding the pilot closure from a
  fresh checkout with `scripts/setup_lean.sh` (2,669 jobs).
- `lpe contrast` on all 12 pilot theorems: 62 explained parts, every one matched to a probe, about 70 s
  in total from an empty contrast cache. 13 parts are closed directly by a routine tactic (mostly
  `aesop`), 49 are not. Many pilot files import too little of Mathlib for `linarith`, `ring` or
  `positivity` to exist there (36 of 62 parts lack at least `norm_num`), so the effective set of
  alternatives varies by file; this is a property of the benchmark files, not a failure.
- Smoke run with the real checker, real goal states and real verdicts on the first two pilot theorems,
  with mock models (the rebuilder writes the original proof only when the explanation came from a
  prompt that contained verdicts): `contrastive` 2/2 masked and unmasked, `grounded` 0/2, `none` 0/2.
  This tests the plumbing only; it is not an experimental result.
- No model API key was available, so there are still no real explain/rebuild numbers.

**Next**

- Thursday (evaluation rigour): paired statistics in `lpe report` (ROADMAP item 8) are now the
  bottleneck for comparing six strategies on 12 theorems; then the verdict-faithfulness check
  (item 14), which needs no API key for its plumbing.
- Consider whether the alternatives should run with a fixed extra import (e.g. `Mathlib.Tactic`) so
  every file gets the same closers; that changes what "routine" means and would need its own build.
- When an API key is available: run the pilot with `none,decoy,flat,recursive,grounded,contrastive`.

## 2026-11-26 (Thu) — statistics in `lpe report`, per-sample outcomes

**Changed**

- `lpe/stats.py` (pure Python, no new dependency): Wilson score intervals, the exact McNemar test on
  discordant theorems, a seeded paired percentile bootstrap over theorems, Holm's step-down adjustment,
  and the unbiased pass@k estimator.
- `lpe report`: a 95% CI column (Wilson) for each strategy's success rate; every line of the
  "gain over `none`" and "gain over `decoy`" sections now has the paired difference in success rate with
  its bootstrap interval, the exact McNemar p-value and the Holm-adjusted p-value within that section;
  a pass@k table when rows have more than one sample. With six strategies (plus masked variants) on
  12 theorems the raw +gained/−lost counts invited reading noise as signal (ROADMAP item 8).
- `reconstruct` records whether each independent sample (including its repair rounds) compiled, and
  result rows carry `sample_success`, `samples`, `feedback` and `all_samples`. New `run --all-samples`
  keeps sampling after the first success, which costs more but gives per-theorem success counts for the
  unbiased pass@k estimator; without it the report uses "a success within the first k samples", which is
  also unbiased but noisier. Rows written before this change count as one sample.
- Choices follow the small-benchmark practice of Li & Li 2026 (paired problem-level contrasts, exact
  tests, Holm) and Miller 2024 (inference on per-question paired differences); Hariri et al. 2025 is the
  reason pass@k is shown as a description, not used for the tests.
- `docs/literature.md`: new section on evaluation statistics (Miller 2024; Hariri et al. 2025; Li & Li
  2026 on Lean feedback vs. fresh samples). `docs/ROADMAP.md`: item 8 done; new items 16 (repair rounds
  vs. fresh samples at equal budget) and 17 (size the next benchmark from a power calculation, with
  file-clustered intervals).

**Observed while testing the report**

- On synthetic 12-theorem data, the percentile bootstrap interval excluded zero for a +5/−0 gain while
  the exact test gave p = 0.0625: at this size the bootstrap is too narrow, and the report says to go by
  p. The smallest gain the pilot can call significant is 6 theorems with none lost (p = 0.031); the
  pilot can only detect very large effects, which is the argument for ROADMAP item 17.

- Fixed: `run --overwrite` ignored the existing rows but still appended to the file, so a rerun
  duplicated every row and inflated `n` in the report. It now replaces the file.

**Verified**

- `python3 -m pytest -q`: 46 passed. New tests check the statistics against hand-computed values,
  per-sample recording with and without `--all-samples` and with repair rounds, an offline
  `run --samples 4 --all-samples` + `report` end to end with mock models and a fake checker, and that
  `--overwrite` replaces rather than appends (this test fails on the previous code).
- `python3 -m lpe sanity benchmarks/pilot.toml`: all 12 ok, after rebuilding the pilot closure from a
  fresh checkout with `scripts/setup_lean.sh`.
- Smoke run with the real Lean checker on the first three pilot theorems, `none,flat`,
  `--samples 2 --all-samples --feedback 0`, with mock models (the rebuilder writes the original proof
  on every second call, and only when shown an explanation): `flat` 3/3 with pass@1 50% and pass@2 100%,
  `none` 0/3, and the paired line `+3 / -0 (n=3) p=0.25`. This tests the plumbing only; it is not an
  experimental result.
- No model API key was available, so there are still no real explain/rebuild numbers.

**Next**

- Friday (robustness & engineering): the checker starts one `lake env lean` per candidate; with
  `--all-samples` the number of checks grows with the samples, so reusing one Lean process (REPL) or
  checking candidates in parallel is now worth doing.
- ROADMAP item 14 (verdict faithfulness) still has no plumbing; item 16 needs only an API key and the
  flags added tonight.
- When an API key is available: run the pilot with `none,decoy,flat,recursive,grounded,contrastive`,
  then use its discordance rates for the power calculation of item 17.

## 2026-11-27 (Fri) — checker cache, `environment` failures, `--jobs`

**Changed**

- `lpe/lean_check.py`: verdicts are cached in `.cache/check/`, keyed by the exact file Lean compiles
  (the candidate spliced into the truncated original file, plus the `#print axioms` line), the toolchain,
  `lean/lake-manifest.json` and a checker version number. A cached result carries its original errors, so
  repair prompts are unchanged. `run` uses it by default (`--no-check-cache` to turn it off); `sanity`
  never does, since its job is to test the current build. The checker counts Lean runs and cache hits,
  and `run` prints them at the end. Rebuilders repeat themselves across samples, masked/unmasked runs and
  resumed runs, and each repeat used to cost a full `lake env lean` with Mathlib imports loaded.
- Fixed: errors in the file *before* the declaration (in practice, an import whose `.olean` is not built)
  were filtered out as "not the candidate's", after which the missing `#print axioms` output made the
  check fail with `axioms used: []`. Such failures are now reported with reason `environment` and the
  real message; a Lean/Lake exit without any diagnostic is reported as `crash`. Neither is cached, nor are
  timeouts, since they describe the machine rather than the candidate. This matters for the report:
  `failure_reasons` no longer mixes setup problems into wrong proofs.
- `run --jobs N` and `sanity --jobs N`: N theorems at once on threads (the work is waiting on Lean and on
  model APIs). A worker owns a whole theorem, so goal-state and verdict extraction for a theorem never
  run twice at once, and rows of one theorem stay in strategy order; rows are appended as they finish.
  All on-disk caches (LLM replies, goal states, verdicts, checks) are now written atomically
  (`lpe/cachefile.py`), and the LLM usage counters are locked.
- Design follows the two cheap parts of Kimina Lean Server (Dos Santos et al. 2025): a pool of
  workers and reuse of work already done. Its third part, a warm REPL per import header, is ROADMAP
  item 18 (new). `docs/literature.md` has a new section on checking infrastructure (Kimina Lean Server;
  AXLE and Shen & Shi 2026 on proof-state snapshotting, the latter two from their abstracts only).

**Verified**

- `python3 -m pytest -q`: 56 passed (Lean built). New tests use a stand-in for `lake` that counts its
  invocations: identical candidates run Lean once (also across checker instances); a changed manifest or
  toolchain invalidates the cache; `environment`, `crash` and `timeout` results are classified and never
  written; banned tokens never reach Lean; a corrupt cache entry is rechecked; concurrent atomic writes
  leave one complete file; `run --jobs 3` writes exactly the rows of `run --jobs 1` (6 theorems ×
  5 strategy/mask pairs) and resumes correctly; `sanity --jobs 4` prints in benchmark order. One test
  round-trips the cache with the real Lean checker.
- `python3 -m lpe sanity benchmarks/pilot.toml`: all 12 ok, after rebuilding the pilot closure from a
  fresh checkout with `scripts/setup_lean.sh`. Wall time 22.5 s serially, 13.0 s with `--jobs 2` on this
  2-core machine.
- A file importing a module that is not built (`Mathlib.Analysis.SpecialFunctions.Gamma.Basic`) is now
  reported as `environment` with Lean's "object file … does not exist" message, and nothing is cached.
- Smoke run with the real checker on the first four pilot theorems, `none,flat`, `--mask both
  --samples 4 --all-samples --feedback 0 --jobs 2`, with mock models (the rebuilder alternates between
  `simp` and the original proof): 48 candidates, 8 Lean runs, 40 answered from the cache; a rerun with
  `--overwrite` made no Lean runs. The mock rebuilder repeats itself far more than a real model would, so
  this shows the plumbing, not the saving to expect. No model API key was available; there are still no
  real explain/rebuild numbers.

**Next**

- Saturday (training groundwork, ROADMAP item 10): export rows as a training dataset with
  reward = success − λ·leakage; the check cache makes best-of-n explanation selection cheaper to score.
- ROADMAP item 18 (warm checker): build the leanprover-community `repl` for v4.36.0 from GitHub and
  measure seconds per check against the cold checker; the cache only helps repeated candidates.
- When an API key is available: run the pilot with all six strategies and `--jobs 2`, and record the
  cache hit rate of a real rebuilder.

## 2026-11-28 (Sat) — `lpe export`: rewards, best-of-n, preference pairs

**Changed**

- New `lpe/dataset.py` and `lpe export`, the first piece of ROADMAP item 10. Result rows become
  *candidate explanations*, one per (theorem, explanation text); rows with the same text (the same
  explanation rebuilt by another run or rebuilder) are pooled. Only explanations written about the theorem
  count (`flat`, `recursive`, `grounded`, `contrastive`); masked rows are left out unless
  `--include-masked`, because their text was edited after the explainer wrote it. Each candidate gets
  reward = success − λ·leak_rate − μ·[Lean notation], where success is the fraction of successful samples
  when the run drew all samples and 0/1 otherwise. `--leak-gate g` withholds the success credit from
  explanations leaking more than a fraction g of the proof's lemma names, after the leakage gate in CARD
  (Luo et al. 2026): with a linear penalty alone, a rebuilt proof outweighs heavy copying.
- Three formats: `records` (every candidate and the fields behind its reward), `sft` (best-of-n: the
  best candidate per theorem, if its reward reaches `--min-reward`, as a chat example) and `pairs`
  (chosen/rejected explanations of one theorem whose rewards differ by at least `--min-margin`; equal
  rewards never pair). The input of `sft` and `pairs` is exactly the one-pass `flat` prompt (now
  `explain.flat_prompt`), so explanations built bottom-up over the proof tree become targets for a
  one-pass explainer: the distillation half of the chess recipe (Bhaskar et al. 2026). `--skip-easy`
  drops theorems that the `none` baseline rebuilt, since they say little about any explanation.
- `run` rows now store `statement` (in context) and `proof`, so an export needs no Mathlib checkout;
  older rows are completed from the benchmark with `--bench`.
- `docs/literature.md`: new section on rewards for training explainers and formalizers (CARD, read in
  part; FormaRL and Sorg et al. 2025 from abstract/workshop pages only). The Sakana "RL teachers" paper
  (arXiv:2506.08388), the closest analogue of a rebuild reward, could not be fetched and is listed under
  follow-ups. ROADMAP: item 10 narrowed to the remaining distillation loop; new items 19 (paraphrase-aware
  leakage before any RL, since a verbatim-match leak penalty invites paraphrased lemma names) and 20
  (choose among reward variants against a human rating).

**Verified**

- `python3 -m pytest -q`: 63 passed with Lean built (58 + 5 skipped without). New tests: the success
  score and reward (including the gate), pooling of identical texts and exclusion of `none`/`decoy`/masked
  rows, best-of-n with its tie-break (shorter explanation), preference pairs at two margins, that the SFT
  input equals the `flat` prompt, the `--bench` fallback for old rows, and an offline `run` + `export` in
  all three formats with mock models and a fake checker.
- `python3 -m lpe sanity benchmarks/pilot.toml --jobs 2`: all 12 ok, after rebuilding the pilot closure
  from a fresh checkout with `scripts/setup_lean.sh`.
- Smoke run with the real Lean checker on all 12 pilot theorems, `none,flat,recursive`, `--mask both
  --samples 2 --all-samples --feedback 0 --jobs 2`, mock models (the rebuilder writes the original proof
  only for four theorems and only when given the bottom-up explanation): 120 Lean runs, `report` shows
  `recursive` 4/12 and the others 0/12; `export` gives 24 candidates, 4 `sft` examples (all `recursive`,
  reward 1.0) and 4 pairs. This checks the plumbing only. No model API key was available, so there is still
  no real data to export.

**Next**

- Sunday (consolidation): README/ROADMAP read-through against the code; `cli.py` is now ~600 lines and
  `cmd_run`'s row building could move into its own function shared with tests.
- Item 10(a): several explanation samples per theorem (`--explanations N`), so best-of-n is a real
  selection rather than a choice among strategies; the check cache keeps the extra rebuilds affordable.
- Item 19: normalised leak matching, before anyone trains on the reward.

## 2026-11-29 (Sun) — consolidation: result files survive interrupted runs

**Changed**

- New `lpe/results.py`. The row that `run` writes is now built by `results.make_row` instead of inline
  in `cmd_run`, and the choice of explanation for a strategy (decoy donor, goal states and verdicts for
  `grounded`/`contrastive`, with the skip reason when they are missing) is one function,
  `cli._explanation_for`. `cmd_run` shrank by about 40 lines; the rows are unchanged.
- Fixed: a run interrupted while writing a row (rows with a trace are larger than the file buffer, so one
  `write` can reach the disk in pieces) left half a JSON line at the end of the results file. `report` and
  `export` then crashed, and a resumed `run` crashed too, or, had it got past that, would have glued its
  next row onto the fragment. Now `results.read_rows` skips an unparsable *last* line without a trailing
  newline with a warning (any other bad line is still an error, with file and line number), and `run`
  calls `results.repair_tail` before appending: the fragment is cut off, or a complete last row that only
  lacks its newline gets one. `report`, `export` and the resume check share the same reader.
- Small clean-ups: `import re` moved to the top of `cli.py`; the local `results` in `cmd_sanity` renamed so
  it does not shadow the new module. README: the resume behaviour is described, the layout lists
  `results.py`, and `explain.py`'s strategy list includes `contrastive`.
- `docs/literature.md`: Cetin, Zhao & Tang 2025 (RL teachers; the follow-up from last night, now read in
  part) and Bastounis, Circelli & Hansen 2026 (Lean-verified formalizations that do not follow the
  informal proof). ROADMAP: item 11 now also compares the *rebuilt* proof's goal chain with the
  original's, since a compiling rebuild may not have followed the explanation; new item 21 (a dense rebuild
  score from the rebuilder's log-probability of the original proof, and a lemma-list-free leakage score in
  the style of the RL-teacher KL term).

**Verified**

- `python3 -m pytest -q`: 67 passed with Lean built (62 passed, 5 skipped without). New
  `tests/test_results.py`: blank lines and a partial last row are skipped, a bad line elsewhere (or a
  broken line that does end in a newline) is an error naming its line, `repair_tail` in all four cases,
  and an offline `run` whose last row is cut in half: `report` still works and warns, and the resumed
  `run` removes the fragment and redoes exactly that one row.
- `python3 -m lpe sanity benchmarks/pilot.toml --jobs 2`: all 12 ok, after rebuilding the pilot closure
  from a fresh checkout with `scripts/setup_lean.sh`.
- Smoke run with the real Lean checker on all 12 pilot theorems, `none,flat --mask off --feedback 0
  --jobs 2`, mock models: 24 rows; after cutting the last row to 300 bytes, `report` warned and counted 23
  rows, the resumed run removed the fragment and redid one row (answered from the check cache), and
  `report`/`export` read all 24. Plumbing only; no model API key was available, so still no real numbers.

**Next**

- Item 10(a): `--explanations N` (several explanation samples per theorem and strategy), so that best-of-n
  in `export` is a real selection.
- Item 19: normalised leak matching before anyone trains on the reward; item 21 offers a second,
  name-free leakage signal once an endpoint with prompt log-probabilities is available.
- `ruff check` with default rules reports ~30 style findings across the package (mostly import order and
  `re.S`-style aliases); worth one mechanical clean-up commit with a project ruff config, not mixed with
  behaviour changes.

## 2026-11-30 (Mon) — worked example: one theorem through every stage

The worked example requested for 2026-11-29 had not been started (that night went to consolidation), so it
took priority over the Monday literature focus tonight; the literature share went to papers on presenting
formal proofs to readers, which is what the example is for.

**Changed**

- New `examples/add_factorial/`: `Nat.add_factorial_succ_le_factorial_add_succ` from the pilot set, taken
  through every stage of the pipeline. Chosen because it is the shortest pilot proof (12 lines) with real
  structure (a case split on $2 \le i$, then a three-arm `match`, one arm needing a computation), its
  mathematics can be checked by hand, and its Mathlib file has a small import closure. The README shows
  the theorem with file, line and Mathlib revision; the proof tree with the explainer calls it implies;
  the output of `lpe goals` and `lpe contrast`; the exact prompts of every explainer call for `flat`,
  `recursive`, `grounded` and `contrastive`, node by node (recorded with a stand-in model, so the
  children's explanations inside parent prompts are marked placeholders); and the rebuilder's prompt.
- New `scripts/example.py` (called by `examples/add_factorial/run.sh`) writes all of this to `out/` and
  renders the example's `README.md` from `README.in.md`, inlining the files, so the text cannot drift from
  the commands. With `ANTHROPIC_API_KEY` set (or `--explainer`/`--reconstructor`) it also runs stage 5:
  `lpe explain` per strategy, `lpe run` with `none,flat,recursive,grounded,contrastive` masked and
  unmasked, `lpe report` and `lpe export --format records`. `decoy` is left out because a one-theorem
  file has no donor. **Stage 5 has not been run: there was no API key.** The README says so where the
  outputs will go.
- Stage 5b of the example is a hand-written explanation by me, in the explainer's format and marked as
  not tool output, with a proof written to follow it (`by_cases`/`obtain` and a doubling bound for
  $i = 1$, unlike the original's `match` and rewrite chain). The script checks it through `LeanChecker`
  (accepted) and reports its leakage (0/12 lemma names).
- Fixed, found while reading the example's prompts: at a bullet `·`, Lean's info tree lists every open
  goal, and `grounded`/`contrastive` prompts showed all of them as the bullet's "goal before", so the
  explainer of the case $2 \le i$ was also shown the case $i < 2$. `goals.goals_before` now keeps only
  the first goal for bullets, in both `annotate` and `step_view` (and so in `lpe goals`); the routine
  alternatives of `contrast.py` were already tried on the first goal only.
- Top-level README links the example and lists `examples/` and `scripts/example.py`.
- `docs/literature.md`: new section on readable presentation of formal proofs: Kambhamettu et al. 2026
  (Explorable Proofs), Zhu et al. 2026 (LeanArchitect), Patel et al. 2026 (LeanTutor). ROADMAP: item 1
  points at the example as the cheapest first real data point; item 4 cites LeanTutor's step-wise result
  and its one-step-one-tactic caveat; new items 22 (explanations published with the goal state beside each
  paragraph, rebuilt proofs labelled by paragraph) and 23 (a blueprint-structured output format).

**Verified**

- `tests/test_example.py`: regenerating into a temporary directory reproduces the committed source-only
  files (needs the Mathlib sources), and, with the module built, the goal states, verdicts, all prompts,
  the hand-written check and the README byte for byte, with Lean asked again through a fresh cache. A
  third test runs stage 5 with the API replaced by a stand-in whose rebuilder returns the original proof:
  9 rows, all rebuilt, `report` and `export` written. Plumbing only. Without `lake` the Lean tests skip.
- New test in `tests/test_goals.py` for the bullet fix (fails without it).
- `python3 -m pytest -q`: 71 passed with Lean built (67 before tonight). `python3 -m lpe sanity
  benchmarks/pilot.toml --jobs 2`: all 12 ok, after building the pilot closure from a fresh checkout with
  `scripts/setup_lean.sh`.

**Next**

- With a key: `examples/add_factorial/run.sh`, commit `out/5_model/` and the regenerated README; this is
  the first real explanation the project will have produced.
- Item 10(a) `--explanations N` and item 19 (normalised leak matching) are still open from last week.
- The example shows that `linarith`, `ring`, `norm_num`, `positivity` are unavailable in low-level files
  like `Factorial/Basic`; the contrast verdicts for such files rest on three tactics. Worth a note in
  `lpe report` or a per-file count of available alternatives.

## 2026-12-01 (Tue) — proof tree checked against Lean's tactic positions

Tuesday focus is proof-state grounding. The roadmap lists the indentation-built proof tree as the main
weakness of the first version; tonight it is checked against Lean's info trees for the first time.

**Changed**

- `lpe/goals.py`: `unconfirmed_steps(root, states)` lists the steps of the indentation tree at whose line
  and column Lean's info tree starts no tactic. Case alternatives (`| succ n ih =>`) and `calc` steps are
  not tactics and are exempt. `lpe goals` marks such steps (`! Lean starts no tactic here`) and prints a
  per-theorem count; `lpe goals --check-tree` exits with an error if any remain.
- Run on the pilot, the check found two proofs whose tree was wrong: in
  `Nat.sum_properDivisors_eq_one_iff_prime` an `apply` on its own line with its term and two arguments
  indented below became an `apply` step with a fake sub-step (the lemma name) that had the two
  arguments as fake sub-steps of its own, and in `Nat.totient_eq_iff_prime` a `refine` with its term on the next line became a step with a
  child. The recursive strategies explained these fragments of a term as separate parts of the proof,
  with no goal state attached.
- `lpe/extract.py`: a line indented under a tactic whose argument is a term (`apply`, `refine`, `exact`,
  `exacts`, `use`, `exists`, `convert`, `show`) now continues that term, unless the line above ends in
  `by`, `=>` or `from`, which open a tactic block. Bullets are not affected (their indented lines are
  real steps). With this, `lpe goals benchmarks/pilot.toml --check-tree` reports no unconfirmed step
  on any of the 12 pilot theorems. The worked example's theorem has no such line, and its outputs are
  unchanged.
- `docs/literature.md`: ProofFlow (Cabral et al. 2025), on keeping a proof's dependency structure intact
  when translating it; its point that structure must be right before it is translated is the reason for
  tonight's check. ROADMAP item 11 gains their per-step dependency test as a structural check on rebuilt
  proofs. README describes the check and qualifies the limitation on the indentation tree.

**Verified**

- New tests in `tests/test_goals.py`: multi-line `apply`/`refine` terms are joined, while `exact … by`
  blocks and bullets keep their sub-steps; `unconfirmed_steps` on hand-made records flags a continuation
  line and exempts alternatives and `calc` steps; with the pilot modules built, every pilot tree matches
  Lean's tactic starts (fails on the old parser, which `lpe goals --check-tree` confirmed by reporting 3
  and 1 unconfirmed steps on the two proofs above).
- `python3 -m pytest -q`: 74 passed with Lean built. `python3 -m lpe sanity benchmarks/pilot.toml --jobs 2`:
  all 12 ok, after building the pilot closure from a fresh checkout with `scripts/setup_lean.sh`.
- Mock explainer smoke check: the recursive pass now makes 3 explainer calls on each of the two affected
  theorems. No model API key was available, so there are still no real results; stage 5 of the worked
  example remains pending.

**Next**

- The check confirms but does not repair. A step at a bullet whose tactic continues on the next line
  (`· exact foo` then an indented argument) is still split; the check would flag it, and the fix would be
  to rebuild the tree from the tactic spans (`end_line`/`end_col` are already recorded) when states exist.
  Keep `recursive` and `grounded` on the same tree when doing so.
- Run `--check-tree` on every new benchmark (item 9) before running models on it.
- Still open from last week: item 10(a) `--explanations N`, item 19 normalised leak matching.

## 2026-12-02 (Wed) — paraphrase-aware leakage, masked-success reward, several explanations per theorem

Wednesday focus is explanation strategies. Before any strategy is trained against the export's reward,
two gaps in that reward had to close, both carried over from last week: the leak count only saw lemma
names spelled exactly as in Lean (ROADMAP item 19), and best-of-n could only choose among strategies, one
explanation each (item 10(a)).

**Changed**

- `lpe/explain.py`: `leakage` now also gives a loose count, which matches a lemma name with its
  separators changed or dropped and in any case (`add pow`, `add-pow`, `AddPow`, LaTeX `add\_pow`, the
  full dotted name as `nat add pow`). Verbatim is a lower bound, loose an upper bound (a name made of
  ordinary words can match prose). Masking removes the loose forms too, so a masked explanation no longer
  passes a spelled-out name to the rebuilder.
- Result rows record `leak_rate_loose`, and masked rows keep the explanation as written
  (`explanation_raw`). `lpe report` has a "loose leak" column and a table per strategy of theorems rebuilt
  with and without masking ("unmasked only" = the names may have carried the rebuild).
- `lpe export`: masked rows are pooled with the explanation as written and give each candidate a masked
  success. `--success unmasked|masked|min` chooses what the reward credits and `--loose-leak` penalises
  (and gates on) the loose rate. Crediting the masked rebuild removes the incentive to quote names in any
  spelling, rather than only detecting it; Turpin et al. 2025 show how quietly models learn around a
  detector that is part of the reward, and Sorg et al. 2025 show it for type-check rewards.
- `lpe run --explanations N` (`--explainer-temperature`, default 1 when N > 1): N explanation samples per
  theorem and strategy, each a separately cached call (`LLM.sampled`), each rebuilt; rows record
  `explanation_sample`, and resuming skips samples already done. The report's comparisons stay on the
  first sample; a last table gives the share of explanations that rebuilt and how often at least one did
  (the oracle bound for best-of-n). `export` treats each sample as a candidate.
- The worked example's hand-written check now prints the loose count as well (0/12, as verbatim).
- `docs/literature.md`: Turpin et al. 2025 (verbalising reward hacking), FaithformBench (Cornish et al.
  2026, formalizers that "silently correct" invalid steps) and claimcheck (Amster et al. 2026,
  back-translation without seeing the target). ROADMAP item 3 takes FaithformBench's design: keep a
  corruption only if Lean refutes the corrupted claim, and count rebuilds that succeed anyway; item 19 now
  holds only the measurement still to be done.

**Verified**

- New tests: loose matches and non-matches (words inside longer words, other words in between, LaTeX
  commands), loose ⊇ verbatim, masking of loose forms; masked pooling under the three `--success` modes,
  leak of a candidate seen only through masked rows, `--loose-leak` penalty and gate; the report's loose
  column (with `–` for old rows) and masking table; `run --explanations 3` with a mock explainer (three
  rows, resume redoes nothing, report table, `sft` picks the one sample that rebuilt).
- `python3 -m pytest -q`: 81 passed with Lean built (74 before). `python3 -m lpe sanity
  benchmarks/pilot.toml --jobs 2`: all 12 ok, after building the pilot closure from a fresh checkout with
  `scripts/setup_lean.sh`; `lpe goals benchmarks/pilot.toml --check-tree` passes.
  `examples/add_factorial/run.sh --no-model` regenerates the example with only the leakage line changed.
- Mock end-to-end run on the example's theorem (`none,flat,recursive`, `--mask both`, `--explanations 2`)
  through `run`, `report` and `export --success masked`. Plumbing only: no model API key was available,
  so there are still no real results, and stage 5 of the worked example is still pending.

**Next**

- With a key: the worked example's stage 5, then the pilot (item 1) with `--explanations 2` so item 19's
  measurements (loose vs. verbatim leak, unmasked-only rebuilds, false positives of the loose match) come
  from the same run.
- Item 3 with FaithformBench's check that a corruption is false in Lean; this needs only the goal states
  and `TryTactics`-style refutation, both of which exist.
- Still open from yesterday: rebuild the tree from Lean's tactic spans for bullets whose tactic continues
  on the next line.

## 2026-12-03 (Thu) — held-out theorems added to Mathlib after 2026-07-01

Thursday focus is evaluation rigour. Every pilot theorem has been in Mathlib for a long time, so a
rebuild, even from no explanation, may be the model remembering the proof. ROADMAP item 9 asked for
theorems added after the models' training cut-off; miniCTX (Hu et al. 2024) uses the same time split for
provers. This adds the tool to find them and a first held-out set.

**Changed**

- `lpe/heldout.py`, `lpe select --added-after DATE`: candidates are the files changed since the last
  Mathlib commit before DATE (`git diff` on the Lake checkout, which has full history). A theorem is kept
  only if its name is declared there now but not before, its name occurs nowhere in Mathlib at the
  cutoff (catches moves between files), no deprecated old name points to it (`alias old := new` and
  `@[deprecated new] theorem old`, the traces of a rename), and no line of its proof of 40+ characters
  existed at the cutoff (a rename that left no trace). Sources at the cutoff are read once with
  `git archive` and searched in memory; the commit that first declares each theorem is found by binary
  search over the first-parent history, because a path-limited `git log` took minutes per file on the
  fresh checkout. Entries carry `added` and `added_in`; names are now written fully qualified (from the
  open namespaces) in both modes of `select`.
- `benchmarks/heldout.toml`: 12 tactic proofs (7–16 lines) added between 2026-07-01 and 2026-10-23,
  mostly elementary number theory (prime divisors of binomials, largest prime factor, squares via
  factorisation, Stirling numbers, fundamental discriminants), chosen by hand from the candidates for
  content and for an import closure close to the pilot's (about 50 extra modules). Checking the commits
  by hand showed that the first version of the filter let a rename through (`four_pow_le_..._centralBinom`,
  deprecated by attribute rather than alias); the deprecation check now covers both forms, which also
  drops a genuine generalisation (`prodPrimeFactors_one_sub`, its older special case deprecated in its
  favour). Conservative by design: a false "new" would undo the point of the set.
- Parser (`lpe/extract.py`), found by `--check-tree` on the new set, which had 4 mismatches where the
  pilot had none: a `have` claim broken over two lines, a statement broken before `=`, and arguments
  continued below `simpa … using f` are now joined into one step; a `where` structure-instance proof is
  rejected by `find_declaration` instead of being read as a tactic block. The pilot's trees are unchanged
  (compared before and after).
- `docs/literature.md`: new section on held-out and time-split benchmarks (miniCTX; RLMEval, Poiroux et
  al. 2025; LemmaBench, Peyronnet et al. 2026). ROADMAP item 9 now lists what is left: the memorisation
  comparison, growth, dated batches per toolchain bump, blueprint projects as held-out theorems with
  human explanations.

**Verified**

- New tests (`tests/test_heldout.py`) on a small git repository with a history: cutoff commit, a new
  theorem kept, an unchanged one, a theorem moved from another file, a rename with an alias, a rename by
  deprecation attribute with a changed proof, and a renamed copy of an old proof are all classified
  correctly, the added date is the first declaring commit, and `select --added-after` writes the one
  genuine theorem with its qualified name. Parser tests for the three continuation forms and `where`;
  the Lean tree test now runs on both benchmarks.
- `python3 -m pytest -q`: 88 passed with Lean built. `python3 -m lpe sanity` on `pilot.toml` and
  `heldout.toml` (`--jobs 2`): all 12 + 12 ok. `lpe goals --check-tree` passes on both.
- Mock end-to-end run on the held-out set (`none,decoy,flat,recursive,grounded`, `--mask both`, mock
  explainer and a mock rebuilder that returns the original proof) through `run` and `report`. Plumbing
  only: no model API key was available, so there are no real results on either set, and stage 5 of the
  worked example is still pending.

**Next**

- With a key: item 1 on the pilot and the same run on `heldout.toml` (item 9(a)); the worked example's
  stage 5.
- Item 9(b): the held-out set is small (12) and two theorems share a file; widen the search beyond
  number theory with `--max-imports` relative to an already-built closure (a flag that counts only
  modules not yet built would make this cheaper than the manual comparison done tonight).
- Still open: item 3 (corrupted-step control with FaithformBench's refutation check) and rebuilding the
  tree from Lean's tactic spans for bullets whose tactic continues on the next line.

## 2026-12-04 (Fri) — proof trees checked on whole Mathlib files

Friday focus is robustness. `lpe goals --check-tree` only ever tested the parser on the 24 benchmark
theorems, and the open item from Tuesday (bullets whose tactic continues on the next line) had never been
seen in them. LeanTree (Kripner et al. 2025, added to literature.md tonight) reports that a careful
conversion of Mathlib proofs into goal trees failed on 23% of them, so the parser was likely to be wrong
on layouts the benchmarks simply do not contain. Tonight measures that on every tactic proof of a few
hundred files and fixes what turned up.

**Changed**

- `lean/GoalStates.lean`: optional fourth argument `positions`, which records tactic positions without
  pretty-printing goals (a whole file in seconds). The default output is unchanged.
- `lpe/treecheck.py`, `lpe treecheck FILES|DIRS|MODULES|BENCH.toml [--jobs N] [--strict]`: one Lean run
  per file, then for every tactic proof with more than one step, the indentation tree against Lean's
  tactic starts, in both directions: steps of the tree where Lean starts no tactic (as `--check-tree`),
  and lines where Lean starts a tactic at the line's first character but the tree has no step (a real
  step swallowed as a continuation; new in `goals.joined_tactic_lines`). Tactics after `t <;>` and tactic
  blocks inside an open bracket belong to their step on purpose and are not reported. Lean's output is
  cached by file content and script in `.cache/treecheck/`.
- Run on the 23 benchmark files and 391 more files from the pilot's built import closure (414 files,
  2458 tactic proofs), the parser as of yesterday had fake steps in 50 proofs and swallowed steps in 27.
  Fixes in `lpe/extract.py`, each from a case in that run:
  - a bullet or case alternative whose tactic takes a term (`· exact foo` with its argument below, or
    `· convert!` alone with the term on the next line) now continues like the bare tactic does; lines at
    the bullet's tactic column remain its steps (Tuesday's open item);
  - a claim with its proof term given (`obtain ⟨x, rfl⟩ : p := foo` or `have := foo` with arguments
    below), a `calc` step's term, and `suffices h : p from` with its term below are continued; a `=>`
    ending a `fun` in such a term no longer opens a block;
  - a line left of the steps under a term-mode `have`/`let … := by` block but right of its step is the
    outer term resuming, not a step;
  - lines starting with `using`, `at`, `with` or `generalizing` continue the line above;
    `simp … at *` no longer counts as ending in a multiplication (which had swallowed the next step);
  - a bullet after `t <;>`, deeper or at the same column, is a sub-step of that line with its own block,
    instead of being glued, with all its steps, onto it;
  - comment lines inside `/- … -/` blocks in a proof are skipped; `blank_comments` (nested block
    comments, line comments, strings) is used by `find_declaration`, `heldout.declared_names` and
    `treecheck`, so theorems in commented-out code (Mathlib keeps unported Lean 3 code that way in
    `Data/Nat/Squarefree.lean`) are no longer found.
  After the fixes all 2458 proofs agree with Lean in both directions. The trees of all 24 benchmark
  theorems are byte-for-byte unchanged (compared before and after), so no prompt or earlier result is
  affected.
- Two files could not be elaborated by the stand-alone runner (`Order/BooleanAlgebra/Basic.lean`,
  `Algebra/Group/End.lean`): a `private` lemma of the same file is reported unknown where a public term
  uses it. Setting the main module name did not help; reported as "Lean failed" and left as ROADMAP item
  24(b).
- `docs/literature.md`: LeanTree (Kripner, Šustr, Straka 2025) and The Network Structure of Mathlib
  (Li, Peng, Severini, Shafto 2026). ROADMAP item 24 collects what is left. README documents
  `treecheck` and the continuation rules.

**Verified**

- New tests: `tests/test_treecheck.py` (declaration selection and skip reasons, splitting one file's
  records by declaration, reporting both kinds of disagreement, target resolution, the core-Lean fixture
  end to end through `TreeChecker` and the `treecheck` command, `joined_tactic_lines`, bullets after
  `<;>`); in `tests/test_goals.py`, bullet/alternative continuations and the Mathlib layouts above, and
  declarations inside comments.
- `python3 -m pytest -q`: 99 passed with Lean built (88 before). `python3 -m lpe sanity` on `pilot.toml`
  and `heldout.toml` (`--jobs 2`): all 12 + 12 ok, after building both closures from a fresh checkout with
  `scripts/setup_lean.sh`; `lpe goals --check-tree` passes on both. `lpe treecheck` on the 414 files:
  0 disagreements, 2 files not elaborated.
- Mock end-to-end run on two pilot theorems (`none,flat,recursive,grounded`, mock explainer, mock
  rebuilder returning the original proof) through `run` and `report`. Plumbing only: no model API key
  was available, so there are still no real results and stage 5 of the worked example is still pending.

**Next**

- With a key: item 1 on the pilot and the held-out set; the worked example's stage 5.
- Item 24(a): `treecheck` on all ~1100 built Mathlib modules (about 25 minutes on 2 cores) and on any
  new benchmark before it is used; 24(b), the two files the runner cannot elaborate.
- Still open: item 3 (corrupted-step control with the refutation check).

## 2026-12-05 (Sat) — corrupted-step control and hard negatives

Saturday focus is the training pipeline. Rewards so far credit an explanation for whatever the rebuilder
manages, and a strong rebuilder can rebuild from an explanation that is wrong in a step: FaithformBench
(Cornish et al. 2026) calls this silent correction, and Fragile Thoughts (Vaithinathan Aravindan &
Kejriwal 2026, added tonight) finds large models recompute and correct an inserted arithmetic error. Until
that is measured, a high reward does not show that the explanation's content was used, and preference
data built from rewards alone cannot prefer a right explanation over a wrong one that the rebuilder
corrected. Tonight builds the Lean side of ROADMAP item 3 (verified-false claims), the control strategy
that uses them, and hard-negative preference pairs from it.

**Changed**

- `lean/TryTactics.lean`: optional `extra` list of tactics tried at one position only. Existing output
  unchanged (the worked example's verdicts are byte-identical).
- `lpe/corrupt.py`, `lpe corrupt BENCH [--theorem]`: the claims of a proof (`have h : P`, `obtain … : P`,
  `replace h : P`, when another step follows), up to eight variants of each (`strict`: `≤` ↔ `<`;
  `off_by_one`: a numeral ±1; `operator`: `+`/`-`/`*` swapped; `reverse`: one relation negated), and for
  each, Lean's attempt to prove its negation at the step after the claim, where the claim is a hypothesis
  (`decide`, or `omega`/`simp_all`/`norm_num`/`linarith`/`nlinarith` after `intro`). Only refuted variants
  are corruptions; a claim whose own negation is provable marks a contradictory context and is skipped.
  Cached in `.cache/corrupt/`.
  A first version tested the variants at the claim's own step, without the claim in scope: on the pilot
  none of 15 variants was refuted, since refuting a near miss there amounts to re-proving the claim with a
  routine tactic. With the claim in scope: pilot 6 of 22 refuted (4 of 12 theorems get a corruption),
  held-out 1 of 42 (1 of 12). Every refuted variant is a negation; no strict/off-by-one/operator near miss
  was refuted, because near misses of a true claim are mostly contingent (`2 < p` for a prime `p`), not
  false. Half the pilot proofs state no claim at all (the worked example's theorem among them).
- `corrupted` strategy (`explain.corrupt_explanation`): the `flat` explanation (same cached sample) edited
  by the explainer to assert the chosen variant, changing as little as possible; the row's trace records
  claim, variant, kind, refuting tactic and whether the text changed. Theorems without a refuted variant
  are skipped with a message.
- `lpe report`: a "Corrupted-step control" table pairing `flat` and `corrupted` per theorem (both, real
  only, corrupted only, neither; Δ, exact McNemar p, and the share rebuilt despite the false claim).
  Edits that left the text unchanged are left out and counted.
- `lpe export --format pairs --hard-negatives` (`dataset.corruption_pairs`): each `flat` explanation
  chosen over its corrupted edit, whatever either rebuilt. `corrupted` rows are never candidates.
- Worked example: stage 3 now includes `lpe corrupt` (no claims in this proof, so `corrupted` is skipped
  there); `run.sh` passes `corrupted` to `lpe run`.
- `docs/literature.md`: Lanham et al. 2023 (inserted mistakes as a faithfulness test) and Fragile
  Thoughts (2026). ROADMAP item 3 rewritten around what is left (real runs, goal-level corruptions for
  proofs without claims, false near misses), item 10(d) for hard negatives.

**Verified**

- New tests (`tests/test_corrupt.py`): claim extraction (binders, `obtain`, bullets, no claim), mutation
  kinds and the operators they must not touch (`:=`, `<;>`, `=>`, identifiers with digits), interpreting
  verdicts (refuted / open / contradictory context / no tactic), the pick order, Lean on the core fixture
  (`m + (k + 2) = …` refuted; `b < b + c` not refuted next to `b ≤ b + c`, `b > b + c` refuted; cache
  hit), and `run` → `report` → `export` with the strategy (rows, skip message, table, no corrupted text
  in records or plain pairs, one hard-negative pair).
- `python3 -m pytest -q`: 108 passed with Lean built (99 before). `python3 -m lpe sanity` on `pilot.toml`
  and `heldout.toml` (`--jobs 2`): 12 + 12 ok, after building both closures from a fresh checkout.
  `scripts/example.py --no-model` reproduces every committed Lean output of the worked example.
- Mock end-to-end run on the pilot with real Lean checking (`none,flat,corrupted`, mock explainer, mock
  rebuilder returning the original proof unless the explanation was edited) through `run`, `report` and
  `export --hard-negatives`: 4 corrupted rows, report table and 4 pairs as expected. Plumbing only: no
  model API key was available, so there are no real results, and the worked example's stage 5 is still
  pending.

**Next**

- With a key: item 1 with `corrupted` added, and item 3(a) with two rebuilders of different strength.
- Item 3(b): corrupt goals from `lpe goals` for proofs without claims, so the control covers more than 4
  pilot theorems; 3(e): false near misses rather than negations.
- Still open: 24(b) (two files the stand-alone runner cannot elaborate), item 9(b) (grow the held-out set).
