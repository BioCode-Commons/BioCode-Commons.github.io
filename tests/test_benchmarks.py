import copy
import hashlib
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import benchmarks as b
import sync_benchmarks as sync
from scripts.homepage import load_tools, paired_totals, render_homepage, tested_tools, TOOLS_FILE

PLACEHOLDERS = r'\{\{(?:TOOL_ROWS|SCALE_TICKS|TOOL_COUNT|COMPARISON_COUNT|STYLES_VERSION|TEST_SCALE|HERO_DEMO)\}\}'

class PublishedBenchmarks(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((ROOT / 'benchmarks/NuExpansionHunter.json').read_text())

    def test_template_matches_reviewed_checksum(self):
        # Update tests/nonbenchmark-template.sha256 deliberately when the template is redesigned.
        template = (ROOT / 'template.html').read_text()
        original_template = (ROOT / 'tests/nonbenchmark-template.sha256').read_text().strip()
        template = re.sub(PLACEHOLDERS, '', template)
        template = '\n'.join(line for line in template.splitlines() if line.strip())
        self.assertEqual(hashlib.sha256(template.encode()).hexdigest(), original_template)

    def test_all_published_records(self):
        for p in b.PROJECTS:
            b.validate(json.loads((ROOT / 'benchmarks' / (p + '.json')).read_text()), p)

    def test_first_publication(self):
        p = 'NuVCFtools'
        pending = {'schema_version': 1, 'project': p, 'status': 'unpublished'}
        self.assertEqual(b.validate(pending, p), pending)
        self.assertNotIn('<table>', b.render_table(pending))
        self.assertNotIn('×', b.render_summary(pending))
        for change in ({'rows': []}, {'status': 'typo'}, {'project': 'NuTRF'}):
            with self.assertRaises(ValueError):
                b.validate({**pending, **change}, p)
        measured = {**self.data, 'project': p,
                    'evidence_url': self.data['evidence_url'].replace(self.data['project'], p)}
        self.assertIn('<table>', b.render_table(b.validate(measured, p)))
        self.assertIn('×', b.render_summary(measured))
        with self.assertRaises(ValueError):
            b.validate({**measured, 'rows': []}, p)

    def test_memory_measure_uses_source_label(self):
        for metric in ('Peak RAM', 'Peak RSS'):
            d = {**self.data, 'memory_metric': metric}
            self.assertIn(metric, b.render_header(b.validate(d, d['project'])))
            self.assertIn(metric, b.render_summary(d))
        d.pop('memory_metric')
        self.assertIn('Peak RSS', b.render_header(d))
        with self.assertRaises(ValueError):
            b.validate({**d, 'memory_metric': 'unknown'}, d['project'])

    def test_invalid_numbers(self):
        for value in (0, -1, True, '1', float('nan'), float('inf')):
            d = copy.deepcopy(self.data)
            d['rows'][0]['candidate_seconds'] = value
            with self.assertRaises(ValueError): b.validate(d, d['project'])

    def test_invalid_metadata(self):
        for key, value in [('rss_unit', 'GB'), ('evidence_url', 'https://github.com/x/y/blob/main/BENCHMARKS.md'), ('project', 'Unknown')]:
            d = copy.deepcopy(self.data); d[key] = value
            with self.assertRaises(ValueError): b.validate(d, 'NuExpansionHunter')

    def test_duplicate_rows(self):
        self.data['rows'].append(copy.deepcopy(self.data['rows'][0]))
        with self.assertRaises(ValueError): b.validate(self.data, self.data['project'])

    def test_text_is_escaped(self):
        self.data['rows'][0]['dataset'] = '<script>alert(1)</script>'
        self.assertNotIn('<script>', b.render_rows(self.data))
        with self.assertRaises(ValueError): b.segments([{'text': 'x', 'url': 'javascript:alert(1)'}])

    def test_speedup_is_calculated(self):
        self.data['rows'][0]['baseline_seconds'] = 100
        self.data['rows'][0]['candidate_seconds'] = 25
        self.assertIn('<td>4.000×</td>', b.render_rows(self.data))

    def test_only_placeholders_change(self):
        template = (ROOT / 'template.html').read_text()
        rendered = render_homepage(template, ROOT / 'benchmarks')
        pieces = re.split(PLACEHOLDERS, template)
        cursor = 0
        for piece in pieces:
            pos = rendered.find(piece, cursor)
            self.assertGreaterEqual(pos, cursor)
            cursor = pos + len(piece)
        self.assertNotIn('{{', rendered)
        self.assertEqual(rendered, render_homepage(template, ROOT / 'benchmarks'))

    def test_homepage_uses_every_published_row(self):
        rendered = render_homepage((ROOT / 'template.html').read_text(), ROOT / 'benchmarks')
        articles = {re.search(r'id="tool-([a-z]+)"', a).group(1): a
                    for a in rendered.split('<tbody class="tool"')[1:]}
        revisions = json.loads((ROOT / 'benchmarks/sources.json').read_text())
        for tool in load_tools():
            self.assertIn(tool['name'].lower(), articles)
        for project in b.PROJECTS:
            source = json.loads((ROOT / 'benchmarks' / (project + '.json')).read_text())
            article = articles[project.lower()]
            if source.get('status') == 'unpublished':
                self.assertNotIn('class="speed"', article)
                self.assertNotIn('<table>', article)
                continue
            self.assertEqual(article.count('<th scope="row">'), len(source['rows']))
            self.assertIn(source['evidence_url'], article)
            self.assertIn(f"/{project}/blob/{revisions[project]}/benchmarks/published.json", article)

    def test_verification_totals_count_both_programs_and_repetitions(self):
        # Node times already sum all samples. Include repeat runs in counts and hours.
        scope = {'batches': [dict(label='test', pairs=4, threads=8, repeats=3,
                                   baseline_seconds=300, candidate_seconds=150)]}
        self.assertEqual(paired_totals(scope), (12, 3))
        tools = tested_tools(load_tools())
        totals = {t['name']: paired_totals(t['output_check']['scale']) for t in tools}
        self.assertEqual({name: row[0] for name, row in totals.items()},
                         {'NuBWA': 180, 'NuExpansionHunter': 64, 'NuMAFFT': 21, 'NuTRF': 27})
        self.assertAlmostEqual(totals['NuBWA'][1], 19805.385, places=3)
        self.assertAlmostEqual(sum(row[1] for row in totals.values()), 22145.863, places=3)
        rendered = render_homepage((ROOT / 'template.html').read_text(), ROOT / 'benchmarks')
        self.assertIn('<strong>≈22,100</strong>', rendered)
        self.assertIn('<strong>292</strong>', rendered)
        self.assertIn('180 paired runs · ≈19,800 core-hours', rendered)
        for t in tools:
            self.assertIn(f'<th scope="row"><a href="{t["output_check"]["source"]}">', rendered)

    def test_partial_proof_includes_scope_and_evidence(self):
        data = json.loads(TOOLS_FILE.read_text())
        proof = next(t['formal'] for t in data['tools'] if t['name'] == 'NuExpansionHunter')
        self.assertEqual(proof['status'], 'partial')
        rendered = render_homepage((ROOT / 'template.html').read_text(), ROOT / 'benchmarks')
        row = rendered.split('id="detail-nuexpansionhunter"')[1].split('</dl>')[0]
        self.assertIn(proof['source'], row)
        self.assertIn(proof['text'], row)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'tools.json'
            for field in ('source', 'text'):
                with patch.dict(proof, {field: None}):
                    path.write_text(json.dumps(data))
                    with self.assertRaises(ValueError):
                        load_tools(path)

    def test_invalid_timing_batches(self):
        batch = dict(label='test', pairs=1, threads=8, repeats=3,
                     baseline_seconds=300, candidate_seconds=150)
        for change in ({'pairs': True}, {'pairs': 0}, {'threads': 0.5}, {'repeats': -1},
                       {'baseline_seconds': float('inf')}, {'candidate_seconds': 0}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                paired_totals({'batches': [{**batch, **change}]})
        for batches in ([], [batch, batch]):
            with self.assertRaises(ValueError):
                paired_totals({'batches': batches})

    def test_project_scope_and_evidence(self):
        tools = {t['name']: t for t in load_tools()}
        self.assertEqual(set(tools), {'Krinon', 'NuBWA', 'NuExpansionHunter', 'NuMAFFT',
                                      'NuSTAR', 'NuTRF', 'NuVCFtools', 'RuGATK', 'RuHTSJDK'})
        for name in ('NuSTAR', 'RuGATK', 'RuHTSJDK'):
            self.assertIsNone(tools[name]['output_check']['scale'])
            self.assertIsNotNone(tools[name]['output_check']['source'])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'tools.json'
            for name, change in [('NuBWA', {'source': tools['NuBWA']['repo'] + '/blob/main/BENCHMARK.md'}),
                                 ('RuGATK', {'source': None}),
                                 ('NuSTAR', {'scale': tools['NuBWA']['output_check']['scale']})]:
                data = copy.deepcopy(tools)
                data[name]['output_check'].update(change)
                path.write_text(json.dumps({'tools': list(data.values())}))
                with self.subTest(name=name), self.assertRaises(ValueError):
                    load_tools(path)

    def test_registry_rules(self):
        tools = load_tools()
        self.assertEqual([t['name'] for t in tools], sorted((t['name'] for t in tools), key=str.lower))
        with tempfile.TemporaryDirectory() as directory:
            data = json.loads(TOOLS_FILE.read_text())
            data['tools'][0]['output_check']['status'] = 'verified'
            path = Path(directory) / 'tools.json'
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                load_tools(path)
            data = json.loads(TOOLS_FILE.read_text())
            data['tools'] = [t for t in data['tools'] if t['benchmark'] != 'NuTRF']
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                load_tools(path)
            data = json.loads(TOOLS_FILE.read_text())
            next(t for t in data['tools'] if t['name'] == 'NuSTAR')['credit'] = None
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                load_tools(path)

    def test_homepage_escapes_published_text(self):
        with tempfile.TemporaryDirectory() as directory:
            for project in (*b.PROJECTS, 'sources'):
                source = ROOT / 'benchmarks' / (project + '.json')
                (Path(directory) / source.name).write_bytes(source.read_bytes())
            source = Path(directory) / 'NuSTAR.json'
            data = json.loads(source.read_text())
            data['rows'][0]['dataset'] = '</script><script>alert(1)</script>'
            source.write_text(json.dumps(data))
            rendered = render_homepage((ROOT / 'template.html').read_text(), directory)
            self.assertNotIn('</script><script>alert(1)</script>', rendered)
            self.assertIn('&lt;/script&gt;&lt;script&gt;', rendered)

    def test_failed_fetch_does_not_write(self):
        before = {p: p.read_bytes() for p in (ROOT / 'benchmarks').glob('*.json')}
        with patch.object(sync, 'fetch', side_effect=OSError('unavailable')):
            with self.assertRaises(OSError): sync.main()
        self.assertEqual(before, {p: p.read_bytes() for p in before})

    def test_snapshot_uses_commit_not_moving_main(self):
        calls = []
        def fake(url):
            calls.append(url)
            if '/git/ref/' in url: return {'object': {'sha': 'a' * 40}}
            project = url.split('/')[4]
            return json.loads((ROOT / 'benchmarks' / (project + '.json')).read_text())
        with patch.object(sync, 'fetch', side_effect=fake):
            snapshot, refs = sync.collect()
        self.assertEqual(set(snapshot), set(b.PROJECTS))
        self.assertTrue(all('/' + 'a' * 40 + '/' in u for u in calls if 'raw.githubusercontent' in u))

if __name__ == '__main__': unittest.main()
