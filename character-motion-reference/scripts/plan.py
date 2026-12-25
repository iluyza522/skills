"""Print a JSON production plan. No network, generation or filesystem changes."""
import argparse
import json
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


def custom(path):
    spec = json.loads(Path(path).read_text(encoding='utf-8-sig'))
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
        if not re.fullmatch(r'[0-9]{2,3}[A-Z]?', e['id']) or not e['pose'].strip():
            raise ValueError("Invalid phase id or missing pose")
        cameras = e.get('views', spec.get('views', default))
        if not isinstance(cameras,str) or not re.fullmatch('[RLFBQPH]+',cameras):
            raise ValueError("Invalid views")
        prefix = f"X-{code}-{e['id']}"
        if any(x['key']==prefix for x in events):
            raise ValueError("Duplicate phase id")
        groups.append([prefix+'-'+v for v in cameras])
        events.append(dict(key=prefix, name=e['name'], pose=e['pose'], views=cameras))
    if not groups:
        raise ValueError("Missing events")
    return groups, dict(name=spec['name'], invariants=spec.get('invariants',''), events=events)


def plan(a):
    groups = []
    layouts = {}
    actions = []
    if not a.action or a.include_base:
        groups = base(a.mode,a.run_layout)
        if a.mode != 'preview':
            if a.mode=='native':
                groups += [['Q03'],['Q04']]
            else:
                layouts = LAYOUTS.copy()
    for path in a.action:
        block, info = custom(path)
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
    requested = set(a.ids or all_ids)
    done = set(a.done)
    unknown = (requested | done) - set(all_ids)
    if unknown:
        raise ValueError('Unknown ids: '+', '.join(sorted(unknown)))
    todo = requested - done
    render = [[i for i in g if i in todo] for g in groups]
    render = [g for g in render if g]
    tables = {k:v for k,v in layouts.items() if k in todo}
    missing = sorted({i for inputs in tables.values() for i in inputs if i not in requested|done})
    actions_out = []
    for action in actions:
        events = []
        for e in action['events']:
            cameras = ''.join(v for v in e['views'] if e['key']+'-'+v in todo)
            if cameras:
                events.append(dict(e,views=cameras))
        if events:
            actions_out.append(dict(action,events=events))
    return dict(requested=len(requested), reused=sorted(requested&done),
                first_pass_requests=len(render), render=render, layout_only=tables,
                check_existing_inputs=missing, actions=actions_out)


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=['standard','high','preview','separate','native'],default='standard')
    parser.add_argument('--run-layout', choices=['phase','camera'],default='phase')
    parser.add_argument('--action',action='append',default=[],metavar='FILE')
    parser.add_argument('--include-base',action='store_true')
    parser.add_argument('--ids',nargs='+',metavar='ID')
    parser.add_argument('--done',nargs='+',default=[],metavar='ID')
    args=parser.parse_args()
    if hasattr(sys.stdout,'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    try:
        print(json.dumps(plan(args),ensure_ascii=False,indent=2))
    except (OSError,ValueError,KeyError,TypeError,AttributeError) as err:
        parser.error(str(err))
