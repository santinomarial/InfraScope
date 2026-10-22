# InfraScope

InfraScope is a planned AI-assisted software reliability investigation tool. It aims to help developers investigate real GitHub issues, pull requests, and repository histories to find recurring bugs, trace attempted fixes, and assess whether similar failures reappear over time.

## Problem and Motivation

Large open-source projects accumulate years of bug reports, discussions, fixes, and regressions. Determining whether a failure has happened before can mean manually searching many records and piecing together their relationships and timelines. That work is time-consuming and makes historical reliability evidence difficult to use.

## Proposed Solution

InfraScope is intended to retrieve relevant GitHub records, identify potentially related failures, reconstruct the history around them, and produce evidence-backed investigation reports with links to their sources. The tool is not yet implemented; these capabilities are planned.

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
- pytest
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

This project is at its initial checkpoint. The roadmap above describes planned work only; no application functionality has been implemented yet.
