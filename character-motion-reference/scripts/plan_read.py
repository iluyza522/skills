"""Lossless pose references and on-demand reading of a plan.py JSON document."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from types import SimpleNamespace


POSE = ('key', 'name', 'pose', 'drive', 'rules', 'f', 'staging', 'checks')
PREFLIGHT = ('key', 'name', 'staging', 'checks')


def _json(data, sort=False):
    return json.dumps(data, ensure_ascii=False, separators=(',', ':'), allow_nan=False, sort_keys=sort)


def _stamp(plan):
    # Cover queue, timing and warnings too. Never resolve a stale or redirected reference.
    return 'poses/1:' + sha256(_json(plan, True).encode('utf8')).hexdigest()


def _contexts(action):
    for e in action['events']:
        for side in ('before', 'after'):
            if e.get(side):
                yield e[side], POSE
    for anchor in action.get('motion', {}).get('anchors', []):
        yield anchor, POSE
    for note in action.get('preflight', []):
        yield note, PREFLIGHT


def _project(source, fields, row):
    full = {k: source[k] for k in fields if k in source}
    if fields is PREFLIGHT:
        full.setdefault('staging', None)  # legacy events without a pose note
    if 'cycle_shift' in row:
        full['cycle_shift'] = row['cycle_shift']
    return full


def _rewrite(action, reading):
    # In a preview, the only full description of a pose may be a neighbour.
    sources = {e['key']: e for e in action['events']}
    if len(sources) != len(action['events']):
        raise ValueError('同一动作内的事件编号必须唯一')
    for row, fields in _contexts(action):
        key = row.get('key')
        if not isinstance(key, str) or not key:
            raise ValueError('计划中的姿势缺少有效事件编号')
        if 'ref' not in row:
            if fields is POSE:
                sources.setdefault(key, row)
            if reading or key not in sources:
                continue
        elif not reading or key not in sources:
            raise ValueError(f'{key} 引用缺少可用的姿势定义')
        source = sources[key]
        if source is row:
            continue
        full = _project(source, fields, row)
        ref = {k: full[k] for k in ('key', 'name', 'f', 'cycle_shift') if k in full}
        ref['ref'] = True
        if reading:
            if _json(row, True) != _json(ref, True):
                raise ValueError(f'{key} 引用与姿势定义不符')
        elif _json(row) != _json(full):
            continue  # Keep any changed cue and any unknown fields in full.
        row.clear()
        row.update(full if reading else ref)


def expand(plan):
    """Accept full plans and restore compact ones, without modifying the input."""
    if (not isinstance(plan, dict) or not isinstance(plan.get('actions'), list)
            or not isinstance(plan.get('render'), list)):
        raise ValueError('需要 plan.py 输出的计划')
    if 'brief' not in plan:
        for a in plan['actions']:
            if (any('ref' in row for row in a['events']) or
                    any('ref' in row for row, _ in _contexts(a))):
                raise ValueError('存在未展开的姿势引用，缺少计划校验信息')
        return plan
    result = json.loads(_json(plan))
    stamp = result.pop('brief')
    for a in result['actions']:
        _rewrite(a, True)
    if stamp != _stamp(result):
        raise ValueError('精简计划已改变或不完整，请从动作源文件重新排程')
    return result


def compact(plan):
    """Use references only when a multi-pose action saves at least 1,000 characters."""
    result = expand(plan)
    actions = []
    for a in result['actions']:
        if len(a['events']) >= 3:
            original = _json(a)
            copy = json.loads(original)
            _rewrite(copy, False)
            if len(original) - len(_json(copy)) >= 1000:
                a = copy
        actions.append(a)
    if actions == result['actions']:
        return result
    return dict(result, actions=actions, brief=_stamp(result))


def event(plan, key):
    """Open one queued pose or one of its views. Adjacent poses are context only."""
    source = expand(plan)
    hits = [(a, e) for a in source['actions'] for e in a['events']
            if e['key'] == key or any(e['key'] + '-' + v == key for v in e['views'])]
    if len(hits) != 1:
        raise ValueError('请指定本次排图中唯一的事件编号或视图编号，邻拍或已复用视图不在出图队列中')
    action, current = hits[0]
    window = {p['key']: p for p in (current.get('before'), current, current.get('after')) if p}
    # A changed note survives compaction. A one-pose read must not hide the conflict.
    window.update({e['key']: e for e in action['events'] if e['key'] in window})
    for row, fields in _contexts(action):
        original = window.get(row['key'])
        if original and _json(row, True) != _json(_project(original, fields, row), True):
            raise ValueError(f"{row['key']} 的多处摆姿说明不一致，请先展开完整计划核对")
    code = current['key'].rsplit('-', 1)[0][2:]
    views = current['views'] if key == current['key'] else key[-1]
    wanted = [current['key'] + '-' + v for v in views]
    render, queue = [], []
    for i, group in enumerate(source['render'], 1):
        cells = [j for j, v in enumerate(group, 1) if v in wanted]
        if cells:
            queue.append(dict(group=i, cells=cells))
            render.append([group[j - 1] for j in cells])
    if sorted(v for g in render for v in g) != sorted(wanted):
        raise ValueError('事件与出图队列不一致')
    motion = action.get('motion', {})
    result = dict(id=code, name=action['name'], invariants=action.get('invariants', ''),
                  motion={k: v for k, v in motion.items() if k not in ('anchors', 'checks')},
                  event=dict(current, views=views), render=render, queue=queue)
    if 'requires3D' in action:
        result['requires3D'] = action['requires3D']
    active = {c for p in window.values() for c in p.get('checks', [])}
    checks = motion.get('checks', [])
    rows = [p for p in source.get('allocations', []) if p['id'] == code]
    if len(rows) > 1:
        raise ValueError('动作排程编号重复')
    if rows:
        if __package__:
            from . import adaptive
        else:
            sys.dont_write_bytecode = True
            import adaptive
        local = dict(rows[0], selected=wanted, reused=[])
        context, bands = adaptive.local_scope(local)
        flow = adaptive.workflow(dict(source, allocations=[local]), SimpleNamespace(ids=wanted))
        detection = local['detection']
        scoped = adaptive.sampling.capture(dict(allocations=[local], workflow=flow))
        result.update(focus=flow['focus'][0], fps=local['fps'], bands=bands,
                      sufficient=scoped['sufficient'], warnings=scoped['warnings'],
                      windows=scoped['windows'])
        if 'continuity' in local:
            flow = local['continuity']
            ids = {k.rsplit('-',1)[-1] for k in context}
            cues = [dict(j, at=[k for k in j['at'] if k in ids]) for j in flow['joins']]
            result['continuity'] = dict(flow, joins=[j for j in cues if j['at']])
        if 'seam_frame' in detection:
            result['seam_frame'] = detection['seam_frame']
        # Hold inheritance can extend the relevant interval beyond the visible neighbours.
        checks = local['checks']
        edges = {k.rsplit('-', 1)[1] for k in context}
        active.update(c['name'] for c in checks if c['from'] in edges or c['through'] in edges)
    result['checks'] = [c for c in checks if c['name'] in active]
    criteria = {c['name']: c for c in result['checks']}
    if active != set(criteria) or len(criteria) != len(result['checks']):
        raise ValueError('选中事件的检查定义不完整或重名')
    for c in motion.get('checks', []):
        if c['name'] in active and any(criteria[c['name']].get(k) != v for k, v in c.items()):
            raise ValueError('动作与排程中的检查定义不一致，请先核对完整计划')
    return result


def main():
    parser = argparse.ArgumentParser(description='展开计划，或只读指定的排图事件和关联信息。输出到标准输出。')
    parser.add_argument('plan', type=Path, help='完整或精简计划 JSON')
    parser.add_argument('--event', help='事件或视图，例如 X-BACKSTEP-IAI-05 或 X-BACKSTEP-IAI-05-R')
    args = parser.parse_args()
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    try:
        data = json.loads(args.plan.read_bytes())
        result = expand(data) if args.event is None else event(data, args.event)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, OverflowError, RecursionError) as err:
        parser.error(f'无法读取动作计划。{err}')


if __name__ == '__main__':
    main()
