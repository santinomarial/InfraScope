# Changes Following Heemy Kalam's Feedback

## November 15 Critique Follow-up

1. **Build the missing model component.** Added an optional OpenAI pair judge with a configurable model, five relationship labels, cited excerpts, and missing-evidence fields. Inputs exclude reference annotations. Invalid citations and incomplete causal evidence requirements fall back to uncertainty. A model claim always remains provisional. The main task is now framed as helping a developer investigate a report; reliable recurrence detection remains an unproven goal.
2. **Compare a distinct method.** Added BM25 followed by model reranking over the same candidate pool, alongside agreement and evidence-error measurements. Precision comparisons require complete predictions and resolved reference labels for both methods on the same cases. Live performance has not been measured: there is no configured API key. Preparing 65 evidence packets is a dry run, not a substitute for that experiment.
3. **Remove log noise.** New queries and candidate indexes remove fenced-code and routine-log noise while retaining error lines. New reference extraction excludes passing test lines. All four incidental references disappear under that filter. Original rankings remain reproducible through the legacy query strategy; the focused development results are saved separately and have unresolved precision because new candidates lack labels.
4. **Arrange independent labeling.** Prepared a blind 20-pair packet and an agreement checker. A human has not completed it. AI-assisted annotations remain explicitly identified.
5. **Reserve unseen cases.** Reserved eight unlinked seed cases with all labels unreviewed, excluding every endpoint from the development pairs and every explicit frozen-body link endpoint. These cases have no reported evaluation results and must not be used for tuning.
6. **Shorten documentation.** Reduced the README to the purpose, one main workflow, current results, and limits. Moved detailed commands and model evaluation instructions into `docs/`.
7. **Choose one entry path.** Present `trace` → `case-report` first; `--judge` adds model analysis to that workflow. Data collection and evaluation commands are documented as supporting tools.
8. **Publish reproducible work.** Include the reviewed labels, saved development results, judge code, review templates, and tests together in version control. Credentials, local databases, and model-run packets remain excluded.

The critique's 0.08 precision applies to only five fully resolved development cases; it is not a general estimate of false leads per user. Zero recurrence labels describe the reviewed pairs, not every possible relationship among 676 reports. Older-only candidates prevent one kind of future leakage, but current report text and later comments still make this retrospective analysis.

The [judge guide](judge.md) documents what is implemented and what still needs a live model run. The [evaluation guide](../evaluation/README.md) includes the three original raw-link miss analyses, independent review procedure, and held-out reservation.

## Connect Search and Investigation

The new `trace` command starts from a report, extracts search terms, retrieves older candidates, and collects their discussions and linked PRs. `case-report` combines those histories into one timeline with source links. It shows explicit references between reports and whether referenced PRs merged before the seed report opened.

```sh
python3 infrascope.py trace --repo redis/redis --issue 16085 --candidates 2
python3 infrascope.py case-report --repo redis/redis --issue 16085
```

The live check searched 666 earlier reports. It selected #16078, with three reference observations connecting it to #16085, and #8828, a keyword candidate without an explicit connection in the collected evidence. The second candidate has a referenced PR merged before the seed report. That chronology alone is insufficient to establish recurrence, so the report leaves the causal conclusion unresolved.

Saved histories are reused unless `--refresh` is requested. Each source's collection timestamp, pagination limits, unavailable links, and retrieval failures are visible. Reports created after the seed are excluded from candidate retrieval. The timeline can include later follow-up discussions, and current report text is used; this is a retrospective investigation rather than a reconstruction of knowledge at the original reporting date.

## Expand the Corpus and Evaluate Report Pairs

The original 16-report sample is retained. Additional collection used separate yearly searches from 2016 through 2025:

- Redis's `class:bug` label yielded 18 reports.
- Reports with `bug` in the title yielded 650 reports, capped at 100 per year.
- After deduplication and inclusion of existing investigation records, the frozen evaluation corpus contains 676 reports spanning 2016–2026.

The [collection manifest](../evaluation/historical-collection.json) records per-year queries, counts, caps, and API completeness flags. The sample favors the earliest matching reports in each year. Titles and labels select candidate bug reports; they are not independent validation of the reports' claims.

The [pair dataset](../evaluation/redis-pairs.json) contains 10 seed cases and 65 reviewed pairs. The original 55 pairs received AI-assisted evidence review, and ten unrelated contrast pairs were added. Each judgment includes a reason and excerpts located in the frozen reports. Labels are 55 unrelated, five shared symptoms, three same cause, and two uncertain. These are development annotations, not independently verified human labels. The [review list](../evaluation/pair-review.md) records every decision.

Eleven pairs retain raw reference evidence, but four references appear only in passing test output. One unlinked pair, #14441/#14304, describes the same unsupported Illumos `ps j` invocation. This demonstrates why a GitHub mention cannot supply a causal label and why missing links cannot supply a negative label.

Evaluation compares unweighted BM25 with title-weighted BM25 using the same terms, stemming, text, and earlier-report pool. URLs and issue-number references are removed from retrieval text to reduce trivial matching. The temporary index excludes later reports from term statistics as well as results.

```sh
python3 infrascope.py evaluate-pairs --dataset evaluation/redis-pairs.json --k 5
```

Both methods achieved **0.70 mean known-link recall at 5** over the ten cases. Both retrieve all three labeled same-cause matches in their top five. Mean causal precision is 0.08 across only five fully resolved cases; the other five have uncertain or shared-symptom results and are excluded. No pair establishes an effective fix followed by the same bug returning, so recurrence recall remains null. The [saved results](../evaluation/redis-pair-results.json) include counts, annotation provenance, and each ranking. No title-weighting improvement is demonstrated. The added negatives are outside the existing top five and do not change rankings.

## Validation and Remaining Work

All 83 automated tests passed. Coverage includes yearly sampling, older-only candidates, reference masking, pair-label requirements, cached/offline investigations, timeline deduplication, and report export. Judge tests cover citation fabrication, missing causal evidence, later-edited fix comments, structured API requests, refusals, incomplete responses, API failures, interrupted runs, dataset binding, missing reranking judgments, and blind-review preparation. The connected GitHub workflow was previously checked live; the new OpenAI workflow has only mocked API tests and dry-run evidence preparation. Original Redis failures were not reproduced.

The evidence review, ten additional negatives, configurable LLM classifier, and reranking evaluation code are implemented. Independent human verification, resolving the seven symptom-only/uncertain pairs, labeling the reserved held-out cases, and live model evaluation remain. Ten linked development cases are too small and too biased toward observable references to establish general recurrence-detection accuracy. Embedding retrieval and a graphical interface remain future work.
