# Video plan (5 minutes)

Talking points and timings, not a script. Slides orient the audience for about 1 minute 45 seconds; the demo takes about 3 minutes and answers the problem statement on one real Redis case.

## Before you record

- Start the app with a GitHub token so live collection is not rate-limited: `export GITHUB_TOKEN=...`, then `.venv/bin/python -m streamlit run streamlit_app.py --server.address 127.0.0.1`. Confirm the sidebar says AI review uses `gpt-4.1`.
- Do one dry run of the demo below. It warms GitHub data, and the AI review of #14491 has returned *same cause* on every `gpt-4.1` run so far.
- Open a second browser window on the same server for the Discussion step.
- Keep the backup ready: **Try an example** (redis#16085) needs no network, and slide 9 (microsoft/vscode#349165) shows a linked report the review calls unrelated.

## Slides (about 1:45)

| Slide | Time | Point to make |
|---|---|---|
| 1. Have we seen this bug before? | 10 s | Problem: what failed last time, what was fixed, did the fix reach my version. |
| 2. What I see after I paste an issue | 15 s | Finding first, then matches, evidence and discussion. **Scope since Journal 5:** Discussion tab, timeline linked to GitHub events, and Suggested remedy / Test result posts are all in place; added verified-quote AI review and the fix check, which answers what Journal 5 left open. |
| 3. Which older reports should I read? | 15 s | Decision 1: explicit links first, BM25 fills the rest. |
| 4. When can I call a bug recurring? | 15 s | Decision 2: earlier failure, effective fix, later failure in a version with the fix; InfraScope checks which release shipped it. |
| 5. How do I check the AI's reasoning? | 15 s | Decision 3: a label stands only on verified quotes from both reports. |
| 6–7. Evaluation | 25 s | 70% known-link recall for the keyword baseline on Redis; 20/20 random public bug reports finished, no recurrence overclaims. Robustness, not recall. |
| 8. Did the fix reach my version? | 10 s | Set up the demo question, then switch to the app. |

## Demo (about 3:00): redis#14491

1. **Paste** `https://github.com/redis/redis/issues/14491` with AI review on (sidebar checkbox) and open it. (20 s)
2. **Finding and top match.** #14382 is first, *selected by GitHub reference*: the reporter asked whether it was a duplicate, and the two reports share few keywords. (30 s)
3. **AI citations for #14382.** *Same cause*, with quotes verified in both reports; point at the *Supports: cause* badges and a source link. (35 s)
4. **Fix check on the #14382 card.** *8.2.2 predates the fix for #14382, first released in 8.2.3. Upgrading to 8.2.3 is the documented remedy.* Open **Fix check evidence**: the version comes from the crash-log line `Redis version=8.2.2`, not the `RedisBloom version 8.2.3` module line, and the fix version from a collaborator's comment. This is a duplicate on an older release, not a recurrence. (40 s)
5. **Evidence timeline.** When each report and comment happened, on one chart; select a marker to open its GitHub source. (20 s)
6. **Discussion.** On the #14382 thread, post a *Suggested remedy* ("Upgrade to 8.2.3"); in the second window, post a *Test result*. Both appear in each window within seconds. (35 s)

Close in one sentence: InfraScope found the earlier report, showed why it is related, and answered whether the fix reached this version, each with a source.

## If something goes wrong

- **GitHub rate limit:** the message says when to retry. Switch to **Try an example**, which needs no GitHub requests.
- **AI review error or slow response:** the matches, fix check, timeline and discussion work without it.
- **Different AI label on the day:** open the citations and show that the label is held to verified quotes; the fix check does not depend on the model.
