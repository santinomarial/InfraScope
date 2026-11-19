# Saved browser example

`demo-histories.json` contains public GitHub snapshots for Redis reports
[#16085](https://github.com/redis/redis/issues/16085) and
[#16078](https://github.com/redis/redis/issues/16078), exported from the local
collector database. Each snapshot retains its collection timestamp, original
source URLs, discussion, and coverage limits.

The browser's **Try saved example** button imports these snapshots and the 676
records in `evaluation/redis-pairs.json` into the selected database. It does not
use the evaluation pair labels, call GitHub, or run the AI judge. Existing newer
records and snapshots are preserved. A fresh investigation is saved using the
current retrieval code. Candidates without a packaged history remain visibly
incomplete; this example does not establish recurrence.
