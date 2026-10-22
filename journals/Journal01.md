# Project Journal 01 — InfraScope

## 1. Problem Description, Uniqueness, and Motivation
For my final project, I want to build InfraScope, a tool that helps software developers investigate recurring bugs and reliability problems in open-source projects. Large repositories can accumulate thousands of GitHub issues, pull requests, and discussions over several years. When a developer encounters a bug, it can be difficult to determine whether a similar problem occurred before, what caused it, whether someone attempted to fix it, and whether the problem eventually reappeared.

My idea is to create a tool that examines this history and connects related information. For example, someone investigating a connection timeout in Redis could use InfraScope to find similar historical reports, identify relevant pull requests, and reconstruct how developers previously addressed the problem. The tool would use AI to compare issue descriptions, investigate potential relationships, and generate reports that link directly to the original evidence.

I researched existing solutions, particularly GitHub's issue search, GitHub Copilot, and Sentry. GitHub allows developers to search issues and pull requests using filters, while Copilot can answer questions about repository code. Sentry can also identify when previously resolved application errors occur again. These tools already address important parts of software debugging and reliability analysis.

I want to focus on tracing recurring failures through GitHub discussions, from the original report to attempted fixes and later incidents. I find this problem interesting because a reported bug may have a long history that is difficult to uncover through ordinary searches. InfraScope would make it easier to investigate that history and understand what the available evidence actually shows.

## 2. Why the Problem Is Complex
I think the most challenging part will be determining whether different bug reports actually describe the same underlying problem.

Two GitHub issues might use completely different language to describe similar failures. Conversely, two issues might mention the same error message but have unrelated causes. A useful investigation therefore requires examining issue descriptions, comments, timestamps, linked pull requests, and the outcomes of previous fixes.

The application will also need to retrieve information from GitHub, organize it in a database, search large amounts of text, and distinguish confirmed relationships from possible similarities. A major challenge will be preventing the system from claiming that a regression occurred simply because two reports sound alike.

Building a tool that can collect, search, connect, and interpret this information involves several components that must work together. It would be difficult to implement and refine the entire process within the course timeline without AI assistance.

I plan to use generative AI to help prototype the application, develop retrieval methods, investigate programming errors, and build tests. The application itself will also use an LLM to analyze related records and generate evidence-backed explanations.

## 3. Expertise I Bring to the Project
To address this problem, I plan to use GitHub's API to collect information about issues, pull requests, and previous fixes. I will organize this information in a database so that the application can search through historical records and identify potentially related problems.

I will then use AI to analyze issue descriptions, compare reported symptoms, and examine how developers attempted to resolve them. By combining this information with timestamps and links between issues and pull requests, InfraScope will reconstruct the history of a particular problem and identify cases where similar failures may have occurred again.

I also plan to test the results against actual GitHub discussions to check whether the connections identified by the application are accurate. This should help reduce incorrect conclusions and make the investigation reports more reliable.

## 4. Course Goals and Moving Beyond My Comfort Zone
One of my goals in CS 1066 is to become more effective at using generative AI to solve complex programming problems. I want to improve my ability to describe technical requirements clearly, evaluate AI-generated code, and refine solutions through debugging and testing.

InfraScope will allow me to apply several concepts we have covered, including working with APIs, JSON, dictionaries, data processing, databases, prompting, and iterative development.

The project will involve developing a process for retrieving information from large collections of GitHub records, identifying relationships between issues, and evaluating the accuracy of AI-generated investigations. I expect that getting these components to work together reliably will require substantial experimentation, testing, and refinement.

By the end of the project, I hope to have a working prototype that can investigate a specific reliability problem in an open-source repository and produce a useful, verifiable report. I also want to become better at using AI as a development tool while maintaining responsibility for the correctness of the final application.

## Research References

1. [GitHub Documentation — Filtering and Searching Issues and Pull Requests](https://docs.github.com/en/issues/tracking-your-work-with-issues/using-issues/filtering-and-searching-issues-and-pull-requests)
2. [GitHub Documentation — Repository Indexing for Copilot](https://docs.github.com/en/copilot/concepts/prompting-and-context/repository-indexing)
3. [GitHub Documentation — Linking Pull Requests to Issues](https://docs.github.com/en/issues/tracking-your-work-with-issues/using-issues/linking-a-pull-request-to-an-issue)
4. [Sentry Documentation — Issue Status and Regressions](https://docs.sentry.io/product/issues/states-triage/)
5. [Redis — GitHub Repository](https://github.com/redis/redis)
