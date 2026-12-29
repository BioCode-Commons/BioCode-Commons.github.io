"""Render the homepage tool table from the tool registry and validated benchmark records.

Speed figures come only from records that pass `scripts.benchmarks.validate`.
Every value taken from the registry or a record is HTML-escaped here.
"""

import hashlib
import html
import json
import math
import re
import statistics
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from scripts.benchmarks import PROJECTS, render_table, validate
from scripts.vision import vision_graph

ROOT = Path(__file__).resolve().parents[1]
TOOLS_FILE = ROOT / 'content' / 'tools.json'

# Speedup bars use a log scale so 1.2× and 20× both stay readable.
SCALE_MIN, SCALE_MAX = 1.0, 25.0
SCALE_TICKS = (1, 2, 5, 10, 20)

# status -> (short label, long label, tone)
OUTPUT_CHECK = {
    'identical': ('Matched', 'Matched on tested inputs', 'ok'),
    'passed': ('Passed', 'Checks passed on reported workloads', 'pending'),
    'near': ('Near match', 'Small documented differences', 'pending'),
    'partial': ('Partial', 'Selected components tested', 'pending'),
    'differences': ('Gaps', 'Known compatibility gaps', 'pending'),
    'not_published': ('Not yet', 'Not yet published', 'none'),
    'not_applicable': ('n/a', 'No changes to compare yet', 'none'),
}
FORMAL = {
    'partial': ('Partial', 'Selected operations proved', 'pending'),
    'not_published': ('Not yet', 'Not yet published', 'none'),
}
FUZZING = {
    'matched': ('Matched', 'Matched within the reported test scope', 'ok'),
    'partial': ('Partial', 'Selected components fuzzed', 'pending'),
    'summary': ('No findings', 'No confirmed bugs, summary only', 'pending'),
    'not_published': ('Not yet', 'No report listed yet', 'none'),
}
# Several audits cover related programs. Match each tool to its reviewed report.
FUZZ_REPORTS = {
    'NuBWA': 'bwa/bwa-mem2-ub-and-crashes/README.md',
    'NuExpansionHunter': 'expansionhunter/README.md',
    'NuMAFFT': 'README.md',
    'NuTRF': 'README.md',
    'NuVCFtools': 'vcftools/README.md',
}
ICONS = {
    'ok': '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3.5 8.5l3 3 6-7" /></svg>',
    'pending': '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="5" /></svg>',
    'none': '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 8h8" /></svg>',
}


def esc(value):
    return html.escape(str(value), quote=True)


def https(value):
    parts = urlsplit(value)
    if parts.scheme != 'https' or not parts.hostname or parts.username:
        raise ValueError(f'Registry links must be HTTPS URLs: {value!r}')
    return value


def link(url, text, cls=''):
    attr = f' class="{cls}"' if cls else ''
    return f'<a{attr} href="{esc(https(url))}">{esc(text)}</a>'


def load_tools(path=TOOLS_FILE):
    tools = json.loads(Path(path).read_text())['tools']
    names = [tool['name'] for tool in tools]
    if names != sorted(names, key=str.lower) or len(set(names)) != len(names):
        raise ValueError('List tools once each, alphabetically')
    linked = [tool['benchmark'] for tool in tools if tool['benchmark']]
    if sorted(linked) != sorted(PROJECTS):
        raise ValueError('Every published benchmark project needs exactly one registry entry')
    for tool in tools:
        name = tool['name']
        if tool['benchmark'] and tool['benchmark'] != name:
            raise ValueError(f'Benchmark project mismatch for {name}')
        date.fromisoformat(tool['reviewed'])
        validate_migration(tool)
        check = tool['output_check']
        if check['status'] not in OUTPUT_CHECK:
            raise ValueError(f'Unknown output-check status for {name}')
        if check['status'] not in ('not_published', 'not_applicable') and not check['source']:
            raise ValueError(f'Missing output-check evidence for {name}')
        report = tool.get('fuzzing')
        if 'fuzzing' in tool:
            expected = FUZZ_REPORTS.get(name)
            if not isinstance(report, dict) or not all(isinstance(report.get(k), str) and report[k].strip()
                                                       for k in ('summary', 'text', 'source', 'amount')):
                raise ValueError(f'Provide fuzz testing scope and evidence for {name}')
            base = r'https://github\.com/E-bench/audit-report/blob/[0-9a-f]{40}/'
            if not expected or not re.fullmatch(base + re.escape(expected), report['source']):
                raise ValueError(f'Pin the reviewed fuzz testing report for {name}')
            # The audit's top-level summary has no per-tool detail, so it can only support 'summary'.
            if report.get('status') not in FUZZING or (report['status'] == 'summary') != (expected == 'README.md'):
                raise ValueError(f'Unsupported fuzz testing status for {name}')
            if report['status'] == 'matched':
                if (type(report.get('cases')) is not int or report['cases'] <= 0
                        or report.get('case_kind') not in ('generated', 'corpus')):
                    raise ValueError(f'Count and classify the tested cases for {name}')
                if report['amount'] != f"{case_count(report['cases'])} cases":
                    raise ValueError(f'Fuzz testing count differs from the displayed amount for {name}')
            elif 'cases' in report or 'case_kind' in report:
                raise ValueError(f'Only matched reports contribute case counts for {name}')
            if 'finding' in report:
                finding = report['finding']
                if (report['status'] in ('summary', 'not_published') or not isinstance(finding, dict)
                        or type(finding.get('count')) is not int or finding['count'] <= 0
                        or not finding.get('program') or not finding.get('text')):
                    raise ValueError(f'Describe the fuzz testing findings for {name}')
        formal = tool['formal']
        if formal['status'] not in FORMAL:
            raise ValueError(f'Unknown formal-verification status for {name}')
        if formal['status'] == 'partial' and (
                not all(formal.get(k) for k in ('source', 'text', 'summary', 'result', 'result_source'))
                or type(formal.get('proof_entries')) is not int or formal['proof_entries'] <= 0):
            raise ValueError(f'Provide proof scope and evidence for {name}')
        # A development audit can document a partial comparison, never a timing total.
        audit_check = report and check['status'] == 'partial' and check['source'] == report['source']
        project_reports = [tool['repo_benchmark_url'], formal.get('source'), formal.get('result_source')]
        if not audit_check:
            project_reports.append(check['source'])
        for source in project_reports:
            if source and not re.fullmatch(re.escape(tool['repo']) + r'/blob/[0-9a-f]{40}/.+', source):
                raise ValueError(f'Pin the {name} report to a full commit SHA')
        if check['status'] == 'identical':
            if not check['amount'] or not check['scale']:
                raise ValueError(f'Missing comparison scope for {name}')
            paired_totals(check['scale'])
        elif check['scale'] is not None:
            raise ValueError(f'Only documented output matches count toward totals ({name})')
        if bool(tool['based_on']) != bool(tool['credit']):
            raise ValueError(f"Credit the original authors of {tool['name']}")
    return tools


def published(record):
    return record is not None and record.get('status') != 'unpublished'


def ratios_of(record):
    return [r['baseline_seconds'] / r['candidate_seconds'] for r in record['rows']]


def ratio_text(values, suffix='×'):
    low, high = min(values), max(values)
    if round(low, 1) == round(high, 1):
        return f'{low:.1f}{suffix}'
    return f'{low:.1f}–{high:.1f}{suffix}'


def memory_text(record):
    changes = [100 * (1 - r['candidate_rss'] / r['baseline_rss']) for r in record['rows']]
    low, high = min(changes), max(changes)
    metric = record.get('memory_metric', 'Peak RSS')
    if abs(low) < 0.5 and abs(high) < 0.5:
        return f'{metric} within 0.5% of the original'
    if low >= -0.5:
        return f'{metric} {max(low, 0):.0f}–{high:.0f}% lower'
    if high <= 0.5:
        return f'{metric} {abs(min(high, 0)):.0f}–{abs(low):.0f}% higher'
    return f'{metric} from {abs(low):.0f}% higher to {high:.0f}% lower'


def commit_of(evidence_url):
    # validate() requires evidence pinned as /blob/<40-hex SHA>/.
    return evidence_url.split('/blob/', 1)[1][:7]


def scale(value):
    value = min(max(value, SCALE_MIN), SCALE_MAX)
    return 100 * math.log(value / SCALE_MIN) / math.log(SCALE_MAX / SCALE_MIN)


def scale_ticks():
    return ''.join(f'<span style="left:{scale(t):.2f}%">{t}×</span>' for t in SCALE_TICKS)


def speed_cell(tool, record, original):
    if not published(record):
        if tool['repo_benchmark_url']:
            return ('<td class="col-speed"><a class="repo-result" href="'
                    f'{esc(https(tool["repo_benchmark_url"]))}">Reported in repository'
                    '<span aria-hidden="true"> ↗</span></a></td>')
        return '<td class="col-speed"><span class="muted">Not yet published</span></td>'
    values = ratios_of(record)
    median = statistics.median(values)
    low, high = scale(min(values)), scale(max(values))
    n = len(values)
    tip = (f'{n} published comparison{"s" if n != 1 else ""} against {original}: '
           f'{min(values):.2f}× to {max(values):.2f}× faster wall time, median {median:.2f}×')
    return (f'<td class="col-speed"><div class="speed" title="{esc(tip)}">'
            f'<span class="speed-track"><span class="speed-range" '
            f'style="left:{low:.2f}%;width:{max(high - low, 0):.2f}%"></span>'
            f'<span class="speed-median" style="left:{scale(median):.2f}%"></span></span>'
            f'<span class="speed-value">{esc(ratio_text(values))}</span></div></td>')


def status_cell(cls, table, status, *notes):
    short, long, tone = table[status]
    note = ''.join(f'<span class="status-amount">{esc(n)}</span>' for n in notes if n)
    return (f'<td class="{cls}"><span class="status status-{tone}" title="{esc(long)}">'
            f'{ICONS[tone]}{esc(short)}</span>{note}</td>')


def tested_tools(tools):
    return [t for t in tools if t['output_check']['status'] == 'identical']


def paired_totals(scope):
    """Sum the same comparisons for both measures. Round only for display."""
    batches = scope.get('batches')
    if not isinstance(batches, list) or not batches:
        raise ValueError('Expected timing batches for matched outputs')
    pairs = core_seconds = 0
    seen = set()
    for batch in batches:
        label = batch.get('label')
        if not label or label in seen:
            raise ValueError('Each timing batch needs a distinct label')
        seen.add(label)
        for key in ('threads', 'pairs', 'repeats'):
            if type(batch.get(key)) is not int or batch[key] <= 0:
                raise ValueError(f'{key} must be a positive integer')
        for key in ('baseline_seconds', 'candidate_seconds'):
            value = batch.get(key)
            if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
                raise ValueError(f'{key} must be finite and positive')
        pairs += batch['pairs'] * batch['repeats']
        # Durations are already summed across the pairs in one repetition.
        seconds = batch['baseline_seconds'] + batch['candidate_seconds']
        core_seconds += seconds * batch['threads'] * batch['repeats']
    return pairs, core_seconds / 3600


def round_hours(hours):
    return f'≈{round(hours, -2 if hours >= 1000 else 0):,.0f}'


def test_scale(tools):
    tested = tested_tools(tools)
    rows = []
    runs = hours = 0
    for tool in tested:
        check = tool['output_check']
        scope = check['scale']
        count, estimate = paired_totals(scope)
        runs += count
        hours += estimate
        hours_label = 'core-hour' if round(estimate) == 1 else 'core-hours'
        rows.append(
            f'<tr><th scope="row">{link(check["source"], tool["name"])}</th>'
            f'<td>{esc(scope["data"])}<span>{esc(scope["hardware"])}</span></td>'
            f'<td class="num" data-label="pairs">{count}</td>'
            f'<td class="num" data-label="{hours_label}">{round_hours(estimate)}</td></tr>')
    stats = (f'<div class="scale-stats">'
             f'<div><strong>{round_hours(hours)}</strong><span>core-hours</span></div>'
             f'<div><strong>{runs:,}</strong><span>paired runs</span></div>'
             f'<div><strong>{len(tested)}</strong><span>tools with matched outputs</span></div>'
             f'</div>')
    table = (f'<table class="scale-table" aria-label="Paired runs with matching outputs"><thead><tr>'
             f'<th scope="col">Tool</th><th scope="col">Data</th>'
             f'<th scope="col" class="num">Pairs</th><th scope="col" class="num">Core-hours</th></tr></thead>'
             f'<tbody>{"".join(rows)}</tbody></table>')
    return stats + '\n' + table


def hero_demo(tools, records):
    # Rotate only through tools whose output match and speed are both published here.
    slides = []
    for t in tools:
        record = records.get(t['benchmark'])
        if t['demo'] and t['output_check']['status'] == 'identical' and published(record):
            mode = t['output_check'].get('mode')
            slides.append({
                'tool': t['name'], 'original': t['based_on']['name'],
                'format': t['demo']['format'], 'line': t['demo']['line'],
                'speedup': round(statistics.median(ratios_of(record)), 1),
                'amount': t['output_check']['amount'] + (f' in {mode}' if mode else ''),
            })
    data = json.dumps(slides, ensure_ascii=False, separators=(',', ':'))
    return data.replace('&', '\\u0026').replace('<', '\\u003c').replace('>', '\\u003e')


def evidence_date(value):
    day = date.fromisoformat(value)
    return f'<time datetime="{day.isoformat()}">{day.day} {day:%b %Y}</time>'


def validate_migration(tool):
    migration = tool.get('migration')
    if not migration:
        return
    name = tool['name']
    if not tool['output_check']['source'] or not migration.get('updated'):
        raise ValueError(f'Missing dated port evidence for {name}')
    if date.fromisoformat(migration['updated']) > date.fromisoformat(tool['reviewed']):
        raise ValueError(f'Port status for {name} postdates the review')
    if 'files' in migration:
        counts = migration['files']
        if (set(counts) != {'total', 'mapped', 'passed', 'under_review'}
                or any(type(n) is not int or n < 0 for n in counts.values())
                or counts['total'] == 0 or counts['mapped'] > counts['total']
                or counts['passed'] + counts['under_review'] != counts['mapped']):
            raise ValueError(f'Inconsistent file counts for {name}')
    elif not migration.get('summary'):
        raise ValueError(f'Describe the migration scope for {name}')


def migration_summary(migration):
    if 'files' in migration:
        files = migration['files']
        return f'{files["mapped"]} of {files["total"]} source files mapped to Rust.'
    return esc(migration['summary'])


def project_link(tool, label):
    slug = esc(tool['name'].lower())
    return (f'<a class="project-link" href="#tool-{slug}">{esc(label)}'
            '<span aria-hidden="true"> →</span></a>')


def spotlights(tools, records):
    """Summarize reviewed output checks independently of the refreshed timing feed."""
    projects = {tool['name']: tool for tool in tools}
    result = projects['NuExpansionHunter']
    picard, gatk = projects['RuPicard'], projects['RuGATK']
    check = result['output_check']
    record = records[result['benchmark']]
    parts = []
    if published(record):
        median = statistics.median(ratios_of(record))
        parts.append((f'{median:.1f}×', 'median speedup'))
    if check['scale']:
        pairs, _ = paired_totals(check['scale'])
        parts.append((pairs, 'paired runs'))
        amount = check['amount'].split(' ', 1)
        if len(amount) == 2:
            parts.append(amount)
    metrics = ''.join(f'<div><dt>{esc(label)}</dt><dd>{esc(value)}</dd></div>'
                      for value, label in parts)
    proof = result['formal']
    scope = ' ' + esc(proof['summary']) if proof['status'] == 'partial' else ''
    if check['scale']:
        threads = [group['threads'] for group in check['scale']['batches']]
        span = str(min(threads)) if min(threads) == max(threads) else f'{min(threads)}–{max(threads)}'
        mode = check.get('mode')
        opening = f'In {esc(mode)}, outputs' if mode else 'Outputs'
        summary = (f'{opening} matched {esc(result["based_on"]["name"])} in all completed pairs '
                   f'at {span} threads.')
    else:
        summary = esc(check['text'])
    files = picard['migration']['files']
    groups = [('passed', files['passed'], 'passed file checks'),
              ('review', files['under_review'], 'under review'),
              ('unmapped', files['total'] - files['mapped'], 'unmapped')]
    legend = ''.join(f'<li class="file-{key}"><b>{count}</b> {label}</li>'
                     for key, count, label in groups)
    latest = max(t['migration']['updated'] for t in (picard, gatk))
    return f'''          <article class="spotlight published">
            <div class="spot-meta">
              <span class="spot-kind"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M3 3v14h14M6.5 13V9m4 4V5m4 8V7"/></svg>Published result</span>
              <span>Reviewed {evidence_date(result["reviewed"])}</span>
            </div>
            <h3>{esc(result["name"])}</h3>
            <dl class="spot-metrics">{metrics}</dl>
            <p>{summary}{scope}</p>
            <div class="spot-actions">{project_link(result, "View tests, fuzzing and proofs")}</div>
          </article>
          <article class="spotlight migrating">
            <div class="spot-meta">
              <span class="spot-kind"><svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="5" cy="4" r="2"/><circle cx="15" cy="5" r="2"/><circle cx="5" cy="16" r="2"/><path d="M5 6v8m10-7c0 5-10 1-10 7"/></svg>Rust migration</span>
              <span>Updated {evidence_date(latest)}</span>
            </div>
            <h3>Picard &amp; GATK</h3>
            <p><strong>Picard</strong> · {migration_summary(picard["migration"])}</p>
            <ul class="file-key">{legend}</ul>
            <p class="file-note">Each check covers one source file. Coverage of whole commands varies.</p>
            <p><strong>GATK</strong> · {migration_summary(gatk["migration"])}</p>
            <div class="spot-actions">{project_link(picard, "Picard status")}{project_link(gatk, "GATK status")}</div>
          </article>'''


def credit_block(tool):
    credit = tool['credit']
    if not credit:
        return (f'<p class="detail-credit"><span>Original work</span>'
                f'New aligner by the {esc(tool["name"])} contributors.</p>')
    label = {'doi.org': 'Paper', 'github.com': 'Upstream repository'}.get(
        urlsplit(credit['paper']).hostname, 'Citation')
    return (f'<p class="detail-credit"><span>Original work</span>{esc(credit["text"])} '
            f'{link(credit["paper"], label)}</p>')


def fuzz_details(tool):
    report = tool.get('fuzzing')
    if not report:
        return f'<span class="status status-none">{ICONS["none"]}No report listed yet</span>'
    tone = FUZZING[report['status']][2]
    return (f'<span class="status status-{tone}">{ICONS[tone]}{esc(report["summary"])}</span>'
            f'<span>{esc(report["text"])} {link(report["source"], "Read audit")}</span>')


def stat(value, label):
    return f'<div><strong>{esc(value)}</strong><span>{esc(label)}</span></div>'


def case_count(cases):
    return f'{cases / 1e6:.1f}M' if cases >= 1e6 else f'{cases:,}'


def fuzz_results(tools):
    """Count generated test executions separately from checks on a fixed corpus."""
    matched = [t for t in tools if t.get('fuzzing', {}).get('status') == 'matched']
    generated = [t for t in matched if t['fuzzing']['case_kind'] == 'generated']
    stats = (stat(case_count(sum(t['fuzzing']['cases'] for t in generated)), 'generated cases')
             + stat(len(matched), 'tool with matched outputs' if len(matched) == 1 else 'tools with matched outputs'))
    scope = []
    for t in matched:
        if t['fuzzing']['case_kind'] == 'corpus':
            scope.append(f'{esc(t["name"])} matched on a separate corpus of {t["fuzzing"]["cases"]:,} cases.')
    if generated:
        names = ', '.join(esc(t['name']) for t in generated)
        scope.insert(0, f'{names} matched on valid inputs in the generated tests.')
    items = []
    for tool in tools:
        report = tool.get('fuzzing') or {}
        finding = report.get('finding')
        if finding:
            items.append(f'<li><strong>{finding["count"]}</strong><div><h5>bugs in {esc(finding["program"])}</h5>'
                         f'<p>{esc(finding["text"])} {link(report["source"], "Read audit")}</p></div></li>')
    return (f'<div class="scale-stats">{stats}</div>'
            f'<p class="scale-note">{" ".join(scope)}</p>'
            f'<h4 class="findings-title">Upstream bugs found</h4><ul class="findings">{"".join(items)}</ul>')


def proof_results(tools):
    proved = [t for t in tools if t['formal']['status'] == 'partial']
    entries = sum(t['formal']['proof_entries'] for t in proved)
    stats = stat(entries, 'entries with proofs') + stat(len(proved), 'tool' if len(proved) == 1 else 'tools')
    notes = ''.join(f'<p><strong>{esc(t["name"])}</strong> · {esc(t["formal"]["result"])} '
                    f'{link(t["formal"]["source"], "Proof register")} · '
                    f'{link(t["formal"]["result_source"], "Proof times")}</p>' for t in proved)
    return f'<div class="scale-stats">{stats}</div>{notes}'


def detail_row(tool, record, original, slug, revision):
    check = tool['output_check']
    _, check_long, check_tone = OUTPUT_CHECK[check['status']]
    formal = tool['formal']
    _, formal_long, formal_tone = FORMAL[formal['status']]
    proof = ''
    if formal['status'] == 'partial':
        proof = f'<span>{esc(formal["text"])} {link(formal["source"], "Proof obligations")}</span>'
    source = ''
    if check['source'] and check['source'] != tool.get('fuzzing', {}).get('source'):
        source = ' ' + link(check['source'], 'Source')
    migration = tool.get('migration')
    project = '<dt>Implementation</dt>'
    port_note = ''
    counts = ''
    if migration:
        project = f'<dt>Rust migration · {evidence_date(migration["updated"])}</dt>'
        port_note = f' {migration_summary(migration)}'
        if 'files' in migration:
            files = migration['files']
            counts = (f'Of the mapped files, {files["passed"]} passed individual differential checks '
                      f'and {files["under_review"]} remain under review. ')
    scale_line = ''
    if check['scale']:
        runs, hours = paired_totals(check['scale'])
        hours_label = 'core-hour' if round(hours) == 1 else 'core-hours'
        scale_line = (f'<span class="detail-scale">{runs} paired runs · {round_hours(hours)} {hours_label} · '
                      f'{esc(check["scale"]["hardware"])}</span>')
    links = [link(tool['repo'], 'Repository', 'button-link'),
             link(tool['repo'] + '/issues/new', 'Report an issue', 'button-link')]
    speed = '<p>No timing comparisons published here yet.</p>'
    measurements = ''
    if published(record):
        values = ratios_of(record)
        speed = (f'<p class="detail-speed"><strong>{esc(ratio_text(values))}</strong> '
                 f'faster wall time than {esc(original)} (median {statistics.median(values):.1f}×) · '
                 f'{esc(memory_text(record))}</p>')
        links.append(link(record['evidence_url'],
                          f'Evidence @ {commit_of(record["evidence_url"])}', 'button-link'))
        if not re.fullmatch('[0-9a-f]{40}', revision):
            raise ValueError('Pin the benchmark snapshot to a full commit SHA')
        data_url = f'{tool["repo"]}/blob/{revision}/benchmarks/published.json'
        measurements = f'''
              <details class="measurements">
                <summary>All {len(record['rows'])} measurements</summary>
                <p class="benchmark-note">{link(data_url, 'Timing data @ ' + revision[:7])}</p>
{render_table(record)}
              </details>'''
    elif tool['repo_benchmark_url']:
        note = esc(tool.get('performance_note', 'The project reports timings in its repository.'))
        speed = f'<p>{note} {link(tool["repo_benchmark_url"], "Read report")}</p>'
    return f'''          <tr class="detail-row" id="detail-{slug}" hidden>
            <td colspan="7">
              <div class="detail">
                <div class="detail-main">
                  <dl class="detail-project">
                    <div>{project}<dd>{esc(tool["description"])}{port_note}</dd></div>
                    <div><dt>Performance</dt><dd>{speed}</dd></div>
                  </dl>
                  {credit_block(tool)}
                </div>
                <dl class="detail-checks">
                  <div><dt>Output comparison</dt><dd><span class="status status-{check_tone}">{ICONS[check_tone]}{esc(check_long)}</span><span>{counts}{esc(check['text'])}{source}</span>{scale_line}</dd></div>
                  <div><dt>Fuzz testing</dt><dd>{fuzz_details(tool)}</dd></div>
                  <div><dt>Formal verification</dt><dd><span class="status status-{formal_tone}">{ICONS[formal_tone]}{esc(formal_long)}</span>{proof}</dd></div>
                </dl>
              </div>{measurements}
              <div class="detail-footer">
                <div class="detail-links">{''.join(links)}</div>
                <span>Evidence reviewed {evidence_date(tool["reviewed"])}</span>
              </div>
            </td>
          </tr>'''


def tool_rows(tool, record, revision):
    based = tool['based_on']
    original = based['name'] if based else 'the reference tool'
    slug = esc(tool['name'].lower())
    credit = tool['credit']
    check = tool['output_check']
    fuzz = tool.get('fuzzing') or {'status': 'not_published'}
    if based:
        cite = credit['short'] + (f", {credit['year']}" if credit['year'] else '')
        origin = f'{link(based["url"], based["name"])}<span class="credit">{esc(cite)}</span>'
    else:
        origin = '<span class="muted">New aligner</span>'
    return f'''        <tbody class="tool" id="tool-{slug}">
          <tr class="tool-row">
            <th scope="row" class="col-tool">
              <button type="button" class="tool-toggle" aria-expanded="false" aria-controls="detail-{slug}">
                <span class="tool-name">{esc(tool['name'])}</span>
                <span class="tool-task">{esc(tool['task'])}</span>
              </button>
            </th>
            <td class="col-origin">{origin}</td>
            {speed_cell(tool, record, original)}
            {status_cell('col-check', OUTPUT_CHECK, check['status'], check['amount'], check.get('mode'))}
            {status_cell('col-fuzz', FUZZING, fuzz['status'], fuzz.get('amount'))}
            {status_cell('col-formal', FORMAL, tool['formal']['status'])}
            <td class="col-more" aria-hidden="true"><span class="chevron"></span></td>
          </tr>
{detail_row(tool, record, original, slug, revision)}
        </tbody>'''


def load_records(directory):
    return {
        project: validate(json.loads((Path(directory) / f'{project}.json').read_text()), project)
        for project in PROJECTS
    }


def render_homepage(template, directory, tools_path=TOOLS_FILE):
    records = load_records(directory)
    revisions = json.loads((Path(directory) / 'sources.json').read_text())
    tools = load_tools(tools_path)
    comparisons = sum(len(r['rows']) for r in records.values() if published(r))
    styles = (ROOT / 'styles.css').read_bytes()
    values = {
        'SPOTLIGHTS': spotlights(tools, records),
        'VISION_GRAPH': vision_graph(),
        'TOOL_ROWS': '\n'.join(tool_rows(t, records.get(t['benchmark']), revisions.get(t['benchmark'], ''))
                               for t in tools),
        'SCALE_TICKS': scale_ticks(),
        'TOOL_COUNT': str(len(tools)),
        'TEST_SCALE': test_scale(tools),
        'FUZZ_RESULTS': fuzz_results(tools),
        'PROOF_RESULTS': proof_results(tools),
        'HERO_DEMO': hero_demo(tools, records),
        'COMPARISON_COUNT': str(comparisons),
        'STYLES_VERSION': hashlib.sha256(styles).hexdigest()[:10],
    }
    for key, value in values.items():
        token = '{{' + key + '}}'
        if template.count(token) != 1:
            raise ValueError(f'Expected one {token} placeholder')
        template = template.replace(token, value)
    if '{{' in template:
        raise ValueError('Unknown placeholder in template')
    return template
