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


def facts_table(summary, urls=None, run_url=None):
    hz = summary['profile']['dda_hz']
    if type(hz) is not int or hz <= 0:
        raise ValueError('invalid summary rate')
    programs = summary['programs']
    rows = [p for p in programs if p['status'] != 'unchanged']
    totals = summary.get('totals', {})
    count = totals.get('programs', len(programs))
    changed = totals.get('changed', sum(p['status'] in ('changed', 'added', 'removed') for p in programs))
    failed = totals.get('failed', sum(p['status'] == 'failed' for p in programs))
    added = totals.get('violations_added', sum(len(p.get('violations_added', [])) for p in programs))
    removed = totals.get('violations_removed', sum(len(p.get('violations_removed', [])) for p in programs))
    checks = summary.get('limit_only', [])
    bad = sum(p['status'] == 'failed' for p in checks)
    limit_line = f'Limit checks on generated moves: {len(checks)}, {bad} failed.'
    if not rows:
        lead = f'No recording changed ({cell(count)} programs).'
    else:
        lead = f'**Motion report**: {cell(changed)} of {cell(count)} programs changed, {cell(failed)} failed, limit violations +{cell(added)} / −{cell(removed)}.'
    if checks:
        lead += ' ' + limit_line
    if run_url:
        lead += f' [Open the run]({run_url})'
    result = lead + '\n'
    from motion_coverage import note
    warning = note(summary.get('coverage'))
    if warning: result += '\n' + warning + '\n'

    def table(headings, values):
        return ('\n| ' + ' | '.join(headings) + ' |\n|' + '---|' * len(headings) + '\n'
                + ''.join('| ' + ' | '.join(row) + ' |\n' for row in values))

    if rows:
        columns = [('Program', lambda p: p['program']), ('Status', lambda p: p['status'])]
        def metric(p, key, seconds=False):
            def side(entry):
                if entry is None:
                    return '—'
                return f"{entry[key]/hz:.3f}" if seconds else str(entry[key])
            return side(p.get('before')) + ' → ' + side(p.get('after'))
        if any(p.get('before') or p.get('after') for p in rows):
            columns += [('Segments before → after', lambda p: metric(p, 'segments')),
                        ('End seconds before → after', lambda p: metric(p, 'end_tick', True))]
        if any(p.get('before') and p.get('after') for p in rows):
            columns.append(('Final steps equal', lambda p: ('yes' if p['before']['final_steps'] == p['after']['final_steps'] else 'no') if p.get('before') and p.get('after') else '—'))
        if any(p.get('violations_added') or p.get('violations_removed') for p in rows):
            columns.append(('Violations added / removed', lambda p: f"{len(p.get('violations_added', []))} / {len(p.get('violations_removed', []))}"))
        if any(p.get('first_difference') for p in rows):
            columns.append(('First differing record', lambda p: (p.get('first_difference') or {}).get('record', '—')))
        if any(p['status'] == 'failed' for p in rows):
            columns.append(('Failure', lambda p: p.get('failure', {}).get('reason', '—')))
        if any('base_probe' in p for p in rows):
            def source(p):
                probe = p.get('base_probe', {})
                return ('base build, new PR program' if probe.get('status') == 'measured' else
                        'unavailable: ' + probe.get('reason', '') if probe.get('status') == 'unavailable' else
                        'base lock' if p.get('before') else 'none')
            columns.append(('Before source', source))
        headings = [name for name, _ in columns]
        values = [[cell(fn(p)) for _, fn in columns] for p in rows]
        if urls is not None:
            headings.append('Viewer')
            for row, p in zip(values, rows):
                row.append('[open](' + urls[p['program']] + ')')
        result += table(headings, values)

    interesting = [p for p in checks if p['status'] == 'failed' or p['violations_added'] or p['violations_removed']]
    if interesting:
        headings = ['Probe', 'Gate', 'Current violations', 'Added', 'Removed']
        if bad:
            headings.append('Failure')
        values = []
        for p in interesting:
            row = [p['program'], p['status'], len(p['violations']), len(p['violations_added']), len(p['violations_removed'])]
            if bad:
                row.append(p.get('failure', {}).get('reason', '—'))
            values.append([cell(v) for v in row])
        result += table(headings, values)
    return result
