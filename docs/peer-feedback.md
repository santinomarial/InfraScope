# Changes Following Heemy Kalam's Feedback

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

The [pair dataset](../evaluation/redis-pairs.json) contains 10 seed cases and 55 review pairs. Eleven pairs contain explicit reference evidence with source links. All causal labels remain unreviewed. The [review list](../evaluation/pair-review.md) provides a readable index of the reports and references.

Evaluation compares unweighted BM25 with title-weighted BM25 using the same terms, stemming, text, and earlier-report pool. URLs and issue-number references are removed from retrieval text to reduce trivial matching. The temporary index excludes later reports from term statistics as well as results.

```sh
python3 infrascope.py evaluate-pairs --dataset evaluation/redis-pairs.json --k 5
```

Both methods achieved **0.70 mean known-link recall at 5** over the ten cases. The [saved results](../evaluation/redis-pair-results.json) include each ranking and score. This is evidence of link recovery, not causal accuracy or an improvement from title weighting.

## Validation and Remaining Work

All 57 automated tests passed. New coverage includes yearly sampling and interrupted collection, older-only candidates, reference masking, pair-label requirements, cached/offline investigations, shared-event deduplication, and combined report export. The connected workflow was also checked on live Redis data.

The next evaluation work is to review the 55 pairs, add difficult unlinked pairs and independently reviewed negatives, and reserve separate cases for final testing. Ten linked seed cases remain too small and too biased toward observable references to establish general recurrence-detection accuracy. An LLM classifier and semantic retrieval remain future work.
