#!/usr/bin/env python3
"""Build the merged homepage from published benchmark records."""

from pathlib import Path
from scripts.homepage import render_homepage

ROOT = Path(__file__).resolve().parent
template = (ROOT / 'template.html').read_text()
rendered = render_homepage(template, ROOT / 'benchmarks')
(ROOT / 'index.html').write_text(rendered)
print('Built index.html from the merged homepage and validated benchmarks.')
