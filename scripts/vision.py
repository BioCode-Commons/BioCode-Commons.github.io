"""Draw the homepage's illustrative comparison of two ways to work.

Both tracks share one clock, and every bar of one kind has the same length in both.
Rust and proofs starts with the same four gains as testing alone, in the same order.
None of the numbers here are measurements.
"""

import math

# Share of the timeline taken by each kind of work, in percent.
PORT, FULL_TEST, OPTIMIZE = 7, 22.8, 2.2
TESTED, PROVED = 4, 14
LOOP_START = PORT + FULL_TEST
PROOF = (100 - FULL_TEST - LOOP_START) / PROVED - OPTIMIZE

# Later gains tend to be smaller. These fixed factors vary the size of each one.
VARIATION = (1, 1.35, .55, 1.2, .8, 1.5, .35, 1.1, .9, 1.4, .3, 1.15, .7, 1.1)

# Space above the final Rust level, in percent of the plot height.
HEADROOM = 17
LABELS = {'port': 'Port', 'full': 'Full test'}


def levels():
    """Total gain after each speedup, scaled so the last one is 1."""
    total = [0]
    for k, factor in enumerate(VARIATION, 1):
        total.append(total[-1] + math.log((5 + k) / (4 + k)) * factor)
    return [value / total[-1] for value in total]


def tracks():
    """Return (bars, curve points) for each way of working."""
    gain = levels()
    step = 100 / TESTED
    bars, points = [], [(0, 0)]
    for i in range(TESTED):
        start = i * step
        bars += [('opt', start, OPTIMIZE), ('full', start + OPTIMIZE, step - OPTIMIZE)]
        if i:
            points.append((start, gain[i]))
        points.append((start + 8, gain[i + 1]))
    testing = bars, points + [(100, gain[TESTED])]

    bars, points = [('port', 0, PORT), ('full', PORT, FULL_TEST)], [(0, 0), (LOOP_START, 0)]
    for i in range(PROVED):
        start = LOOP_START + i * (OPTIMIZE + PROOF)
        bars += [('opt', start, OPTIMIZE), ('prove', start + OPTIMIZE, PROOF)]
        points.append((start + OPTIMIZE + PROOF, gain[i + 1]))
    bars.append(('full', 100 - FULL_TEST, FULL_TEST))
    return testing, (bars, points + [(100, gain[PROVED])])


def curve(points):
    """Sample a smooth line that passes through every point and never dips (monotone cubic)."""
    slopes = [(b[1] - a[1]) / (b[0] - a[0]) for a, b in zip(points, points[1:])]
    tangents = [slopes[0]]
    for a, b in zip(slopes, slopes[1:]):
        tangents.append(2 * a * b / (a + b) if a * b > 0 else 0)
    tangents.append(slopes[-1])
    samples, j = [], 0
    for n in range(201):
        t = n / 2
        while j < len(slopes) - 1 and t > points[j + 1][0]:
            j += 1
        (x0, y0), (x1, y1) = points[j], points[j + 1]
        h = x1 - x0
        u = (t - x0) / h
        value = ((2 * u**3 - 3 * u**2 + 1) * y0 + (u**3 - 2 * u**2 + u) * h * tangents[j]
                 + (3 * u**2 - 2 * u**3) * y1 + (u**3 - u**2) * h * tangents[j + 1])
        samples.append((t, 100 - value * (100 - HEADROOM)))
    return samples


def path(samples):
    return 'M' + 'L'.join(f'{x:g} {y:.2f}' for x, y in samples)


def bar(kind, start, width):
    label = LABELS.get(kind, '')
    return f'<span class="bar bar-{kind}" style="left:{start:.2f}%;width:{width:.2f}%"><i>{label}</i></span>'


def track(name, key, bars):
    return f'''            <div class="race-track">
              <p class="race-name race-{key}">{name}</p>
              <div class="race-bars"><div class="race-done">{''.join(bar(*b) for b in bars)}</div></div>
            </div>'''


def vision_graph():
    (test_bars, test_points), (rust_bars, rust_points) = tracks()
    test_line, rust_line = curve(test_points), curve(rust_points)

    def total(name, key, count):
        return (f'<div class="race-{key}"><b>{count}</b>'
                f'<span>speedups</span><span class="race-way">{name}</span></div>')

    def marker(name, key, samples):
        top = f'{samples[-1][1]:.2f}'
        return (f'<span class="race-end" style="top:{top}%">{name}</span>'
                f'<span class="race-dot race-{key}" style="top:{top}%"></span>')

    return f'''<div class="race" aria-hidden="true">
            <div class="race-totals">
              {total('Rust and proofs', 'rust', PROVED)}
              {total('Testing alone', 'test', TESTED)}
              <span class="race-note">Illustrative</span>
            </div>
            <div class="race-plot">
              <svg class="race-lines" viewBox="0 0 100 100" preserveAspectRatio="none"><defs><linearGradient id="race-fade" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-opacity=".28"/><stop offset="1" stop-opacity=".03"/></linearGradient></defs><path class="race-area" d="{path(rust_line)}V100H0Z"/><path class="race-line race-test" d="{path(test_line)}"/><path class="race-line race-rust" d="{path(rust_line)}"/></svg>
              {marker('Testing alone', 'test', test_line)}
              {marker('Rust and proofs', 'rust', rust_line)}
            </div>
            <p class="race-axis"><span>Original speed</span><span>Time <span class="arrow">→</span></span></p>
{track('Testing alone', 'test', test_bars)}
{track('Rust and proofs', 'rust', rust_bars)}
          </div>'''
