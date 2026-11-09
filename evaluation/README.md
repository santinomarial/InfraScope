# Retrieval Evaluation

## Report-pair evaluation

Following peer feedback, the primary evaluation can now start from a bug report rather than a hand-written keyword query. Create a frozen dataset with `prepare-pairs`, then run `evaluate-pairs`. The original query-based workflow is retained below for comparison with the first prototype.

```sh
python3 infrascope.py prepare-pairs --repo redis/redis --max-seeds 20 --output data/pairs-new.json
python3 infrascope.py evaluate-pairs --dataset data/pairs-new.json --k 5 --output data/pair-results-new.json
```

The preparation step selects seed reports spread across the dates of available linked pairs. You can supply repeated `--seed NUMBER` arguments instead. Each case contains explicit references with source URLs and a review pool formed from known references plus both methods' top results. Missing links do not create negative labels.

Both ranking methods use the same automatically extracted terms and the same earlier candidate reports. Explicit URLs and issue numbers are removed from retrieval text. A temporary index contains only older records, so later reports cannot influence the rankings or term statistics. The baseline uses stemmed BM25 with equal title/body weights. The comparison changes only the title weight to 2. This tests the weighting choice, not an AI model.

Labels for each pair begin as `unreviewed`. Fill in the case's `reviewer` and a pair's `reason` before choosing:

- `unrelated`: evidence supports different problems.
- `shared_symptoms`: similar symptoms, without evidence of a shared cause.
- `same_cause`: evidence supports a shared underlying cause; this may be a duplicate rather than a recurrence.
- `recurrence`: evidence supports the same cause returning after an effective fix. Record the relevant versions, fix, and later failure.
- `uncertain`: evidence cannot resolve the relationship.

The report includes **known-link recall at k** and **reciprocal rank** to measure whether explicitly connected older reports are retrieved. These weak labels are not proof of recurring bugs. A generic mention, a duplicate, and an actual regression can all create references.

**Reviewed causal recall** uses only pairs labeled `same_cause` or `recurrence` as positives. **Reviewed causal precision** divides retrieved positives by k and remains null if returned pairs are uncertain/unreviewed or outside the review pool. An incomplete review pool cannot establish overall precision or recall for Redis history. Inspect the returned IDs when increasing k beyond the preparation pool size.

The dataset freezes current titles and descriptions, including possible later edits. It constrains candidate creation dates but does not recreate knowledge available when the seed originally opened. Linked seeds are deliberately enriched for observable relationships. Add difficult unlinked cases and independently reviewed negatives before claiming general relationship accuracy. Keep a separate set of cases for final evaluation rather than tuning and scoring on the same cases.

This milestone asks whether ranked keyword search returns useful reports for an investigation query. It does **not** evaluate whether two reports prove a recurring bug or share a root cause.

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
