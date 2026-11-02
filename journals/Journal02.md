**Prototype video:** [Watch the InfraScope prototype demonstration](https://drive.google.com/file/d/14HszA3YG7QWqkB0JsHzaSAVKNvOWK7Ds/view?usp=sharing)

# Journal 02 — InfraScope

## Problem Statement

Debugging involves recognizing patterns from GitHub reports of bugs and past solutions. Past history might be available from GitHub in the form of several bug reports with similar symptoms, but without specifying whether the cause behind the symptom is similar in all reports. The developer has to establish what took place previously, what was done about it, and whether the more recent report indicates a bug that returned or something else entirely. InfraScope will obtain GitHub information and generate timelines to show failures, past attempts at resolving the failure, and subsequent failures, complete with links to the source.

## Decomposition and Ordered Work Schedule

1. **Specify the data model and evidence rules.** Define the issue fields and the conditions for calling failures related. I can provide the AI example issues that fit and don't fit to make rules clear. Definitions determine collection and evaluation.

2. **Collect issues into SQLite.** Specify API pagination, necessary fields, duplicates prevention and error handling to AI; test the corresponding behaviors with the simulated API responses. Collecting has to be done before retrieval as searches require stored issues.

3. **Build retrieval and an evaluation dataset.** Create the keyword search functionality and manually annotate issues as related and unrelated in the meantime. These tasks can be performed in parallel after collecting is done. I can ask AI to improve retrieval approaches, test them against my annotations and introduce semantic search after.

4. **Link fixes and create timelines.** Retrieve issues' discussions and pull requests they relate to. I can ask AI to perform relationship extraction and sorting by date to build timelines; test the result against the source data. Retrieval reduces the number of issues to investigate in detail.

5. **Evaluate LLM similarities judgments.** Ask the LLM to cite the sources and distinguish shared symptoms from a common cause evidence. I can test the results by rephrasing prompts on labeled examples; evaluate unsupported conclusions. This relies on the collected evidence from Task 4.

6. **Create and evaluate the interface.** Specify a Streamlit flow to enter the problem, see the matching issues and open evidence. AI will be able to code individual elements, and user difficulties will help to improve them. This step follows all others as an evaluation of the full investigation process.

## Prototype and Testing

Current prototype allows to collect the issue and perform basic text search via standard Python libraries. A live import stored 16 Redis issues after excluding pull requests. Searches by titles/descriptions on the term "maxmemory" yield 3 matches. Rerun the import leaves 16 stored issues, showing duplicates prevention.

All 10 automated tests passed checking pagination, filtering, no description, storing, updating, search, bad requests, network failures and API errors. They confirm that older versions of records cannot overwrite newer versions. The current database stores a bounded sample, thus non-findings of a search are not conclusive in terms of no failure happening. AI analysis and timelines are unimplemented yet.

## Questions for My Mentor

- How will I determine if my tool can find recurring bugs when connected bug reports are easily traceable, but disconnected bug reports may not have sufficient information to determine if the same underlying bugs are present?
- What conditions should my tool use to decide whether it needs more Redis repository data or has enough evidence to generate a report?
