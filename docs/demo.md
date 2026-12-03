# Demo script (about 6 minutes)

Two real Redis cases show what InfraScope is for: given a new bug report, find the earlier report it relates to, show the evidence, and say how strong the relationship is without overclaiming.

## Before you present

- Open the hosted app and click **Try an example** once, then **AI review → Run AI review**, so the packaged case already carries a review (it is reused on later clicks until the app restarts).
- Confirm the sidebar says AI review uses `gpt-4.1` and that `GITHUB_TOKEN` is set on the host (otherwise visitors share GitHub's 60 requests per hour).
- Optional warm-up: paste the live case below once so its GitHub data is cached.

## 1. The problem (30 s)

"When a crash report comes in, the first question is: have we seen this before, and was it fixed? Answering that means digging through hundreds of old issues, comments and pull requests."

## 2. Packaged case: redis#16085 (2 min)

1. Landing page → **Try an example**.
2. **Finding**: GitHub links #16085 with #16078. The stat tiles show how many older reports were searched.
3. **Top match #16078**, *Selected by GitHub reference*. Open **Inspect evidence** to show the three source links.
4. Second match #10578 came from keyword search only. Its review says *unrelated*: ranking is not the conclusion.
5. **AI citations for #16078**: the model's label (*same cause*) stands only because verified quotations from **both** reports name the same change (#15151). Point at the *Supports: cause* badges and the source links.
6. **Evidence timeline** → filter **Pull requests**: the fix PRs #16083 and #16086 appear on the same timeline as the reports.

## 3. Live case: redis#14491 (2 min)

1. **Change issue** (or the landing page) → paste `https://github.com/redis/redis/issues/14491` → **Continue**.
2. InfraScope reads the discussion, where the reporter asked whether this is a duplicate of #14382. **#14382 is the top match, selected by GitHub reference.** It shares few keywords, which is why references come first.
3. **AI review → Run AI review.** Expected: **same cause**. Explain the distinction the app enforces: both reports predate the fix in 8.2.3, so this is a duplicate, not a *recurrence*. A recurrence label needs dated evidence of an effective earlier fix, a later failure, and a version containing the fix. If a model claims recurrence without that evidence, InfraScope keeps only the shared-cause label it can support.

## 4. Trust and limits (1 min)

- **Coverage & limits** shows the search terms, how much history was collected, and what was not.
- Every AI quotation is located word for word in the sources; unverifiable ones are discarded and counted.
- Labels remain hypotheses. A link or a merged PR does not prove a fix worked; absence of a match proves nothing about the rest of the repository.
- Engineers can discuss any report or PR in **Discussion** and share a link to the thread.

## If something goes wrong

- **GitHub rate limit**: the message says when to retry. Use **Try an example**, which needs no GitHub requests.
- **AI review error or slow response**: the evidence and matches remain usable without it.
- **Fallback recording**: keep a screen recording of sections 2 and 3.
