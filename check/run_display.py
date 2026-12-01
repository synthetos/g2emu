# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Shared measured windows and Markdown facts for run summaries and publication."""
import html


def difference_window(program, hz, end=None):
    tick = (program.get('first_difference') or {}).get('tick')
    if type(tick) is not int or tick < 0:
        return None
    if type(hz) is not int or hz <= 0:
        raise ValueError('invalid summary rate')
    if end is None:
        ends = [entry['end_tick'] for entry in (program.get('before'), program.get('after')) if entry]
        if not ends:
            return None
        end = max(ends)
    if type(end) is not int or end < 0:
        raise ValueError('invalid run end')
    half = round(hz / 10)
    return [min(end, max(0, tick-half)), min(end, tick+half)]


def cell(value):
    return html.escape(str(value)).replace('|', '&#124;').replace('`', '&#96;').replace('\n', ' ').replace('\r', ' ').replace('[', '&#91;').replace(']', '&#93;')


def facts_table(summary, urls=None):
    hz = summary['profile']['dda_hz']
    if type(hz) is not int or hz <= 0:
        raise ValueError('invalid summary rate')
    headings = ['Program', 'Status', 'Segments before → after', 'End seconds before → after',
                'Final steps equal', 'Violations added / removed', 'First differing record', 'Failure']
    probes = any('base_probe' in p for p in summary['programs'])
    if probes:
        headings.append('Before source')
    if urls is not None:
        headings.append('Viewer')
    result = '| ' + ' | '.join(headings) + ' |\n|' + '---|' * len(headings) + '\n'
    for p in summary['programs']:
        if p['status'] == 'unchanged':
            continue
        a, b = p.get('before'), p.get('after')
        def metric(entry, key, seconds=False):
            if entry is None:
                return '—'
            return f"{entry[key]/hz:.3f}" if seconds else str(entry[key])
        equal = ('yes' if a['final_steps'] == b['final_steps'] else 'no') if a and b else '—'
        values = [p['program'], p['status'],
                  metric(a, 'segments') + ' → ' + metric(b, 'segments'),
                  metric(a, 'end_tick', True) + ' → ' + metric(b, 'end_tick', True),
                  equal, f"{len(p.get('violations_added', []))} / {len(p.get('violations_removed', []))}",
                  (p.get('first_difference') or {}).get('record', ''), p.get('failure', {}).get('reason', '')]
        if probes:
            probe = p.get('base_probe', {})
            values.append('base build, new PR program' if probe.get('status') == 'measured' else
                          'unavailable: ' + probe.get('reason', '') if probe.get('status') == 'unavailable' else
                          'base lock' if a else 'none')
        row = [cell(v) for v in values]
        if urls is not None:
            row.append('[open](' + urls[p['program']] + ')')
        result += '| ' + ' | '.join(row) + ' |\n'
    return result
