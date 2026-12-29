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
from scripts.vision import curve, tracks
from scripts.homepage import fuzz_results, load_tools, paired_totals, render_homepage, tested_tools, TOOLS_FILE

PLACEHOLDERS = r'\{\{(?:SPOTLIGHTS|TOOL_ROWS|SCALE_TICKS|TOOL_COUNT|COMPARISON_COUNT|STYLES_VERSION|TEST_SCALE|VISION_GRAPH|FUZZ_RESULTS|PROOF_RESULTS|HERO_DEMO)\}\}'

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
        row = rendered.split('id="detail-nuexpansionhunter"')[1].split('<tbody class="tool"')[0].split('</section>')[0]
        self.assertIn(proof['source'], row)
        self.assertIn(proof['text'], row)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'tools.json'
            for field in ('source', 'text'):
                with patch.dict(proof, {field: None}):
                    path.write_text(json.dumps(data))
                    with self.assertRaises(ValueError):
                        load_tools(path)

    def test_vision_sits_between_spotlights_and_catalog(self):
        page = render_homepage((ROOT / 'template.html').read_text(), ROOT / 'benchmarks')
        self.assertIn('href="#vision"', page.split('id="spotlights"')[0].split('class="hero-actions"')[1])
        self.assertLess(page.index('id="spotlights"'), page.index('id="vision"'))
        self.assertLess(page.index('id="vision"'), page.index('id="tools"'))
        vision = page.split('id="vision"')[1].split('</section>')[0]
        # The workflow is a direction. It must not read as something every tool already uses.
        self.assertIn('working toward a new workflow', vision)
        self.assertIn('Illustrative', vision)
        self.assertLess(page.index('id="verification"'), page.index('id="results"'))
        self.assertIn('href="#verification"', vision)
        methods = page.split('id="verification"')[1].split('</section>')[0]
        self.assertIn('<h3>Large-scale output testing</h3>', methods)
        self.assertIn('<h3>Fuzz testing</h3>', methods)
        self.assertIn('<h3>Formal verification</h3>', methods)
        self.assertNotIn('local preview only', page.lower())
        self.assertNotIn('data-preview-switcher', page)

    def test_vision_graph_compares_both_tracks_fairly(self):
        (test_bars, test_points), (rust_bars, rust_points) = tracks()
        self.assertEqual([[b[0] for b in bars].count('opt') for bars in (test_bars, rust_bars)], [4, 14])
        for bars in (test_bars, rust_bars):
            end = 0
            for kind, start, width in bars:
                self.assertAlmostEqual(start, end)
                end = start + width
            self.assertAlmostEqual(end, 100)
        for kind in ('opt', 'full'):
            widths = {round(b[2], 6) for b in test_bars + rust_bars if b[0] == kind}
            self.assertEqual(len(widths), 1, kind)
        # The first four gains match, and no line ever drops.
        gains = [sorted({y for _, y in points})[:5] for points in (test_points, rust_points)]
        self.assertEqual(gains[0], gains[1])
        for points in (test_points, rust_points):
            heights = [y for _, y in curve(points)]
            self.assertTrue(all(b <= a + 1e-9 for a, b in zip(heights, heights[1:])))
        page = render_homepage((ROOT / 'template.html').read_text(), ROOT / 'benchmarks')
        vision = page.split('id="vision"')[1].split('</section>')[0]
        self.assertRegex(vision, r'<b>14</b><span>speedups</span><span class="race-way">Rust and proofs<')
        self.assertRegex(vision, r'<b>4</b><span>speedups</span><span class="race-way">Testing alone<')
        self.assertIn('Testing alone completes 4 speedups', vision)
        self.assertIn('then completes 14 speedups', vision)
        self.assertEqual(vision.count('class="bar bar-opt"'), 18)
        self.assertEqual(vision.count('class="bar bar-prove"'), 14)

    def test_bwa_example_is_in_the_published_vision(self):
        page = render_homepage((ROOT / 'template.html').read_text(), ROOT / 'benchmarks')
        vision = page.split('id="vision"')[1].split('</section>')[0]
        self.assertEqual(page.count('First example: BWA'), 1)
        self.assertNotIn('<!-- vision-example -->', page)
        row = vision.split('<aside ', 1)[1].split('</aside>', 1)[0]
        text = re.sub('<[^>]*>', '', row)
        for label in ('First example: BWA', '2.13× faster', '138 min', '65 min',
                      '74 proof obligations', 'One full sample'):
            self.assertIn(label, text)
        self.assertLess(vision.index('</figure>'), vision.index('<aside '))
        self.assertLess(vision.index('</aside>'), vision.index('How we verify changes today'))
        self.assertRegex(row, r'href="https://github\.com/E-bench/bio-formal-verification/blob/'
                              r'[0-9a-f]{40}/README\.md#measured-speedups"[^>]*>Private report</a>')

    def test_fuzzing_is_separate_from_output_checks_and_proofs(self):
        template = (ROOT / 'template.html').read_text()
        page = render_homepage(template, ROOT / 'benchmarks')
        reports = {'NuBWA': 'bwa/bwa-mem2-ub-and-crashes/README.md', 'NuExpansionHunter': 'expansionhunter/README.md',
                   'NuMAFFT': 'README.md', 'NuTRF': 'README.md', 'NuVCFtools': 'vcftools/README.md'}
        for tool in load_tools():
            row = page.split('id="tool-' + tool['name'].lower() + '"')[1].split('</tbody>')[0]
            self.assertEqual(row.count('<dt>Fuzz testing</dt>'), 1)
            self.assertEqual(row.count('class="col-fuzz"'), 1)
            if tool['name'] in reports:
                self.assertTrue(tool['fuzzing']['source'].endswith('/' + reports[tool['name']]))
                self.assertIn(tool['fuzzing']['source'], row)
                self.assertIn(tool['fuzzing']['amount'], row)
            else:
                self.assertIn('No report listed yet', row)
                self.assertNotIn('audit-report', row)

    def test_bug_card_lists_only_bugs_our_version_handles(self):
        page = render_homepage((ROOT / 'template.html').read_text(), ROOT / 'benchmarks')
        card = page.split('verify-card-findings')[1].split('</article>')[0]
        self.assertEqual(re.findall(r'<strong>(\d+)</strong><div><h5>bugs in ([^<]+)</h5>', card),
                         [('7', 'BWA-MEM2 2.3'), ('4', 'ExpansionHunter 5.0.0')])
        self.assertIn('<strong>46.1M</strong><span>generated cases</span>', card)

    def test_fuzz_case_total_excludes_corpus_and_component_runs(self):
        tools = load_tools()
        reports = {t['name']: t['fuzzing'] for t in tools if 'fuzzing' in t}
        self.assertEqual(reports['NuExpansionHunter']['case_kind'], 'generated')
        self.assertEqual(reports['NuBWA']['case_kind'], 'corpus')
        self.assertIn('separate corpus of 4,529 cases', fuzz_results(tools))
        # A small corpus can disappear in rounding. Vary it enough to expose a mixed total.
        with patch.dict(reports['NuBWA'], {'cases': 2000000}):
            card = fuzz_results(tools)
            self.assertIn('<strong>46.1M</strong><span>generated cases</span>', card)
            self.assertIn('separate corpus of 2,000,000 cases', card)
            self.assertIn('<strong>2</strong><span>tools with matched outputs</span>', card)

    def test_krinon_distinguishes_timing_and_comparison_builds(self):
        tool = next(t for t in load_tools() if t['name'] == 'Krinon')
        self.assertIn('8c9aad5', tool['performance_note'])
        for revision in ('2b01033', 'bfee8a8'):
            self.assertIn(revision, tool['output_check']['text'])
        self.assertEqual(tool['output_check']['status'], 'near')
        self.assertIsNone(tool['output_check']['scale'])

    def test_proof_results_need_an_entry_count_and_pinned_source(self):
        page = render_homepage((ROOT / 'template.html').read_text(), ROOT / 'benchmarks')
        self.assertIn('<strong>7</strong><span>entries with proofs</span>', page.split('id="results"')[1])
        data = json.loads(TOOLS_FILE.read_text())
        formal = next(t for t in data['tools'] if t['name'] == 'NuExpansionHunter')['formal']
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'tools.json'
            results = page.split('id="results"')[1]
            for field in ('source', 'result_source'):
                self.assertIn(formal[field], results)
            for change in ({'proof_entries': 0}, {'proof_entries': True}, {'result': ''},
                           {'result_source': formal['result_source'].replace('8bee3085544f2d729e386fda6c1463f40aa2be3e', 'main')}):
                with self.subTest(change=change), patch.dict(formal, change):
                    path.write_text(json.dumps(data))
                    with self.assertRaises(ValueError):
                        load_tools(path)

    def test_summary_audit_cannot_support_a_match(self):
        data = json.loads(TOOLS_FILE.read_text())
        tools = {t['name']: t for t in data['tools']}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'tools.json'
            for name, change in (('NuMAFFT', {'status': 'matched'}), ('NuBWA', {'status': 'summary'}),
                                 ('NuBWA', {'status': 'proved'}), ('NuBWA', {'amount': ''}),
                                 ('NuBWA', {'case_kind': 'unknown'}), ('NuBWA', {'cases': True}),
                                 ('NuBWA', {'amount': '4,999 cases'}), ('NuVCFtools', {'cases': 1000}),
                                 ('NuTRF', {'finding': {'count': 1, 'program': 'x', 'text': 'y'}}),
                                 ('NuBWA', {'finding': 'wrong type'}),
                                 ('NuBWA', {'finding': {'count': True, 'program': 'x', 'text': 'y'}})):
                with self.subTest(name=name, change=change), patch.dict(tools[name]['fuzzing'], change):
                    path.write_text(json.dumps(data))
                    with self.assertRaises(ValueError):
                        load_tools(path)

    def test_expansionhunter_match_states_its_mode(self):
        page = render_homepage((ROOT / 'template.html').read_text(), ROOT / 'benchmarks')
        self.assertIn('In streaming mode, outputs matched', page.split('id="vision"')[0])
        self.assertIn('matched on', page)
        self.assertIn('23 whole genomes in streaming mode', page)
        row = page.split('id="tool-nuexpansionhunter"')[1].split('</tbody>')[0]
        self.assertIn('<span class="status-amount">streaming mode</span>', row)
        self.assertIn('It does not say whether seeking mode was tested with CRAM input.', row)

    def test_fuzzing_reports_require_scoped_pinned_evidence(self):
        data = json.loads(TOOLS_FILE.read_text())
        tools = {t['name']: t for t in data['tools']}
        report = tools['NuExpansionHunter']['fuzzing']
        unpinned = re.sub('[a-f0-9]{40}', 'main', report['source'])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'tools.json'
            for change in ({'text': None}, {'source': unpinned}, tools['NuBWA']['fuzzing']):
                with patch.dict(report, change):
                    path.write_text(json.dumps(data))
                    with self.assertRaises(ValueError):
                        load_tools(path)
            check = tools['NuVCFtools']['output_check']
            self.assertEqual(check['status'], 'partial')
            self.assertIsNone(check['scale'])
            with patch.dict(check, {'source': report['source']}):
                path.write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    load_tools(path)
            with patch.dict(tools['NuSTAR'], {'fuzzing': report}):
                path.write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    load_tools(path)
            with patch.dict(report, {'text': '<b>scope</b>'}):
                path.write_text(json.dumps(data))
                page = render_homepage((ROOT / 'template.html').read_text(), ROOT / 'benchmarks', path)
                self.assertIn('&lt;b&gt;scope&lt;/b&gt;', page)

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
                                      'NuSTAR', 'NuTRF', 'NuVCFtools', 'RuGATK', 'RuHTSJDK', 'RuPicard'})
        for name in ('NuSTAR', 'RuGATK', 'RuHTSJDK', 'RuPicard'):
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

    def test_spotlight_links_and_project_evidence(self):
        page = render_homepage((ROOT / 'template.html').read_text(), ROOT / 'benchmarks')
        section = page.split('id="spotlights"')[1].split('</section>')[0]
        targets = re.findall(r'class="project-link" href="#tool-([a-z]+)"', section)
        self.assertEqual(targets, ['nuexpansionhunter', 'rupicard', 'rugatk'])
        self.assertIn('10 tools', page)
        for slug in targets:
            self.assertEqual(page.count(f'id="tool-{slug}"'), 1)
            self.assertIn(f'aria-controls="detail-{slug}"', page)
        for tool in load_tools():
            slug = tool['name'].lower()
            detail = page.split(f'id="detail-{slug}"')[1].split('<tbody class="tool"')[0].split('</section>')[0]
            for label in ('Performance', 'Output comparison', 'Formal verification', tool['reviewed']):
                self.assertIn(label, detail)
            if tool.get('migration'):
                self.assertIn('Rust migration', detail)
                self.assertIn(tool['output_check']['source'], detail)
                self.assertIn(tool['migration']['updated'], detail)
        self.assertIn('488</b> passed file checks', section)
        self.assertIn('8</b> under review', section)
        self.assertIn('1</b> unmapped', section)
        self.assertNotIn('100%', section)

    def test_spotlight_uses_validated_speed_and_separate_output_scope(self):
        template = (ROOT / 'template.html').read_text()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'NuExpansionHunter.json'
            for source in (ROOT / 'benchmarks').glob('*.json'):
                (Path(directory) / source.name).write_bytes(source.read_bytes())
            self.data['rows'] = [dict(self.data['rows'][0], baseline_seconds=6, candidate_seconds=2)]
            path.write_text(json.dumps(self.data))
            card = render_homepage(template, directory).split('id="spotlights"')[1].split('</article>')[0]
            self.assertIn('<dd>3.0×</dd>', card)
            self.assertIn('<dd>64</dd>', card)
            path.write_text(json.dumps(dict(schema_version=1, project='NuExpansionHunter', status='unpublished')))
            card = render_homepage(template, directory).split('id="spotlights"')[1].split('</article>')[0]
            self.assertNotIn('median speedup', card)
            self.assertIn('<dd>64</dd>', card)

    def test_port_status_consistency(self):
        data = json.loads(TOOLS_FILE.read_text())
        project = next(t for t in data['tools'] if t['name'] == 'RuPicard')
        migration = project['migration']
        files = migration['files']
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'tools.json'
            for values, change in ((files, {'passed': True}), (files, {'total': 490}),
                                   (files, {'under_review': -1}), (files, {'mapped': 493}),
                                   (migration, {'updated': '2026-14-02'}),
                                   (migration, {'updated': '2027-01-01'})):
                with self.subTest(change=change), patch.dict(values, change):
                    path.write_text(json.dumps(data))
                    with self.assertRaises(ValueError):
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
