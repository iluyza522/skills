"""Plan motion through transitions, then account for the evidence actually supplied."""
import math

if __package__:
    from . import kinematics, pose_check as pose
else:
    import kinematics
    import pose_check as pose


# Read relationships, never action names, weapon types or camera presets.
def _risks(row, outgoing):
    changes = row['changes']
    tags = row['cues'] | outgoing
    if 'impact' in changes:
        yield '区分穿过、受阻与落空，交代冲量和回弹'
    if changes & {'release', 'handoff', 'contact', 'support'}:
        yield '对齐交接两侧的位姿和速度，明确离开后谁接力'
    if changes & {'stop', 'reverse', 'extreme'} or 'hold' in outgoing:
        yield '倒推制动起点，查急停、折返与残余摆动'
    if tags & {'arc', 'fast', 'coupled'}:
        yield '连看远端扫迹、转面和身体带动，保留出段余势'
    if tags & {'tight', 'moving', 'hidden'}:
        yield '在固定空间和相对参照下复核途中间隙与遮挡'


def plan(spec, rows):
    """Derive handoffs even for legacy actions. Bind optional probes before budgeting."""
    m = spec.get('motion', {})
    loop = m.get('loop', False)
    n = len(rows)
    if n == 1 and not loop:
        if isinstance(m.get('continuity'), dict) and 'watch' in m['continuity']:
            raise ValueError('单一姿势没有可验证的运动区间')
        return None
    by_id = {r['raw']['id']:i for i, r in enumerate(rows)}
    checks = {c['name'].strip(): c for c in m.get('checks', [])}
    edges = n if loop else n-1

    def span(c):
        a, b = (by_id[c[k].strip()] for k in ('from', 'through'))
        return range(a, b+n if b < a or c.get('next_cycle') else b)

    joins = {}
    for i, row in enumerate(rows):
        outgoing = rows[(i+1) % n]['cues'] if i < edges else set()
        advice = list(_risks(row, outgoing))
        if not i and loop:
            advice.append('接缝沿下一圈实际位移继续，复查接缝两侧的速度和转向')
        for cue in advice:
            joins.setdefault(cue, []).append(row['raw']['id'])
    covered = {i for c in checks.values() for i in span(c)}
    flow = dict(status='proposed', joins=[dict(at=ids, advice=cue) for cue,ids in joins.items()], gaps=[
        [rows[i]['raw']['id'], rows[(i+1) % n]['raw']['id']]
        for i in range(edges) if i not in covered])
    if 'continuity' not in m:
        return flow

    design = m['continuity']
    fields = {'entry', 'path', 'brake', 'exit'}
    if (not isinstance(design, dict) or not fields <= design.keys()
            or set(design)-fields-{'load', 'watch'}
            or any(not isinstance(s, str) or not s.strip()
                   for k,s in design.items() if k != 'watch')):
        raise ValueError('motion.continuity 需要 entry、path、brake、exit，可加 load 和 watch')
    flow.update(status='planned', design={k:v for k,v in design.items() if k!='watch'})
    if 'watch' not in design:
        return flow
    watch = design['watch']
    if not isinstance(watch, list) or not watch:
        raise ValueError('continuity.watch 应列出实际需要的动态测量')
    seen, covered, linked = set(), set(), set()
    for item in watch:
        if (not isinstance(item, dict) or set(item)-{'check','kind','points','hz'}
                or not isinstance(item.get('check'),str) or item['check'] not in checks
                or not isinstance(item.get('kind'),str) or item['kind'] not in kinematics.WIDTH):
            raise ValueError('watch 需要有效的 check、动态 kind 和 points，可加 hz')
        name, kind, pts = item['check'], item['kind'], item.get('points')
        if (not isinstance(pts, list) or len(pts) != (3 if kind == 'twist_rate' else 2)
                or not all(isinstance(p, str) and p.strip() for p in pts)
                or len(pts) != len(set(pts)) or (name,kind,tuple(pts)) in seen):
            raise ValueError(f'{name} 的 watch 点名有误或监测项重复')
        seen.add((name,kind,tuple(pts)))
        hz = item.get('hz', 1)
        if type(hz) not in (float, int) or not math.isfinite(hz) or hz <= 0:
            raise ValueError('watch.hz 需要正数')
        path = span(checks[name])
        if not path:
            raise ValueError(f'{name} 是单拍，无法判断连续变化')
        for i in path:
            row = rows[i % n]
            row['floor'] = max(row.get('floor', 0), hz)
        # Event boundaries already supply one interval each.
        extra = kinematics.WIDTH[kind] - 1 - len(path)
        if extra > 0:
            row = rows[path[0]]
            row['intervals'] = max(row.get('intervals', 0), 1 + extra)
        # Scalar speed alone misses a corner travelled at constant speed.
        if kind in ('acceleration','axis_acceleration','turn_rate','jerk'):
            covered.update(path)
            linked.update(path[1:])
    if set(range(edges)) - covered:
        raise ValueError('watch 须用能发现折向的测量贯穿全部区间，含起势与余势')
    if set(range(1, edges+int(loop))) - linked:
        raise ValueError('watch 在交接处断开，需跨过该拍。循环从首拍测到下一圈第二拍，加 next_cycle:true')
    flow['watch'] = watch
    return flow


def evidence(flow, out, fulfilled, index):
    """Keep dynamics separate from pose coverage, projections and manual review."""
    if not flow:
        return
    watch = flow.get('watch', [])
    why, pending = [], []
    if not watch:
        why.append('未指定贯穿动作的动态测量，逐拍满足不能证明整段连贯')
    if flow.get('gaps'):
        why.append('部分相邻事件之间没有连续检查')
    if out['source']['unit'] == 'px':
        why.append('画面投影不能验证空间运动')
    armed = out['source'].get('armed') or (index and pose.has_sword(next(iter(index.values()))))
    if armed and not flow.get('design', {}).get('load'):
        why.append('持械动作缺少载荷与惯性设计')
    windows = {r['name'] for r in out['windows']}
    states = set()
    for w in watch:
        name = w['check']
        if name not in windows:
            continue
        key = name, w['kind'], tuple(w['points'])
        if key not in fulfilled:
            pending.append(w)
        else:
            states.update(fulfilled[key])
    if pending:
        why.append('按同一检查和点序补齐含 max 的全区间三维规则')
    if not out['sufficient']:
        why.append('未达到计划采样密度')
    if index is None:
        status = 'planned'
    elif 'revise' in states:
        status = 'revise'
    elif pending or why or states != {'met'}:
        status = 'unverified'
    else:
        status = 'met'
    out['continuity'] = dict(scope=out['scope'], status=status, pending=pending, reasons=why)
