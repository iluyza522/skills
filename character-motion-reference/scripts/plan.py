"""Print a JSON production plan. No network, generation or filesystem changes."""
import argparse
import json
import math
from pathlib import Path
import re
import sys

VIEWS = dict(travel="RF", jump="RQ", lateral="FQ", sweep="QFH", draw="BQR",
             weapon="QRF", contact="RQ", detail="FQ", general="QR")
LAYOUTS = {"Q03": ["R04-" + v for v in "FRBQ"],
           "Q04": [f"R{i:02}-{v}" for v in "RF" for i in range(1, 6)]}


def sets_for(prefix, groups):
    return [[f"{prefix}{i:02}" for i in group] for group in groups]


def singles(prefix, n):
    return sets_for(prefix, [[i] for i in range(1, n + 1)])


def base(mode, layout):
    groups = sets_for('M', [[1], [2, 3, 4], [5, 6, 7, 8]])
    phases = [[f"R{i:02}-{v}" for v in "RFBQ"] for i in range(1, 11)]
    if mode == 'preview':
        return groups[:2] + [phases[3]]
    if layout == 'camera':
        phases = [[f"R{i:02}-{v}" for i in range(start, start+5)]
                  for v in "RFBQ" for start in (1, 6)]
    if mode == 'high':
        groups += sets_for("D", [[1],[2],[3],[4],[5],[6,7],[8,9],[10],[11],[12,13],[14]])
        return groups + singles('J', 10) + phases + singles('S', 10) + singles('A', 12) + singles('Q', 2)
    groups += sets_for('D', [[1,2,3],[4,5],[6,7,8],[10,11,12,13],[9,14]])
    groups += sets_for('J', [[1,2],[3,4],[9,5],[6,7],[8,10]])
    groups += phases
    groups += sets_for('S', [[1,2,4],[3,6],[5,8],[7,9,10]])
    groups += sets_for('A', [[1,2],[3,4],[5,6],[7,10],[8,9],[11,12]])
    return groups + [['Q01','Q02']]


def phrase(data, field):
    value = data.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Expected nonempty {field}")
    return value.strip()


def planner():
    if __package__:
        from . import adaptive
    else:
        sys.dont_write_bytecode = True
        import adaptive
    return adaptive


def timing(spec, events):
    """Optional authoring time belongs to the action, not to the render queue."""
    m = spec['motion']
    if not any('f' in row for row in spec['events']) and 'fps' not in m and 'cycle_frames' not in m:
        return {}
    fps = m.get('fps')
    if type(fps) not in (int, float) or not math.isfinite(fps) or fps <= 0:
        raise ValueError('Timed events require positive motion.fps')
    last = -1
    for source, event in zip(spec['events'], events):
        f = source.get('f')
        if type(f) not in (int, float) or not math.isfinite(f) or f < 0 or f <= last:
            raise ValueError('Expected strictly increasing non-negative event frame f')
        event['f'] = last = f
    result = {'fps': fps}
    if 'cycle_frames' in m:
        period = m['cycle_frames']
        if not m.get('loop') or type(period) is not int or period <= last - events[0]['f']:
            raise ValueError('motion.cycle_frames must exceed the event span of a loop')
        result['cycle_frames'] = period
    return result


def neighbours(events, loop=False, chosen=()):
    """Keep a pose's physical neighbours even for a one-view revision of a legacy action."""
    def context(i):
        if not loop and not 0 <= i < len(events):
            return None
        event = events[i % len(events)]
        fields = ('key', 'name', 'pose', 'drive', 'rules', 'f', 'staging', 'checks')
        brief = {k: event[k] for k in fields if k in event}
        if i < 0 or i >= len(events):
            brief['cycle_shift'] = -1 if i < 0 else 1
        return brief

    for i, event in enumerate(events):
        event.update(before=context(i - 1), after=context(i + 1))
    return [context(i) for i in chosen]


def describe_motion(spec, events):
    """Resolve contact intervals and neighbouring poses *before* selecting views."""
    m = spec['motion']
    if not isinstance(m, dict):
        raise ValueError('Expected motion object')
    loop, spans, anchors = m.get('loop', False), m.get('spans', []), m.get('anchors')
    if type(loop) is not bool or not isinstance(spans, list):
        raise ValueError('motion.loop must be boolean and motion.spans a list')
    if not isinstance(anchors, list) or not anchors:
        raise ValueError('Expected at least one motion anchor')
    ids = {e['id']: i for i, e in enumerate(spec['events'])}

    def index(key):
        if not isinstance(key, str) or key not in ids:
            raise ValueError(f'Unknown motion event id: {key!r}')
        return ids[key]

    def interval(row):
        start, end = index(row.get('from')), index(row.get('through'))
        if end < start or row.get('next_cycle'):
            if not loop:
                raise ValueError('Reversed motion span on a non-looping action')
            end += len(events)
        return (events[j % len(events)] for j in range(start, min(end+1, start+len(events))))

    details = timing(spec, events)
    chosen = [index(key) for key in anchors]
    if len(set(chosen)) != len(chosen):
        raise ValueError('Duplicate motion anchor')
    for source, event in zip(spec['events'], events):
        drive = ('维持上拍的姿势' if event.get('held_from') and 'drive' not in source
                 else phrase(source, 'drive'))
        event.update(drive=drive, rules=[])
    for span in spans:
        if not isinstance(span, dict):
            raise ValueError('Expected motion span object')
        rule = phrase(span, 'rule')
        for event in interval(span):
            event['rules'].append(rule)

    # Derive the criteria in the design process. The planner retains their
    # scope across camera filters, revisions and loop seams, never a verdict.
    if 'checks' in m:
        checks = m['checks']
        if not isinstance(checks, list):
            raise ValueError('motion.checks must be a list')
        fields = ('name', 'from', 'through', 'basis', 'failure', 'design', 'test')
        criteria = {}
        for i, source in enumerate(checks):
            try:
                if not isinstance(source, dict) or set(source) - set(fields) - {'next_cycle'}:
                    raise ValueError('Expected only ' + ', '.join(fields))
                item = {k: phrase(source, k) for k in fields}
                if 'next_cycle' in source:
                    if source['next_cycle'] is not True or not loop:
                        raise ValueError('next_cycle:true 仅用于循环区间')
                    item['next_cycle'] = True
                name = item['name']
                if name in criteria:
                    raise ValueError(f'Duplicate check name {name}')
                for event in interval(item):
                    event.setdefault('checks', []).append(name)
                criteria[name] = dict(item, status='planned')
            except ValueError as err:
                raise ValueError(f"{spec['id']} motion.checks[{i}]: {err}") from err
        details['checks'] = list(criteria.values())

    if any(e.get('held_from') or set(e.get('staging', {})) == {'avoid'} for e in events):
        planner().resolve_notes(spec, events, details.get('checks', []))
    return dict(intent=phrase(m, 'intent'), setup=phrase(m, 'setup'), loop=loop,
                anchors=neighbours(events, loop, chosen), **details)


def custom(path):
    return from_spec(json.loads(Path(path).read_text(encoding='utf-8-sig')))


def requires_3d(spec):
    """Structural minimum. Other complex staging can opt in regardless of kind."""
    if type(spec.get('requires3D', False)) is not bool:
        raise ValueError('requires3D 应为布尔值')
    if spec.get('requires3D') or spec.get('kind') in {'draw','weapon','sweep','contact','travel','jump','lateral'}:
        return True
    continuity = spec.get('motion', {}).get('continuity')
    if isinstance(continuity, dict) and continuity.get('load'):
        return True
    return any({'support','handoff','impact'}.intersection(e.get('changes', [])) or
               {'coupled','moving'}.intersection(e.get('incoming', [])) for e in spec['events'])


def from_spec(spec):
    code = spec['id']
    if not re.fullmatch(r'[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*', code):
        raise ValueError(f"Invalid action id {code}")
    kind = spec.get('kind','general')
    if kind not in VIEWS:
        raise ValueError(f"Unknown action kind {kind}")
    default = VIEWS[kind]
    if spec.get('lead') == 'left':
        default = default.translate(str.maketrans("RQ", "LP"))
    groups, events = [], []
    for e in spec['events']:
        held = ('motion' in spec and e.get('incoming') == ['hold'] and
                'pose' not in e and len(events) > 0)
        pose = events[-1]['pose'] if held else e.get('pose')
        if not re.fullmatch(r'[0-9]{2,3}[A-Z]?', e['id']) or not isinstance(pose,str) or not pose.strip():
            raise ValueError("Invalid phase id or missing pose")
        cameras = e.get('views', spec.get('views', default))
        if (not isinstance(cameras,str) or not re.fullmatch('[RLFBQPH]+',cameras)
                or len(set(cameras))!=len(cameras)):
            raise ValueError("Invalid views")
        prefix = f"X-{code}-{e['id']}"
        if any(x['key']==prefix for x in events):
            raise ValueError("Duplicate phase id")
        groups.append([prefix+'-'+v for v in cameras])
        event = dict(key=prefix, name=e['name'], pose=pose, views=cameras)
        if held:
            event['held_from'] = events[-1]['key']
        if 'staging' in e:
            staging = e['staging']
            if not isinstance(staging, dict):
                raise ValueError(f'{prefix}: expected a staging object')
            try:
                short = 'motion' in spec and 'incoming' in e and set(staging) == {'avoid'}
                fields = ('avoid',) if short else ('basis', 'show', 'build', 'avoid')
                event['staging'] = {k: phrase(staging, k) for k in fields}
            except ValueError as err:
                raise ValueError(f'{prefix} staging: {err}') from err
        events.append(event)
    if not groups:
        raise ValueError("Missing events")
    info = dict(name=spec['name'], invariants=spec.get('invariants',''), events=events)
    if 'motion' in spec:
        info['motion'] = describe_motion(spec, events)
    elif any('f' in row for row in spec['events']):
        raise ValueError('事件包含 f 时需要 motion.fps、动作意图和时序')
    else:
        neighbours(events)
    info['requires3D'] = requires_3d(spec)
    return groups, info


def preflight(action, events, order, focus=None):
    """Review the decisive poses first, without requesting any extra views."""
    anchors = action.get('motion', {}).get('anchors', [])
    selected = sorted(events, key=lambda e: order[e['key']])
    poses = {}
    for e in [*anchors, *selected]:
        key = e['key']
        if focus is not None and key not in focus:
            continue
        if key not in poses:
            poses[key] = dict(key=key, name=e['name'], staging=e.get('staging'))
            if 'checks' in e:
                poses[key]['checks'] = e['checks']
    return list(poses.values())


def plan(a):
    groups = []
    layouts = {}
    actions = []
    allocations = []
    complete_actions = set()
    prepare = getattr(a, 'prepare', False)
    adaptive_requested = (prepare and bool(a.action)) or any(
        getattr(a,key,False) for key in ('adaptive','continuity','require_continuity')) or any(
        getattr(a, key, None) is not None
        for key in ('max_views','max_images','max_samples','max_hz','samples'))
    if adaptive_requested and not a.action:
        raise ValueError('自动分配需要 --action 动作文件')
    if getattr(a,'samples',None) is not None and len(a.action)!=1:
        raise ValueError('每次只对一个动作接入一份实测轨迹')
    if not a.action or a.include_base:
        groups = base(a.mode,a.run_layout)
        if a.mode != 'preview':
            if a.mode=='native':
                groups += [['Q03'],['Q04']]
            else:
                layouts = LAYOUTS.copy()
    for index, path in enumerate(a.action):
        spec = json.loads(Path(path).read_text(encoding='utf-8-sig'))
        block, info = from_spec(spec)
        if (adaptive_requested or {'continuity','probes'}.intersection(spec.get('motion', {})) or
                any('changes' in e or 'incoming' in e for e in spec['events'])):
            adaptive = planner()
            allocation, block = adaptive.allocate(spec, info, a)
            allocations.append(allocation)
            if not a.ids:
                complete_actions.add(index)
        if any({e['key'].rsplit('-',1)[0] for e in other['events']} &
               {e['key'].rsplit('-',1)[0] for e in info['events']} for other in actions):
            raise ValueError("Duplicate action id")
        groups.extend(block)
        actions.append(info)
    if a.mode in ('native','separate'):
        groups = [[i] for g in groups for i in g]
    all_ids = [i for g in groups for i in g] + list(layouts)
    if len(set(all_ids)) != len(all_ids):
        raise ValueError("Duplicate job id or repeated camera")
    selection = a.ids or all_ids
    requested = set(selection)
    done = set(a.done)
    unknown = (requested | done) - set(all_ids)
    if unknown:
        raise ValueError('Unknown ids: '+', '.join(sorted(unknown)))
    if allocations:
        requested = adaptive.select(groups, allocations, a.ids, done, layouts,
                                    getattr(a,'max_views',None),getattr(a,'max_images',None))
    todo = requested - done
    order = {}
    for view in selection:
        if view in todo:
            order.setdefault(view.rsplit('-', 1)[0], len(order))
    render = [[i for i in g if i in todo] for g in groups]
    render = [g for g in render if g]
    tables = {k:v for k,v in layouts.items() if k in todo}
    missing = sorted({i for inputs in tables.values() for i in inputs if i not in requested|done})
    actions_out = []
    review = []
    focus = None
    if prepare and (a.ids or a.mode == 'preview'):
        focus = {key for p in allocations for key in adaptive.local_scope(p)[0]}
    # An explicitly requested full review is additional to the local one.
    strict_staging = getattr(a, 'require_staging', False)
    strict_checks = getattr(a, 'require_checks', False)
    extra = []
    for index, action in enumerate(actions):
        events = []
        for e in action['events']:
            cameras = ''.join(v for v in e['views'] if e['key']+'-'+v in todo)
            if cameras:
                events.append(dict(e,views=cameras))
        if events:
            checks = preflight(action, events, order, focus)
            actions_out.append(dict(action, events=events, preflight=checks))
        # A limited artwork budget must not silently skip checking the rest
        # of an adaptive action. Explicit one-view revisions stay local.
        if focus is not None:
            review.extend(e for e in action['events'] if e['key'] in focus)
            if strict_staging or strict_checks:
                if index in complete_actions:
                    extra.extend(e for e in action['events'] if e['key'] not in focus)
                elif events:
                    anchors = action.get('motion', {}).get('anchors', [])
                    extra.extend(e for e in anchors if e['key'] not in focus)
        elif index in complete_actions:
            review.extend(action['events'])
        elif events:
            review.extend(checks)
    if prepare or strict_staging:
        staging_scope = review + extra if strict_staging else review
        incomplete = [f"{e['key']} ({e['name']})" for e in staging_scope if e.get('staging') is None]
        if incomplete:
            raise ValueError('Missing staging (basis, show, build, avoid) for: ' + ', '.join(incomplete))
    if prepare or strict_checks:
        check_scope = review + extra if strict_checks else review
        missing_checks = [e['key'] for e in check_scope if not e.get('checks')]
        if missing_checks:
            raise ValueError('No motion.checks cover: ' + ', '.join(missing_checks))
    result = dict(requested=len(requested), reused=sorted(requested&done),
                  first_pass_requests=len(render), render=render, layout_only=tables,
                  check_existing_inputs=missing, actions=actions_out)
    if allocations:
        result['allocations'] = allocations
    if prepare:
        result['workflow'] = planner().workflow(result, a)
    if getattr(a, 'brief', False):
        if __package__:
            from . import plan_read
        else:
            sys.dont_write_bytecode = True
            import plan_read
        return plan_read.compact(result)
    return result


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=['standard','high','preview','separate','native'],default='standard')
    parser.add_argument('--run-layout', choices=['phase','camera'],default='phase')
    parser.add_argument('--action',action='append',default=[],metavar='FILE')
    parser.add_argument('--include-base',action='store_true')
    parser.add_argument('--prepare',action='store_true', help='Select work for this scope, with adaptive counts and both design checks')
    parser.add_argument('--brief', action='store_true', help='Fold redundant pose descriptions in long actions. Expand with plan_read.py')
    parser.add_argument('--adaptive',action='store_true',help='Plan keys, breakdowns, references and sampling for custom actions')
    parser.add_argument('--max-views',type=int,help='Cap total selected views including reused views')
    parser.add_argument('--max-images',type=int,help='Cap new canvases across the entire queue')
    parser.add_argument('--max-samples',type=int,help='Limit verification samples per action')
    parser.add_argument('--max-hz',type=float,help='Highest available sampling rate in Hz')
    parser.add_argument('--samples',type=Path,help='Optional measured metre point array for one action with motion.probes')
    parser.add_argument('--require-staging', action='store_true',
                        help='Require staging notes for adaptive events, or selected poses and anchors')
    parser.add_argument('--continuity', action='store_true',
                        help='Derive transition risks and missing intervals in an existing action')
    parser.add_argument('--require-continuity', action='store_true',
                        help='Require carry-in, path, braking, exit and interval coverage for moving actions')
    parser.add_argument('--require-checks', action='store_true',
                        help='Require planned checks for adaptive events, or selected poses and anchors. Does not evaluate animation.')
    parser.add_argument('--ids',nargs='+',metavar='ID')
    parser.add_argument('--done',nargs='+',default=[],metavar='ID')
    args=parser.parse_args()
    if hasattr(sys.stdout,'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    try:
        print(json.dumps(plan(args),ensure_ascii=False,indent=2,allow_nan=False))
    except (OSError,ValueError,KeyError,TypeError,AttributeError,OverflowError) as err:
        parser.error(str(err))
