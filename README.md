# InfraScope

InfraScope helps developers investigating a Redis bug find older reports, inspect discussions and linked fixes, and read their history in one sourced timeline. It collects GitHub data into SQLite and retrieves candidates with BM25. An optional OpenAI judge now proposes relationships and reranks those candidates using cited excerpts. Its conclusions remain hypotheses for review; the project has not demonstrated reliable recurrence detection.

## Start here

Use Python 3.10+ with SQLite FTS5. No third-party Python packages are required. From the repository folder:

```sh
python3 infrascope.py collect --repo redis/redis --max-pages 3
python3 infrascope.py trace --repo redis/redis --issue 16085 --candidates 5
python3 infrascope.py case-report --repo redis/redis --issue 16085 --output data/investigation.md
```

Collection and tracing contact GitHub; results depend on the bounded sample. `case-report` reads the saved investigation offline. Output files must be new. Databases and generated reports stay in ignored `data/`. Set `GITHUB_TOKEN` locally if you need a higher GitHub rate limit.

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

These numbers describe agreement with provisional development annotations, not general accuracy. The new query cleanup retains all three labeled causal matches, but introduces unreviewed candidates, so its causal precision is unresolved. **The live LLM comparison has not run: no API key is configured.** A blind 20-pair human review and eight reserved unlinked seed cases are prepared but unlabeled. Details and reproducible commands are in the [evaluation guide](evaluation/README.md).

## Evidence limits

Similar symptoms, links, and merged PRs do not establish a shared cause or an effective fix. The judge checks exact quotations and requires additional evidence for causal claims; it cannot verify that an explanation is true. Missing evidence remains explicit. Candidates must be older than the seed, but current text and later comments make this retrospective analysis. Searches cover a bounded sample, and absence of a match proves nothing about the rest of the repository.

## Development

```sh
python3 -m unittest discover -s tests -v
```

[Advanced commands](docs/commands.md) · [Judge and reranking](docs/judge.md) · [Peer-feedback changes](docs/peer-feedback.md) · [Pair review](evaluation/pair-review.md) · [Initial prototype video](https://drive.google.com/file/d/14HszA3YG7QWqkB0JsHzaSAVKNvOWK7Ds/view?usp=sharing)
