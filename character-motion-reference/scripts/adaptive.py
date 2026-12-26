"""Size pose work, views and verification independently from event-local evidence."""
import math
import sys
from bisect import bisect_left, bisect_right
from decimal import Decimal

if __package__:
    from . import continuity, probe_motion, sampling
else:
    import continuity
    import probe_motion
    import sampling


# Creative choices, not anatomy or engineering limits. See adaptive.md.
CHANGES = dict(contact='接触', release='分离', handoff='交接', support='换支撑',
               impact='冲击', reverse='反向', extreme='极值', beat='表演转折', stop='制动')
MOTION = dict(hold='静持', arc='绕行', fast='快速', tight='窄间隙', moving='移动参照',
              coupled='联动', hidden='遮挡', fine='细部', uncertain='待试摆')
CONTACT = {'contact', 'release', 'support', 'handoff', 'impact'}


def tags(row, key, allowed):
    seq = row.get(key, [])
    if (not isinstance(seq, list) or any(not isinstance(s, str) or s not in allowed for s in seq)
            or len(seq) != len(set(seq))):
        raise ValueError(f"{row.get('id')}: {key} 需要不重复的标记，可选 {', '.join(allowed)}")
    return set(seq)


def default_gap(cues, fps):
    seconds = .5 if 'hold' in cues else .1 if 'fast' in cues else .2
    return max(1, round(seconds*fps))


def classify(spec, info):
    source = spec['events']
    m = spec.get('motion', {})
    loop = m.get('loop', False)
    fps = m.get('fps', 60)
    if 'fps' not in m and any('f' in e for e in source):
        raise ValueError('已给帧号，需要 motion.fps 和所有事件的 f')
    anchors = {anchor:i for i,anchor in enumerate(m.get('anchors', []))}
    boundaries = {sp[k] for sp in m.get('spans', []) for k in ('from','through')}
    single = {c['from'].strip() for c in m.get('checks', [])
              if c['from'].strip()==c['through'].strip() and not c.get('next_cycle')}
    # A constraint over every listed pose does not necessarily cross the seam.
    indices = {row['id']:i for i,row in enumerate(source)}
    active = set()
    for span in [*m.get('spans', []), *m.get('checks', [])]:
        a, b = indices[span['from'].strip()], indices[span['through'].strip()]
        active.update(j % len(source) for j in range(a, b+len(source) if b<a or span.get('next_cycle') else b))
    rows = []
    for i, (raw, event) in enumerate(zip(source, info['events'])):
        changes = tags(raw, 'changes', CHANGES)
        path = tags(raw, 'incoming', MOTION)
        if not i and not loop and path:
            raise ValueError('非循环动作首拍没有 incoming 区间')
        if 'hold' in path and (len(path)>1 or changes):
            raise ValueError('hold 只用于整段静止，变化处请另列事件')
        t = event.get('f', 0 if not i else rows[-1]['f'] + default_gap(path, fps))
        anchor = raw['id'] in anchors
        why = [v for k,v in CHANGES.items() if k in changes]
        if anchor:
            why.append('决定性姿势')
        if raw['id'] in boundaries:
            why.append('约束边界')
        if raw['id'] in single:
            why.append('独立检查时刻')
        if not i or (not loop and i == len(source)-1):
            why.append('起势' if not i else '收势')
        if i and 'hold' in path and raw['id'] not in single and not anchor:
            role, why = 'hold', ['延续上一姿势，锁定停留时长']
        elif why:
            role = 'key'
        else:
            role, why = 'breakdown', ['衔接已有事件']
        rows.append(dict(f=t, role=role, why=why, key=event['key'], name=event['name'],
                         changes=changes, cues=path, anchor=anchor, rank=anchors.get(raw['id']),
                         constrained=i in active, point=raw['id'] in single,
                         raw=raw, event=event))
    return rows


def spans_for(rows, loop, fps, period):
    spans = []
    for i, left in enumerate(rows):
        if i == len(rows)-1 and not loop:
            break
        right = rows[(i+1) % len(rows)]
        start, end = left['f'], right['f']
        wrap = i == len(rows)-1
        if wrap:
            end = (float(Decimal(str(end)) + Decimal(str(period))) if period
                   else start+default_gap(right['cues'], fps))
        if not start < end <= sys.float_info.max:
            raise ValueError('请检查时间精度和周期')
        spans.append(dict(start=start, end=end, wrap=wrap))
    return spans


def resolve_notes(spec, events, checks):
    """Expand only low-risk shorthand, before anchoring or filtering any view."""
    rows = classify(spec, {'events':events})
    by_name = {c['name']:c for c in checks}
    for i, r in enumerate(rows):
        e = r['event']
        if e.get('held_from') and (r['role'] != 'hold' or 'drive' in r['raw'] or e['rules']):
            raise ValueError(f"{r['key']}: 决定性姿势、单拍检查或受约束事件须显式写 pose、drive 和 staging")
        if set(e.get('staging', {})) != {'avoid'}:
            continue
        names = e.get('checks', [])
        if not names:
            raise ValueError(f"{r['key']}: 简写需要 motion.checks 覆盖本拍")
        if e.get('held_from'):
            previous = events[i-1]
            inherited = previous.get('staging')
            if not inherited:
                raise ValueError(f"{r['key']}: 上拍缺少可继承的摆法")
            e['staging'].update(basis=inherited['basis'], show=inherited['show'],
                                build='保持上一拍的最终姿势与控制值，不重放来程')
            continue
        # Explicit [] means smooth travel, not an absent path assessment.
        previous, following = rows[i-1], rows[(i+1) % len(rows)]
        if (r['role']=='breakdown' and r['cues'] <= {'arc'} and not e['rules']
                and 'views' not in r['raw'] and (previous['changes'] | following['changes']).isdisjoint(CONTACT)
                and following['cues'] <= {'arc','hold'}):
            bases = dict.fromkeys(by_name[n]['basis'] for n in names)
            e['staging'].update(basis='、'.join(bases), show=e['pose'], build=e['drive'])
            continue
        raise ValueError(f"{r['key']}: 关键、受约束或复杂事件须写完整 staging (basis, show, build, avoid)")


def rate(cues, changes, constrained):
    if 'hold' in cues:
        return 4, 1
    level = 1
    if constrained or cues or changes:
        level = 2
    if cues & {'tight','fast','moving','fine'} or changes & CONTACT:
        level = 3
    if changes & {'impact','handoff'} or ('fast' in cues and
            (cues & {'tight','coupled','moving','fine'} or changes & CONTACT)):
        level = 4
    if 'fast' in cues and 'impact' in changes:
        level = 5
    return 60 * 2**(level-1), level


def add_poses(seg, cues, changes, measured):
    # Segment timing determines available display frames, not the amount of art.
    a, b = seg['start'], seg['end']
    reasons = [MOTION[k] for k in MOTION if k in cues]
    pins = sorted(set(measured['pins']))
    result = [dict(f=t, why=['实测路径偏离直线插值']) for t in pins]
    if 'hold' in cues:
        return result
    complexity = len(cues & {'arc','tight','coupled','moving','uncertain'})
    complexity += int(bool(changes & {'handoff','impact','support','reverse'}))
    # Space a few blocking poses into the largest open gaps. Exact subframe
    # observations are preserved, never rounded to a nearby display frame.
    n = min(3, complexity)
    if not n:
        return result
    why = reasons + [CHANGES[k] for k in CHANGES if k in changes]
    while len(pins) < n:
        choices = []
        for u, v in zip([a]+pins, pins+[b]):
            if math.floor(u)+1 >= v:
                continue
            t = max(math.floor(u)+1, min(math.ceil(v)-1, round(u+(v-u)/2)))
            choices.append((min(t-u,v-t),t))
        if not choices:
            break
        _, t = max(choices)
        pins.append(t)
        pins.sort()
        result.append(dict(f=t, why=why))
    return sorted(result, key=lambda r:r['f'])


def bands_for(seg, left, right, measured, poses, fps):
    """Separate the brief change of contact from the slower approach."""
    sa, sb = seg['start'], seg['end']
    cues = right['cues']
    a, b = left['event'], right['event']
    constrained = left['constrained'] or left['point'] or right['point']
    incoming, outgoing = left['changes'], right['changes']
    cuts = {sa, sb}
    window = fps*.075
    if 'hold' not in cues and sb-sa > 2*window:
        if incoming & CONTACT:
            cuts.add(sa+window)
        if outgoing & CONTACT:
            cuts.add(sb-window)
    bounds = sorted(cuts)
    for u, v in zip(bounds,bounds[1:]):
        local = set()
        if u == sa:
            local.update(incoming)
        if v == sb:
            local.update(outgoing)
        if 'hold' in cues:
            local.clear()
        hz, priority = rate(cues, local, constrained)
        why = [MOTION[k] for k in MOTION if k in cues]
        why += [CHANGES[k] for k in CHANGES if k in local]
        if left.get('floor', 0) > hz:
            hz = math.ceil(left['floor'])
            priority = max(4,priority)
            why.append('全程轨迹所需采样率')
        if measured['hz']>hz:
            hz = math.ceil(measured['hz'])
            priority = max(4,priority)
            why.append('相对速度与允许步长')
        if not why:
            why.append('持续约束' if constrained else '常规运动')
        yield dict(start=u,end=v,hz=hz,priority=priority,why=why,
                   pins=[p['f'] for p in poses if u < p['f'] < v], wrap=seg['wrap'],
                   source=a['key'], target=b['key'])


def timing(spec, rows, samples, limit, ceiling):
    if limit is not None and (type(limit) is not int or limit < 1):
        raise ValueError('max-samples 必须为正整数')
    if ceiling is not None and (type(ceiling) not in (int,float) or not 0<ceiling<=sys.float_info.max):
        raise ValueError('max-hz 必须为有限正数')
    m = spec.get('motion', {})
    loop = m.get('loop', False)
    estimated = 'fps' not in m or (loop and 'cycle_frames' not in m)
    fps = m.get('fps', 60)
    spans = spans_for(rows, loop, fps, m.get('cycle_frames'))
    warnings = []
    if estimated and spans:
        warnings.append('未指定完整时序，帧号和检测量为试算，定时后需重排')
    if spans and not any('changes' in r['raw'] or 'incoming' in r['raw'] for r in rows):
        warnings.append('仅依据事件与现有约束试算。需从创作意图补推变化、路径与遮挡后复排')
    if not spans and (samples is not None or 'probes' in m):
        raise ValueError('单帧无法推断实测运动，需另一个时刻或改用姿势检查')
    if samples is not None:
        if estimated:
            raise ValueError('接入实测数据前需明确帧率、各拍帧号和循环周期')
        stats = probe_motion.analyse(samples, m.get('probes'), spans, fps)
    else:
        stats = [dict(hz=0, pins=[], warnings=[]) for _ in spans]
        if 'probes' in m:
            probe_motion.analyse([], m['probes'], spans, fps)
            warnings.append('未输入实测轨迹，本轮只按设计规划')
    events = [dict(f=r['f'], role=r['role'], key=r['key'], name=r['name'], why=r['why']) for r in rows]
    breakdowns, segments = [], []
    for i,(seg, measured) in enumerate(zip(spans,stats)):
        left, right = rows[i], rows[(i+1)%len(rows)]
        warnings.extend(f"{left['name']}至{right['name']} · {x}" for x in measured['warnings'])
        if 'hold' in right['cues'] and (measured['pins'] or measured['hz']):
            warnings.append(f"{right['name']} 静持段有实测相对运动，请检查漂移或修订静持标记")
        # A derivative of order k needs k separate time intervals, even
        # on a subframe action. The schedule still obeys external caps.
        if left.get('intervals'):
            hz = fps * left['intervals'] / (seg['end']-seg['start'])
            left['floor'] = max(hz, left.get('floor', 0))
        poses = add_poses(seg, right['cues'], left['changes'] | right['changes'], measured)
        breakdowns.extend(dict(p, role='breakdown',source=left['key'],target=right['key']) for p in poses)
        segments.extend(bands_for(seg, left, right, measured, poses, fps))
    if segments:
        # A measured seam is a new instant. Never substitute the opening pose
        # for the independently observed end of a cycle with root travel.
        check = sampling.schedule(segments,fps,False,limit,ceiling)
        for band, seg in zip(check['bands'],segments):
            band.update({k:seg[k] for k in ('why','source','target','wrap','priority')})
        if loop:
            check['seam_frame'] = spans[-1]['end']
    else:
        check = dict(count=1, minimum=1, required=1, sufficient=True,frames=[rows[0]['f']],bands=[],warnings=[])
    return dict(fps=fps, loop=loop, estimated=estimated, events=events,
                keyframes=[e for e in events if e['role']=='key'],
                breakdowns=sorted([e for e in events if e['role']=='breakdown']+breakdowns,key=lambda p:p['f']),
                holds=[e for e in events if e['role']=='hold'], detection=check,
                feedback=samples is not None, warnings=warnings)


def references(spec, rows, preview):
    """Choose useful views. Explicit view sequences are retained in a full plan."""
    shots, groups = [], []
    candidates = [r for r in rows if r['role'] != 'hold']
    needed = {r['key'] for r in candidates}
    if preview:
        core = min((r for r in candidates if r['anchor']),key=lambda r:r['rank'],
                   default=max(candidates, key=lambda r: (
                       bool(r['changes'] & {'impact', 'handoff'}),
                       bool(r['changes'] & CONTACT),
                       len(r['changes']) + len(r['cues']),
                       -abs(r['f'] - candidates[len(candidates)//2]['f']))))
        i = candidates.index(core)
        if spec.get('motion',{}).get('loop'):
            needed = {candidates[j % len(candidates)]['key'] for j in (i-1,i,i+1)}
        else:
            start = min(max(i-1, 0),max(0,len(candidates)-3))
            needed = {r['key'] for r in candidates[start:start+3]}
    for i, r in enumerate(rows):
        e, changes, cues = r['event'], r['changes'], r['cues']
        fixed = 'views' in spec or 'views' in r['raw']
        primary = r['role']=='key'
        contact = bool(changes & CONTACT)
        detail = 'fine' in cues or 'handoff' in changes
        depth = contact or bool(cues & {'tight','hidden','moving','coupled'})
        useful = primary or detail or depth or 'arc' in cues or 'uncertain' in cues
        count = int(useful) + int(depth or detail) + int(detail and depth or 'hidden' in cues)
        views = e['views']
        if fixed:
            # An action-wide angle list doesn't turn a time hold into a new
            # picture. An explicit view on this very event can still request one.
            count = 0 if r['role']=='hold' and 'views' not in r['raw'] else len(views)
        else:
            extra = 'HPLFB' if spec.get('lead')=='left' else 'HQRFB'
            views = ''.join(dict.fromkeys(views+extra))[:max(count,len(views))]
        if preview:
            count = int(e['key'] in needed)
        e['views'] = views
        group = []
        for j, cam in enumerate(views):
            code = e['key']+'-'+cam
            close = detail and j==count-1 and j>0 and not fixed
            if close and group:
                groups.append(group)
                group = []
            group.append(code)
            if j>=count:
                continue
            if fixed and not preview:
                why = '指定视角'
            elif close:
                why = '细部接触'
            elif j:
                why = '解除遮挡' if 'hidden' in cues else '复核纵深与支点'
            elif primary:
                why = '关键姿势'
            else:
                why = '过渡轮廓'
            # Keep the main shot of a transition before its supplementary
            # cameras or close-up. Explicit --ids can still isolate any view.
            weight = (90 + 1/(1+r['rank']) if r['anchor'] else
                      82 if changes & {'impact','handoff'} else 78 if contact else
                      70 if primary else 69)
            if not j and (i==0 or i==len(rows)-1):
                weight=max(weight,74)
            if j:
                weight = 68 if close else 60 if j==1 else 40
            shots.append(dict(id=code, reason=why, priority=weight))
        if group:
            groups.append(group)
    return shots, groups


def check_windows(info, rows, schedule):
    """Map each planned check to inclusive time ranges even if no art is being made."""
    by_id = {r['raw']['id']:r['f'] for r in rows}
    times = schedule['frames']
    result = []
    for check in info.get('motion', {}).get('checks', []):
        a, b = by_id[check['from']], by_id[check['through']]
        wrap = b < a or check.get('next_cycle',False)
        if wrap:
            # At the seam the next cycle's opening instant has already been counted.
            count = len(times)-bisect_left(times,a) + max(0,bisect_right(times,b)-1)
            b = float(Decimal(str(schedule['seam_frame'])) +
                      (Decimal(str(b))-Decimal(str(rows[0]['f']))))
        else:
            count = bisect_right(times,b)-bisect_left(times,a)
        result.append(dict(check, start=a,end=b,wrap=wrap,samples=count))
    return result


def allocate(spec, info, opts):
    rows = classify(spec, info)
    derive = ('continuity' in spec.get('motion', {}) or getattr(opts, 'continuity', False)
              or getattr(opts, 'require_continuity', False))
    flow = continuity.plan(spec, rows) if derive else None
    if flow and flow['status'] == 'proposed' and getattr(opts, 'require_continuity', False):
        raise ValueError('正式动作请先在 motion.continuity 规划来势、路径、制动和去向')
    if flow and flow['gaps'] and getattr(opts, 'require_continuity', False):
        raise ValueError(f"motion.checks 缺少跨拍检查 {flow['gaps']}")
    samples = getattr(opts,'samples',None)
    if samples is not None:
        import json
        from pathlib import Path
        samples = json.loads(Path(samples).read_text(encoding='utf-8-sig'))
        if not isinstance(samples,list):
            raise ValueError('实测轨迹需要帧数组')
    result = timing(spec, rows, samples, getattr(opts,'max_samples',None),
                    getattr(opts,'max_hz',None))
    if flow:
        result['continuity'] = flow
    shots, groups = references(spec, rows, opts.mode=='preview')
    result.update(id=spec['id'],name=spec['name'],status='planned',references=shots,
                  checks=check_windows(info,rows,result['detection']))
    return result,groups


def select(groups, plans, opted, done, layouts, max_views=None, max_images=None):
    """Limit ALL adaptive jobs together, charging only new sheets to max_images."""
    for value in (max_views,max_images):
        if value is not None and (type(value) is not int or value<0):
            raise ValueError('图数上限应为非负整数')
    scores = {}
    for p in plans:
        for shot in p['references']:
            scores[shot['id']] = shot['priority']
    reserved = set(layouts)
    ids = {v:i for i,g in enumerate(groups) for v in g}
    # Preserve the base atlas and explicitly requested revisions, or explain a conflict.
    codes = {'X-'+p['id'] for p in plans}
    reserved.update(k for k in ids if k.rsplit('-',2)[0] not in codes)
    if opted:
        reserved = set(opted)
    taken = {ids[k] for k in reserved - done if k in ids}
    if ((max_views is not None and len(reserved) > max_views) or
            (max_images is not None and len(taken) > max_images)):
        raise ValueError('指定编号或固定基础图集超出预算，请先按交付范围区分图数和视图数')
    selected = set(reserved)
    if not opted:
        for v in sorted(scores, key=lambda k:-scores[k]):
            if max_views is not None and len(selected)>=max_views:
                break
            if v not in done:
                if max_images is not None and len(taken)>=max_images and ids[v] not in taken:
                    continue
                taken.add(ids[v])
            selected.add(v)
    for p in plans:
        prefix='X-'+p['id']
        possible = [v for v in ids if v.rsplit('-',2)[0]==prefix]
        chosen = [v for v in possible if v in selected]
        p['selected'] = chosen
        p['reused'] = [v for v in chosen if v in done]
        p['omitted'] = [r['id'] for r in p['references'] if r['id'] not in selected]
        if p['omitted'] and not opted:
            p['warnings'].append(f"按预算暂缓 {len(p['omitted'])} 格，未据此减少动作和检测要求")
        p['counts'] = dict(keyframes=len(p['keyframes']), breakdowns=len(p['breakdowns']),
                           holds=len(p['holds']),recommended_views=len(p['references']),views=len(chosen),
                           images=len({ids[v] for v in chosen if v not in done}),
                           samples=p['detection']['count'])
    return selected

def local_scope(p):
    """Only current work and the transitions into/out of shared held poses."""
    selected = {v.rsplit('-',1)[0] for v in set(p['selected'])-set(p['reused'])}
    if not selected:
        return set(), []
    groups = []
    for event in p['events']:
        if event['role'] != 'hold' or not groups:
            groups.append(set())
        groups[-1].add(event['key'])
    for group in groups:
        if group & selected:
            selected.update(group)
    bands = [b for b in p['detection']['bands'] if
             b['source'] in selected or b['target'] in selected]
    context = selected | {b[k] for b in bands for k in ('source','target')}
    return context, bands


def workflow(result, opts):
    """Choose a work scope after selection and reuse. Keep the full design intact."""
    if opts.ids:
        scope = 'selection'
    elif opts.mode == 'preview':
        scope = 'preview'
    elif not opts.action or opts.include_base:
        scope = 'atlas'
    else:
        scope = 'action'
    local = scope in ('selection','preview')
    focus = []
    for p in result.get('allocations', []):
        # One-shot work reviews the two physical transitions, even at a loop
        # seam. Caps on a full order must never quietly shorten its review.
        detection = p['detection']
        bands = detection['bands']
        if local:
            context, bands = local_scope(p)
            if not context:
                continue
        ranges = []
        for b in bands:
            if ranges and b['start'] == ranges[-1][1]:
                ranges[-1][1] = b['end']
            else:
                ranges.append([b['start'],b['end']])
        if not ranges:
            t = p['events'][0]['f']
            ranges = [[t,t]]
        times = detection['frames']
        count = sum(bisect_right(times,b)-bisect_left(times,a) for a,b in ranges)
        focus.append(dict(id=p['id'],ranges=ranges,samples=count,estimated=p['estimated'],
                          review_limits=bool(p['warnings'] or not detection['sufficient'])))
    steps = []
    planned = [view for group in result['render'] for view in group]
    complex_events = {e['key'] for a in result['actions'] if a.get('requires3D') for e in a['events']}
    simulation = [v for v in planned if v.startswith(('R', 'A', 'S')) or v.rsplit('-', 1)[0] in complex_events]
    if planned == ['M01']:
        steps.append('只出独立人物概念图 M01，展示实图并等待用户明确确认这一版，未确认不分解动作')
    elif planned:
        steps.append('先核对造型。新角色停在独立概念图 M01，用户明确确认后再分解动作。已确认角色沿用原图')
    if result['reused']:
        steps.append('复用已核对项')
    if result['check_existing_inputs']:
        steps.append('核对排版来源')
    if result['actions']:
        flows = [p['continuity'] for p in result.get('allocations', [])
                 if 'continuity' in p and set(p.get('selected', []))-set(p.get('reused', []))]
        if flows:
            if any(f['gaps'] for f in flows):
                steps.append('补齐事件之间的检查空档')
            steps.append('先接上前后动势，再定制动与传力' if local else '先定整段来势、扫迹、制动与去向')
        steps.append('锁定未改部分，核对所选姿势' if scope=='selection' else '先试决定性姿势与相邻动作')
    if simulation:
        steps.append('按选定造型和装备做连续三维模拟，检查支撑、骨骼关节与武器握持，按实际帧号和机位提取姿势图')
    if planned and planned != ['M01']:
        # One canvas can contain several views or a three-pose study.
        if not simulation and (len(planned) > 1 or any(v.startswith('J') for v in planned)):
            steps.append('批量前核对试摆中的骨骼关节、支撑与武器握持。未通过或看不清时先修正复查')
        if simulation:
            steps.append('逐格核实模拟结果。未通过或看不清先修正复查，通过后用人物概念图、对应三维关键帧和该格提示词生图')
        steps.append('检查通过后按范围制作短样' if scope=='preview' else '只制作已获授权且通过适用检查的画面')
        if simulation:
            steps.append('成图对照同机位模拟帧与概念图验收，复查邻拍衔接')
    if focus:
        steps.append('复查所选姿势及前后衔接' if local else '按全招检查区间复核')
    if result['layout_only']:
        steps.append('用合格画面排版')
    return dict(scope=scope, steps=steps, focus=focus, simulationViews=simulation)

