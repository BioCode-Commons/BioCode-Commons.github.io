"""Render the merged homepage from validated, source-linked benchmark records."""

import json
from pathlib import Path

from scripts.benchmarks import PROJECTS, validate


PROJECT_KEYS = {
    'NuSTAR': 'nustar',
    'NuExpansionHunter': 'nuexp',
    'NuTRF': 'nutrf',
    'NuMAFFT': 'numafft',
    'NuVCFtools': 'nuvcftools',
}


def format_range(values, suffix):
    low, high = min(values), max(values)
    if round(low, 2) == round(high, 2):
        return f'{low:.2f}{suffix}'
    return f'{low:.2f}–{high:.2f}{suffix}'


def memory_summary(rows):
    changes = [100 * (1 - row['candidate_rss'] / row['baseline_rss']) for row in rows]
    if min(changes) >= 0:
        return f'{min(changes):.1f}–{max(changes):.1f}% less'
    if max(changes) <= 0:
        return f'{abs(max(changes)):.1f}–{abs(min(changes)):.1f}% more'
    return 'Varies; see rows'


def project_panel(data):
    title = data['project']
    if data.get('status') == 'unpublished':
        return {
            'title': title,
            'badge': 'Pending',
            'subtitle': 'No benchmark results published yet.',
            'metrics': {'speedup': 'Pending', 'ramCut': 'Pending', 'match': 'Pending'},
            'headers': ['Dataset / task', 'Original wall (s)', 'Updated wall (s)',
                        'Speedup', 'Peak memory'],
            'rows': [['Pending', 'Pending', 'Pending', 'Pending', 'Pending']],
            'note': '',
            'evidenceUrl': '',
        }

    decimals = data['display']
    ratios = [row['baseline_seconds'] / row['candidate_seconds'] for row in data['rows']]
    rows = []
    for row in data['rows']:
        rows.append([
            f"{row['dataset']} · {row['resources']}",
            f"{row['baseline_seconds']:,.{decimals['time_decimals']}f}",
            f"{row['candidate_seconds']:,.{decimals['time_decimals']}f}",
            f"{row['baseline_seconds'] / row['candidate_seconds']:.3f}×",
            (f"{row['baseline_rss']:,.{decimals['rss_decimals']}f} → "
             f"{row['candidate_rss']:,.{decimals['rss_decimals']}f} {data['rss_unit']}"),
        ])
    return {
        'title': title,
        'badge': 'Published benchmark',
        'subtitle': ''.join(segment['text'] for segment in data['caption']),
        'metrics': {'speedup': format_range(ratios, '×'),
                    'ramCut': memory_summary(data['rows']),
                    'match': 'See source'},
        'headers': ['Dataset / task · resources', 'Original wall (s)',
                    'Updated wall (s)', 'Speedup',
                    f"{data.get('memory_metric', 'Peak RSS')} ({data['rss_unit']})"],
        'rows': rows,
        'note': ''.join(segment['text'] for segment in data['note']),
        'evidenceUrl': data['evidence_url'],
    }


def render_homepage(template, directory):
    records = {
        project: validate(json.loads((Path(directory) / f'{project}.json').read_text()), project)
        for project in PROJECTS
    }
    panels = {PROJECT_KEYS[project]: project_panel(records[project]) for project in PROJECTS}
    exp = records['NuExpansionHunter']
    if exp.get('status') == 'unpublished':
        hero_speedup = hero_memory = 'Pending'
    else:
        hero_speedup = format_range(
            [row['baseline_seconds'] / row['candidate_seconds'] for row in exp['rows']], '×')
        hero_memory = f"{max(100 * (1 - row['candidate_rss'] / row['baseline_rss']) for row in exp['rows']):.1f}%"
    data_json = json.dumps(panels, ensure_ascii=False, separators=(',', ':'))
    # A dataset string cannot terminate the surrounding script or become HTML.
    data_json = data_json.replace('&', '\\u0026').replace('<', '\\u003c').replace('>', '\\u003e')
    values = {'BENCHMARK_DATA_JSON': data_json, 'HERO_SPEEDUP': hero_speedup,
              'HERO_MEMORY_SAVING': hero_memory}
    for key, value in values.items():
        token = '{{' + key + '}}'
        if template.count(token) != 1:
            raise ValueError(f'Expected one {token} placeholder')
        template = template.replace(token, value)
    return template
