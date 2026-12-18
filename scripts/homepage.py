"""Render the homepage tool table from the tool registry and validated benchmark records.

Speed figures come only from records that pass `scripts.benchmarks.validate`.
Every value taken from the registry or a record is HTML-escaped here.
"""

import hashlib
import html
import json
import math
import statistics
from pathlib import Path
from urllib.parse import urlsplit

from scripts.benchmarks import PROJECTS, render_table, validate

ROOT = Path(__file__).resolve().parents[1]
TOOLS_FILE = ROOT / 'content' / 'tools.json'

# Speedup bars use a log scale so 1.2× and 20× both stay readable.
SCALE_MIN, SCALE_MAX = 1.0, 25.0
SCALE_TICKS = (1, 2, 5, 10, 20)

# status -> (short label, long label, tone)
OUTPUT_CHECK = {
    'identical': ('Identical', 'Matches the original', 'ok'),
    'not_published': ('Not yet', 'Not yet published', 'none'),
    'not_applicable': ('n/a', 'No changes to compare yet', 'none'),
}
FORMAL = {
    'not_published': ('Not yet', 'Not yet published', 'none'),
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
    linked = {tool['benchmark'] for tool in tools if tool['benchmark']}
    if linked != set(PROJECTS):
        raise ValueError('Every published benchmark project needs exactly one registry entry')
    for tool in tools:
        if tool['output_check']['status'] not in OUTPUT_CHECK:
            raise ValueError(f"Unknown output-check status for {tool['name']}")
        if tool['output_check']['status'] == 'identical' and not (
                tool['output_check'].get('amount') and tool['output_check'].get('scale')):
            raise ValueError(f"Say how much data {tool['name']}'s output check covered")
        if bool(tool['based_on']) != bool(tool['credit']):
            raise ValueError(f"Credit the original authors of {tool['name']}")
        if tool['formal']['status'] not in FORMAL:
            raise ValueError(f"Unknown formal-verification status for {tool['name']}")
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


def status_cell(cls, table, status, amount=None):
    short, long, tone = table[status]
    note = f'<span class="status-amount">{esc(amount)}</span>' if amount else ''
    return (f'<td class="{cls}"><span class="status status-{tone}" title="{esc(long)}">'
            f'{ICONS[tone]}{esc(short)}</span>{note}</td>')


def tested_tools(tools):
    return [t for t in tools if t['output_check']['status'] == 'identical']


def round_hours(hours):
    if hours >= 1000:
        return f'≈{round(hours, -2):,.0f}'
    return f'{hours:,}'


def test_scale(tools):
    tested = tested_tools(tools)
    runs = sum(t['output_check']['scale']['runs'] for t in tested)
    hours = sum(t['output_check']['scale']['core_hours'] for t in tested)
    stats = (f'<div class="scale-stats">'
             f'<div><strong>{round_hours(hours)}</strong><span>core-hours</span></div>'
             f'<div><strong>{runs}</strong><span>paired runs</span></div>'
             f'<div><strong>{len(tested)}</strong><span>tools, every output identical</span></div>'
             f'</div>')
    rows = '\n'.join(
        f'<tr><th scope="row">{esc(t["name"])}</th>'
        f'<td>{esc(t["output_check"]["scale"]["data"])}<span>{esc(t["output_check"]["scale"]["hardware"])}</span></td>'
        f'<td class="num" data-label="runs">{t["output_check"]["scale"]["runs"]}</td>'
        f'<td class="num" data-label="core-hours">{round_hours(t["output_check"]["scale"]["core_hours"])}</td></tr>'
        for t in tested)
    table = (f'<table class="scale-table"><thead><tr><th scope="col">Tool</th><th scope="col">Data</th>'
             f'<th scope="col" class="num">Runs</th><th scope="col" class="num">Core-hours</th></tr></thead>'
             f'<tbody>{rows}</tbody></table>')
    return stats + '\n' + table


def hero_demo(tools, records):
    # Rotate only through tools whose output match and speed are both published here.
    slides = []
    for t in tools:
        record = records.get(t['benchmark'])
        if t['demo'] and t['output_check']['status'] == 'identical' and published(record):
            slides.append({
                'tool': t['name'], 'original': t['based_on']['name'],
                'format': t['demo']['format'], 'line': t['demo']['line'],
                'speedup': round(statistics.median(ratios_of(record)), 1),
                'amount': t['output_check']['amount'],
            })
    data = json.dumps(slides, ensure_ascii=False, separators=(',', ':'))
    return data.replace('&', '\\u0026').replace('<', '\\u003c').replace('>', '\\u003e')


def credit_block(tool):
    credit = tool['credit']
    if not credit:
        return ''
    label = 'Paper' if 'doi.org' in credit['paper'] else 'Citation'
    return (f'<p class="detail-credit"><span>Original work</span>{esc(credit["text"])} '
            f'{link(credit["paper"], label)}</p>')


def detail_row(tool, record, original, slug):
    check = tool['output_check']
    _, check_long, check_tone = OUTPUT_CHECK[check['status']]
    _, formal_long, formal_tone = FORMAL[tool['formal']['status']]
    source = ' ' + link(check['source'], 'Source') if check['source'] else ''
    scale = check.get('scale')
    scale_line = (f'<span class="detail-scale">{scale["runs"]} paired runs · '
                  f'{round_hours(scale["core_hours"])} core-hours · {esc(scale["hardware"])}</span>'
                  if scale else '')
    links = [link(tool['repo'], 'Repository', 'button-link')]
    speed = ''
    measurements = ''
    if published(record):
        values = ratios_of(record)
        speed = (f'<p class="detail-speed"><strong>{esc(ratio_text(values))}</strong> '
                 f'faster wall time than {esc(original)} (median {statistics.median(values):.1f}×) · '
                 f'{esc(memory_text(record))}</p>')
        links.append(link(record['evidence_url'],
                          f'Evidence @ {commit_of(record["evidence_url"])}', 'button-link'))
        measurements = f'''
              <details class="measurements">
                <summary>All {len(record['rows'])} measurements</summary>
{render_table(record)}
              </details>'''
    elif tool['repo_benchmark_url']:
        links.append(link(tool['repo_benchmark_url'], 'Results in repository', 'button-link'))
    return f'''          <tr class="detail-row" id="detail-{slug}" hidden>
            <td colspan="6">
              <div class="detail">
                <div class="detail-main">
                  <p class="detail-description">{esc(tool['description'])}</p>
                  {speed}{credit_block(tool)}
                  <div class="detail-links">{''.join(links)}</div>
                </div>
                <dl class="detail-checks">
                  <div><dt>Same output on real data</dt><dd><span class="status status-{check_tone}">{ICONS[check_tone]}{esc(check_long)}</span><span>{esc(check['text'])}{source}</span>{scale_line}</dd></div>
                  <div><dt>Formal verification</dt><dd><span class="status status-{formal_tone}">{ICONS[formal_tone]}{esc(formal_long)}</span></dd></div>
                </dl>
              </div>{measurements}
            </td>
          </tr>'''


def tool_rows(tool, record):
    based = tool['based_on']
    original = based['name'] if based else 'the reference tool'
    slug = esc(tool['name'].lower())
    credit = tool['credit']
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
            {status_cell('col-check', OUTPUT_CHECK, tool['output_check']['status'], tool['output_check']['amount'])}
            {status_cell('col-formal', FORMAL, tool['formal']['status'])}
            <td class="col-more" aria-hidden="true"><span class="chevron"></span></td>
          </tr>
{detail_row(tool, record, original, slug)}
        </tbody>'''


def load_records(directory):
    return {
        project: validate(json.loads((Path(directory) / f'{project}.json').read_text()), project)
        for project in PROJECTS
    }


def render_homepage(template, directory, tools_path=TOOLS_FILE):
    records = load_records(directory)
    tools = load_tools(tools_path)
    comparisons = sum(len(r['rows']) for r in records.values() if published(r))
    styles = (ROOT / 'styles.css').read_bytes()
    values = {
        'TOOL_ROWS': '\n'.join(tool_rows(t, records.get(t['benchmark'])) for t in tools),
        'SCALE_TICKS': scale_ticks(),
        'TOOL_COUNT': str(len(tools)),
        'TEST_SCALE': test_scale(tools),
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
