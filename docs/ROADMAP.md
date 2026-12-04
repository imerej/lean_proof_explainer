# Roadmap

Prioritised work items. Each item says what to build and how to tell whether it worked.
Citations refer to [literature.md](literature.md). Done items move to the bottom with the date;
item numbers are kept, so the log can refer to them.

## Next

1. **Run the pilot with real models.** `none,decoy,flat,recursive,grounded,contrastive` × masked/unmasked on
   `benchmarks/pilot.toml`. Nothing has been measured yet; every claim about which strategy is better
   waits on this. *Measure:* the report's gain over `none` **and** over `decoy`.
   The cheapest first data point: `examples/add_factorial/run.sh` with a key runs every strategy on one
   theorem and fills in the worked example's pending model stage.

2. **Measure grounding.** The `grounded` strategy (recursive pass + Lean goal states, see Done) exists
   but has not been run with real models. *Measure:* rebuild gain of `grounded` over `recursive` at equal
   leakage, plus the leakage of Lean notation from the goal states into the prose (now recorded per row
   as `lean_notation` and reported as the "Lean notation" column). Hattori et al. 2025 report better step
   translations with states; whether that survives a rebuild test is open.

3. **Corrupted-step control: measure it and widen it.** `lpe corrupt` and the `corrupted` strategy
   (see Done) exist: a variant of one `have`/`obtain`/`replace` claim, kept only if Lean proves its
   negation at the next step (with the claim as a hypothesis), edited into the `flat` explanation, and paired with `flat` in the
   report. Still to do: (a) run it with real models next to `flat` (and with two rebuilders of different
   strength, since Vaithinathan Aravindan & Kejriwal 2026 find that large models recompute and correct an
   inserted arithmetic error while small ones follow it); (b) proofs without stated claims (see the log of
   2026-12-05) get no corruption: corrupt a goal from `lpe goals` instead (the goal after a node, refuted
   the same way) and have the explainer edit the sentence that states it; (c) more kinds: a dropped
   hypothesis of a `have` with binders, a changed quantity or scale that keeps the argument's shape (the
   kind of error large models fail to notice), a swapped quantifier; (d) corrupt the `grounded`
   explanation as well, whose node-by-node structure makes the edited sentence easy to locate. Also check
   the edit: the corrupted text must state the variant (claim matching as in item 11) and differ from
   `flat` only there (diff length). (e) On both benchmarks every refuted variant is a negation
   (`reverse` kind); no strict/off-by-one/operator near miss was refuted, because near misses of a true
   claim are mostly contingent, not false. Near misses that are false need a different source: an
   off-by-one in an equation between closed terms, or a bound changed past the value the proof
   establishes (read from the goal states), checked the same way.
   *Measure:* success(real) − success(corrupted) per rebuilder; the share of rebuilds that succeed
   despite a verified-false claim (silent correction), as in FaithformBench (Cornish et al. 2026) and the
   "adding mistakes" test of Lanham et al. 2023.

4. **Step-level reconstruction with diagnosis.** Rebuild one sub-proof (`have` block, case) at a time
   from its node explanation, with the rest of the proof fixed. This localizes *which* node's
   explanation is insufficient, in the spirit of diagnose-then-repair round trips (Amrollahi et al.
   2026). LeanTutor (Patel et al. 2026) found step-wise formalization better than whole-proof generation,
   but warns that informal steps do not map one-to-one onto tactics; our nodes are blocks, not tactics.
   *Measure:* fraction of nodes rebuilt; agreement between node failures and whole-proof failures.

5. **Targeted refinement.** When step-level rebuild fails at node k, regenerate only node k's
   explanation with the rebuilder's failed attempt and Lean's error as feedback, then re-consolidate
   upward. *Measure:* whole-proof rebuild success after one refinement round vs. regenerating the whole
   explanation, at equal explainer calls.

6. **Premise context.** Give the explainer informal statements of the library lemmas the proof uses
   (docstrings or a one-line informalization, generated in dependency order as in Herald), so it can
   describe facts instead of naming lemmas. *Measure:* leakage rate down, masked success up.

7. **Claim-level faithfulness score.** Extract the intermediate claims stated in an explanation,
   formalize each as a `have` with `sorry`-free proof search, and report the fraction Lean confirms
   under the theorem's hypotheses (cf. Lean-probing in Mohammad & Sheikh 2026). A finer and
   leakage-independent signal than whole-proof rebuild.

9. **Held-out theorems: measure memorisation.** `benchmarks/heldout.toml` (12 theorems added after
   2026-07-01) and `lpe select --added-after` exist (see Done). Still to do: (a) run `none` and the best
   strategy on both sets with the same models; the drop of `none` from pilot to held-out estimates how
   much of the pilot baseline is recollection (miniCTX, Hu et al. 2024, use the same time split for
   provers); (b) grow the held-out set to the size item 17 asks for, keeping one theorem per file where
   possible; (c) after each toolchain bump, a new batch with a later date (LemmaBench, Peyronnet et al.
   2026), with the batch date recorded in result rows; (d) a blueprint project started after the cut-off
   would give held-out theorems with a human explanation to compare ours against (RLMEval, Poiroux et
   al. 2025). *Measure:* success(`none`, pilot) − success(`none`, held-out), and whether the gain of an
   explanation strategy over `none` is larger on the held-out set.

10. **Distillation loop.** `lpe export` (see Done) writes rewarded explanations, best-of-n SFT examples
    with the one-pass `flat` prompt as input, and preference pairs; `run --explanations N` (see Done) gives
    best-of-n several samples per strategy to choose from. Also missing: (d) hard negatives in `pairs`: the real explanation
    chosen over its `corrupted` edit (item 3) whatever either rebuilt, so preference training cannot reward
    an explanation the rebuilder had to correct. Still missing: (b) a fine-tuning run of a small open explainer on
    the `sft` export, then (c) a second round in which the fine-tuned model is the explainer, as in the
    chess recipe. *Measure:* masked rebuild success of the fine-tuned one-pass explainer against the
    teacher's `flat` and `recursive` on held-out theorems (item 9), at equal leakage.

11. **Waypoint agreement.** Formalize the intermediate claims of an explanation and compare them with the
    real goal chain now available from `lpe goals` (how many explanation claims match a goal the proof
    actually passes through, up to `simp`-normalization or a short proof of equivalence). A rebuilder
    variant that first writes the claims as a chain of `have … := by sorry` and then fills the gaps
    separates "the explanation names the right waypoints" from "the rebuilder can find the tactics"
    (Wang et al. 2025, chain of states). Run the same comparison on the *rebuilt* proof's goal chain against the
    original's: a compiling rebuild that passes through none of the explanation's waypoints did not follow
    it (Bastounis et al. 2026 document Lean proofs that silently take another route than the informal
    text). *Measure:* waypoint recall vs. rebuild success, per theorem; the share of successful rebuilds
    that follow the original's waypoints.
    ProofFlow (Cabral et al. 2025) adds a structural test that needs no claim matching: for each `have` of
    the rebuilt proof, which earlier facts its proof uses (hypothesis names in its info-tree subtree),
    compared with the corresponding `have` of the original.

12. **Leaf templates.** Describe leaves with stereotyped meaning (`rw`, `simp only`, `obtain`, `intro`,
    `constructor`) from their before/after states with a fixed template instead of a model call, as in
    Hattori et al. 2025. *Measure:* explainer calls saved at equal rebuild success.

13. **Measure contrast.** Run `contrastive` against `grounded` (same tree, same states; the only
    difference is Lean's verdict on routine alternatives). *Measure:* rebuild gain at equal leakage;
    and, per Rastogi 2026, an ablation that deletes only the "why not" sentences from contrastive
    explanations (length-matched deletion as control) to see whether the rebuilder uses them.

14. **Verdict faithfulness.** Check each explained part's "routine / non-routine" wording against the
    verdict table from `lpe contrast` (trace rows carry a `contrast` summary). A cheap instance of
    tool-checked claims (Hebbar et al. 2026). *Measure:* fraction of parts whose explanation contradicts
    Lean's verdict.

15. **Richer contrasts.** Beyond fixed closers: the original tactic with one premise removed, the
    proof's next step applied one step early, or the case split skipped. Each tells the explainer why a
    specific ingredient is needed, closer to the best-move-vs-alternative contrasts of chess.
    *Measure:* as item 13, contrastive-rich vs. contrastive.

16. **Repair rounds vs. fresh samples.** Run the rebuilder at equal attempt budgets with
    `--samples 4 --feedback 0 --all-samples` against `--samples 2 --feedback 1 --all-samples` (and count
    tokens, since a repair prompt is much longer). Li & Li 2026 find that Lean feedback never beats
    fresh resampling for their provers, and that showing the failed proof makes the model copy it.
    *Measure:* pass@k at equal attempts and at equal tokens, per strategy; if feedback does not help,
    make `--feedback 0` the default and spend the budget on samples.

17. **Benchmark size from a power calculation.** With the paired exact test on 12 theorems, a strategy
    must rebuild at least 6 more theorems than the baseline with none lost to reach p < 0.05, which only
    a very large effect can do. Use the first real pilot's discordance rate and Miller 2024's power
    formula to set the size of the next benchmark (item 9), and add file-clustered intervals since
    theorems from one Mathlib file are not independent. *Measure:* the number of theorems needed to
    detect a 15-point gain with 80% power.

18. **Warm checker.** Keep one Lean REPL per theorem with the truncated file prefix already elaborated,
    and check each candidate as a new command in that environment instead of a fresh `lake env lean`
    (Kimina Lean Server's import cache; Shen & Shi 2026 for reusing elaborated state). Needs the
    leanprover-community `repl` built against v4.36.0 from GitHub, and care that a candidate cannot leave
    anything behind for the next (each check must start from the saved environment). *Measure:* seconds
    per check on the pilot against the cold checker, with identical verdicts on a set of right and wrong
    candidates.

19. **Paraphrase-aware leakage: measure it.** The loose leak count, the masking table in `lpe report` and
    `lpe export --success masked|min` exist (see Done); nothing has been measured. On the first real
    pilot run: leak rate loose vs. verbatim per strategy (a gap means explanations spell names out), how
    often an explanation rebuilds unmasked but not masked, and a hand check of 20 loose-only matches for
    false positives (names made of ordinary words). If the false-positive rate is high, restrict the
    loose match to names with at least one token that is not an English word.
    *Measure:* as above; then whether best-of-n under `--success masked` picks different explanations
    than under `--success unmasked`.

20. **Reward design check.** Before training on the export, compare reward variants (linear λ, the
    leak gate of CARD (Luo et al. 2026), masked success) by how they rank the pilot's explanations against
    a small human rating of the same explanations (the readability rubric is still to be written).
    *Measure:* rank correlation of each variant with the human rating.

21. **Dense rebuild score.** Score an explanation by the mean and minimum per-token log-probability of
    the original proof under an open rebuilder that is given statement + explanation (Cetin et al. 2025),
    alongside binary rebuild success; and score leakage as the explanation's surprise to the same model
    when it has *not* seen the proof (their KL term), which needs no lemma list. Needs an OpenAI-compatible
    endpoint that returns prompt log-probabilities (e.g. a local vLLM server). *Measure:* correlation of
    the dense score with rebuild success over the pilot's explanations; whether it separates `decoy` from
    `flat` on theorems that neither rebuilds.

22. **Explanations aligned with goal states.** Publish each explanation with, beside every paragraph of
    the recursive trace, the goal state of the node it explains (as `lpe goals` prints it), in the spirit
    of Explorable Proofs (Kambhamettu et al. 2026). Then label each part of a rebuilt proof with the
    paragraph it follows (by matching the rebuilt proof's goal chain to the nodes', cf. item 11).
    *Measure:* fraction of rebuilt-proof parts that can be assigned to a paragraph; whether failed
    rebuilds fail at the parts whose paragraphs were least specific.

23. **Blueprint-structured explanations.** An output format for the recursive strategies in the style of
    blueprints (LeanArchitect, Zhu et al. 2026): numbered claims, each with "uses: claim k" edges and a
    two-line informal proof, instead of free prose. Same tree and prompts otherwise. *Measure:* rebuild
    gain of the structured format over prose at equal leakage and length.

24. **Parser coverage beyond the benchmark files.** `lpe treecheck` (see Done) found 50 proofs with
    fake steps and 27 with swallowed steps among 2458 tactic proofs of 414 files, all now fixed. Still to
    do: (a) run it on every file of the built closure after each Mathlib bump and before adding theorems
    to a benchmark (`--strict`), so a new layout is caught before it reaches a prompt; (b) find out why
    the stand-alone runner cannot elaborate `Mathlib/Order/BooleanAlgebra/Basic.lean` and
    `Mathlib/Algebra/Group/End.lean` (a `private` lemma of the same file reported as unknown in a public
    term), which would also break `goals`/`contrast` on theorems of such files; (c) LeanTree (Kripner et
    al. 2025) lists `calc`, `convert`, `<;>` and `all_goals` as the constructs that do not fit a tree of
    single-goal steps: count how often each appears in benchmark proofs and decide whether a `t <;> s`
    step should be explained as one step or as `s` applied per goal. *Measure:* disagreements per 1000
    proofs on the whole closure (currently 0 on the 414 files checked).

## Done

- 2026-11-23 — `scripts/setup_lean.sh`: toolchain from GitHub releases + build of the benchmark's
  import closure, for machines without access to the Lean release and Mathlib cache servers.
- 2026-11-23 — `decoy` control strategy (another theorem's flat explanation) and a paired
  "gain over decoy" section in `lpe report`.
- 2026-11-24 — Goal states per tactic from Lean's info trees (`lean/GoalStates.lean`, `lpe/goals.py`,
  `lpe goals`) and the `grounded` strategy that gives them to every node of the recursive pass.
- 2026-11-25 — `contrastive` strategy: Lean's verdict on routine alternatives (`simp`, `omega`,
  `linarith`, …) at the goal each explained part starts from (`lean/TryTactics.lean`, `lpe/contrast.py`,
  `lpe contrast`); `lean_notation` leakage per result row and in `lpe report`.
- 2026-11-26 — Statistics in `lpe report` (`lpe/stats.py`): Wilson intervals per strategy, exact
  McNemar p-values with Holm adjustment and paired bootstrap intervals for the gains over `none` and
  `decoy`, pass@k from per-sample outcomes (`sample_success` in result rows; `run --all-samples` draws
  every sample for the unbiased estimator).
- 2026-11-27 — Checker cache (`.cache/check/`, keyed by the compiled file, toolchain and Lake manifest;
  machine failures never cached and reported as `environment`/`crash`/`timeout`) and `run --jobs` /
  `sanity --jobs` for per-theorem parallelism.
- 2026-11-28 — `lpe export` (`lpe/dataset.py`): result rows pooled into candidate explanations with
  reward = success − λ·leak − μ·[Lean notation] (optional leak gate); `records`, best-of-n `sft` (flat
  prompt as input) and preference `pairs` formats; result rows now store `statement` and `proof`.
- 2026-11-30 — Worked example `examples/add_factorial/` (one pilot theorem through every stage, with
  real goal states, verdicts and prompts; regenerated by `scripts/example.py`, checked by
  `tests/test_example.py`); bullets now show only the goal they focus on in grounded prompts.
- 2026-12-01 — Proof tree checked against Lean: multi-line `apply`/`refine`/`exact` terms are joined
  into one step (two pilot proofs had them split into fake sub-steps), and `lpe goals [--check-tree]`
  reports any tree step at which Lean's info tree starts no tactic.
- 2026-12-02 — Paraphrase-aware leakage (item 19, code part): a loose leak count that also matches lemma
  names with separators changed or dropped and in any case, masking that removes those forms too, a
  "loose leak" column and a masked-vs-unmasked table in `lpe report`, and `lpe export --success
  unmasked|masked|min` / `--loose-leak` (masked rows now keep the explanation as written).
- 2026-12-02 — `run --explanations N` / `--explainer-temperature` (item 10(a)): several explanation
  samples per theorem and strategy, each rebuilt and exported as its own candidate; `lpe report` keeps its
  comparisons on the first sample and adds a best-of-n table.
- 2026-12-03 — Held-out set (item 9, first part): `lpe select --added-after DATE` (`lpe/heldout.py`) keeps
  only theorems whose name is absent from Mathlib at the last commit before DATE, with no deprecated old
  name pointing to them and no distinctive proof line already present, and records the commit that
  added each; `benchmarks/heldout.toml` has 12 such theorems (all pass `sanity` and `--check-tree`).
  Parser: claims continued on a deeper line, lines starting with an infix operator and arguments after
  `using` are joined; `where` proofs are rejected.
- 2026-12-04 — `lpe treecheck` (`lpe/treecheck.py`; `GoalStates.lean` gains a `positions` mode): the tree
  of every tactic proof in whole files compared with Lean's tactic starts, in both directions (fake
  steps, and real steps joined onto the line above). Parser fixes for the layouts it found: a bullet's or
  alternative's term tactic continued below, a claim's proof term or a `calc` step's term continued,
  `from` followed by its term, a term resuming after a nested `by`, continuation lines starting with
  `using`/`at`/`with`, `simp … at *`, a bullet after `t <;>`, comment blocks inside proofs, and
  declarations inside block comments (no longer found by `find_declaration`, `select` or `treecheck`).
- 2026-12-05 — Corrupted-step control (item 3, code part): `lpe corrupt` (`lpe/corrupt.py`;
  `TryTactics.lean` gains per-position tactics) writes variants of each claim a proof states and keeps
  those whose negation Lean proves at the claim's step; the `corrupted` strategy edits the `flat`
  explanation to assert the first such variant, and `lpe report` pairs it with `flat`. Corrupted
  explanations are never exported as training targets.
