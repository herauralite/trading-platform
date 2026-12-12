"""Fail closed on state-specific changes. Run after visual_state_capture.cjs."""
import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

GATE = Path(__file__).resolve().parents[2] / 'docs/qa-evidence/hybrid-ui-integration/gate'
STATES = ['normal', 'positions', 'delayed', 'critical', 'critical-outage', 'disconnected', 'unknown', 'recovered']
SIZES = {360: 800, 390: 844, 834: 1112, 1440: 900}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def changes(a, b):
    """Compare the same component and property, never a global bag of allowed values."""
    for section in ('tokens', 'styles', 'glyphs', 'layout'):
        old, new = a[section], b[section]
        for key in sorted(old.keys() | new.keys()):
            l, r = old.get(key), new.get(key)
            if l == r:
                continue
            if section == 'styles' and l and r:
                for prop in sorted(l.keys() | r.keys()):
                    if l.get(prop) != r.get(prop):
                        yield [section, key, prop, l.get(prop), r.get(prop)]
            else:
                yield [section, key, 'value', l, r]
    for key in ('guardian', 'message', 'header', 'meterText'):
        if a.get(key) != b.get(key):
            yield ['content', key, 'value', a.get(key), b.get(key)]


def fingerprint(scope, delta):
    return digest(json.dumps([scope, delta], sort_keys=True).encode())


def pending_changes(scope, differences, allowed):
    return [d for d in differences if fingerprint(scope, d) not in allowed]


def controls(sample, scope):
    import copy
    probes = [('tokens', '--blue', None, '#123456'),
              ('styles', 'card', 'borderRadius', '37px'),
              ('styles', 'heading', 'fontFamily', sample['styles']['amount1']['fontFamily']),
              ('styles', 'amount2', 'color', sample['styles']['sync']['color']),
              ('glyphs', 'heading', None, ['LiberationSans-Bold']),
              ('styles', 'icon', 'strokeWidth', '8px'),
              ('styles', 'bar2', 'opacity', '0.15'),
              ('layout', 'switcher', None, [0, 0, 1, 1])]
    tests = []
    for section, key, prop, value in probes:
        bad = copy.deepcopy(sample)
        if prop:
            bad[section][key][prop] = value
        else:
            bad[section][key] = value
        delta, = changes(sample, bad)
        require(delta[:2] == [section, key], 'mutation escaped comparison')
        unrelated = {fingerprint({**scope, 'state': 'unknown'}, delta),
                     fingerprint(scope, [section, 'unrelated', *delta[2:]])}
        require(pending_changes(scope, [delta], unrelated) == [delta], 'wrong-state/component approval')
        require(not pending_changes(scope, [delta], {fingerprint(scope, delta)}), 'exact match failed')
        tests.append([section, key, prop, 'rejected without matching approval'])
    return tests


def audit(folder, heads):
    approvals = json.loads((GATE / 'exceptions.json').read_text())
    allowed = set()
    for entry in approvals:
        require(entry['decision'] == 'approved' and entry['founderEvidence'].strip(), 'missing founder decision')
        allowed.add(fingerprint(entry['scope'], entry['delta']))
    report = {'heads': heads, 'checks': [], 'blockers': [], 'unapproved': 0}
    for width, height in SIZES.items():
        for state in STATES:
            stem = folder / f'{width}-{state}'
            paths = [Path(f'{stem}-{side}') for side in ('main', 'pair')]
            a, b = [json.loads(p.with_suffix('.json').read_text()) for p in paths]
            c = a['conditions']
            require(c == b['conditions'], f'{stem} render conditions differ')
            require((c['width'], c['height'], c['dpr'], c['state']) == (width, height, 1, state), 'wrong frame')
            require(c['fontManifest'] == digest((GATE / 'fonts.sha256').read_bytes()), 'font drift')
            require(a['amounts'] == b['amounts'] and a['disclosure'] == b['disclosure'], 'financial or disclosure drift')
            for p, data in zip(paths, (a, b)):
                require(digest(p.with_suffix('.png').read_bytes()) == data['png'], 'image changed')
                require(data['overflow'] == 0 and data['styles']['card'] and data['glyphs']['heading'], 'missing evidence')
            require(c['offline'] == (state in ('delayed', 'critical-outage')), 'outage mismatch')
            require(c['disconnected'] == (state == 'disconnected'), 'connection mismatch')
            require(c['clock'] == a['clock'] == b['clock'] and a['dpr'] == b['dpr'] == 1, 'clock/DPR mismatch')
            require(c['payloads'].keys() >= {'progress', 'connections', 'snapshot'}, 'missing response hash')
            scope = {'heads': heads, **c}
            if state == 'normal' and width == 390:
                report['controls'] = controls(a, scope)
            if any('past the limit' in text and 'can still be lost today' in text for text in b['meterText']):
                report['blockers'].append(f'{width} {state} contradictory daily room note')
            result = subprocess.run(['magick', 'compare', '-metric', 'AE', '-highlight-color', '#ff3e65',
                                     '-lowlight-color', '#101822', *[str(p.with_suffix('.png')) for p in paths],
                                     f'{stem}-diff.png'], capture_output=True, text=True)
            require(result.returncode in (0, 1), result.stderr)
            pixels = int(float(result.stderr.split()[0]))
            differences = list(changes(a, b))
            if pixels:
                differences.append(['pixels', 'viewport', 'sha256', a['png'], b['png']])
            pending = pending_changes(scope, differences, allowed)
            report['checks'].append({'scope': scope, 'pixels': pixels, 'changes': differences, 'pending': pending})
            report['unapproved'] += len(pending)
    # This tool cannot grant founder acceptance, even with zero machine differences.
    blocked = bool(report['unapproved'] or report['blockers'])
    report['result'] = 'HOLD' if blocked else 'Ready for independent review'
    (folder / 'audit.json').write_text(json.dumps(report, indent=2))
    print(report['result'], len(report['checks']), 'frames,', report['unapproved'], 'unapproved differences')
    return 2 if blocked else 0


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('folder', type=Path)
    parser.add_argument('heads', nargs='+', help='full reference and candidate commit IDs')
    args = parser.parse_args()
    require(len(args.heads) >= 2 and all(re.fullmatch('[0-9a-f]{40}', h) for h in args.heads), 'invalid heads')
    raise SystemExit(audit(args.folder, args.heads))
