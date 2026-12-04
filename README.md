# InfraScope

**Have we seen this bug before?** When a bug report sounds familiar, a developer needs to know what failed last time, what the team fixed, and whether that fix reached the version they are running. That history is scattered across older issues, comments, pull requests and releases.

InfraScope starts from one GitHub issue and assembles that history with sources:

- **Shortlist of older reports.** Issues the report, its discussion or its timeline link to come first, even when they share no words; BM25 keyword search over older issues fills the remaining places. Each match says why it was selected.
- **Optional AI review.** An OpenAI model labels each pair (`unrelated`, `shared_symptoms`, `same_cause`, `recurrence`, `uncertain`) and quotes both reports. InfraScope keeps only quotations it can find word for word, and a label stands only when verified quotations from both reports support it.
- **Fix check.** From GitHub records rather than the model, InfraScope finds the version the new report names and where the earlier report's fix shipped (maintainer comments, release notes, pull requests that close the issue), then says whether that version contains the fix. On redis#14491 it reports that 8.2.2 predates the fix released in 8.2.3, matching the maintainer's answer.
- **Evidence timeline and discussion.** Dated events from every report on one timeline, and shared threads where engineers can post a suggested remedy or test result.

Every conclusion is a sourced lead for review. InfraScope has not demonstrated reliable recurrence detection, and a fix shipping is not proof that it worked.

## Repository structure

| Path | Contents |
|---|---|
| `streamlit_app.py`, `ui_data.py`, `investigation_notes.py`, `blind_review_ui.py`, `.streamlit/` | Web app: investigation workspace, discussion threads, blind-review page, theme and styles |
| `infrascope.py` | Command-line interface (`collect`, `search`, `trace`, `case-report`, `timeline`, evaluation commands) |
| `github.py`, `storage.py`, `history.py` | GitHub REST client with an endpoint allowlist, SQLite storage, discussion and linked-record collection |
| `retrieval.py`, `relationships.py`, `report_text.py`, `corpus.py` | BM25 search (SQLite FTS5), reference extraction, query cleanup, frozen corpora |
| `investigation.py` | Builds an investigation: shortlist, histories, findings, Markdown report |
| `judge.py`, `judge_evaluation.py` | AI pair judge, quotation verification and evidence gates; scoring against labels |
| `fixcheck.py` | Fix check: affected version, where the fix shipped, verdict |
| `commit_review.py` | Fallback for repositories without issues: repeated changes across recent commits |
| `evaluation.py`, `review_tasks.py`, `evaluation/` | Frozen Redis datasets, labels, results, blind-review packets, and the random public-repo check |
| `examples/` | Packaged Redis investigation behind **Try an example** |
| `docs/` | [5-minute video plan](docs/demo.md), [commands](docs/commands.md), [judge guide](docs/judge.md), [peer-feedback changes](docs/peer-feedback.md) |
| `journals/` | Course journals |
| `tests/` | 120 automated tests and fixtures |

Local databases and generated reports go to `data/`, which Git ignores.

## Set up and run

**Requirements:** Python 3.11 or newer with SQLite FTS5 (standard in python.org and Homebrew builds). Optional: a `GITHUB_TOKEN` for a higher GitHub rate limit or private repositories, and an OpenAI API key for AI review.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-ui.txt
.venv/bin/python -m streamlit run streamlit_app.py --server.address 127.0.0.1
```

Open **http://localhost:8501**. Click **Try an example** for a packaged Redis case that needs no network, or paste a GitHub issue URL (for example `https://github.com/redis/redis/issues/14491`) and click **Open in InfraScope**. You can also paste a repository (`owner/name`) to browse its recent issues.

- **GitHub token.** Without one, GitHub allows 60 requests per hour and an investigation uses about 10 to 15. Set it in the shell before starting the app: `export GITHUB_TOKEN=...` (a fine-grained, read-only token is enough).
- **AI review.** Put the key in `.streamlit/secrets.toml`, which Git ignores, and restart the app. Then check **Classify and rerank with AI** in the sidebar before investigating, or click **AI review → Run AI review** on an open investigation. Each review sends the two reports and their evidence to OpenAI, about two requests per investigation, billed to the key's project.

  ```toml
  [openai]
  api_key = "YOUR_PROJECT_API_KEY"
  model = "gpt-4.1"
  ```

  `OPENAI_API_KEY` and `OPENAI_MODEL` environment variables also work. `INFRASCOPE_DB` overrides the SQLite file location.

**Command line** (standard library only):

```sh
python3 infrascope.py trace --repo redis/redis --issue 14491 --candidates 2
python3 infrascope.py case-report --repo redis/redis --issue 14491 --output data/case-14491.md
```

Add `--judge --model gpt-4.1` to `trace` for AI review (needs `OPENAI_API_KEY`). See [commands](docs/commands.md) for collection and evaluation commands.

**Deploy on Streamlit Community Cloud.** Choose the repository, branch `main`, entry point `streamlit_app.py`, and Python 3.13 under Advanced settings. Paste these secrets, keeping `GITHUB_TOKEN` above any section so it becomes an environment variable:

```toml
GITHUB_TOKEN = "github_pat_..."

[openai]
api_key = "YOUR_PROJECT_API_KEY"
model = "gpt-4.1"
```

Community Cloud storage is temporary, so discussions and saved investigations disappear when the app restarts.

## Testing

**Automated tests.** `python3 -m unittest discover -s tests` runs 120 tests offline with GitHub and OpenAI stubbed; use `.venv/bin/python` to include the Streamlit workflow tests. They cover collection and pagination, rate-limit and error handling, BM25 search, reference extraction (including crash-log numbers that are not issue links), timelines, quotation matching and evidence gates, the fix check's version detection and verdicts, the CLI, and end-to-end app workflows such as investigating, discussion threads across sessions, and AI review with provider failures.

**Frozen Redis evaluation.** 676 Redis reports with 65 AI-assisted pair labels across 10 development cases ([evaluation guide](evaluation/README.md)):

| BM25 keyword search, top 5 | Result | Scope |
|---|---:|---|
| Known-link recall | 0.70 | 10 cases; includes incidental references |
| Labeled causal recall | 1.00 | 3 positive cases |
| Causal precision | 0.08 | 5 fully resolved cases |
| Recurrence recall | Not defined | No confirmed recurrences in the sample |

Weighting titles more showed no gain. These numbers describe the keyword baseline against provisional labels, not the live shortlist, which puts explicit references first.

**Random public bug reports.** 20 bug reports sampled at random from 20 public repositories (seed fixed, [details](evaluation/README.md#random-public-bug-reports-december-2026)): all 20 investigations finished (median 16 s, no AI errors). Where GitHub records an older linked issue, InfraScope shortlisted it: 1 of 1 for ziglang/zig#22667 (labeled same cause), and 2 of 6 for anthropics/claude-code#8790 because the default shortlist has two slots. The AI made no recurrence claims and 8% of its quotations were discarded as unverifiable. On the same 40 matches the fix check found no fix for 35, could not identify the version for 4, and flagged one fix already present in the reported version. This tests robustness, not recall.

**Live checks.** The packaged case (redis#16085 → #16078) and redis#14491 → #14382 were labeled `same_cause` by `gpt-4.1` with every quotation verified; `gpt-4.1-mini` proposed an unsupported `recurrence` on #14491 in both of its runs, which is why `gpt-4.1` is the default.

## Known limitations and bugs

- **Bounded search.** InfraScope searches a sample of older issues (recent issues plus GitHub search results). Not finding a match says nothing about the rest of the repository.
- **Shortlist limits.** An issue that links many reports fills the shortlist in the order links appear; only a few referenced reports are fetched per investigation (the app warns when it skips some). Pull requests are treated as fixes, never as earlier reports.
- **AI review.** Quotation checks verify wording, not meaning: a model can quote real text and misread it. Labels can differ between runs, and `gpt-4.1-mini` mislabeled a known duplicate.
- **Fix check.** It needs the report to name a version that matches a release tag. A backport under a different commit appears only through release notes or maintainer comments. A fix in a pre-release (for example `3.0.0-alpha.1`) is reported as the final release. Hedged maintainer comments ("should be fixed in 0.1.1") count as statements. It shows where a fix shipped, not that it worked, and an offline re-trace drops it.
- **Evaluation.** Labels are AI-assisted and unreviewed by an independent person; the 20-pair blind review and the eight reserved cases remain unlabeled. The random sample measures robustness, not recall.
- **Deployment.** On Streamlit Community Cloud, discussions and saved investigations are lost on restart, and display names in discussions are self-reported.
- **Minor UI.** Some timeline legend markers render small, and dropdowns use Streamlit's gray background.

## Next steps

1. **Independent labels.** Complete the blind 20-pair review and label the reserved cases, so precision and recall come from someone other than the author and the AI.
2. **Measure the fix check.** Build a small labeled set of fix and version cases and report how often the verdict is right; detect backports by searching release branches for cherry-picked commits.
3. **Rank linked reports.** When an issue links many reports, rank them (for example by how often and where they are mentioned) instead of taking the first ones.
4. **Better keyword misses.** Add embedding search alongside BM25 and compare it on the frozen known-link recall.
5. **Persistent hosting.** Deploy with durable storage so discussions and investigations survive restarts.

## Citations and acknowledgments

- **Data and services:** the GitHub REST and GraphQL APIs; public issues from redis/redis and the 20 sampled repositories listed in [`evaluation/random-sample/sample.json`](evaluation/random-sample/sample.json); the OpenAI Responses API for optional AI review.
- **Libraries:** [Streamlit](https://streamlit.io), [Altair](https://altair-viz.github.io), [pandas](https://pandas.pydata.org), and SQLite's FTS5 BM25 ranking. The interface uses the [Inter](https://rsms.me/inter/) typeface from Google Fonts.
- **Feedback:** Heemy Kalam's peer critique shaped the judge, the reranking comparison, log-noise filtering and the evaluation reserve ([changes](docs/peer-feedback.md)).
- **AI assistance:** AI coding assistants helped write code, tests and documentation, as recorded in the course journals. No code was copied from online tutorials.
