# InfraScope

InfraScope is a project to build an AI-assisted GitHub bug investigation tool. It will help developers find related bug reports, trace previous fixes, and investigate whether a failure has returned. The initial focus is the public [Redis repository](https://github.com/redis/redis).

Bug reports can describe similar symptoms without identifying the same cause. InfraScope's goal is to assemble the relevant reports, discussions, and fixes into a timeline with source links, showing which connections are supported and which remain uncertain.

## Current Prototype

The current version is a Python command-line tool that:

- Collects a limited sample of GitHub issues, excluding pull requests.
- Stores their titles, descriptions, states, timestamps, and source links in SQLite.
- Updates existing records without creating duplicates or replacing newer data with older versions.
- Searches stored titles and descriptions for a word or phrase.

AI analysis, connections to fixes, timelines, and a graphical interface are planned. Search results currently indicate matching text; they do not establish that reports describe the same underlying bug.

[Watch the prototype demonstration](https://drive.google.com/file/d/14HszA3YG7QWqkB0JsHzaSAVKNvOWK7Ds/view?usp=sharing).

## Run It

Use Python 3.10 or newer. Run these commands from the repository folder. No additional Python packages are needed.

**1. Collect Redis issues:**

```sh
python3 infrascope.py collect --repo redis/redis
```

This creates `data/infrascope.sqlite3`. The database stays on your computer and is excluded from Git.

By default, collection requests one page of up to 100 GitHub records. That page can contain pull requests, which the tool excludes, so fewer than 100 issues may be stored. To collect more pages, add `--max-pages 3`. Public repositories can be accessed without a token; an optional `GITHUB_TOKEN` environment variable supports authenticated requests if needed.

**2. View three stored reports:**

```sh
python3 infrascope.py list --repo redis/redis --limit 3
```

**3. Search their titles and descriptions:**

```sh
python3 infrascope.py list --repo redis/redis --query maxmemory
```

Search only checks collected records. No matches does not mean the repository has never had that problem.

**4. Repeat collection to check duplicate prevention:**

```sh
python3 infrascope.py collect --repo redis/redis
```

If the returned issues have not changed, the stored count stays the same. In the verified prototype run, collection stored 16 issues, search returned three matches, and repeating collection kept the total at 16. Live results can change as the repository changes.

## Tests

```sh
python3 -m unittest discover -s tests -v
```

The ten tests cover collection, pagination, filtering, storage, updates, search, and error handling. They use simulated API responses and temporary databases, so they do not require network access or modify your collected data.

## Offline Example

To try the tool without contacting GitHub, import the synthetic sample into a separate database:

```sh
python3 infrascope.py collect --repo demo/demo --fixture tests/fixtures/issues.json --db data/demo.sqlite3
python3 infrascope.py list --repo demo/demo --db data/demo.sqlite3 --query timeout
```

This stores two fictional issues and returns one timeout match. The sample does not represent actual Redis bugs.

## Next Steps

1. Evaluate retrieval against manually reviewed bug reports.
2. Collect related discussions and pull requests to connect reports with attempted fixes.
3. Build timelines and evaluate LLM judgments using source evidence.
4. Create a Streamlit interface for reviewing investigations.

Project journals: [Journal 01](journals/Journal01.md) · [Journal 02](journals/Journal02.md).
