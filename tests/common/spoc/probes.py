## SPDX-License-Identifier: LGPL-2.1
## Copyright (c) 2026 OWNTECH TECHNOLOGIES
##
## @file probes.py
## @brief The SPOC bench's two direct probes (Core-staging#16): which scope channel is on which CUT pin, and the edge
##        measurements made on them. CH2 = PA9 (PWMA low side), CH3 = PB12 (PWMC high side), x10, ground springs.
##
## Never route a probed pin through the MUX while timing it: the MUX path slows the pin's own edge (2.8 -> 9-16 ns).
import statistics

PROBES = {2: 'PA9', 3: 'PB12'}
EDGE_SCALE_S = 20e-9     # 20 ns/div, trigger at mid screen
EDGES = (('POSitive', True), ('NEGative', False))
# Edge limits, between springs seated and spring lifted (tip on), 2026-12-01, medians of 8 captures (Core-staging#74):
#   PA9   seated: peak <= 0.26 V, 10-90 % <= 2.8 ns; lifted: peak >= 1.25 V, >= 6.2 ns
#   PB12  seated: peak <= 0.31 V, 10-90 % <= 2.9 ns; lifted: peak >= 0.89 V, >= 6.5 ns
PEAK_MAX_V = {2: 0.60, 3: 0.55}
EDGE_MAX_S = {2: 4.0e-9, 3: 4.0e-9}


def fine_waveform(scope, ch):
    """waveform() of a record fine enough for edges (points 0.5 ns apart or less); RuntimeError on a coarse one."""
    t, v = scope.waveform(ch)
    if t[1] - t[0] > 0.6e-9:
        raise RuntimeError(f'CH{ch}: coarse scope record, {(t[1] - t[0]) * 1e9:.1f} ns between points')
    return t, v


def crossing(t, v, level, rising):
    """First time v crosses level in the given direction (interpolated), or None."""
    for i in range(1, len(v)):
        if (v[i - 1] < level <= v[i]) if rising else (v[i - 1] > level >= v[i]):
            return t[i - 1] + (level - v[i - 1]) / (v[i] - v[i - 1]) * (t[i] - t[i - 1])
    return None


def edge_metrics(t, v, rising):
    """One edge at mid record: settled level before and after (medians of the first 30 % and the last 15 %), the peak
    beyond the settled level (V) and the 10-90 % time (s); None without an edge."""
    n = len(v)
    start, end = statistics.median(v[:n * 3 // 10]), statistics.median(v[-n * 15 // 100:])
    if abs(end - start) < 1.0 or (end > start) != rising:
        return None
    a = crossing(t, v, start + 0.1 * (end - start), rising)
    b = crossing(t, v, start + 0.9 * (end - start), rising)
    if a is None or b is None:
        return None
    return {'peak_V': max(v) - end if rising else end - min(v), 'rise_s': b - a, 'settled_V': end}


def ringing(scope, ch, n=8):
    """Edge metrics of one probe, both edges, medians of n captures: only that channel on (4 GSa/s), 20 ns/div. The
    caller drives the probed pin and switches the MUX off. @return {edge: {peak_V, rise_s, settled_V, n, wave}}"""
    scope.display_only(ch)
    scope.setup_channel(ch, scale=1.0, offset=-1.65, probe=10)
    scope.set_timebase(EDGE_SCALE_S)
    out = {}
    for slope, rising in EDGES:
        scope.set_edge_trigger(ch, 1.65, slope=slope, sweep='NORMal')
        rows, wave = [], None
        for _ in range(n):
            try:
                scope.single()
            except RuntimeError:  # ScopeError: no trigger, so no edge on this probe
                break
            t, v = fine_waveform(scope, ch)
            m = edge_metrics(t, v, rising)
            if m:
                rows.append(m)
                wave = wave or {'t': t, 'v': v}
        key = 'rising' if rising else 'falling'
        out[key] = None if len(rows) < (n + 1) // 2 else {
            **{k: statistics.median(r[k] for r in rows) for k in ('peak_V', 'rise_s', 'settled_V')},
            'peak_range': [min(r['peak_V'] for r in rows), max(r['peak_V'] for r in rows)],
            'rise_range': [min(r['rise_s'] for r in rows), max(r['rise_s'] for r in rows)],
            'n': len(rows), 'wave': wave}
    return out


def ringing_ok(ch, m):
    """True when one edge (ringing()[edge]) is within the probe's limits; False also when no edge was captured."""
    return m is not None and m['peak_V'] <= PEAK_MAX_V[ch] and m['rise_s'] <= EDGE_MAX_S[ch]


def ringing_limits(ch):
    return f'peak beyond the settled level <= {PEAK_MAX_V[ch]:.2f} V, 10-90 % <= {EDGE_MAX_S[ch] * 1e9:.1f} ns'


def ringing_text(m):
    if m is None:
        return 'no edge'
    return (f"peak {m['peak_V']:.2f} V ({m['peak_range'][0]:.2f}-{m['peak_range'][1]:.2f}), 10-90 % {m['rise_s'] * 1e9:.2f} ns "
            f"({m['rise_range'][0] * 1e9:.2f}-{m['rise_range'][1] * 1e9:.2f}), settled {m['settled_V']:.2f} V, n {m['n']}")


def dead_times(scope, n=7):
    """Cross-leg dead times with both legs in phase, from n captures per edge at 50 ns/div, CH2 and CH3 alone (2 GSa/s):
    (PA9 fall -> PB12 rise, PB12 fall -> PA9 rise), lists of seconds, crossings at 1.65 V."""
    scope.display_only(*PROBES)
    scope.set_timebase(50e-9)
    out = []
    for slope, rising in EDGES:
        scope.set_edge_trigger(3, 1.65, slope=slope, sweep='NORMal')
        vals = []
        for _ in range(n):
            scope.single()
            t, v2 = fine_waveform(scope, 2)
            _, v3 = fine_waveform(scope, 3)
            c3, c2 = crossing(t, v3, 1.65, rising), crossing(t, v2, 1.65, not rising)
            if c3 is not None and c2 is not None:
                vals.append(c3 - c2 if rising else c2 - c3)
        out.append(vals)
    return tuple(out)


def pulse_width(scope, ch):
    """Width of the pulse on a probe, at 50 ns/div around its rising edge; None when the pin shows none."""
    scope.set_timebase(50e-9)
    scope.set_edge_trigger(ch, 1.65, sweep='AUTO')
    scope.single()
    t, v = fine_waveform(scope, ch)
    a = crossing(t, v, 1.65, True)
    if a is None:
        return None
    k = next(i for i, x in enumerate(t) if x > a)
    b = crossing(t[k:], v[k:], 1.65, False)
    return None if b is None else b - a
