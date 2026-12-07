#!/usr/bin/env python3
# SPDX-License-Identifier: LGPL-2.1
# Copyright (c) 2026 OWNTECH TECHNOLOGIES
"""Overlay completeness: every Twist and Ownverter overlay declares what the Shield API reads (Core-staging#105).

Build-only tier check (no hardware, no firmware build). Each overlay is put on top of the Spin board's devicetree,
preprocessed with cpp and parsed with Zephyr's dtlib (python-devicetree from PlatformIO's framework-zephyr). Then,
for every status-okay node the Shield API iterates over (legs of the power shield, sensors and their ADC channels),
each property the API reads without a default must be present, and so must the conversion parameters its
sensor-conv-type needs: the API reads those with a default of 0, so a missing gain silently converts to 0.
Properties the API reads with a default are listed as defaulted, never an error. This is the overlay structure
check of GLOSSARY.md, and the calibration change class's devicetree check (#13); it says nothing about overlay
contents (the values).

The READS table below is checked against the Shield API's sources first: every property the sources read must be
in the table, and every property in the table must be read by the sources. So the table cannot drift silently.

    python3 tools/overlay_completeness.py              # all Twist and Ownverter overlays; exit 1 on a gap
    python3 tools/overlay_completeness.py --self-test  # an overlay with a property removed must fail, by name
    python3 tools/overlay_completeness.py --summary "$GITHUB_STEP_SUMMARY"
"""
import argparse
import glob
import os
import re
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHIELD_API = os.path.join(REPO, 'zephyr', 'modules', 'owntech_shield_api', 'zephyr', 'src')
FAMILIES = ('twist', 'ownverter')

# What the Shield API reads, per kind of node. required: read with no default (DT_PROP, DT_STRING_TOKEN,
# DT_PROP_BY_IDX, DT_PHA_BY_IDX, DT_PHANDLE); defaulted: read with a default (DT_PROP_OR, DT_NODE_HAS_PROP);
# boolean: absent means false, never a gap.
READS = {
    'power-shield': {'required': ['default-frequency', 'min-frequency'], 'defaulted': [], 'boolean': []},
    'leg': {'required': ['leg-name', 'pwm-pin-num', 'default-adc', 'default-adc-decim', 'default-modulation',
                         'default-edge-trigger', 'default-dead-time', 'default-phase-shift'],
            'defaulted': ['pwm-x1-high', 'current-pin-num', 'driver-pin-num', 'capa-pin-num'],
            'boolean': ['output1-inactive', 'output2-inactive']},
    'sensor': {'required': ['sensor-name', 'sensor-conv-type', 'default-adc', 'default-order'], 'defaulted': [],
               'boolean': []},
    'channel': {'required': ['spin-pin', 'io-channels'], 'defaulted': [], 'boolean': ['differential']},
}
# Conversion parameters, read as DT_PROP_OR(sensor, default_<param>, 0): required by the sensor's conversion type.
CONVERSION = {'LINEAR': ['default-gain', 'default-offset'],
              'THERMISTANCE': ['default-r0', 'default-b', 'default-rdiv', 'default-t0']}
# Read by the sources, but on a node outside this check (the Ownverter temperature mux, read only when
# CONFIG_SHIELD_OWNVERTER: a missing property fails that build), or a parameter covered by CONVERSION.
OUTSIDE = {'mux-spin-pin-1', 'mux-spin-pin-2'}

# Gaps already ticketed: reported as KNOWN, not failing the check. A known gap that no longer occurs is reported, so
# the entry can go.
KNOWN = {'ownverter_v0_9_0: /power-shield: min-frequency': '#114'}
BINDINGS = os.path.join(REPO, 'zephyr', 'dts', 'bindings')
DT_CALL = re.compile(r'\bDT_(PROP|PROP_OR|PROP_BY_IDX|STRING_TOKEN|NODE_HAS_PROP|PHA_BY_IDX|PHANDLE)\s*\(')


def zephyr_dir():
    core = os.environ.get('PLATFORMIO_CORE_DIR', os.path.expanduser('~/.platformio'))
    z = os.path.join(core, 'packages', 'framework-zephyr')
    if not os.path.isdir(os.path.join(z, 'scripts', 'dts', 'python-devicetree')):
        sys.exit(f'{z}: no framework-zephyr with python-devicetree (install it with a PlatformIO build first)')
    return z


def second_arg(text, start):
    """@return the second top-level argument of the call whose '(' is at start, stripped."""
    depth, args, cur = 0, [], ''
    for ch in text[start:]:
        if ch == '(':
            depth += 1
            if depth == 1:
                continue
        elif ch == ')':
            depth -= 1
            if depth == 0:
                args.append(cur)
                break
        if ch == ',' and depth == 1:
            args.append(cur)
            cur = ''
        else:
            cur += ch
    return args[1].strip() if len(args) > 1 else ''


def source_reads():
    """@return the devicetree property names (dashed) the Shield API sources read."""
    props = set()
    for path in glob.glob(os.path.join(SHIELD_API, '*.[ch]*')):
        text = open(path, encoding='utf-8').read()
        for m in DT_CALL.finditer(text):
            arg = second_arg(text, m.end() - 1)
            if arg.startswith('default_##') or arg == 'param_name':
                continue  # the conversion parameters: expanded below
            if re.fullmatch(r'[a-z][a-z0-9_]*', arg):
                props.add(arg.replace('_', '-'))
        for m in re.finditer(r'SENSOR_DEFAULT_PARAM\s*\(\s*node_id\s*,\s*([a-z0-9_]+)\s*\)', text):
            if m.group(1) != 'param_name':
                props.add('default-' + m.group(1).replace('_', '-'))
    return props


def table_props():
    props = set(OUTSIDE)
    for kind in READS.values():
        for k in ('required', 'defaulted', 'boolean'):
            props.update(kind[k])
    for params in CONVERSION.values():
        props.update(params)
    return props


def check_table():
    """@return a list of disagreements between READS/CONVERSION and the sources."""
    src, tab = source_reads(), table_props()
    out = [f'the Shield API reads "{p}", which the READS table does not list' for p in sorted(src - tab)]
    out += [f'the READS table lists "{p}", which the Shield API sources never read' for p in sorted(tab - src)]
    return out


def parse(overlay, z):
    """@return the dtlib DT of the Spin board with the overlay on top."""
    sys.path.insert(0, os.path.join(z, 'scripts', 'dts', 'python-devicetree', 'src'))
    from devicetree import dtlib
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, 'in.dts')
        with open(src, 'w') as f:
            f.write(f'#include "spin.dts"\n#include "{os.path.abspath(overlay)}"\n')
        inc = [os.path.join(z, 'dts', 'arm'), os.path.join(z, 'dts'), os.path.join(z, 'dts', 'common'),
               os.path.join(z, 'include'), os.path.join(z, 'include', 'zephyr'),
               os.path.join(z, '_pio', 'modules', 'hal', 'stm32', 'dts'),
               os.path.join(REPO, 'zephyr', 'boards', 'owntech', 'spin'), os.path.dirname(os.path.abspath(overlay)),
               os.path.join(REPO, 'zephyr', 'include'), os.path.join(REPO, 'zephyr', 'dts')]
        out = os.path.join(tmp, 'out.dts')
        cmd = ['cpp', '-nostdinc', '-undef', '-x', 'assembler-with-cpp', '-D__DTS__', '-P']
        cmd += [a for d in inc for a in ('-I', d)] + [src, '-o', out]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f'cpp failed: {r.stderr.strip()[:400]}')
        return dtlib.DT(out)


def binding_defaults():
    """@return {compatible: {property: default}} from the bindings' `default:` values (top level and child-binding
    merged): the build fills them in, dtlib does not."""
    import yaml
    out = {}
    for path in glob.glob(os.path.join(BINDINGS, '*.yaml')):
        b = yaml.safe_load(open(path, encoding='utf-8')) or {}
        comp = b.get('compatible')
        if not comp:
            continue
        d = out.setdefault(comp, {})
        for block in (b.get('properties') or {}, (b.get('child-binding') or {}).get('properties') or {}):
            for name, spec in block.items():
                if isinstance(spec, dict) and 'default' in spec:
                    d[name.strip()] = spec['default']
    return out


def okay(node):
    st = node.props.get('status')
    return st is None or st.to_string() == 'okay'


def compatible(node):
    c = node.props.get('compatible')
    return c.to_strings() if c else []


def check_overlay(overlay, z):
    """@return (gaps, defaulted): lists of 'node: property' strings."""
    dt = parse(overlay, z)
    defaults = binding_defaults()
    gaps, defaulted = [], []

    def need(node, kind, extra=(), comp=None):
        bd = defaults.get(comp or (compatible(node) or [''])[0], {})
        for p in list(READS[kind]['required']) + list(extra):
            if p in node.props:
                continue
            if p in bd:
                defaulted.append(f'{node.path}: {p} (binding default {bd[p]})')
            else:
                gaps.append(f'{node.path}: {p}')
        for p in READS[kind]['defaulted']:
            if p not in node.props:
                defaulted.append(f'{node.path}: {p}')

    shields = [n for n in dt.node_iter() if 'power-leg' in compatible(n)]
    if not shields:
        gaps.append('/: no power shield node (compatible "power-leg")')
    for ps in shields:
        need(ps, 'power-shield')
        legs = [c for c in ps.nodes.values() if okay(c)]
        if not legs:
            gaps.append(f'{ps.path}: no status-okay leg')
        for leg in legs:
            need(leg, 'leg', comp='power-leg')
    sensors = [n for n in dt.node_iter() if 'shield-sensors' in compatible(n) and okay(n)]
    if not sensors:
        gaps.append('/: no status-okay sensor (compatible "shield-sensors")')
    for s in sensors:
        conv = s.props['sensor-conv-type'].to_string() if 'sensor-conv-type' in s.props else None
        if conv is not None and conv not in CONVERSION:
            gaps.append(f'{s.path}: sensor-conv-type "{conv}" is none of {", ".join(CONVERSION)}')
        need(s, 'sensor', CONVERSION.get(conv, ()))
        channels = list(s.nodes.values())
        if not channels:
            gaps.append(f'{s.path}: no ADC channel child')
        for ch in channels:
            need(ch, 'channel', comp='shield-sensors')
    return gaps, defaulted


def overlays():
    return sorted(p for fam in FAMILIES for p in glob.glob(os.path.join(REPO, 'zephyr', 'boards', 'shields', fam,
                                                                        f'{fam}_v*.overlay')))


def run(paths, z):
    """@return (rows, ok): rows (overlay name, gaps, defaulted)."""
    rows, ok = [], True
    for p in paths:
        name = os.path.basename(p)[:-len('.overlay')]
        try:
            gaps, defaulted = check_overlay(p, z)
        except Exception as exc:  # noqa: BLE001 - a parse failure is a gap of the overlay
            gaps, defaulted = [f'does not parse: {exc}'], []
        known = [g for g in gaps if f'{name}: {g}' in KNOWN]
        gaps = [g for g in gaps if g not in known]
        ok &= not gaps
        rows.append((name, gaps, defaulted, known))
    return rows, ok


def self_test(z):
    """An overlay with one required property removed must fail and name it; the original must pass."""
    src = os.path.join(REPO, 'zephyr', 'boards', 'shields', 'twist', 'twist_v1_4_2.overlay')
    text = open(src, encoding='utf-8').read()
    m = re.search(r'^\s*default-offset\s*=.*;\s*$', text, flags=re.M)
    if not m:
        return False, 'twist_v1_4_2.overlay has no default-offset line to remove'
    with tempfile.TemporaryDirectory() as tmp:
        broken = os.path.join(tmp, 'twist_v9_9_9.overlay')
        with open(broken, 'w') as f:
            f.write(text[:m.start()] + text[m.end():])
        for extra in glob.glob(os.path.join(os.path.dirname(src), '*.dtsi')):
            with open(os.path.join(tmp, os.path.basename(extra)), 'w') as f:
                f.write(open(extra, encoding='utf-8').read())
        gaps_bad, _ = check_overlay(broken, z)
    gaps_good, _ = check_overlay(src, z)
    named = any(g.endswith(': default-offset') for g in gaps_bad)
    ok = named and not gaps_good
    return ok, (f'removed default-offset -> {len(gaps_bad)} gap(s), named: {named}; original -> '
                f'{len(gaps_good)} gap(s)')


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--self-test', action='store_true')
    ap.add_argument('--verbose', action='store_true', help='also list defaulted properties')
    ap.add_argument('--summary', help='append a Markdown summary to this file (GitHub job summary)')
    ap.add_argument('overlay', nargs='*', help='overlays to check (default: every Twist and Ownverter overlay)')
    args = ap.parse_args()
    z = zephyr_dir()
    drift = check_table()
    for d in drift:
        print(f'TABLE  {d}')
    if args.self_test:
        ok, msg = self_test(z)
        print(f'{"PASS" if ok else "FAIL"}  self-test: {msg}')
        return 0 if ok and not drift else 1
    rows, ok = run(args.overlay or overlays(), z)
    seen = {f'{name}: {k}' for name, _, _, known in rows for k in known}
    for name, gaps, defaulted, known in rows:
        print(f'{"PASS" if not gaps else "FAIL"}  {name}: {len(gaps)} missing, {len(known)} known, '
              f'{len(defaulted)} defaulted')
        for g in gaps:
            print(f'       missing   {g}')
        for k in known:
            print(f'       known     {k} ({KNOWN[f"{name}: {k}"]})')
        for d in defaulted if args.verbose else ():
            print(f'       defaulted {d}')
    if not args.overlay:
        for k in sorted(set(KNOWN) - seen):
            print(f'NOTE   known gap {k} ({KNOWN[k]}) no longer occurs: remove it from KNOWN')
    if args.summary:
        with open(args.summary, 'a', encoding='utf-8') as f:
            f.write('## Overlay completeness (overlay structure)\n\n| Overlay | Missing | Defaulted |\n|---|---|---|\n')
            for name, gaps, defaulted, known in rows:
                cells = gaps + [f'{k} (known, {KNOWN[f"{name}: {k}"]})' for k in known]
                f.write(f'| {name} | {"<br>".join(cells) or "none"} | {len(defaulted)} |\n')
            if drift:
                f.write('\n**READS table out of step with the Shield API:** ' + '; '.join(drift) + '\n')
            f.write('\n')
    return 0 if ok and not drift else 1


if __name__ == '__main__':
    sys.exit(main())
