# InfraScope

InfraScope helps developers investigating a GitHub issue find older reports, inspect discussions and linked fixes, and read their history in one sourced timeline. It collects GitHub data into SQLite and retrieves candidates with BM25. An optional OpenAI judge now proposes relationships and reranks those candidates using cited excerpts. Its conclusions remain hypotheses for review; the project has not demonstrated reliable recurrence detection.

## Start here

Open the visual workspace locally. From the repository folder, using Python 3.11+ with SQLite FTS5:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-ui.txt
.venv/bin/python -m streamlit run streamlit_app.py --server.address 127.0.0.1
```

Visit **http://localhost:8501**, paste a GitHub repository URL or `owner/name`, and click **Open in InfraScope**. InfraScope collects the latest page of activity (up to 100 records before filtering pull requests). Choose a report and click **Investigate this issue** to fetch its discussion and compare it with older reports. InfraScope also asks GitHub search for older reports that share the issue's words, so matches are not limited to the recent sample. Turn this off under **Collection options**. You can also paste an issue URL directly. If the sample contains no issues and none are saved locally, InfraScope compares file changes across up to ten recent commits, groups repeated changes to timing or toolchain settings, and links each finding to its commits. Private repositories require a local `GITHUB_TOKEN` with access to the repository and the relevant data.

An investigation gives priority to older issues referenced in the report, discussion, or timeline, including references that share no keywords. It fills remaining places with keyword matches. Each new result shows how InfraScope selected it. The finding at the top summarizes the evidence for this shortlist and identifies any possible recurrence for source review.

The **Evidence timeline** plots dated events for each report and marks when the issue under investigation opened. Select a marker to inspect its GitHub source. In **Discussion**, choose a report or pull request and post a comment, suggested remedy, or test result under a display name. The shareable discussion link opens that thread for other engineers on the same running server. Posts live in its SQLite database and appear in open threads within about five seconds. To collaborate across computers, use a shared deployment with persistent storage. Display names are self-reported.

**Try an example** opens a packaged Redis investigation. The result starts with the finding and the top matching report. Use **Change issue** to investigate another report or adjust collection settings, **AI review** to review the matches, and **Share & export** to reopen or download the investigation. See [example sources](examples/README.md).

### Deploy on Streamlit Community Cloud

Select the repository, branch `main`, and entrypoint `streamlit_app.py`. Under **Advanced settings**, choose Python 3.13 (3.11 or newer is required; the version cannot be changed after deployment) and paste the secrets below. The host installs the UI from `requirements.txt`. After deployment, open **Try an example**, then paste a public GitHub issue URL to check live collection.

```toml
GITHUB_TOKEN = "github_pat_..."

[openai]
api_key = "YOUR_PROJECT_API_KEY"
model = "gpt-4.1"
```

Keep `GITHUB_TOKEN` at the top level, above any `[section]`. Community Cloud exposes top-level secrets as environment variables, which is where InfraScope reads the token. Without it, every visitor shares GitHub's 60 requests per hour for the host's address, and one investigation can use several requests. A fine-grained token with read-only access to public repositories is enough. Omit the `[openai]` table to run without AI review.

Community Cloud local files can be lost when the app restarts or redeploys. For durable discussions and investigation links, host the app with a persistent volume and point `INFRASCOPE_DB` at a SQLite file on that volume.

### Provide AI review for visitors

Set the key once on the machine hosting InfraScope. In Streamlit Community Cloud, use the secrets block above. For a local server, put these settings in `.streamlit/secrets.toml`, which Git ignores.

```toml
[openai]
api_key = "YOUR_PROJECT_API_KEY"
model = "gpt-4.1"
```

`gpt-4.1` is the default. In two live runs on a known Redis duplicate (#14491 and #14382), it labeled the pair `same_cause` both times with every quotation verified, while `gpt-4.1-mini` proposed an unsupported `recurrence` both times. This is a spot check, not a benchmark; the mini model costs less per review. Restart the app after configuring secrets. Visitors open the hosted URL, check **Classify and rerank with AI**, and investigate an issue. OpenAI charges the owner’s project for the requests. A separate installation needs its own server configuration. The server also accepts `OPENAI_API_KEY` and `OPENAI_MODEL` as environment variables. Set `INFRASCOPE_DB` on the host to override the default SQLite file.

The terminal workflow remains available without third-party Python packages:

```sh
python3 infrascope.py collect --repo redis/redis --max-pages 3
python3 infrascope.py trace --repo redis/redis --issue 16085 --candidates 5
python3 infrascope.py case-report --repo redis/redis --issue 16085 --output data/investigation.md
```

Collection and tracing contact GitHub. `trace` also searches GitHub for older reports that share the seed's words (`--no-discover` skips this). Results still depend on a bounded sample. `case-report` reads the saved investigation offline. Output files must be new. Databases and generated reports stay in ignored `data/`. Set `GITHUB_TOKEN` locally if you need a higher GitHub rate limit.

For model-assisted classification and reranking, configure `OPENAI_API_KEY` and replace `YOUR_MODEL_ID` with your chosen OpenAI model:

```sh
python3 infrascope.py trace --repo redis/redis --issue 16085 --candidates 5 --judge --model YOUR_MODEL_ID
python3 infrascope.py case-report --repo redis/redis --issue 16085
```

This sends the selected reports and available evidence to OpenAI and makes up to five billable model requests. The model is configurable with `--model` or `OPENAI_MODEL`. See the [judge guide](docs/judge.md) for an offline preview, batch evaluation, and evidence checks.

## Does it work?

The collector, search, timelines, and judge integration have automated offline tests. The frozen corpus has **676 Redis reports**. The original development evaluation has **65 AI-assisted pair labels**, including three same-cause pairs and no confirmed recurrences.

| Original BM25 result at 5 | Both weighting variants | Scope |
|---|---:|---|
| Mean causal precision | 0.08 | Only 5 fully resolved cases |
| Labeled causal recall | 1.00 | Only 3 positive cases |
| Raw-link recall | 0.70 | 10 cases; includes incidental references |
| Recurrence recall | Not defined | No recurrence positives |

These numbers measure the keyword methods against provisional development annotations. They do not measure the live shortlist that uses explicit references. The focused query retains all three labeled causal matches and introduces unreviewed candidates. Individual investigations have used live AI review. The frozen benchmark still lacks a completed live model comparison, independent labels for the 20 blind review pairs, and labels for the eight reserved cases. See the [evaluation guide](evaluation/README.md).

## Evidence limits

Similar symptoms, links, and merged PRs do not establish a shared cause or an effective fix. The judge discards quotations it cannot find word for word in the sources and requires additional evidence for causal claims; it cannot verify that an explanation is true. Missing evidence remains explicit. Candidates must be older than the seed, but current text and later comments make this retrospective analysis. Searches cover a bounded sample, and absence of a match proves nothing about the rest of the repository.

## Development

```sh
python3 -m unittest discover -s tests -v
```

Use `.venv/bin/python` instead of `python3` to also run the Streamlit workflow tests.

[Demo script](docs/demo.md) · [Advanced commands](docs/commands.md) · [Judge and reranking](docs/judge.md) · [Peer-feedback changes](docs/peer-feedback.md) · [Pair review](evaluation/pair-review.md) · [Initial prototype video](https://drive.google.com/file/d/14HszA3YG7QWqkB0JsHzaSAVKNvOWK7Ds/view?usp=sharing)
