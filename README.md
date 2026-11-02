# InfraScope

InfraScope is an early prototype of an AI-assisted software reliability investigation tool. It aims to help developers investigate real GitHub issues, pull requests, and repository histories to find recurring bugs, trace attempted fixes, and assess whether similar failures reappear over time. The current prototype collects GitHub issues, stores them in SQLite, and supports basic local text search.

## Run the Prototype

Requires Python 3.10 or newer. No third-party packages or API key are required for public data.

```sh
python3 infrascope.py collect --repo redis/redis --max-pages 1
python3 infrascope.py list --repo redis/redis
python3 infrascope.py list --repo redis/redis --query timeout --limit 5
```

Collection requests up to 100 records per page, including pull requests, then excludes pull requests. Therefore one page can yield fewer than 100 issues. The default is one page: this is a bounded sample of recently created records, not the entire repository history. Increase `--max-pages` to sample more pages. Search only covers issues already stored; an empty result does not mean the repository has never had that problem.

The database defaults to `data/infrascope.sqlite3` and is ignored by Git. Repeating collection updates existing rows using repository and issue number as the key; older records do not overwrite newer ones. Stored fields include title, description, state, source URL, and creation/update timestamps. Comments, PR relationships, and AI analysis are not implemented yet. Search uses a case-insensitive literal substring (SQLite's default case folding is primarily ASCII).

If GitHub rate-limits requests, wait and retry or supply a token through the `GITHUB_TOKEN` environment variable. The program does not print or store that token. Network/API failures return an error without importing a partial fetched batch.

### Reproducible Offline Demo

The fixture contains two **synthetic issues** and one synthetic pull request. These are not Redis reports; use the separate demo repository and database below.

```sh
python3 infrascope.py collect --repo demo/demo --fixture tests/fixtures/issues.json --db data/demo.sqlite3
python3 infrascope.py list --repo demo/demo --db data/demo.sqlite3
python3 infrascope.py list --repo demo/demo --db data/demo.sqlite3 --query timeout
python3 infrascope.py collect --repo demo/demo --fixture tests/fixtures/issues.json --db data/demo.sqlite3
python3 -m unittest discover -s tests -v
```

Expect two stored issues, one timeout match, and still two issues after the repeated import. All ten tests should pass. Tests cover persistence, filtering, updates, stale records, search, pagination, invalid input, and network/API failures without contacting GitHub.

### Video Walkthrough (Under Three Minutes)

1. Explain that issue collection is the first task in the project decomposition.
2. Run the live collection and list commands, or explicitly identify the offline fixture as synthetic.
3. Demonstrate text search and repeat collection to show that stored issues are not duplicated.
4. Run the tests and explain that similarity analysis and timelines are future work.

Upload your recording, enable viewing for anyone with the link, and replace the placeholder at the top of `journals/Journal02.md` before submission.

## Problem and Motivation

Large open-source projects accumulate years of bug reports, discussions, fixes, and regressions. Determining whether a failure has happened before can mean manually searching many records and piecing together their relationships and timelines. That work is time-consuming and makes historical reliability evidence difficult to use.

## Proposed Solution

InfraScope is intended to retrieve relevant GitHub records, identify potentially related failures, reconstruct the history around them, and produce evidence-backed investigation reports with links to their sources. Issue collection and basic local text search are implemented; relationship analysis and investigation reports are planned.

## Planned Features

- Retrieve issues and pull requests from public GitHub repositories using the GitHub REST API.
- Store record metadata, descriptions, timestamps, and relationships in SQLite.
- Search historical records with keyword and semantic retrieval.
- Use an LLM to assess similarities between bug reports and identify potential recurring failures.
- Reconstruct timelines of reported problems, attempted fixes, and subsequent reports.
- Generate investigation reports with direct links to supporting issues and pull requests.
- Provide an interactive Streamlit interface.
- Evaluate retrieval accuracy and investigation quality against manually verified examples.

## Planned Technology Stack

- Python
- GitHub REST API
- SQLite
- Pandas
- Streamlit
- LLM API
- Python unittest (current prototype tests)
- Optional embeddings for semantic retrieval

## Public Data Source and Initial Scope

The initial investigation target is the public [`redis/redis`](https://github.com/redis/redis) repository. InfraScope is planned to use publicly available issue, pull request, and repository-history data retrieved through the GitHub REST API.

## Development Roadmap

1. Define the investigation workflow and data model for GitHub records.
2. Retrieve and store public issues and pull requests for the initial repository.
3. Build and evaluate keyword-based historical search.
4. Explore semantic retrieval and LLM-assisted similarity investigation.
5. Reconstruct event timelines and generate evidence-linked reports.
6. Develop the Streamlit interface and evaluate investigation quality.

## Project Status

The Journal 02 prototype implements bounded issue collection, SQLite persistence, and basic text search through a command-line interface. Ten automated tests pass, and a live one-page Redis import was verified. AI investigation, PR collection, timelines, and the Streamlit interface remain planned work.

API references: [repository issues](https://docs.github.com/en/rest/issues/issues#list-repository-issues) and [pagination](https://docs.github.com/en/rest/using-the-rest-api/using-pagination-in-the-rest-api).
