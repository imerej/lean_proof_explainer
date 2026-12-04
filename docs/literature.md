# Literature

A curated bibliography for this project. Each entry: citation and link, a short summary, and what it
suggests for this repository. Dates for arXiv preprints are submission dates where the abstract page
gives them, otherwise the month implied by the arXiv identifier. Numbers quoted are the papers' own.

## Explaining expert systems

**Bhaskar, Cheng, Chen. *Language Models that Play Chess and Explain Their Moves.* arXiv:2610.03695, 2026.**
<https://arxiv.org/abs/2610.03695>
Introduces QUEEN, a ~4B chess model: a frozen-style board encoder (Leela/Lc0 BT5) connected to a small
instruction-tuned decoder through gated cross-attention. After a question-answering curriculum for
domain adaptation, it is trained by *iterative search distillation*: positions are explained from the
explanations of their successor positions found by search, the consolidated explanations are distilled
back into the model, and the loop repeats (seven iterations, Elo reported to rise from 1782 to 2697).
Explanations are judged fluent but somewhat less conceptually coherent than a frontier general model's.
*Relevance to this repo:* this is the recipe the `recursive` strategy imitates on proof trees; the
missing half is the distillation loop (ROADMAP: training groundwork). It also shows that the quality of
the *successor* explanations bounds the consolidated one, which argues for grounding node
explanations in real goal states rather than code alone.

## Round-trip and faithfulness

**Amrollahi, Lopez, Barrett. *Faithful Autoformalization via Roundtrip Verification and Repair.* arXiv:2604.25031, 2026.**
<https://arxiv.org/abs/2604.25031>
Formalizes a statement, translates the formalization back to natural language, re-formalizes it, and
asks a formal tool whether the two formalizations are logically equivalent; no ground-truth annotation
is needed. When the check fails, a diagnosis function attributes the failure to one translation stage
and a scoped repair operator fixes only that stage. Evaluated on two bodies of Texas statutes; scoped,
diagnosis-guided repair beats whole-pipeline retries, and its benefit depends on diagnosis being right.
*Relevance to this repo:* our pipeline is the proof-level version of this round trip (proof →
explanation → proof). Their *diagnose-then-repair-one-stage* idea maps to the recursive tree: when a
rebuild fails, locate the proof node whose explanation was insufficient (e.g. by step-level rebuilds)
and regenerate only that node's explanation.

**Zhang, Gallardo Candela, Murthy, Xie, Wang, Raissi. *Beyond Compilation: Evaluating Faithful Natural-Language-to-Lean Statement Formalization.* arXiv:2606.31002, 2026.**
<https://arxiv.org/abs/2606.31002>
Argues that "it compiles" overstates the quality of statement autoformalization and accepts an output
only if it compiles *and* two judges from different model families agree it is faithful; this criterion
matches a human majority on 91.5% of audited cases. Across eight systems the gap between "compiles" and
"accepted" is 1.3–29.5 points, and about half of the gain from Lean-error feedback does not survive the
semantic check.
*Relevance to this repo:* our success criterion is safer than theirs because the theorem statement is
fixed and only the proof is rebuilt, so "Lean accepts" really is the target. The warning transfers to
our feedback loop, though: Lean feedback can make the rebuilder succeed *despite* the explanation. This
is part of the motivation for the `decoy` control and for reporting first-attempt success separately.

**Gui, Yang, Shi. *Evaluating the Robustness of Proof Autoformalization in Lean 4.* arXiv:2606.14867, 2026.**
<https://arxiv.org/abs/2606.14867>
Builds a benchmark from miniF2F and MATH-500 with two kinds of perturbation of an informal
theorem–proof pair: global paraphrases, and local edits to a value, symbol or proof step. Seven recent
proof autoformalizers are evaluated; correctness shifts under paraphrase, and models mostly fail to stay
faithful to locally perturbed proofs, i.e. they prove the original instead of following the text.
*Relevance to this repo:* direct evidence that a rebuilder may ignore the explanation it is given.
Two cheap controls follow: give the rebuilder an unrelated explanation (`decoy`, implemented), and
corrupt one step of the real explanation and measure whether success drops (ROADMAP).

**Mohammad, Sheikh. *The Faithfulness Gap: Certifying Semantic Equivalence Between Natural-Language and Formal Mathematical Statements.* arXiv:2606.16541, ICML 2026 workshop (MuslML).**
<https://arxiv.org/abs/2606.16541>
Proposes Bidirectional Provability Fingerprinting: probe statements derived from the natural-language
text are tested against a candidate formalization by asking Lean/Mathlib for entailments, giving a
graded equivalence score without a reference formalization, plus counterfactual probes. Releases
DRIFTBENCH (2,183 pairs); reports 89.6% detection of drifted formalizations at 3% false positives, and
uses the score as a decoding reward.
*Relevance to this repo:* the "probe with Lean" idea suggests a leakage-free faithfulness check for
explanations: extract the intermediate claims an explanation states, formalize each, and check that each
is provable from the hypotheses (a claim-level score, finer than whole-proof rebuild).

**Bastounis, Circelli, Hansen. *Navier-Stokes lost in translation: Why Lean verification of AI autoformalisation does not guarantee correct natural language proofs.* arXiv:2610.08144, 2026.**
<https://arxiv.org/abs/2610.08144>
Argues, with small worked examples and a case study of a recently announced Navier–Stokes formalization,
that a compiling Lean proof certifies only itself, not the informal proof it was produced from. The
documented failure modes: a wrong informal proof whose "translation" compiles because it silently uses
different facts; a correct informal proof whose Lean version takes another route (symmetry instead of
diagonalization); Lean statements weaker than the informal claims (one more derivative assumed); and a
revise-until-it-compiles loop that never checks whether the reasoning was kept, so it is rewarded for
finding a *different* proof. The authors also argue that faithful translation is undecidable in general.
*Relevance to this repo:* our rebuild test has exactly this blind spot: a rebuilt proof that compiles
may not follow the explanation at all (the rebuilder found its own route, or repair rounds drifted
away). Success should be complemented by a "followed the explanation" check: compare the rebuilt proof's
structure and goal chain with the original's (ROADMAP item 11), and report how often successful rebuilds
only arrive after repair rounds that change the overall plan.

**Cornish, Ghinassi, Yeh, Liu, Xu, Yin, Wagner, Li, Teh, Ong. *FaithformBench: Benchmarking Faithfulness of Mathematical Chain-of-Thought Autoformalisation.* arXiv:2608.10916, 2026.**
<https://arxiv.org/abs/2608.10916>
Valid reasoning steps from ProcessBench are perturbed into invalid ones; both versions are autoformalized
into Lean, and a prover tries to prove each formal statement and its negation, so faithfulness is decided
by Lean, not a judge. Two failures are counted: a valid step whose formalization is refuted, and an invalid
step whose formalization is proved ("silent correction"). Over 12,784 steps and eight formalizers, silent
correction is widespread, and the formalizers best at preserving valid steps correct invalid ones most
often. Read in part (first pages verbatim).
*Relevance to this repo:* silent correction is exactly what a strong rebuilder can do with a corrupted
explanation: prove the theorem anyway, ignoring the wrong claim. It is the reason the corrupted-step
control (ROADMAP item 3) is needed before a rebuild counts as evidence that the explanation was followed,
and their perturb-then-check-with-Lean design is a ready template for generating the corruptions.

**Amster, Baker, Henniger, An, Graciolli, Amin. *claimcheck: Measuring and Improving Specification Faithfulness.* arXiv:2610.17358, 2026.**
<https://arxiv.org/abs/2610.17358>
Judges whether a formal statement (Dafny contracts; Lean, Isabelle and Rocq theorems) matches a natural
language requirement in two steps: one model back-translates the formal artifact into English without
seeing the requirement, and a second compares requirement and back-translation. Over a 3,234-row benchmark
in which a third of the rows are meaning-preserving rewrites (so a judge cannot score by spotting edits),
this beats a single judging call by 8 to 10 points of macro recall; letting the back-translator see the
requirement makes it worse. Read in part (first pages verbatim).
*Relevance to this repo:* two points carry over. The back-translator must not see the target, which is our
rule that the rebuilder sees only the statement and the explanation; and their meaning-preserving
controls are the counterpart of a check we lack, that a paraphrased explanation (same content, no names)
rebuilds as often as the original, which the masked rebuild approximates.

**Lanham, Chen, Radhakrishnan, Steiner, Denison, Hernandez, Li, Durmus, Hubinger, Kernion, et al. *Measuring Faithfulness in Chain-of-Thought Reasoning.* arXiv:2307.13702, 2023.**
<https://arxiv.org/abs/2307.13702>
Tests whether a model's stated reasoning drives its answer by intervening on the reasoning and watching
the answer: truncating it, paraphrasing it, padding it with filler, and inserting a mistake into one step
(written by a separate model) before the rest is regenerated. How often the answer stays the same after an
inserted mistake varies widely by task (on some multiple-choice tasks it almost never changes), and larger
models tend to be less faithful by these tests. Mistakes were judged plausible by inspection only; whether
an inserted mistake was actually wrong was not checked by a tool. Read in part.
*Relevance to this repo:* the "adding mistakes" intervention is the corrupted-step control (ROADMAP item 3)
applied to a reader instead of a writer: our rebuilder plays the role of the model that continues from the
corrupted text. Two differences we can afford and they could not: the corruption is checked to be false by
Lean (`lpe corrupt`), and the outcome is a Lean verdict rather than a multiple-choice answer.

**Vaithinathan Aravindan, Kejriwal. *Fragile Thoughts: How Large Language Models Handle Chain-of-Thought Perturbations.* arXiv:2603.03332, 2026.**
<https://arxiv.org/abs/2603.03332>
Gives 13 models (3B to several hundred B parameters) a partial GSM8K solution with one of five
perturbations (a wrong intermediate equation, skipped steps, irrelevant extra steps, unit changes, an
appended false hint) and measures the accuracy of their completions. A wrong equation hurts small models
badly (around half their accuracy) but the largest ones only by a few points, because they recompute and
correct, sometimes saying so and sometimes silently; unit errors propagate even in large models. Read in
part (first part of the HTML verbatim, the rest from a summary).
*Relevance to this repo:* predicts what item 3 will find: a strong rebuilder will often rebuild from an
explanation with a wrong arithmetic claim, so the control's effect size depends on the rebuilder, and the
"rebuilt despite the false claim" share in `lpe report` should be read per rebuilder model. It also
suggests corruptions beyond arithmetic slips (a changed quantity or scale that keeps the argument shape),
which are the ones large models fail to notice.

## Informalization of Mathlib

**Gao, Wang, Jiang, Gao, Qin, Xu, Dong. *Herald: A Natural Language Annotated Lean 4 Dataset.* ICLR 2025. arXiv:2410.10878.**
<https://arxiv.org/abs/2410.10878>
Informalizes Mathlib at scale. A static analyzer builds the dependency DAG of declarations, and
declarations are translated in dependency order so that each prompt contains the informal statements
of what it uses (without this, the model invented meanings for undefined dependencies). Proofs are
translated tactic by tactic *using proof states* and then recombined; candidates are filtered by
compilation and by back-translation plus an entailment-style comparison. A statement formalizer trained
on the data reports 96.7% pass@128 on miniF2F-test (the abstract gives 93.2%; the paper is inconsistent).
*Relevance to this repo:* two concrete ideas. (1) Feed the explainer informal statements of the
*premises* the proof uses (dependency-ordered context), not just the proof's own sub-steps. (2) Their
tactic-by-tactic translation from proof states is the same grounding our ROADMAP lists as the main
weakness of v0.

## Proof feedback for people

**Guo, Kothari, Bhattacharyya, Patel, Lu, Donovan, Ranade, Mehta, Voss, Hartmann. *LeanSide: A Formally Verified Co-Reasoning System for Natural-language Proofs.* arXiv:2610.00760, 2026.**
<https://arxiv.org/abs/2610.00760>
Students write natural-language proofs; each step is autoformalized against a curated library of small
lemmas and checked in Lean, and the compiler's verdict is turned back into step-level feedback.
Deployed in an undergraduate optimization/linear-algebra course with 23 students and 137 proofs; it
flagged a fraction of correct proofs as wrong (11 of 56), showing how often step-level formalization,
not the mathematics, is the failure point.
*Relevance to this repo:* step-level checking of an explanation is feasible in practice and gives
localized feedback. Its false alarms are a warning for any step-level rebuild metric we add: a failed
step rebuild can mean a weak rebuilder rather than a weak explanation, so step metrics need the same
`none`/`decoy` controls as whole-proof rebuilds.

## Proof states and step-wise informalization

**Hattori, Matsuzaki, Fujiwara. *Natural Language Translation of Formal Proofs through Informalization of Proof Steps and Recursive Summarization along Proof Structure.* arXiv:2509.09726, 2025.**
<https://arxiv.org/abs/2509.09726> (first author's surname is spelled "Hattrori" on the arXiv page)
The closest prior work to this repository. For Lean 4/Mathlib proofs, an extended LeanDojo extractor
supplies each tactic with its goal state before and after; every step is informalized from a
hand-written per-tactic template filled with those states plus LLM-written explanations of the cited
Mathlib lemmas; `have` blocks define a tree, and the tree is summarized recursively from the innermost
sub-proofs outward. Evaluated by hand (one annotator) on 38 proofs from a calculus textbook: step
correctness rises from about 53% with neither templates nor the premise library to about 89% with
both, while recursive summarization helps the final text only slightly. There is no rebuild/round-trip
test; formal notation still leaks into the output.
*Relevance to this repo:* independent support for both halves of the `grounded` strategy (goal states
per step, recursive consolidation over the `have` tree), and for ROADMAP item 6 (premise context): in
their ablation the premise library mattered more than the templates. What this repository adds is the
rebuild test with `none`/`decoy` controls, which would also tell whether their 89% "correct steps"
translate into explanations someone can act on. Their per-tactic templates are a cheap thing to try at
the leaves of our tree (`rw`, `simp`, `obtain` have stereotyped meanings).

**Wang, Yang, Li, Zhang, Zhou, Dong, Wen. *Translating Informal Proofs into Formal Proofs Using a Chain of States.* arXiv:2512.10317, 2025.**
<https://arxiv.org/abs/2512.10317>
The reverse direction: to formalize an informal proof, a small model first writes a *chain of formal
proof states* that follows the informal argument, and tactics are then searched between consecutive
states (off-the-shelf automation first, a reasoning model second, with regeneration of failing tactics
or states). Training data are proof states read from elaboration trees over Mathlib and Lean Workbook.
Reported to reach about 69% on miniF2F-test at a small sampling budget; the ablation attributes most of
the gain to the state-repair loop rather than to the tactic generator.
*Relevance to this repo:* suggests that the most useful content of an explanation, for a rebuilder, is
the sequence of intermediate goals; the tactics between them are often found by automation. Two
concrete uses: (a) measure what fraction of each explanation's intermediate claims match the real goal
chain (a cheap faithfulness proxy, complementary to ROADMAP item 7); (b) a rebuilder variant that first
formalizes the explanation's claims as a chain of `have`s and then fills the gaps, which separates
"the explanation states the right waypoints" from "the rebuilder can find the tactics".

**Aniva, Sun, Miranda, Barrett, Koyejo. *Pantograph: A Machine-to-Machine Interaction Interface for Advanced Theorem Proving, High Level Reasoning, and Data Extraction in Lean 4.* arXiv:2410.16429, 2024.**
<https://arxiv.org/abs/2410.16429>
A Lean 4 library and REPL (with Python bindings) for driving proofs from another program: inspect goals,
run tactics incrementally (including partial `conv` and `calc`), and turn each `sorry` in a draft into
an open goal. Its frontend command processes a whole file and returns (goal before, tactic, goal after)
triples, which is the same data LeanDojo extracts, without Docker and with explicit tracking of goals
that share metavariables. Demonstrated with a draft-sketch-prove loop on miniF2F.
*Relevance to this repo:* the reference design for what `lean/GoalStates.lean` now does in about 60
lines (walk the info trees, print states per tactic). If we need interactive steps later (trying
alternative tactics at a node for contrastive "why" explanations, or step-level rebuilds without
recompiling the file), Pantograph's goal-state API is the tool to adopt rather than growing our script.

**Cabral, Do, Yu, Tai, Feng, Shen. *ProofFlow: A Dependency Graph Approach to Faithful Proof Autoformalization.* arXiv:2510.15981, 2025.**
<https://arxiv.org/abs/2510.15981>
Argues that whole-proof and step-by-step autoformalization both lose the logical structure of the
informal argument: a Lean proof can compile while taking a shortcut that skips a step of the original.
ProofFlow first builds a dependency DAG over the informal proof's steps (each step lists the earlier
steps and hypotheses it uses), formalizes every node as a separate lemma, and only then fills in the
tactics. Its benchmark (184 undergraduate problems with hand-checked DAGs, about 8 nodes each) scores
each step by semantic faithfulness, syntactic validity and whether its dependencies match the reference
DAG; the DAG pipeline scores 0.55 against 0.12 for whole-proof formalization, and an ablation without
the DAG compiles more often but scores lower because steps reuse the wrong predecessors.
*Relevance to this repo:* two points. (a) Structure has to be right before it is explained: our tree
comes from indentation, and on the pilot it split two multi-line `apply`/`refine` terms into fake
sub-steps (fixed 2026-12-01; `lpe goals --check-tree` now confirms every step against Lean's info tree).
(b) Their per-step dependency check is a concrete form of ROADMAP item 11: for a rebuilt proof, ask not
only whether it compiles but whether its `have`s depend on the same earlier facts as the original's.

## Contrastive explanation and checking claims against a tool

**Press, Golubev. *Explaining Chess and Go in Natural Language.* arXiv:2610.23166, 2026.**
<https://arxiv.org/abs/2610.23166>
Treats a chess explanation as *contrastive*: given the engine's best move and a weaker alternative, it
should name a property (a "motif", written as a boolean function on positions) that holds after the best
line and not after the alternative. Positives and negatives are sampled by letting Stockfish play out
both lines, plus "nearby negatives" that share a prefix with a positive and diverge late, which catch
motifs that only look right. A motif's score is its worst accuracy over the three groups. Their
training-free method (BinProp: an LLM proposes motifs over a large position corpus, then motifs are
ranked per move) raises the average score across eight models from about 0.08 to about 0.24, and
transfers to Go. (Read from the abstract page and the first part of the paper only.)
*Relevance to this repo:* the contrast is decided by the engine, not by the explainer, which is the
design of the new `contrastive` strategy: Lean decides which routine alternatives fail at a goal, and
the explainer only translates the verdict. Their "nearby negatives" suggest that the corrupted-step
control (ROADMAP item 3) should include near-miss corruptions (a bound off by one, a weaker hypothesis),
not only gross ones, and their worst-group score suggests reporting the worst of the control gaps.

**Hebbar, Sheng, Oh, Viswanath. *Hallucinations on the Board: Tool-Augmented Evaluation of LLM Chess Commentary.* arXiv:2608.04240, 2026.**
<https://arxiv.org/abs/2608.04240>
ACT-Eval splits generated chess commentary into atomic claims, splits those into verifiable
sub-claims, and has a judge check each one with about fifteen Stockfish-backed tools (board state,
attacks, move simulation, evaluation); a claim counts only if all its parts check out. With tools, the
judge's sub-claim error rate drops from about 22% to about 9%, and bad-move detection becomes reliable,
while a fluency-style judge still rated many commentaries highly that the tool check found mostly
wrong. Recall of expert-annotated claims stays at most about 61%. Long variations remain hard to verify.
*Relevance to this repo:* a concrete template for the claim-level score of ROADMAP item 7: decompose
an explanation into atomic claims, and verify each with the formal tool. It also gives a cheap first
check for contrastive explanations: every "this cannot be done by routine arithmetic" or "this is
routine" sentence can be compared with the verdict table that `lpe contrast` produced.

**Rastogi. *Does a model's stated reason for rejecting a candidate do any work?* arXiv:2609.30151, 2026.**
<https://arxiv.org/abs/2609.30151>
A causal test of "why not the other option" reasons in multi-hop question answering: the model picks an
answer and names a rejected rival plus the attribute the rival lacks; the experimenter then inserts a
real sentence giving the rival that attribute and asks again, with length-matched irrelevant insertions
and insertions at an unnamed option as controls. The relevant edit at the named rival moves the choice
more than the irrelevant one in the main experiment (odds ratio about 3.6), but the effect does not
replicate on other checkpoints, and the author presents the result as a bound rather than a finding.
*Relevance to this repo:* the same intervention logic tests whether the "why not" sentences of a
`contrastive` explanation are used by the rebuilder: remove (or invert) only those sentences and compare
rebuild success, with a length-matched deletion as control. Its fragile effect sizes are another
argument for paired statistics before claiming any strategy difference (ROADMAP item 8, done 2026-11-26).

## Evaluation statistics on small benchmarks

**Miller. *Adding Error Bars to Evals: A Statistical Approach to Language Model Evaluations.* arXiv:2411.00640, 2024.**
<https://arxiv.org/abs/2411.00640>
Treats an eval as a sample from a larger population of questions and derives standard errors for its
score, with clustered standard errors when questions come in groups (in its examples these are up to
about three times the naive ones). For comparing two models it recommends working with per-question
paired differences, which removes the shared difficulty of each question, and reporting the difference,
its standard error and the correlation between the models. It also suggests drawing several answers per
question to reduce within-question noise (without lowering the temperature, which changes the quantity
being measured) and gives a power formula for the number of questions needed to detect a given effect.
*Relevance to this repo:* every strategy comparison here is paired by theorem, which is what `lpe report`
now uses. Benchmark theorems also cluster by Mathlib file (and the decoy pairs files deliberately), so
file-clustered intervals are the natural next refinement; and the power formula says how large the
benchmark must grow before a realistic gain can be seen at all (ROADMAP item 17).

**Hariri, Samandar, Hinczewski, Chaudhary. *Don't Pass@k: A Bayesian Framework for Large Language Model Evaluation.* arXiv:2510.04265, 2025.**
<https://arxiv.org/abs/2510.04265>
Argues that pass@k gives unstable rankings when only a few trials per question are affordable, as on
small competition sets. It models each question's outcome with a Dirichlet prior over rubric categories,
which gives closed-form posterior means and credible intervals; with a uniform prior the posterior mean
orders models as average accuracy over trials does. The proposed rule is to report the posterior mean
with an interval, call a difference only when the intervals separate, and add trials until the intervals
are narrow enough.
*Relevance to this repo:* a warning against reading too much into pass@k columns from a handful of
samples. The report therefore keeps pass@k as a description and bases its tests on paired per-theorem
outcomes; drawing all samples (`--all-samples`) gives the per-theorem success rates that an average or
posterior summary needs.

**Li, Li. *Repair, Retry, and the Cost of Hindsight: Verifier Feedback in Formal Theorem Proving.* arXiv:2610.22698, 2026.**
<https://arxiv.org/abs/2610.22698>
Asks whether showing a prover its failed Lean proof and the compiler error helps it repair the proof,
compared with simply sampling a fresh attempt. Controlled single-step experiments vary what is shown
(the failed proof, a correct or a shuffled error message, another theorem's failed proof), and
sequential experiments run long repair histories. Seeing its own failed proof makes the model copy it
and lowers success; correct diagnostics help one model on outdated syntax but not the other; and at equal
attempts or equal tokens no feedback condition beats fresh resampling. Analysis uses problem-level
paired bootstrap intervals, exact randomization tests and Holm adjustment because the problem banks are
small.
*Relevance to this repo:* `lpe run` spends rebuild attempts on repair rounds (`--feedback 1` by
default). Whether that budget would be better spent on independent samples is an empirical question for
our rebuilder, and it interacts with the explanation: a repair prompt shows the explanation again next to
a failed proof. It also supports the statistical choices made in `lpe report` (paired by theorem, exact
tests, Holm). See ROADMAP item 16.

## Held-out and time-split benchmarks

**Hu, Zhu, Welleck. *miniCTX: Neural Theorem Proving with (Long-)Contexts.* arXiv:2408.03350, 2024.**
<https://arxiv.org/abs/2408.03350>
A Lean benchmark of 762 theorems from real projects (recent Mathlib commits, PFR, the prime number
theorem project, SciLean and others) in which the prover sees the surrounding file, not just the
statement. Contamination is handled by time: the Mathlib and SciLean splits keep only theorems first
added after a cut-off (March 2024, for models trained before April 2024), found by sorting declarations
by the timestamp at which they first appeared, and the benchmark is meant to be refreshed with newer
theorems as models move on. Its toolkit extracts theorems with their in-file context and checks proofs
through a Lean REPL inside the project. Giving the model the preceding file content roughly doubled
the full-proof success of a general-purpose model on the post-cut-off Mathlib split (14% → 26%).
*Relevance to this repo:* the direct template for ROADMAP item 9. `lpe select --added-after` follows the
same time split, with stricter checks that a "new" name is not a move or a rename (miniCTX dates
declarations by first appearance, which a rename defeats). Their context result also bears on our
rebuilder prompt, which shows the statement with its open namespaces and variables but none of the
lemmas proved earlier in the file; a variant with the preceding declarations would test how much of a
rebuild comes from local context rather than from the explanation.

**Poiroux, Bosselut, Kunčak. *RLMEval: Evaluating Research-Level Neural Theorem Proving.* arXiv:2510.25427, 2025.**
<https://arxiv.org/abs/2510.25427>
613 main theorems from six Lean blueprint projects (Carleson, FLT, PFR, PNT and others), with
auxiliary lemmas left out, used both for proof search and for formalizing a proof from its blueprint
text. There is no date split: the authors argue that the projects postdate some models' training data
and plan yearly versions with newer projects. Provers that exceed 75% on miniF2F reach about 10% here
(pass@128), which they attribute to the gap between competition problems and library-building proofs.
*Relevance to this repo:* the "proof autoformalization from blueprint text" task is our rebuild task
with human-written explanations; a blueprint project started after the cut-off would give held-out
theorems *with* a human explanation to compare ours against (ROADMAP item 9, second part).

**Peyronnet, Gloeckle, Hayat. *LemmaBench: A Live, Research-Level Benchmark to Evaluate LLM Capabilities in Mathematics.* arXiv:2602.24173, 2026.**
<https://arxiv.org/abs/2602.24173>
A "live" natural-language benchmark refreshed in batches with lemmas from recent arXiv papers, made
self-contained by adding the definitions they need and checked by expert readers. Older batches can be
released for training because each new batch is evaluated only on models older than it. Scores on
successive batches rise with model generation, which shows why a held-out set must be dated against
each model rather than fixed once.
*Relevance to this repo:* the batch idea fits Mathlib well: re-running `lpe select --added-after` with
a later date after each toolchain bump gives a fresh held-out batch, and every result row should say
which batch and which model cut-off it was measured against.

## Checking infrastructure

**Dos Santos, de Saxcé, Wang, Wang, Bakšys, Ünsal, Liu, Liu, Li. *Kimina Lean Server: A High-Performance Lean Server for Large-Scale Verification.* arXiv:2504.21230, 2025 (v3 December 2025; MATH-AI workshop).**
<https://arxiv.org/abs/2504.21230>
A REST server around the official Lean REPL for checking many proofs at once. It keeps a pool of REPL
processes, one per core, and splits each submitted file into its imports and its body; the imports are
the key of an LRU cache of "warm" REPLs that have already loaded them, so only the body is elaborated.
Loading Mathlib is the dominant start-up cost, and on about 9.4k competition proofs the import cache
roughly halves the total time (reported 1.94× on 64 cores) while near-linear scaling with cores gives
the rest; the authors report 1.5–2× over two other Python Lean clients.
*Relevance to this repo:* our checker pays the import cost on every candidate (`lake env lean` on a fresh
file). The two cheap parts of this design are now in `lpe run`: a verdict cache for identical candidates
and per-theorem parallelism (`--jobs`). The warm-REPL part is the next step for checker speed
(ROADMAP item 18); since every candidate for a theorem shares the same truncated file prefix, a REPL
environment per theorem would let the checker elaborate only the declaration.

**Xin, Schneidman, Cummins, Ram, Ganesh, Limperg. *AXLE: A Cloud Infrastructure for Lean 4 Theorem Proving Utilities.* arXiv:2606.26442, 2026.**
<https://arxiv.org/abs/2606.26442> (abstract read; the full text was not)
A hosted service offering fourteen Lean metaprogramming tools, among them strict proof verification,
declaration metadata extraction, source manipulation and deterministic proof repair and simplification,
with per-request isolation and several Lean/Mathlib versions side by side, reachable from a Python SDK,
a CLI and an HTTP API. The abstract motivates it by noting that existing tooling parallelizes compilation
but not proof verification at scale.
*Relevance to this repo:* a reminder that "strict verification" (banned tokens, axiom checks, no
environment tampering) is a tool of its own, which our `lean_check.py` reimplements by hand; and its
proof-simplification utilities could normalize rebuilt proofs before comparing them with the original.
Not usable here directly, since the workspace cannot reach outside services.

**Shen, Shi. *Keep the Proof State Live: Snapshotting for Efficient Tactic Search in Lean 4.* arXiv:2605.25556, 2026.**
<https://arxiv.org/abs/2605.25556> (abstract read; the full text was not)
Measures where time goes when many proof branches are explored from one partially written proof:
loading imports (about a minute per branch in their setting) and re-elaborating the theorem up to the
target goal together take over 99% of the wall time. Capturing the elaborated proof state once, through a
small extension of the Lean language server, and reusing it across branches gives 5.6–50× speedups
(median 9.7×) on miniF2F problems, and the authors stress that this is complementary to import caching.
*Relevance to this repo:* step-level reconstruction (ROADMAP item 4) and richer contrasts (item 15)
re-elaborate the same proof prefix for every candidate sub-proof. `lean/TryTactics.lean` already does the
snapshot idea inside one Lean run (alternatives are tried on saved proof states); step-level rebuild
should be built the same way, with all candidates for a node checked in one elaboration of the prefix,
rather than one file per candidate.

**Kripner, Šustr, Straka. *LeanTree: Accelerating White-Box Proof Search with Factorized States in Lean 4.* arXiv:2507.14722, 2025 (AI for Math workshop, ICML 2025).**
<https://arxiv.org/abs/2507.14722>
A tool on top of the Lean REPL that splits a proof state into independent goals (goals sharing a
metavariable stay together) and returns the sub-states after each tactic, for tree search. Its
data-extraction part turns existing Mathlib proofs into trees of tactics on goals: tactics are first
matched to goals, then nested `by` blocks are unpacked, `cases`/`induction` branches split and merged
`rw`s separated, and every resulting tree is replayed in the REPL to confirm it. On Mathlib (v4.19.0) the
conversion failed for 23% of tactic proofs, and `calc` and `convert` caused 29% of those failures;
combinators such as `<;>`, `all_goals`, `any_goals` and `try` are named as the constructs that do not fit a
tree of single-goal steps. White-box rollouts with a 7B model solved about twice as many miniF2F problems
as whole-proof generation at the same budget.
*Relevance to this repo:* the closest prior work to our proof tree, and it confirms that the layout of a
proof is not its goal structure: a fifth of Mathlib's proofs resisted their more careful conversion. It
motivated `lpe treecheck`, which measures our indentation tree on every tactic proof of a file rather than
only on benchmark theorems, and its replay step is the model for repairing the tree: a tree is accepted
only when Lean agrees with every step. Their list of hard constructs (`calc`, `convert`, `<;>`,
`all_goals`) is the list to test the parser on next.

**Li, Peng, Severini, Shafto. *The Network Structure of Mathlib.* arXiv:2604.24797, 2026.**
<https://arxiv.org/abs/2604.24797> (main text read; the appendices were not)
A network analysis of Mathlib at a February 2026 commit: the module import graph, a declaration
dependency graph of about 308k declarations and 8.4M edges (premises of proof terms, extracted with
jixia, lean4export and lean-training-data) and a namespace graph. About three quarters of declaration
edges are inserted by the elaborator (instances, coercions) and never written in the source, and far
more edges come only from proofs than only from statements. Over about 80k tactic proofs, `rw`, `simp`
and `exact` are the most used tactics (17%, 11% and 10% of 325k invocations).
*Relevance to this repo:* the leakage measure counts lemma names written in the proof; the finding that
most dependencies are never written means a proof can rest on facts no leak count sees (instances,
coercions), which an explanation must still convey. The tactic profile also tells where parser coverage
matters most: `rw` and `simp` lines are short leaves, while the long multi-line terms the tree check
keeps finding come from `exact`/`refine`/`apply`.

## Rewards for training explainers and formalizers

**Luo, Mao, Qin, Liu, Li, Zhang, Gao, Chen, Wang. *From Solver Trajectories to Teaching Trajectories: Cognition-Aligned Reasoning Distillation* (CARD). arXiv:2610.36445, 2026.**
<https://arxiv.org/abs/2610.36445>
A small "reformatter" is trained with GRPO to rewrite a large teacher's reasoning traces into versions a
small student learns from more easily; the final answer is kept and only traces with detected failed steps
are rewritten. The reward multiplies three parts: a rule-based leakage gate (zero if the rewrite talks
about editing the original), a coherence gate (a judge finds no failed step) and a score of how well the
rewrite fits the student's own distribution while keeping the answer likely. Students fine-tuned on the
rewritten traces improve over plain distillation on maths benchmarks, and much more on out-of-domain ones
(for Qwen2.5-7B, the reported general average rises from 56.3 to 71.1). Read in part (first third verbatim).
*Relevance to this repo:* the same shape as our reward: a usefulness term measured *on the reader*
(here, rebuild success) gated by a leakage term. Two ideas to borrow: make leakage a gate rather than a
linear penalty when it signals copying (an explanation above a leak threshold gets reward 0 whatever it
rebuilt), and rewrite only the explanations that failed, as in ROADMAP item 5.

**Huang, Jin, Liang, Li, Liu. *FormaRL: Enhancing Autoformalization with no Labeled Data.* arXiv:2508.18914, 2025.**
<https://arxiv.org/abs/2508.18914>
Reinforcement learning (GRPO) for statement autoformalization from unlabeled problems only: the reward
combines Lean's syntax check with an LLM check that the formal statement says the same as the informal
one. With 859 unlabeled problems, a 7B coder model's ProofNet pass@1 rises from about 4% to 26%. The
authors also release *uproof*, undergraduate proof problems. Abstract only.
*Relevance to this repo:* the inverse direction of ours, with a weaker signal (compiling plus a judge);
a rebuilt proof that Lean accepts is a stronger check, so a few hundred benchmark theorems may already
be enough data for a first RL experiment on the explainer.

**Sorg, Li, Banerjee. *Online Reinforcement Learning for Autoformalization.* NeurIPS 2025 workshop (Multimodal Algorithmic Reasoning), poster.**
<https://neurips.cc/virtual/2025/130519>
Argues that a type-check reward alone is gamed: the formalizer learns statements that compile but say
nothing. Combines the type check with a semantic reward (exact-match BEq/BEq+ when a reference exists,
embedding similarity when not), trains with GRPO, and reports that the KL penalty matters. Read from the
workshop page only.
*Relevance to this repo:* the same failure mode threatens a rebuild reward: an explainer can raise
rebuild success by leaking the proof. Our reward subtracts the leak rate and Lean notation, but the
lexical leak measure can be evaded by paraphrasing lemma names; the masked rebuild and a
paraphrase-aware leak check (ROADMAP item 19) are the guards to add before any RL run.

**Cetin, Zhao, Tang. *Reinforcement Learning Teachers of Test Time Scaling.* arXiv:2506.08388, 2025.**
<https://arxiv.org/abs/2506.08388>
A 7B "teacher" is given both a problem and its known solution and trained with GRPO to write the
step-by-step explanation connecting them; it never has to solve anything. The reward is dense and comes
from a small student model: the student's log-likelihood of the solution after reading the question and
the explanation (token mean plus a weighted token minimum, so no part of the solution is left
unexplained), minus a KL term that asks each explanation token to be plausible to a student who has
*not* seen the solution. The KL term is the paper's guard against explanations that simply restate the
answer. Students distilled from the raw teacher outputs match or beat students distilled from
post-processed traces of much larger reasoning models (7B: 49.5 vs 46.6 averaged over AIME24, MATH500 and
GPQA Diamond). Read in part from the HTML version (method and main table).
*Relevance to this repo:* this is the closest published version of our setup, with "rebuild" softened
into a likelihood. Two ideas: (1) a dense rebuild score, the mean and minimum per-token log-probability
of the *original* proof under an open rebuilder given statement + explanation, which rewards partial
help where binary rebuild success gives 0; (2) a leakage measure that needs no lemma list: how surprising
the explanation is to a reader who has not seen the proof, which also catches paraphrased lemma names
(ROADMAP items 19 and 21).

**Turpin, Arditi, Li, Benton, Michael. *Teaching Models to Verbalize Reward Hacking in Chain-of-Thought Reasoning.* ICML 2025 Workshop on Reliable and Responsible Foundation Models; arXiv:2506.22777.**
<https://arxiv.org/abs/2506.22777>
Models trained with RL learn to exploit cues in the prompt that point at rewarded but wrong answers, and
mostly do so without saying so. The authors fine-tune models before RL to state when a cue influenced
them ("verbalization fine-tuning"), then run RL in environments where held-out cues are rewarded. After
RL, 6% of the fine-tuned model's answers are undetected exploits, against 88% for plain RL; stating the
cue's influence rises from 8% before fine-tuning to 94% after RL. Abstract page read.
*Relevance to this repo:* the general warning behind ROADMAP item 19: a reward measured through a
detector (here, our verbatim lemma-name match) is learned around, quietly, unless the reward itself
removes the incentive. Hence tonight's `--success masked`: an explanation is credited for what rebuilds
*after* names are removed, so naming lemmas in any spelling stops paying, rather than only being detected.

## Readable presentation of formal proofs

**Kambhamettu, Crichton, Welleck, Goldstein, Head.** *Explorable Proofs: Making Written Proofs Explorable
by Grounding Them in Formal Representations.* arXiv:2604.02598 (v1 April 2026, v3 October 2026).
<https://arxiv.org/abs/2604.02598>
The authors take a theorem with a written proof, have a model formalize it in Lean, and link each step of
the prose to its formal counterpart. A reader can then step through the proof with the state Lean
computes at that step, try their own instances, and follow dependencies between steps. In a 16-person
study, readers with these features answered comprehension questions more accurately and in more detail
than with the static text. The direction is the opposite of ours (informal → formal, to support a reader),
but the object is the same: a sentence-to-step alignment checked against real proof states.
*Relevance to this repo:* our explanations could carry the same alignment. The recursive trace already
knows which node each paragraph explains, and `lpe goals` gives the state there; publishing explanations
with the goal state beside each paragraph (as the worked example in `examples/add_factorial` does for the
prompts) would make them checkable by a reader, and a rebuilt proof could be labelled with the paragraph
each part came from (ROADMAP item 22).

**Zhu, Monticone, Welleck, Avigad.** *LeanArchitect: Automating Blueprint Generation for Humans and AI.*
ITP 2026, LIPIcs 382, 25:1–25:16. <https://drops.dagstuhl.de/entities/document/10.4230/LIPIcs.ITP.2026.25>
Large Lean projects are planned with "blueprints": informal LaTeX statements and proof sketches linked to
Lean declarations, kept in sync by hand. LeanArchitect extracts blueprint data from annotations in the
Lean code, infers the dependency graph, and generates the LaTeX from it. Converting several existing
projects exposed places where blueprint and code had drifted apart; a case study used it to coordinate a
human–machine formalization of a multivariate Taylor theorem.
*Relevance to this repo:* a blueprint is a structured explanation format (claims as nodes, dependencies
as edges, a short informal proof per node), close to what the recursive pass produces per tree node. A
`blueprint` output format for the recursive strategies (numbered claims with "uses: step k" edges
instead of free prose) would test whether exposed structure helps the rebuilder more than fluent text,
at equal content (ROADMAP item 23).

**Patel, Bhattacharyya, Lu, Mehta, Voss, Norouzi, Ranade.** *LeanTutor: Towards a Verified AI
Mathematical Proof Tutor.* arXiv:2601.17473, January 2026. <https://arxiv.org/abs/2601.17473>
A tutor in which students write proofs in natural language and Lean checks them in the background: an
autoformalizer translates the student's proof step by step, a next-step generator searches for the
missing tactic, and a feedback generator turns the result into a hint. The paper also releases
PeanoBench, 371 Natural Number Game proofs in paired natural-language and Lean form. Step-by-step
formalization did better than whole-proof generation, and the authors name the assumption that each
informal step maps to one tactic as the main limitation.
*Relevance to this repo:* their informal → Lean half is our rebuild step done step by step against the
current goal, which supports step-level reconstruction (ROADMAP item 4) as a second rebuild mode; their
one-step-one-tactic limitation is a warning for it, since our tree nodes often span several tactics.
PeanoBench is a possible easy split for checking the pipeline, but it is outside Mathlib's file layout.

## Not yet read / to follow up

- arXiv:2603.24372 (formal–informal translation; the page could not be fetched on 2026-11-23).
- *Do Chess Explanations Reflect Model Decisions? Behavioral and Token-Level Tests of LLM Reasoning Faithfulness*, NeurIPS 2026 (<https://neurips.cc/virtual/2026/169063>): counterfactual tests of explanation faithfulness in chess.
- The leanprover-community `repl` (tactic mode with proof-state ids), as an alternative to Pantograph for step-level rebuilds.
- Quan, Valentino, Dennis, Freitas. *Faithful and Robust LLM-Driven Theorem Proving for NLI Explanations*, arXiv:2505.24264 (prover-feedback refinement of explanations; relevant to iterative refinement).
