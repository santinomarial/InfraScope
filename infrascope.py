"""Collect and inspect GitHub issues using only the Python standard library."""

import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys

from evaluation import evaluate_dataset, prepare_dataset, write_dataset
from corpus import collect_years
from github import fetch_issues, normalize_repository
from history import collect_history, load_history, render_timeline, save_history
from retrieval import search_issues
from storage import connect_database, count_issues, find_issues, save_issues
from relationships import prepare_pairs, evaluate_pairs
from investigation import trace_report, load_investigation, render_investigation, discovery_summary
from judge import judge_dataset
from judge_evaluation import evaluate_judge


def repository(value):
    try:
        return normalize_repository(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def positive_int(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("Must be at least 1.")
    return number


def open_existing(path):
    if not path.is_file():
        raise ValueError("Database does not exist. Run collect first.")
    return connect_database(path)


def print_issues(rows, repo, excerpts=False):
    for row in rows:
        # JSON escaping keeps untrusted titles from injecting terminal controls.
        print(f"#{row['number']} [{row['state']}] {json.dumps(row['title'], ensure_ascii=False)}")
        print(f"  {json.dumps(row['url'], ensure_ascii=False)}")
        if excerpts:
            print(f"  Match: {json.dumps(row['excerpt'], ensure_ascii=False)}")
    print(f"Showing {len(rows)} matching issue(s) for {repo}.")


def run_collect(args):
    if args.fixture:
        records = json.loads(args.fixture.read_text(encoding="utf-8"))
    else:
        records = fetch_issues(args.repo, args.max_pages, os.environ.get("GITHUB_TOKEN"),
                               args.label, args.oldest_first)
    connection = connect_database(args.db)
    try:
        count = save_issues(connection, args.repo, records)
        total = count_issues(connection, args.repo)
    finally:
        connection.close()
    print(f"Processed {count} issues; {total} stored for {args.repo} in {args.db}.")
    print("Source: local fixture (not live data)." if args.fixture else
          f"Source: GitHub; at most {args.max_pages} API page(s). This is a bounded sample.")


def run_list(args):
    connection = open_existing(args.db)
    try:
        print_issues(find_issues(connection, args.repo, args.query, args.limit), args.repo)
    finally:
        connection.close()


def run_search(args):
    connection = open_existing(args.db)
    try:
        print_issues(search_issues(connection, args.repo, args.query, args.limit), args.repo, excerpts=True)
    finally:
        connection.close()
    print("Ordered by keyword relevance; matching words appear in brackets. These are leads, not confirmed relationships.")


def run_prepare_eval(args):
    connection = open_existing(args.db)
    try:
        dataset = prepare_dataset(connection, args.repo, args.query)
    finally:
        connection.close()
    write_dataset(args.output, dataset)
    print(f"Saved {len(dataset['records'])} reports and {len(dataset['cases'])} queries to {args.output}.")
    print("All labels are unreviewed. Read the reports and record labels, reasons, and reviewer before evaluation.")


def run_evaluate(args):
    dataset = json.loads(args.dataset.read_text(encoding="utf-8"))
    print(json.dumps(evaluate_dataset(dataset, args.k), indent=2, ensure_ascii=True))
    print("Null scores mean insufficient labels; recall covers labeled relevant reports only.")


def run_collect_years(args):
    connection = connect_database(args.db)
    try:
        manifest = collect_years(connection, args.repo, args.start_year, args.end_year,
                                 args.per_year, args.label, args.output, os.environ.get('GITHUB_TOKEN'), args.bug_title)
    finally:
        connection.close()
    print(f"Saved {len(manifest['records'])} reports across {len(manifest['years'])} year buckets; manifest: {args.output}.")


def run_prepare_pairs(args):
    connection = open_existing(args.db)
    try:
        dataset = prepare_pairs(connection, args.repo, args.seed, args.max_seeds, args.pool_size)
    finally:
        connection.close()
    write_dataset(args.output, dataset)
    print(f"Saved {len(dataset['records'])} reports and {len(dataset['cases'])} seed cases to {args.output}.")
    if not args.seed and len(dataset['cases']) < args.max_seeds:
        print(f"Only {len(dataset['cases'])} stored reports have explicit links to older reports, "
              f"fewer than --max-seeds {args.max_seeds}. Collect more reports or supply --seed.")
    print('Links are weak relationship evidence. Causal labels remain unreviewed.')


def run_evaluate_pairs(args):
    dataset = json.loads(args.dataset.read_text(encoding='utf-8'))
    report = evaluate_pairs(dataset, args.k)
    if args.output:
        write_dataset(args.output, report)
        print(json.dumps(report['summary'], indent=2))
        print(f'Saved full pair evaluation to {args.output}.')
    else:
        print(json.dumps(report, indent=2))


def run_trace(args):
    if args.judge and not args.model:
        raise ValueError('Supply --model or set OPENAI_MODEL when using --judge.')
    connection = connect_database(args.db)
    try:
        result = trace_report(connection, args.repo, args.issue, args.candidates, args.max_pages,
                              args.max_links, os.environ.get('GITHUB_TOKEN'), args.offline, args.refresh,
                              args.model if args.judge else None, discover=not args.no_discover)
    finally:
        connection.close()
    discovery = result.get('discovery')
    if discovery:
        print('GitHub search for older reports: ' + discovery_summary(discovery))
    print(f"Combined seed #{args.issue} with {len(result['comparisons'])} older candidates; "
          f"histories unavailable for {len(result['failures'])} candidates.")
    print(result['conclusion'])
    print('Use case-report with the same --repo, --issue, and --db to inspect the combined timeline.')


def run_judge_pairs(args):
    dataset = json.loads(args.dataset.read_text(encoding='utf-8'))
    connection = open_existing(args.histories_db) if args.histories_db else None
    try:
        run = judge_dataset(dataset, args.output, args.model, args.limit, connection,
                            args.dry_run, args.retrieval_pool)
    finally:
        if connection is not None:
            connection.close()
    print(f"{run['status']}: {len(run['predictions'])}/{run['available_pairs']} pairs saved to {args.output}.")
    print('Dry run: evidence packets only; no model calls or model scores.' if args.dry_run else
          'Judgments are provisional. Use evaluate-judge to measure label agreement and reranking coverage.')


def run_evaluate_judge(args):
    report = evaluate_judge(json.loads(args.dataset.read_text(encoding='utf-8')),
                            json.loads(args.predictions.read_text(encoding='utf-8')), args.k)
    if args.output:
        write_dataset(args.output, report)
    print(json.dumps(report, indent=2, ensure_ascii=True))


def run_case_report(args):
    connection = open_existing(args.db)
    try:
        report = render_investigation(load_investigation(connection, args.repo, args.issue))
    finally:
        connection.close()
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open('x', encoding='utf-8') as output:
            output.write(report)
        print(f'Saved combined report to {args.output}.')
    else:
        print(report)


def run_investigate(args):
    snapshot = collect_history(args.repo, args.issue, args.max_pages, args.max_links,
                               os.environ.get("GITHUB_TOKEN"))
    # Investigated reports and same-repository linked reports become searchable too.
    reports = [snapshot['issue']] + [linked['record'] for linked in snapshot['linked']
                                     if linked['kind'] == 'issues' and linked['repository'] == args.repo]
    connection = connect_database(args.db)
    try:
        save_issues(connection, args.repo, reports)
        save_history(connection, snapshot)
    finally:
        connection.close()
    print(f"Saved history for {args.repo} #{args.issue}: {len(snapshot['comments'])} comments, "
          f"{len(snapshot['events'])} timeline events, {len(snapshot['linked'])} expanded references.")
    coverage = snapshot['coverage']
    print(f"More comment pages: {coverage['comments_truncated']}; more timeline pages: "
          f"{coverage['timeline_truncated']}; references not expanded: {coverage['links_not_expanded']}.")
    print("Run timeline with the same --repo, --issue, and --db to inspect evidence and any collection warnings.")


def run_timeline(args):
    connection = open_existing(args.db)
    try:
        report = render_timeline(load_history(connection, args.repo, args.issue))
    finally:
        connection.close()
    if not args.output:
        print(report)
        return
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as output:
        output.write(report)
    print(f"Saved timeline to {args.output}.")


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    def command(name, handler, help, database=True):
        sub = subparsers.add_parser(name, help=help)
        sub.set_defaults(handler=handler)
        if database:
            sub.add_argument("--repo", type=repository, default="redis/redis")
            sub.add_argument("--db", type=Path, default=Path("data/infrascope.sqlite3"))
        return sub

    collect = command("collect", run_collect, "Fetch a bounded issue sample or import a fixture")
    collect.add_argument("--max-pages", type=positive_int, default=1,
                         help="Maximum API pages, 100 records/page including PRs (default: 1)")
    collect.add_argument("--label", help="Only collect issues with this GitHub label")
    collect.add_argument("--oldest-first", action="store_true",
                         help="Collect the oldest issues instead of the newest")
    collect.add_argument("--fixture", type=Path, help="Import local JSON instead of contacting GitHub")
    years = command('collect-years', run_collect_years, 'Sample bug-labeled issues from multiple years')
    years.add_argument('--start-year', type=int, required=True)
    years.add_argument('--end-year', type=int, required=True)
    years.add_argument('--per-year', type=positive_int, default=100)
    selection = years.add_mutually_exclusive_group()
    selection.add_argument('--label', default='class:bug', help='GitHub label (Redis default: class:bug)')
    selection.add_argument('--bug-title', action='store_true', help='Sample reports with bug in the title instead of filtering by label')
    years.add_argument('--output', type=Path, required=True, help='New collection manifest and frozen reports')
    show = command("list", run_list, "Inspect stored issues or filter by words")
    show.add_argument("--query", default="", help="Case-insensitive; every word must appear")
    show.add_argument("--limit", type=positive_int, default=10)
    search = command("search", run_search, "Rank reports by keyword relevance")
    search.add_argument("--query", required=True, help="Words to match; any word can match")
    search.add_argument("--limit", type=positive_int, default=10)
    prepare = command("prepare-eval", run_prepare_eval, "Snapshot stored reports for manual relevance labeling")
    prepare.add_argument("--query", action="append", required=True, help="Repeat for multiple queries")
    prepare.add_argument("--output", type=Path, required=True, help="New JSON file; never overwrites labels")
    evaluate = command("evaluate", run_evaluate, "Compare search methods on a labeled snapshot", database=False)
    evaluate.add_argument("--dataset", type=Path, required=True)
    evaluate.add_argument("--k", type=positive_int, default=5)
    pairs = command('prepare-pairs', run_prepare_pairs, 'Create report-pair evaluation with link evidence')
    pairs.add_argument('--seed', type=positive_int, action='append')
    pairs.add_argument('--max-seeds', type=positive_int, default=20)
    pairs.add_argument('--pool-size', type=positive_int, default=5)
    pairs.add_argument('--output', type=Path, required=True)
    pair_eval = command('evaluate-pairs', run_evaluate_pairs, 'Evaluate retrieval of older reports', database=False)
    pair_eval.add_argument('--dataset', type=Path, required=True)
    pair_eval.add_argument('--k', type=positive_int, default=5)
    pair_eval.add_argument('--output', type=Path)
    trace = command('trace', run_trace, 'Search from a report and combine candidate histories')
    trace.add_argument('--issue', type=positive_int, required=True)
    trace.add_argument('--candidates', type=positive_int, default=3)
    trace.add_argument('--max-pages', type=positive_int, default=1)
    trace.add_argument('--max-links', type=positive_int, default=3)
    trace.add_argument('--offline', action='store_true', help='Use saved histories only; no network requests')
    trace.add_argument('--refresh', action='store_true', help='Refresh histories instead of reusing saved snapshots')
    trace.add_argument('--no-discover', action='store_true',
                       help='Do not search GitHub for older related reports; rank stored reports only')
    trace.add_argument('--judge', action='store_true', help='Use OpenAI to classify and rerank candidate pairs (billable)')
    trace.add_argument('--model', default=os.environ.get('OPENAI_MODEL'), help='OpenAI model ID; required with --judge')
    judge = command('judge-pairs', run_judge_pairs, 'Run a bounded pair judge, or prepare evidence without API calls', database=False)
    judge.add_argument('--dataset', type=Path, required=True)
    judge.add_argument('--output', type=Path, required=True)
    judge.add_argument('--model', default=os.environ.get('OPENAI_MODEL'))
    judge.add_argument('--limit', type=positive_int, default=5, help='Maximum model calls or dry-run packets (default: 5)')
    judge.add_argument('--retrieval-pool', type=positive_int, default=10, help='BM25 pool size for judge reranking')
    judge.add_argument('--histories-db', type=Path, help='Optional saved histories; no GitHub calls are made by this command')
    judge.add_argument('--dry-run', action='store_true', help='Write evidence packets without a key or model calls')
    judge_eval = command('evaluate-judge', run_evaluate_judge, 'Measure model agreement and paired reranking', database=False)
    judge_eval.add_argument('--dataset', type=Path, required=True)
    judge_eval.add_argument('--predictions', type=Path, required=True)
    judge_eval.add_argument('--k', type=positive_int, default=5)
    judge_eval.add_argument('--output', type=Path)
    case_report = command('case-report', run_case_report, 'Read a saved combined investigation')
    case_report.add_argument('--issue', type=positive_int, required=True)
    case_report.add_argument('--output', type=Path)
    investigate = command("investigate", run_investigate,
                          "Collect one report's discussion and explicitly linked history")
    investigate.add_argument("--issue", type=positive_int, required=True)
    investigate.add_argument("--max-pages", type=positive_int, default=2)
    investigate.add_argument("--max-links", type=positive_int, default=5)
    timeline = command("timeline", run_timeline, "Read a saved investigation as a timeline")
    timeline.add_argument("--issue", type=positive_int, required=True)
    timeline.add_argument("--output", type=Path, help="Write a new Markdown report; does not overwrite files")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        args.handler(args)
    except FileExistsError as error:
        print(f"Error: {error.filename} already exists. Choose a new output path; InfraScope never overwrites files.",
              file=sys.stderr)
        return 1
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
