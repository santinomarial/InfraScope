# Retrieval Evaluation

## Model judge and independent review

The [judge guide](../docs/judge.md) describes the configurable OpenAI classifier, exact-excerpt checks, bounded calls, and BM25→judge reranking. A [dry-run preflight](judge-preflight.json) prepared the 65 annotated pairs without model calls. **Live model agreement, citation-error rates, and reranking performance remain unmeasured.** No API key was configured during implementation. Only two pairs had both histories cached; collect missing history before making claims about timeline-assisted classification.

The [blind review template](human-review-20.json) contains 20 pairs with report text, empty labels, and no AI reasons or rankings. Give a copy to an independent person without showing `redis-pairs.json` or `pair-review.md`. They should read both reports, enter their name in `reviewer`, choose a label, and explain the supporting or missing evidence in `reason`. Ambiguity should remain `uncertain`; do not pressure the reviewer to agree. Selection is stratified across seeds and relationship types, not a population sample. The code prepares this task; it does not pretend a human has completed it.

```sh
python3 -m review_tasks compare --dataset evaluation/redis-pairs.json --review evaluation/human-review-20.json
```

Until labels are entered, agreement is null. A filled reviewer name does not by itself establish independence.

[reserved-holdout.json](reserved-holdout.json) reserves eight seed cases, excluding all development-pair endpoints and all endpoints of explicit references found in frozen bodies. Candidates and labels are unreviewed. Unlinked here means no observed body reference, not proof that no relationship exists; missing discussions and semantic duplicates remain limitations. Do not inspect their outcomes or use their labels while changing prompts/retrieval. Run the frozen final method once after independent labeling. No held-out scores are reported here.

## Random public bug reports, December 2026

This check runs the live shortlist and judge on bug reports outside Redis that were not used during development. It measures whether the pipeline completes and whether its labels stay cautious on unfamiliar repositories. It does not measure recall.

**Method.** [`sample.py`](random-sample/sample.py) uses seed 20261203 to draw 20 random days in 2025. For each day it searches GitHub for `is:issue label:bug created:<day> comments:>=2`, shuffles the results, and takes the first issue from a repository with at least 200 stars, one issue per repository. [`run.py`](random-sample/run.py) runs the app's live path on each issue: load recent issues, trace with 2 candidates, discovery on, at most 3 linked lookups, judge `gpt-4.1`. Ground truth comes from GitHub timelines (`marked_as_duplicate` events and cross-referenced older issues) and issue bodies, recorded in [`github-links.json`](random-sample/github-links.json).

**Results.** All 20 issues completed (median 16 s, no judge errors). Of 40 candidates, 5 were selected by GitHub reference and 35 by keyword search. Final labels: 27 unrelated, 9 shared symptoms, 3 uncertain, 1 same cause, 0 recurrence. The judge discarded 13 of 157 quotations (8%) because they did not appear word for word in the sources. Evidence gates changed 3 proposed `unrelated` labels to `uncertain`.

| Seed issue | GitHub-recorded link | InfraScope result |
|---|---|---|
| ziglang/zig#22667 | Body says older #15057 "appears to be the same issue" | #15057 shortlisted by reference, labeled same cause |
| anthropics/claude-code#8790 | 6 older issues: #6836, #7991, #8077, #8187, #8303, #8763 | Default 2 slots: #8077 and #8187, both shared symptoms. A retrieval-only rerun with 6 candidates and 10 lookups found 4 of 6 (#8077, #8187, #8303, #8763); all 6 slots were references, and it warned that 10 references were not looked up |
| puppeteer/puppeteer#13921 | Duplicates are newer: #13924, #13938, #13999, #14289 | Not a miss; only older reports are searched |
| astral-sh/uv#11043 | Duplicate is newer: #11101 | Not a miss; only older reports are searched |
| triton-lang/triton#8764 | Links #7881, a pull request (bisected bad commit) | Not a candidate by design; pull requests are not shortlisted |

The other 15 issues have no GitHub-recorded older link. The author read the 9 shared-symptom rationales and found them reasonable, for example Dorion push-to-talk keybinding bugs and objdiff MSVC demangling failures. This is not an independent review.

**Limits.** Twenty issues is a small sample. Unlinked misses have no labels, so the absence of a GitHub link says nothing about related reports the shortlist failed to find. Two candidate slots cannot hold every link when an issue has many, as #8790 shows. Labels are model hypotheses with verified quotations, not confirmed relationships.

**Fix check on the same matches.** [`fix_checks.py`](random-sample/fix_checks.py) reran the fix check on the 40 recorded matches ([`fix-checks.json`](random-sample/fix-checks.json); GitHub records only, no model calls). It found no fix for 35, could not identify the reported version for 4, and found one fix already present: xournalpp#6316 reports 1.2.5, while PR #5583, which closes #4336 (a shared-symptoms match), is in the 1.2.5 history and in the 1.2.4 release notes. That is a lead for a possible recurrence, not a confirmed one. An earlier version of the check treated any linked pull request as a fix and produced fix verdicts for unrelated refactoring PRs; counting only PRs that use GitHub's closing keywords removed them, and the app hides fix checks for matches the review labels unrelated. On redis#14491 the check reports that 8.2.2 predates the fix for #14382 first released in 8.2.3, from a collaborator's comment, matching what the maintainer told the reporter.

**Rerun.** Print the summary offline with `python3 evaluation/random-sample/summarize.py`. A live rerun needs `GITHUB_TOKEN` and an OpenAI key in `.streamlit/secrets.toml`, and costs about 40 `gpt-4.1` requests. `run.py` skips issues already in `results.jsonl`, so move that file aside first. `sample.py` uses the `gh` CLI; GitHub search results drift over time, so the frozen [`sample.json`](random-sample/sample.json) is the reference sample.

## Query cleanup experiment

The original annotated dataset explicitly uses `query_strategy: legacy`, preserving its published rankings. New preparation and `trace` use `focused`: fenced code and routine log lines are removed, while diagnostic error lines are retained. Both the seed query and candidate text are cleaned. Source snapshots remain unchanged. New reference extraction ignores passing test lines, removing the four incidental links identified during review; original frozen link evidence remains intact for historical comparison.

[redis-focused-results.json](redis-focused-results.json) is a development-only experiment on the existing ten seeds. It retains all three labeled causal positives, but every top-five case contains unresolved reference labels, so causal precision is null. This is not evidence of a retrieval improvement. Candidate labels need review before comparing precision, and the reserved seeds must remain out of tuning.

The three original raw-link misses were not missed confirmed recurrences:

- **#7704:** the target #5998 appears in a passing ACL test. The actual report fails a CLI pipe write. Retrieving #5998 would not resolve that reported fault.
- **#8828:** #5998 again appears in a passing ACL test; the actual failure concerns `CONFIG SET bind`.
- **#14441:** both raw targets (#5998 and #13973) are passing-test references. BM25 already retrieves #14304, which has the same Illumos `ps j` error, at rank one. Raw-link recall therefore misses a useful unlinked relationship.

## Report-pair evaluation

The committed `redis-pairs.json` now contains **65 AI-assisted judgments** across the original ten seed cases: 55 unrelated, five shared symptoms, three same cause, two uncertain, and zero confirmed recurrences. All 55 original pairs were assessed; ten additional contrast pairs share vocabulary or an investigation context but describe different faults. These are development annotations, **not independently verified human ground truth**. The [review list](pair-review.md) records every decision and reason. Each pair's `review_evidence` stores source URLs and exact excerpts with offsets into the unchanged frozen bodies; these citations do not create new known links.

The three same-cause pairs are #11104/#9223 (slot migration role changes with incomplete prior fix coverage), #14441/#14304 (Illumos `ps j` failure), and #16085/#16078 (listpack back-length compatibility). None supplies evidence of an effective fix followed by the same fault returning. Four of the eleven raw reference pairs merely mention older bugs in **passing tests**. Raw link recall is retained for comparability, not treated as causal recall.

```sh
python3 infrascope.py evaluate-pairs --dataset evaluation/redis-pairs.json --k 5
```

Both methods still have 0.70 mean known-link recall at 5. Both retrieve all three labeled causal positives (1.00 mean labeled-causal recall over only three cases). Mean causal precision is 0.08 over the five cases with fully resolved top-five labels; the other five cases are excluded, so this is not an overall precision estimate. Recurrence recall is `null` because there are no recurrence positives. See [saved results](redis-pair-results.json) for denominators and per-case scores. The ten added contrast pairs are outside both methods' existing top five: they expand the annotated pool without changing these rankings. No ranking parameters were tuned during this review.

Independent review should prioritize the five shared-symptom pairs and two uncertain pairs, then audit the three causal positives. For #10950/#8706, obtain a defrag latency/failover diagnosis; for #11104/#9257, obtain the import crash stack and fix history. A recurrence label additionally requires an effective intervening fix and a later failure in a version containing it. No original Redis reproducer was run during annotation. These are development cases; a future held-out set must use new cases, not a retrospective relabeling of this sample.

Following peer feedback, the primary evaluation can now start from a bug report rather than a hand-written keyword query. Create a frozen dataset with `prepare-pairs`, then run `evaluate-pairs`. The original query-based workflow is retained below for comparison with the first prototype.

```sh
python3 infrascope.py prepare-pairs --repo redis/redis --max-seeds 20 --output data/pairs-new.json
python3 infrascope.py evaluate-pairs --dataset data/pairs-new.json --k 5 --output data/pair-results-new.json
```

The preparation step selects seed reports spread across the dates of available linked pairs. You can supply repeated `--seed NUMBER` arguments instead. Each case contains explicit references with source URLs and a review pool formed from known references plus both methods' top results. Missing links do not create negative labels. If fewer linked reports exist than `--max-seeds`, the command says so and prepares only those.

**Reproducibility.** Link evidence comes from report bodies *and* from any discussion histories saved in the database (`history_snapshots`). Preparing pairs from the frozen records alone therefore finds fewer links than the committed dataset: on an empty database, the 676 frozen records yield six linked seeds. Seeds #7704, #8828 and #14441 lose links because passing-test references are now ignored. #16085 loses its link to #16078, which came from saved histories rather than report text. Those two histories are packaged in [`examples/demo-histories.json`](../examples/demo-histories.json); load them first (the web app's **Try an example** does this) to reproduce that link. Always evaluate the committed `redis-pairs.json` when comparing against the published numbers.

Both ranking methods use the same automatically extracted terms and the same earlier candidate reports. Explicit URLs and issue numbers are removed from retrieval text. A temporary index contains only older records, so later reports cannot influence the rankings or term statistics. The baseline uses stemmed BM25 with equal title/body weights. The comparison changes only the title weight to 2. This tests the weighting choice, not an AI model.

Labels for each pair begin as `unreviewed`. Fill in the case's `reviewer` and a pair's `reason` before choosing:

- `unrelated`: evidence supports different problems.
- `shared_symptoms`: similar symptoms, without evidence of a shared cause.
- `same_cause`: evidence supports a shared underlying cause; this may be a duplicate rather than a recurrence.
- `recurrence`: evidence supports the same cause returning after an effective fix. Record the relevant versions, fix, and later failure.
- `uncertain`: evidence cannot resolve the relationship.

The report includes **known-link recall at k** and **reciprocal rank** to measure whether explicitly connected older reports are retrieved. These weak labels are not proof of recurring bugs. A generic mention, a duplicate, and an actual regression can all create references.

**Reviewed causal recall** uses only pairs labeled `same_cause` or `recurrence` as positives. **Reviewed causal precision** divides retrieved positives by k and remains null if returned pairs are uncertain, unreviewed, labeled only with shared symptoms, or outside the review pool. Similar symptoms do not establish or exclude a common cause. **Reviewed recurrence recall** uses only `recurrence` positives and is null when none exist. Summary scores include their case counts and carry the dataset's review provenance. An incomplete review pool cannot establish overall precision or recall for Redis history. Inspect the returned IDs when increasing k beyond the preparation pool size.

The dataset freezes current titles and descriptions, including possible later edits. It constrains candidate creation dates but does not recreate knowledge available when the seed originally opened. Linked seeds are deliberately enriched for observable relationships. Add difficult unlinked cases and independently reviewed negatives before claiming general relationship accuracy. Keep a separate set of cases for final evaluation rather than tuning and scoring on the same cases.

The pair workflow evaluates retrieval against supplied relationship judgments. It does not test an automatic causal classifier or establish recurrence-detection accuracy. The original keyword-query workflow follows below.

## Starter Dataset

`redis-review.json` freezes the 16 Redis issues collected during the first prototype. It contains two queries, `maxmemory shrink` and `replica output buffer`, with one judgment per report per query. Titles, descriptions, timestamps, and source links are included so later changes to the live database do not change the experiment. This is a small development sample, not a representative benchmark of Redis history.

All 32 judgments start as `unreviewed`. Neither the search algorithm nor an LLM supplies ground-truth labels.

## Review the Reports

Open `redis-review.json` and read each entry in `records`. For each case in `cases`, fill in `reviewer`, then edit the matching issue numbers in `judgments`:

- `relevant`: the report contains evidence useful for investigating the query, such as the named behavior, component, or reproduction details.
- `irrelevant`: the available report describes a different subject or only mentions a query term incidentally.
- `uncertain`: the description is insufficient or ambiguous. Do not force a yes/no decision.
- `unreviewed`: nobody has assessed this report yet.

For every reviewed label, add a `reason` identifying the supporting or missing evidence. The evaluator requires both the reason and reviewer. A shared word alone does not establish relevance, and a relevant report does not prove recurrence.

Use the frozen text to make judgments. If comments or other material from a source link are necessary, record why the snapshot is insufficient as `uncertain`; collect that evidence for a later dataset. Keep the snapshot text and queries unchanged while comparing methods. Review before inspecting rankings where possible to reduce the influence of the algorithm on your labels.

## Compare Methods

From the repository folder:

```sh
python3 infrascope.py evaluate --dataset evaluation/redis-review.json --k 5
```

The evaluator imports the snapshot into a temporary in-memory database. It compares the `list --query` baseline (reports containing every query word, newest first; reported as `all_words_baseline`) with stemmed ranked keyword search (`ranked_keywords`) using the same reports. An earlier version used whole-phrase substring matching, which returned nothing for most multiword queries and made the comparison one-sided. It never reads or modifies your live database.

Each query reports returned issue numbers, label counts, and:

- **Precision at k:** relevant results divided by the requested `k`. Unfilled result slots count as zero. The score is `null` if no decisive labels exist or any returned report is unreviewed or uncertain.
- **Recall of labeled relevant reports at k:** retrieved relevant reports divided by all reports labeled relevant in the snapshot. The score is `null` when no relevant reports are labeled. With incomplete labels, this describes only known positives, not true recall.
- **Unresolved results:** returned reports labeled uncertain or unreviewed.

Results explicitly show whether the snapshot is fully reviewed. No metric estimates missed reports outside the frozen sample. Missing matches and missing labels must not be interpreted as evidence that a bug never occurred.

## Create Another Sample

After collecting more records, export a new file:

```sh
python3 infrascope.py prepare-eval --repo redis/redis \
  --query "maxmemory shrink" --query "replica output buffer" \
  --output data/redis-review-next.json
```

This snapshots all currently stored issues for that repository and creates unreviewed judgments for each query. Existing files are never overwritten, protecting completed labels. Choose a manageable collection size before exporting.

Use this first sample to develop the method. Before claiming that a change improves retrieval generally, label additional queries that were not used to tune the method and evaluate on those separately.

## Review the pairs in a browser

Open **Independent review** in the sidebar or visit `/?view=blind-review` on the running app. An independent reviewer reads both frozen reports, chooses a relationship and explains it. Download the JSON to keep a draft or submit the completed review. Restore the draft in the same view to continue. Each browser session starts with the blank packet.

After all 20 judgments, **Compare my completed review** reveals agreement and disagreements with the original AI-assisted development annotations. To compare against fresh OpenAI predictions on exactly the same text, the project operator can run the following and upload the resulting JSON under **Compare a model run**. The command uses the shell’s configured OpenAI key and model, sends the frozen issue text, and can make up to 20 billable requests.

```sh
python3 infrascope.py judge-pairs --dataset evaluation/human-review-20.json \
  --model "$OPENAI_MODEL" --limit 20 --output data/blind-model-run.json
```

The comparison checks pair identity and evidence packets and reports how many of the 20 pairs have predictions. A partial run has a smaller denominator. The sample supports a pair-classification experiment; measuring ranking improvements requires a separately labeled retrieval pool.
