# Report-pair evidence review

Reviewed November 15, 2026 by Codex. This is AI-assisted annotation of frozen report text, not independent human ground truth. Original issue text and retrieval parameters are unchanged. No Redis reproducer was run.

All 55 original pairs were assessed and ten unrelated contrast pairs were added. Totals: **55 unrelated, five shared symptoms, three same cause, two uncertain, zero recurrence, zero unreviewed**. The seven symptom-only/uncertain pairs still need causal evidence.

Labels describe the reported faults. Reports can share a workflow or cite one another while describing different faults. Shared symptoms do not establish or exclude a common cause. A recurrence requires an effective intervening fix followed by the same fault returning; a persistent bug, duplicate, incomplete fix, or newly introduced regression is insufficient.

Each decision below links both reports. Exact excerpts and zero-based Python string offsets into the frozen bodies are stored in `review_evidence` in [redis-pairs.json](redis-pairs.json). Full frozen bodies are authoritative; links may later change. Existing raw reference evidence is preserved separately.

## Evaluation results

Both methods retain 0.70 mean raw-link recall at 5 across ten cases. Both retrieve all three labeled same-cause matches (1.00 labeled-causal recall over three cases). Mean causal precision is 0.08 over five fully resolved cases; five cases are excluded because returned pairs have unresolved causes. These are retrieval scores against provisional annotations, not classifier accuracy. No recurrence positives exist, so recurrence recall is null. The ten additional negatives are outside the existing top five and do not change the rankings. See [saved results](redis-pair-results.json).

Four raw references are incidental passing-test mentions: #7704/#5998, #8828/#5998, #14441/#5998, and #14441/#13973. Conversely, #14441/#14304 has the same documented failure without an explicit reference in the original snapshot.

## Evidence still needed

- #7704/#7540 and #7704/#7605: determine whether the CLI broken pipe and Tcl close-argument error share a cause.
- #7880/#7878: inspect the ready-key and timer fixes to distinguish missing-key handling from timer scheduling.
- #10198/#8924: verify whether the claimed IDs had been deleted or trimmed in both cases; the older reproducer is missing.
- #10950/#10053: establish whether defrag latency and fragmentation-ratio failures share a mechanism.
- #10950/#8706: obtain latency traces and a diagnosis connecting defrag to failover.
- #11104/#9257: obtain the cluster-import crash stack and fix history.

The three same-cause labels also need independent verification. New held-out cases must be collected separately; this already-inspected sample remains development data.

## Seed #7607

[BUG "make test" fails with exception: Executing test client: tail: + 28: No such file or directory.](https://github.com/redis/redis/issues/7607)

- [#4268](https://github.com/redis/redis/issues/4268) — **unrelated**. The seed fails while invoking tail in a Tcl log-reading helper. #4268 diagnoses an uninitialized replication backlog after role changes; it does not describe a shell-helper failure.

- [#4695](https://github.com/redis/redis/issues/4695) — **unrelated**. The seed shows tail treating its line argument as a filename. #4695 shows a Redis 4.0.1 crash through rejson.so and libc; these are different reported failure paths.

- [#5623](https://github.com/redis/redis/issues/5623) — **unrelated**. #5623 identifies a test-harness port being increased by 100 in external mode. The seed reaches replication tests and fails at exec tail, not at the initial connection.

- [#5998](https://github.com/redis/redis/issues/5998) — **unrelated**; added contrast pair. Both concern test/debugging work, but the seed has a tail invocation error and #5998 identifies unreleased ACL subcommand strings. The documented mechanisms differ.

- [#7540](https://github.com/redis/redis/issues/7540) — **unrelated**. #7540 fails at close $fd write in a CLI test. The seed explicitly reports a new tail error after upgrading Tcl; this is a different failing operation.

- [#7605](https://github.com/redis/redis/issues/7605) — **unrelated**. This is a follow-up report, not evidence of recurrence: #7605 fails at close $fd write, whereas the seed reports a new exec tail failure after the Tcl upgrade.

## Seed #7704

[BUG `make test` fails: exception: Executing test client: error writing "file70": broken pipe. ](https://github.com/redis/redis/issues/7704)

- [#5305](https://github.com/redis/redis/issues/5305) — **unrelated**; added contrast pair. The seed concerns a test process pipe. #5305 identifies missing replication forwarding after a paused client resumes; its replication stream is not the CLI input pipe.

- [#5623](https://github.com/redis/redis/issues/5623) — **unrelated**. #5623 cannot connect to an external test server because the port is overwritten. The seed reaches the CLI pipe test and fails while writing a large key.

- [#5998](https://github.com/redis/redis/issues/5998) — **unrelated**. The reference to #5998 occurs in a passing ACL regression test. The actual failure is a broken pipe while writing a large key in the CLI test, not an ACL allocation leak.

- [#7540](https://github.com/redis/redis/issues/7540) — **shared_symptoms**. Both fail in the non-TTY Piping raw protocol test in Redis 6.0.6. The seed fails on a large-key write with a broken pipe; #7540 fails on close $fd write. A shared test alone does not establish the same cause.

- [#7605](https://github.com/redis/redis/issues/7605) — **shared_symptoms**. Both fail in the same non-TTY CLI test, but the seed has a broken pipe on WSL and #7605 has a Tcl close-argument error on macOS. The frozen reports do not establish one cause.

- [#7607](https://github.com/redis/redis/issues/7607) — **unrelated**. The seed fails writing to the CLI pipe. #7607 fails invoking tail in the replication log helper, a separate operation and test path.

- [#7657](https://github.com/redis/redis/issues/7657) — **unrelated**. #7657 identifies tail rejecting +31 in the replication log helper. The seed fails during a large-key write in the CLI pipe test.

## Seed #7879

[BUG RedisModule_UnblockClient behaviour does not match the documentation](https://github.com/redis/redis/issues/7879)

- [#3016](https://github.com/redis/redis/issues/3016) — **unrelated**. The seed concerns inaccessible private data in a module timeout callback. #3016 concerns variadic MIGRATE error cleanup, retrying freed values, and replication of deletes.

- [#4458](https://github.com/redis/redis/issues/4458) — **unrelated**. Both involve module callbacks, but #4458 concerns command propagation after a reply callback, while the seed concerns NULL private data in the timeout callback.

- [#5305](https://github.com/redis/redis/issues/5305) — **unrelated**. #5305 diagnoses omitted replication forwarding in processUnblockedClients. The seed concerns the module timeout callback private-data API, not replication offsets.

- [#5623](https://github.com/redis/redis/issues/5623) — **unrelated**; added contrast pair. Both mention clients, but #5623 diagnoses a wrong external test-server port. The seed describes a module API returning NULL private data after a client is unblocked.

- [#7004](https://github.com/redis/redis/issues/7004) — **unrelated**. #7004 reports BGSAVE failures, permission denial, and failed replica synchronization. The seed concerns module private-data access after unblocking.

- [#7704](https://github.com/redis/redis/issues/7704) — **unrelated**. The seed is a module timeout/private-data problem. #7704 is a broken pipe in the Tcl CLI integration test.

- [#7878](https://github.com/redis/redis/issues/7878) — **unrelated**. The seed explicitly uses UnblockClient as a workaround for #7878. Its new problem is NULL private data after the timeout callback; #7878 concerns SignalKeyAsReady not invoking the reply callback. A workaround dependency is not a common cause.

## Seed #7880

[BUG Calling RedisModule_SignalKeyAsReady from a timer callback does not trigger the reply callback.](https://github.com/redis/redis/issues/7880)

- [#4371](https://github.com/redis/redis/issues/4371) — **unrelated**. #4371 describes concurrent file-event registration calling stale callbacks in an external multithreaded program. The seed reproduces missing module replies after a Redis timer callback, without that concurrent registration scenario.

- [#4458](https://github.com/redis/redis/issues/4458) — **unrelated**. #4458 reaches a reply callback but replication does not propagate. The seed does not invoke the expected reply callback after signaling from a timer.

- [#5305](https://github.com/redis/redis/issues/5305) — **unrelated**; added contrast pair. Both involve blocked clients, but #5305 documents omitted replication forwarding after unblocking. The seed concerns module key readiness and a missing timer-triggered reply.

- [#7704](https://github.com/redis/redis/issues/7704) — **unrelated**. #7704 fails writing to a CLI test pipe. The seed uses a C module timer and ready-key notification to unblock a client.

- [#7878](https://github.com/redis/redis/issues/7878) — **shared_symptoms**. Both report that SignalKeyAsReady fails to produce a reply. The seed creates the key using RPUSH inside a timer and explicitly distinguishes the earlier missing-key case. Without implementation or fix evidence, a common cause is not established.

- [#7879](https://github.com/redis/redis/issues/7879) — **unrelated**. #7879 unblocks the client but cannot obtain private data in its timeout callback. The seed concerns a ready-key reply callback that never runs after a timer.

## Seed #8828

[BUG `make test` fails on Ubuntu 18.04 (tests/unit/networking.tcl)](https://github.com/redis/redis/issues/8828)

- [#5623](https://github.com/redis/redis/issues/5623) — **unrelated**. #5623 has an external test port overwritten. The seed gets OK when CONFIG SET bind should reject an address; its failure is an address-validation assertion.

- [#5998](https://github.com/redis/redis/issues/5998) — **unrelated**. #5998 is present in a passing ACL regression-test line. The reported failure is CONFIG SET bind returning OK, not the ACL memory leak.

- [#7540](https://github.com/redis/redis/issues/7540) — **unrelated**; added contrast pair. Both fail make test, but #7540 rejects arguments to Tcl close in the CLI suite; the seed receives an unexpected OK from CONFIG SET bind.

- [#7657](https://github.com/redis/redis/issues/7657) — **unrelated**. #7657 fails in exec tail while reading replication logs. The seed fails a CONFIG SET bind assertion in networking.tcl.

- [#7662](https://github.com/redis/redis/issues/7662) — **unrelated**. #7662 identifies tail treating +31 as a file. The seed concerns acceptance of an address that its networking test expects to reject.

- [#7704](https://github.com/redis/redis/issues/7704) — **unrelated**. Both are Ubuntu test runs, but #7704 fails with a CLI broken pipe and the seed fails the CONFIG SET bind assertion. Shared logs are not shared failure evidence.

- [#8530](https://github.com/redis/redis/issues/8530) — **unrelated**. #8530 concerns the process title remaining wrong on Alpine. The seed concerns CONFIG SET bind accepting an address on Ubuntu.

## Seed #10198

[BUG XAUTOCLAIM returns nil for old messages in PEL](https://github.com/redis/redis/issues/10198)

- [#5305](https://github.com/redis/redis/issues/5305) — **unrelated**; added contrast pair. Both use the word stream, but #5305 concerns a replication command stream losing forwarded bytes, whereas the seed concerns pending entries in the Redis Streams data type.

- [#7704](https://github.com/redis/redis/issues/7704) — **unrelated**. The seed concerns missing payloads for pending stream messages. #7704 is a broken pipe in the CLI integration test; its passing stream-test output does not connect the failures.

- [#7986](https://github.com/redis/redis/issues/7986) — **unrelated**. Both mention messages, but #7986 delivers Pub/Sub messages while PUBLISH reports a zero subscriber count. The seed concerns nil payloads when claiming pending stream entries.

- [#8828](https://github.com/redis/redis/issues/8828) — **unrelated**. #8828 fails CONFIG SET bind address validation. The seed concerns pending stream entries and nil XAUTOCLAIM results.

- [#8924](https://github.com/redis/redis/issues/8924) — **shared_symptoms**. Both report that claiming a pending stream message returns nil. #8924 lacks a reproducer and the seed corrects its earlier claim that XREAD found the same message. The frozen text does not establish a shared deletion/trimming cause or a prior effective fix.

- [#9160](https://github.com/redis/redis/issues/9160) — **unrelated**. #9160 concerns incorrect sorted-set scores from ZRANDMEMBER with count 1. The seed concerns missing payloads in stream consumer-group claims.

## Seed #10950

[BUG Ubuntu 22.04 , gcc 11.2.0 , Active defrag test failed](https://github.com/redis/redis/issues/10950)

- [#7704](https://github.com/redis/redis/issues/7704) — **unrelated**. #7704 fails a CLI pipe write. The seed fails an active-defrag maximum-latency assertion in memefficiency.tcl.

- [#8351](https://github.com/redis/redis/issues/8351) — **unrelated**. #8351 aborts during startup on an ARM64 Kubernetes worker. The seed starts normally and fails an active-defrag latency assertion on Ubuntu.

- [#8530](https://github.com/redis/redis/issues/8530) — **unrelated**; added contrast pair. Both report test assertions on Linux, but #8530 checks the process title and the seed checks defragmentation latency.

- [#8706](https://github.com/redis/redis/issues/8706) — **uncertain**. The seed measures excess latency during active defrag; #8706 reports failovers shortly after replica defrag begins. A latency mechanism could connect them, but neither frozen report supplies the diagnosis needed to establish or exclude it.

- [#8828](https://github.com/redis/redis/issues/8828) — **unrelated**. #8828 concerns CONFIG SET bind returning OK for an address expected to fail. The seed concerns defragmentation exceeding a latency threshold.

- [#10053](https://github.com/redis/redis/issues/10053) — **shared_symptoms**. Both fail the active-defrag test, but #10053 exceeds the fragmentation-ratio threshold and the seed exceeds the maximum-latency threshold. The reports do not identify a common cause or show an effective fix followed by regression.

## Seed #11104

[BUG Slot rebalancing can stop due to loading error](https://github.com/redis/redis/issues/11104)

- [#3016](https://github.com/redis/redis/issues/3016) — **unrelated**; added contrast pair. Both discuss migration errors, but #3016 identifies memory lifetime and retry problems in variadic MIGRATE. The seed identifies SETSLOT notifications sent after a node changes role.

- [#5029](https://github.com/redis/redis/issues/5029) — **unrelated**. Both stop slot migration, but #5029 constructs an incorrect CLIENT/MIGRATE call through the Ruby client. The seed sends SETSLOT to nodes whose role changed during rebalance.

- [#6072](https://github.com/redis/redis/issues/6072) — **unrelated**. #6072 shows escaped backslashes producing different key slots and CROSSSLOT errors. The seed identifies masters becoming replicas during slot migration and rejecting SETSLOT.

- [#9223](https://github.com/redis/redis/issues/9223) — **same_cause**. Both identify a master becoming a replica after its last slot moves, so later SETSLOT commands target the wrong role. The seed says the earlier patch covered the source but missed notifications to other nodes. This supports a shared role-transition mechanism with incomplete fix coverage, not a demonstrated return after an effective fix.

- [#9257](https://github.com/redis/redis/issues/9257) — **uncertain**. #9257 shows a segfault during cluster import but gives no stack or diagnosis. The seed diagnoses a role-transition SETSLOT error during rebalance. These differ in operation and symptom, but the import report is too sparse for a confident causal negative.

- [#10346](https://github.com/redis/redis/issues/10346) — **unrelated**. Both involve SETSLOT, but #10346 diagnoses missing epoch advancement when IMPORTING was skipped. The seed concerns commands rejected by nodes that became replicas.

## Seed #14441

[BUG Test fails on Illumos](https://github.com/redis/redis/issues/14441)

- [#5998](https://github.com/redis/redis/issues/5998) — **unrelated**. The ACL #5998 regression test passes in the seed log. The failing operation is ps j in pause_process on Illumos, not ACL memory management.

- [#7607](https://github.com/redis/redis/issues/7607) — **unrelated**; added contrast pair. Both expose platform-sensitive shell helpers in make test, but #7607 invokes tail with a rejected line argument; the seed invokes ps with an unsupported j option.

- [#8173](https://github.com/redis/redis/issues/8173) — **unrelated**. #8173 does not compile TLS code because bool/true/false are undefined. The seed compiles and then fails when its test helper invokes ps j.

- [#8538](https://github.com/redis/redis/issues/8538) — **unrelated**. #8538 fails preprocessing sizeof in PREFIX_SIZE while compiling zmalloc.c. The seed reaches runtime tests and fails on the Illumos ps command.

- [#8601](https://github.com/redis/redis/issues/8601) — **unrelated**. #8601 fails compilation because malloc.h was replaced by stdlib.h on FreeBSD. The seed compiles and fails an unsupported ps option at test runtime.

- [#12396](https://github.com/redis/redis/issues/12396) — **unrelated**. #12396 cannot compile debug.c because execinfo.h is missing. The seed reaches networking tests and fails on ps j.

- [#13973](https://github.com/redis/redis/issues/13973) — **unrelated**. The seed log explicitly passes the test mentioning #13973. That report concerns memory-accounting underflow, whereas the seed aborts because ps rejects option j.

- [#14304](https://github.com/redis/redis/issues/14304) — **same_cause**. Both logs show pause_process executing ps j $pid on the same Illumos release and receiving illegal option -- j in the same prefetch test. Versions 8.2.1 and 8.2.2 show persistence of that portability failure; no intervening effective fix is established.

## Seed #16085

[BUG Cross-version listpack read aborts at listpack.c:1788 after loading a ≤8.8 RDB](https://github.com/redis/redis/issues/16085)

- [#8828](https://github.com/redis/redis/issues/8828) — **unrelated**. #8828 concerns CONFIG SET bind address validation in a test. The seed diagnoses listpack back-length widths changing across versions and asserts when reading old data.

- [#9160](https://github.com/redis/redis/issues/9160) — **unrelated**; added contrast pair. Both involve reading encoded values, but #9160 returns an incorrect sorted-set score specifically with ZRANDMEMBER count 1 on 6.2.4. The seed aborts after reading boundary-sized entries serialized before a listpack-format change in a much later version.

- [#10578](https://github.com/redis/redis/issues/10578) — **unrelated**. Both mention stream reads, but #10578 gets nil from XREAD using the $ cursor without a crash. The seed reads an older serialized boundary-sized listpack entry and aborts in lpValidateNext.

- [#13554](https://github.com/redis/redis/issues/13554) — **unrelated**. Both concern persisted data, but #13554 describes keys disappearing and dump.rdb becoming empty after an EC2/Kubernetes restart on 7.0.12. The seed successfully loads an older RDB and then aborts on a boundary-sized listpack read after an upgrade.

- [#14441](https://github.com/redis/redis/issues/14441) — **unrelated**. #14441 fails a test helper because Illumos ps rejects j. The seed fails listpack validation while reading cross-version serialized data.

- [#16078](https://github.com/redis/redis/issues/16078) — **same_cause**. Both identify PR #15151 changing listpack back-length widths at 16383, 2097151, and 268435455 bytes, causing old entries to fail validation. The seed adds an RDB/stream reproducer for the same compatibility defect. Neither report establishes an effective repair of that defect followed by its return; reported version boundaries also differ.
