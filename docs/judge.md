# Pair judge and BM25 reranking

The main workflow remains `trace` → `case-report`. Add `--judge --model YOUR_MODEL_ID` to `trace` to classify and reorder its BM25 candidates. Same-cause and recurrence hypotheses come first, followed by shared symptoms, uncertainty, and unrelated reports; ties retain BM25 order. This is a second method, not another BM25 title-weight setting. Increasing the candidate pool can improve the available choices, but also increases calls. Reranking cannot recover a report outside that pool.

## Inputs and evidence checks

The model receives the two reports and available saved comments, dated timeline entries, and linked records. It does not receive reference labels, reviewer notes, ranking scores, or reasons from the annotated dataset. Missing histories and omitted text are stated in each packet. Long bodies retain their beginning and end; comments and events are capped. This can omit important evidence. The raw GitHub snapshots remain available for inspection.

The model chooses `unrelated`, `shared_symptoms`, `same_cause`, `recurrence`, or `uncertain`, with a rationale, missing evidence, and exact excerpts identified by source IDs. Reports and comments are supplied as untrusted user data, with instructions not to follow embedded requests. No tools or browsing are enabled for the judge.

Every quotation must occur in the supplied source, word for word. Only presentation may differ: whitespace, letter case, curly quotes, Markdown `` ` `` and `*` markers, edge punctuation, and an ellipsis joining passages that each appear, in order. Each excerpt must be at least eight characters, and InfraScope stores the verbatim source text rather than the model's rendering. A quotation that cannot be located is discarded and counted as an invalid citation; the label is then judged on the remaining verified excerpts. A decisive judgment needs evidence attributable to each report. A copy of the new report in the older report's timeline still counts as one source. A shared pull request can document an earlier fix. A common-cause claim also needs evidence of the cause on each side. For recurrence, the review checks for dated evidence of an effective fix before the new report, a later failure, and evidence that the affected version contains the fix. Comment edits use their update dates. InfraScope rechecks previously accepted judgments when it opens a saved investigation.

A recurrence claim that clears the shared-cause gates but lacks the fix and version evidence is accepted as `same_cause`, since recurrence is a shared cause plus that timing evidence; the review lists the missing recurrence evidence. Other failed evidence gates downgrade the accepted label to `uncertain`, preserving the proposed label and errors. Passing these checks **does not verify semantic entailment or fix effectiveness**: a model can quote real text and misinterpret it. All labels remain provisional, including recurrence. No schema or quotation check makes the model a source of ground truth.

## Preview without a key

```sh
python3 infrascope.py judge-pairs --dataset evaluation/redis-pairs.json \
  --histories-db data/infrascope.sqlite3 --limit 65 --dry-run --output data/packets-new.json
```

Omit `--histories-db` if you have no local database. The command never fetches missing histories; packets say which are unavailable. Collect additional histories with `investigate` before a live run if needed. `--dry-run` makes no model calls, has no predictions, and cannot be scored as a model evaluation.

The recorded [preflight](../evaluation/judge-preflight.json) prepared all 65 annotated pairs; only two pairs had both histories saved. It is not a live benchmark. No API key is stored in the repository or requested in chat.

## Run a bounded evaluation

Configure `OPENAI_API_KEY` in the shell environment and select a model supporting Responses structured outputs. `--model` overrides `OPENAI_MODEL`. Environment files are not loaded automatically. Start with a small call cap:

```sh
python3 infrascope.py judge-pairs --dataset evaluation/redis-pairs.json \
  --histories-db data/infrascope.sqlite3 --model YOUR_MODEL_ID \
  --limit 5 --output data/judge-small.json
```

The first 65 pairs are the annotated review set. For agreement on those pairs use `--limit 65`. The complete union with baseline BM25's top ten contains **113 pairs**; use an explicit `--limit 113` and a new output path to judge that full pool. This can incur 113 model calls. Many additional pool pairs lack reference labels, so even a completed model run may not yield fully resolved causal precision. Reference-label those new pairs independently; never copy model predictions into reference labels.

Results are checkpointed after each pair. Existing files are rejected before any API call. Provider errors, refusals, and incomplete responses are not converted into labels. A provider failure stops the run and preserves completed results. There are no automatic retries or resume support; a new run repeats its selected calls. Use completed partial results for agreement, and plan the full run separately.

```sh
python3 infrascope.py evaluate-judge --dataset evaluation/redis-pairs.json \
  --predictions data/judge-small.json --k 5 --output data/judge-small-scores.json
```

Evaluation checks that the run belongs to the exact dataset. It reports a five-class confusion matrix, agreement with reference labels, abstentions, evidence-gate failures, invalid citation rate, and causal claims on reference-unrelated pairs. Invalid citation rate detects invented or mismatched excerpts; it is **not** a complete hallucination rate. Unsupported causal inference still needs human review.

BM25 and BM25→judge use the same top-ten pool. Reranking is scored only after all candidates in a case have predictions. Mean causal precision at five compares only the same cases with fully resolved reference labels for both methods. Missing, uncertain, or symptom-only references prevent precision claims. Agreement with the existing AI-assisted labels measures consistency, not independent accuracy.

## API implementation

The standard-library client uses the [OpenAI Responses endpoint](https://developers.openai.com/api/reference/resources/responses/methods/create) with `store: false`, a configurable model, and a strict [structured-output schema](https://developers.openai.com/api/docs/guides/structured-outputs). Each response is capped at 3,000 output tokens. The run records the prompt/schema hash, model identifier returned by the API, evidence-packet hash, and token usage when provided. Local validation handles evidence rules, refusals, incomplete outputs, and API errors. HTTP redirects are disabled for the authenticated request.
