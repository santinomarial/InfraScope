# Advanced CLI reference

Start with the trace → case-report workflow in the [README](../README.md). Commands below run from the repository root.

For `trace --judge`, `judge-pairs`, and `evaluate-judge`, see the [model guide](judge.md). New `trace` and `prepare-pairs` runs use focused query cleanup; the committed historical pair dataset explicitly retains its legacy strategy. `search --query` remains a direct keyword search over stored text.

## Run It

Use Python 3.10 or newer. Run these commands from the repository folder. No additional Python packages are needed. Ranked search requires SQLite's FTS5 extension; the tool reports an error if your Python installation lacks it.

**1. Collect Redis issues:**

```sh
python3 infrascope.py collect --repo redis/redis
```

This creates `data/infrascope.sqlite3`. The database stays on your computer and is excluded from Git.

By default, collection requests one page of up to 100 of the newest GitHub records. That page can contain pull requests, which the tool excludes, so fewer than 100 issues may be stored. Use `--max-pages 3` to collect more, `--label <name>` to collect only issues with a GitHub label, and `--oldest-first` to reach older history. Public repositories can be accessed without a token; set `GITHUB_TOKEN` for a higher rate limit. If GitHub rate-limits a request, the error says when to retry.

**2. View three stored reports:**

```sh
python3 infrascope.py list --repo redis/redis --limit 3
```

**3. Filter their titles and descriptions:**

```sh
python3 infrascope.py list --repo redis/redis --query maxmemory
```

`list --query` returns reports containing every query word (case-insensitive, in any order), newest first.

**4. Repeat collection to check duplicate prevention:**

```sh
python3 infrascope.py collect --repo redis/redis
```

If the returned issues have not changed, the stored count stays the same. In the verified prototype run, collection stored 16 issues, search returned three matches, and repeating collection kept the total at 16. Live results can change as the repository changes.

## Ranked Search and Evaluation

```sh
python3 infrascope.py search --repo redis/redis --query "maxmemory shrink" --limit 5
```

`search` matches any query word and ranks results using SQLite FTS5's BM25 function, with title matches weighted twice as heavily as body matches (an untuned starting value). Words are stemmed, so "shrinking" matches "shrink" and "replicas" matches "replica". Results show excerpts with matching terms in brackets. Boolean operators, synonyms, and semantic matching are not supported.

The first search indexes existing records automatically, and later imports keep the index updated. Indexes created before stemming was added are rebuilt automatically.

The [evaluation guide](../evaluation/README.md) explains how to label the included Redis sample and compare ranked search with the `list --query` baseline. The starter sample contains 16 reports and two queries; all judgments begin as **unreviewed**. No search-quality improvement is claimed until those judgments are completed.

```sh
python3 infrascope.py evaluate --dataset evaluation/redis-review.json --k 5
```

## Historical Collection and Report Pairs

The [peer-feedback implementation notes](peer-feedback.md) record the collected sample, live investigation check, and current evaluation results.

The original 16-report example remains available for the first prototype. To build a larger sample covering older history:

```sh
python3 infrascope.py collect-years --repo redis/redis --start-year 2016 --end-year 2025 \
  --per-year 100 --bug-title --output data/redis-bugs-new.json
```

This command collects up to 100 of the earliest reports with `bug` in the title in each year. To filter by Redis's bug label instead, replace `--bug-title` with `--label class:bug`; that label covers relatively few historical reports. Titles and labels are sampling rules, not confirmation that every report describes a genuine bug. Collection saves successful years incrementally and writes a manifest with each year's query, counts, caps, and incomplete-search flags. It spaces requests to respect GitHub's search limits. This is a bounded sample across years, not a complete or random history. Use a new output filename for each run.

Create and evaluate a report-pair dataset from stored reports:

```sh
python3 infrascope.py prepare-pairs --repo redis/redis --max-seeds 20 --output data/redis-pairs-new.json
python3 infrascope.py evaluate-pairs --dataset data/redis-pairs-new.json --k 5
```

Newly prepared pairs include source links for explicit references found in report bodies and saved histories, plus search candidates for review. Their causal labels start as unreviewed. References can appear incidentally in passing test output and do not establish a causal relationship. The evaluation reports recovery of raw links separately from reviewed common-cause or recurrence judgments.

The committed [pair dataset](../evaluation/redis-pairs.json) has 676 reports and 65 AI-assisted pair judgments, including ten added unrelated examples. These annotations require independent human verification. Both retrieval methods recover all three labeled same-cause matches in their top five; no pair confirms recurrence after an effective fix. The [review notes](../evaluation/pair-review.md) explain every judgment, and the [evaluation guide](../evaluation/README.md) reports scores and their limited denominators.

Both methods search the same earlier reports using the same extracted terms, stemming, and cleaned text. The baseline is BM25 with equal title/body weights; the comparison weights the title twice as heavily. URLs and issue-number references are removed from retrieval input. Candidate creation dates precede the seed, but report text reflects current snapshots, so this is a retrospective evaluation. See the [pair-review instructions](../evaluation/README.md#report-pair-evaluation).

## Connected Investigation

```sh
python3 infrascope.py trace --repo redis/redis --issue 16085 --candidates 3
python3 infrascope.py case-report --repo redis/redis --issue 16085 --output data/redis-case-new.md
```

`trace` searches GitHub for older issues using up to two keyword queries with up to 50 results each. It also follows up to `--max-links` missing issue references from the seed's text, comments and timeline. Only earlier issues from the selected repository qualify. Explicit references take priority, and BM25 supplies the remaining candidates. Each comparison records how it entered the shortlist. `--no-discover` limits candidate selection to collected issues. The report identifies failed or capped lookups.

Saved histories carry a collection timestamp. Use `--refresh` to retrieve them again or `--offline` to use saved evidence. History collection follows timeline cross-references and same-repository PRs explicitly named in a report or comment, within `--max-links` per history. The combined timeline shows when reports opened, what engineers discussed and when linked PRs merged. The case finding distinguishes leads, possible shared causes, and evidence of a possible return after a fix. Check the cited versions and fix before drawing a causal conclusion.

## Investigate a Report

Choose a report number from search results, then collect its history:

```sh
python3 infrascope.py investigate --repo redis/redis --issue 16051
python3 infrascope.py timeline --repo redis/redis --issue 16051
```

`investigate` retrieves the report, comments, and GitHub timeline events. It also fetches reports and PRs explicitly identified by timeline cross-references, expanding PRs before issues and same-repository records before others. It does not infer relationships from shared words or follow references recursively. By default, collection stops after two pages per comments/timeline endpoint and five linked records; adjust these with `--max-pages` and `--max-links`. The investigated report and any linked reports from the same repository are also added to the searchable collection.

Links made through GitHub's Development panel appear as `connected` events. GitHub's REST API does not say which item was connected, so the timeline marks these for manual checking.

Evidence is saved as a snapshot in SQLite. Repeating investigation refreshes that snapshot. If the main report, comments, or timeline cannot be retrieved, the previous snapshot remains intact. Unavailable linked records are reported as missing evidence. `timeline` reads the saved snapshot without contacting GitHub.

Export a Markdown report to a new file:

```sh
python3 infrascope.py timeline --repo redis/redis --issue 16051 --output data/redis-16051.md
```

Existing report files are never overwritten. The timeline includes source links to GitHub pages, report openings, comments, references, closures, reopenings, and linked PR merges where available. It reports pagination limits and unexpanded references. Comments show their current text, with edit timestamps when available. Events without usable dates are listed separately.

Comments and raw timeline events remain in the saved snapshot for later analysis, while the rendered report uses short excerpts and omits unrelated activity such as labels.

## Code Layout

- `infrascope.py`: command-line interface.
- `judge.py`: bounded evidence packets, OpenAI transport, citation checks, and checkpointed batches.
- `judge_evaluation.py`: label agreement and paired reranking evaluation.
- `report_text.py`: diagnostic-text extraction and passing-test reference filtering.
- `review_tasks.py`: blind review preparation, agreement checking, and held-out reservation.
- `github.py`: GitHub API requests, pagination, and rate-limit errors.
- `storage.py`: SQLite issue storage and the word-filter baseline.
- `retrieval.py`: FTS5 index and ranked search.
- `evaluation.py`: frozen datasets, label validation, and metrics.
- `history.py`: evidence collection and timeline rendering.
- `corpus.py`: collection across years and progress manifests.
- `relationships.py`: report queries, pair evidence, and comparison metrics.
- `investigation.py`: connected search, candidate histories, and combined reports.

## Tests

```sh
python3 -m unittest discover -s tests -v
```

The tests cover collection, filtering, rate limits, storage, index updates, ranked search, relationship evaluation, combined timelines, and error handling. They use simulated API responses and temporary databases, so they do not require network access or modify your collected data.

## Offline Example

To try the tool without contacting GitHub, import the synthetic sample into a separate database:

```sh
python3 infrascope.py collect --repo demo/demo --fixture tests/fixtures/issues.json --db data/demo.sqlite3
python3 infrascope.py list --repo demo/demo --db data/demo.sqlite3 --query timeout
```

This stores two fictional issues and returns one timeout match. The sample does not represent actual Redis bugs.

## Next Steps

1. Review pair labels, including difficult unlinked candidates, and reserve separate cases for final evaluation.
2. Check combined investigations against source evidence and affected Redis versions.
3. Add and evaluate LLM judgments using source evidence.
4. Create a Streamlit interface for reviewing investigations.

Project journals: [Journal 01](../journals/Journal01.md) · [Journal 02](../journals/Journal02.md).

Ranking implementation reference: [SQLite FTS5 documentation](https://www.sqlite.org/fts5.html).

History API references: [timeline events](https://docs.github.com/en/rest/issues/timeline), [issue comments](https://docs.github.com/en/rest/issues/comments), and [pull requests](https://docs.github.com/en/rest/pulls/pulls).
