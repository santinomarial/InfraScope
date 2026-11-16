"""Remove routine test output while retaining diagnostic error lines."""

import re


ANSI = re.compile(r'\x1b\[[0-?]*[ -/]*[@-~]')
PASSING = re.compile(r'^\s*(?:\[ok\]|\[pass\]|PASS\b)', re.I)
ERROR = re.compile(r'\[err\]|\[exception\]|assertion failed|fatal error|error:|broken pipe|'
                   r'no such file|cannot open|illegal option|wrong # args|expected .+ (?:<|>|equal|match)|'
                   r'undefined reference|segmentation fault', re.I)
NOISE = re.compile(r'^\s*(?:Killing still running|Logged warnings|\[ready\]|\[\d+/\d+|'
                   r'Testing (?:unit|integration)|while executing|invoked from within|'
                   r'\(procedure |\("uplevel"|\(file |make\[?\d*\]?:|gmake\[?\d*\]?:|'
                   r'\s*(?:CC|AR|LINK) |# (?:Server|Clients|Memory|Stats)\s*$)', re.I)


def without_passing_tests(text):
    """Keep references in prose/code, but not incidental successful-test names."""
    return '\n'.join(line for line in ANSI.sub('', text or '').splitlines()
                     if not PASSING.search(line))


def focused_text(text):
    """A deterministic development heuristic, not a semantic diagnosis.

    Fenced code and log blocks are omitted except for explicit error lines.
    Error lines are placed first so long test output cannot bury the failure.
    """
    prose, errors = [], []
    fence = None
    for line in ANSI.sub('', text or '').splitlines():
        stripped = line.strip()
        match = re.match(r'^(`{3,}|~{3,})', stripped)
        if match:
            marker = match[1]
            if fence is None:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence):
                fence = None
            continue
        if not stripped or PASSING.search(line) or NOISE.search(line):
            continue
        if ERROR.search(line):
            errors.append(stripped[:600])
        elif fence is None and not re.match(r'^\s*(?:<[/\w]|\d+:\w\s|[\w_]+:\d)', line):
            prose.append(stripped)
    return '\n'.join(dict.fromkeys(errors))[:6000] + '\n' + '\n'.join(prose)[:12000]
