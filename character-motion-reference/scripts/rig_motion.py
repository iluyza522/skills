"""Kinematic proxy in metres. X forward, Y up, Z right. No dynamics or collision solver."""
import math
import sys
from bisect import bisect_right


LENGTHS = dict(shoulderWidth=.365, hipWidth=.19, spine=.48, neck=.065, head=.105,
               upperArm=.307, forearm=.259, hand=.076, thigh=.42, shin=.415, ankle=.078, foot=.24)
MAX_FRAMES = 36_000


def _add(a, b, scale=1):
    return [x + y * scale for x, y in zip(a, b)]


def _unit(v, label):
    n = math.hypot(*v)
    if not math.isfinite(n) or n < 1e-8:
        raise ValueError(f'{label} 方向退化，请调整控制点')
    return [x / n for x in v]


def _axis(yaw, pitch=0):
    a, b = math.radians(yaw), math.radians(pitch)
    return [math.cos(a) * math.cos(b), math.sin(b), math.sin(a) * math.cos(b)]


def _rotate(a, b, deg):
    t = math.radians(deg)
    return [x * math.cos(t) + y * math.sin(t) for x, y in zip(a, b)]


def _bend(start, end, pole, a, b, label):
    delta = _add(end, start, -1)
    d = math.hypot(*delta)
    if not abs(a - b) < d < a + b + 1e-10:
        raise ValueError(f'{label} 不可达，距离 {d:.4f}m，骨段 {a:.4f}m 和 {b:.4f}m')
    along = _unit(delta, label)
    projected = sum(x*y for x, y in zip(pole, along))
    normal = _unit(_add(pole, along, -projected), label + '弯向')
    u = (a*a - b*b + d*d) / (2*d)
    return _add(_add(start, along, u), normal, math.sqrt(max(0, a*a - u*u)))


def _finite(x):
    return type(x) in (float, int) and -sys.float_info.max <= x <= sys.float_info.max


def _curve(knots, name, n, moving_start=False, moving_end=False):
    """Shape-preserving cubic Hermite interpolation. Angles are unwrapped degrees."""
    if not knots:
        raise ValueError(f'缺少 {name} 控制点')
    times, values = zip(*knots)
    values = [[x] if n == 1 else x for x in values]
    if not all(isinstance(v, list) and len(v) == n and all(map(_finite, v)) for v in values):
        raise ValueError(f'{name} 需要 {n} 个有限数值')
    spans = [b - a for a, b in zip(times, times[1:])]
    rates = [[(v-u)/dt for u, v in zip(a,b)] for a,b,dt in zip(values, values[1:], spans)]
    # Ease into held endpoints. The guard continues moving across the draw / free swing boundary.
    slopes = [rates[0] if moving_start and rates else [0]*n]
    for i in range(1, len(rates)):
        s, t = spans[i-1:i+1]
        slopes.append([3*(s+t)/((2*t+s)/u+(t+2*s)/v) if u*v > 0 else 0
                       for u,v in zip(rates[i-1], rates[i])])
    slopes.append(rates[-1] if moving_end and rates else [0]*n)

    def sample(f):
        i = bisect_right(times, f) - 1
        if i < 0 or i == len(times)-1 or times[i] == f:
            out = list(values[max(i, 0)])
        else:
            dt = spans[i]
            t = (f - times[i]) / dt
            s = 1 - t
            out = [a*s*s*(1+2*t) + b*t*t*(1+2*s) + dt*s*t*(s*u-t*v)
                   for a,b,u,v in zip(values[i], values[i+1], slopes[i], slopes[i+1])]
        return out[0] if n == 1 else out
    return sample


def _controls(keys, sword):
    """In the blade's captive phase the sheath determines blade direction and guard."""
    controls = {}
    def field(name, n=3, default=None, initial=None):
        knots = [(k['f'], k[name]) for k in keys if name in k]
        if initial:
            if knots and knots[0][0] <= initial[0]:
                raise ValueError(f'{name} 仅在离鞘后指定')
            knots.insert(0, initial)
        if not knots and default is not None:
            knots.append((0, default))
        controls[name] = _curve(knots, name, n, moving_start=initial is not None and name == 'guard',
                                moving_end=name == 'draw')

    field('pelvis')
    field('torso', 3, [0, 0, 0])
    field('look', 2, [0, 0])
    field('hipYaw', 1, 0)
    for side, sign in [('R', 1), ('L', -1)]:
        field('foot'+side)
        field('footAngle'+side, 2, [0, 0])
        field('elbow'+side, 3, [-.7, -.9, sign*.6])
        for joint in ('knee', 'hand'):
            if any(joint+side in k for k in keys):
                field(joint+side)
        if 'grip'+side in sword and 'cuff'+side in sword:
            raise ValueError(f'{side} 侧不能同时握柄和控鞘')
        if 'grip'+side not in sword and 'cuff'+side not in sword:
            field('palm'+side)
    if sword:
        allowed = {'blade', 'handle', 'gripR', 'gripL', 'scabbard', 'cuffR', 'cuffL', 'clear'}
        if (sword.keys() - allowed or not {'blade','handle'} <= sword.keys() or
                any(not _finite(v) or v <= 0 for k,v in sword.items() if k != 'clear')):
            raise ValueError('sword 需正数 blade、handle 及有效的长度和握点')
        for grip, length in [('grip','handle'), ('cuff','scabbard')]:
            if grip+'R' in sword and sword[grip+'R'] == sword.get(grip+'L'):
                raise ValueError(f'双手的 {grip} 握点不能重合')
            for side in 'RL':
                if grip+side in sword and sword[grip+side] >= sword.get(length, 0):
                    raise ValueError(f'{grip+side} 须在 {length} 内')
        if 'scabbard' in sword:
            field('mouth')
            field('sheath', 2)
        field('roll', 1, 0)
        guard = axis = None
        if 'clear' in sword:
            f = sword['clear']
            if (type(f) is not int or not any(k['f'] == f and 'draw' in k for k in keys)
                    or sword.get('scabbard', 0) < sword['blade'] or any(k['f'] > f and 'draw' in k for k in keys)):
                raise ValueError('离鞘帧 clear 需有 draw 控制点，鞘长须能容纳刀身')
            field('draw', 1)
            d = controls['draw'](f)
            axis = (f, controls['sheath'](f))
            guard = (f, _add(controls['mouth'](f), _axis(*axis[1]), -d))
        field('axis', 2, initial=axis)
        field('guard', initial=guard)
    unused = set().union(*(k.keys() for k in keys)) - controls.keys() - {'f'}
    if unused:
        raise ValueError('未知或与约束冲突的控制点 ' + ', '.join(sorted(unused)))
    return controls


def _weapon(p, c, sword, f):
    if 'scabbard' in sword:
        sheath = _axis(*c['sheath'])
        p['scabbardMouth'] = c['mouth']
        p['scabbardEnd'] = _add(c['mouth'], sheath, sword['scabbard'])
    if f <= sword.get('clear', -1):
        d = c['draw']
        if d < 0 or (d >= sword['blade']) != (f == sword['clear']):
            raise ValueError(f'F{f} 出鞘距离与 clear 不一致')
        c['axis'] = c['sheath']
        c['guard'] = _add(c['mouth'], sheath, -d)
    yaw, pitch = c['axis']
    axis = _axis(yaw, pitch)
    p['guard'] = c['guard']
    p['tip'] = _add(p['guard'], axis, sword['blade'])
    p['pommel'] = _add(p['guard'], axis, -sword['handle'])
    p['edge'] = _rotate(_axis(yaw, pitch+90), _axis(yaw+90), c['roll'])
    for side in 'RL':
        if 'grip'+side in sword:
            c['palm'+side] = _add(p['guard'], axis, -sword['grip'+side])
        if 'cuff'+side in sword:
            c['palm'+side] = _add(c['mouth'], sheath, sword['cuff'+side])


def _pose(f, c, r, sword):
    yaw, lean, bank = c['torso']
    vertical, lateral = _axis(yaw, 90-lean), _axis(yaw+90)
    up, right = _rotate(vertical, lateral, bank), _rotate(lateral, vertical, -bank)
    p = dict(pelvis=c['pelvis'])
    p['chest'] = _add(p['pelvis'], up, r['spine'])
    p['neck'] = _add(p['chest'], up, r['neck'])
    az, el = c['look']
    p['head'] = _add(p['neck'], _axis(az, 90+el), r['head'])
    p['nose'] = _add(p['head'], _axis(az, el), .95*r['head'])
    if sword:
        _weapon(p, c, sword, f)
    for side, sign in [('R', 1), ('L', -1)]:
        label = f'F{f} {side}'
        hip = p['hip'+side] = _add(p['pelvis'], _axis(c['hipYaw']+90), sign*r['hipWidth']/2)
        sole = c['foot'+side]
        facing, pitch = c['footAngle'+side]
        if sole[1] < -1e-9 or abs(pitch) >= 90:
            raise ValueError(label+' 脚底低于地面或翻转')
        # Pivot about the heel or toe without translating the planted end.
        foot = _axis(facing, pitch)
        pivot = (-.28 if pitch >= 0 else .72) * r['foot']
        base = _add(_add(sole, _axis(facing), pivot), foot, -pivot)
        p['toe'+side] = _add(base, foot, .72*r['foot'])
        p['heel'+side] = _add(base, foot, -.28*r['foot'])
        ankle = p['ankle'+side] = _add(base, _axis(facing, pitch+90), r['ankle'])
        knee = c.get('knee'+side, _axis(facing))
        p['knee'+side] = _bend(hip, ankle, knee, r['thigh'], r['shin'], label+' 膝')
        shoulder = p['shoulder'+side] = _add(p['chest'], right, sign*r['shoulderWidth']/2)
        palm = p['palm'+side] = c['palm'+side]
        # Default to a straight wrist. An explicit hand vector overrides the palm axis.
        hand = c.get('hand'+side)
        if hand is not None:
            end = _add(palm, _unit(hand, label+' 手'), -r['hand'])
            lower = r['forearm']
        else:
            end, lower = palm, r['forearm'] + r['hand']
        elbow = p['elbow'+side] = _bend(shoulder, end, c['elbow'+side], r['upperArm'], lower, label+' 肘')
        p['wrist'+side] = _add(elbow, _unit(_add(end, elbow, -1), label+' 前臂'), r['forearm'])
    return p


def simulate(spec):
    """Solve at every integer frame, retaining absolute frame numbers and world positions."""
    if not isinstance(spec, dict) or not _finite(spec.get('fps')) or spec['fps'] <= 0:
        raise ValueError('需要正帧率 fps')
    keys, rig, sword = spec.get('keys'), spec.get('rig', {}), spec.get('sword', {})
    if (not isinstance(keys, list) or len(keys) < 2
            or any(not isinstance(k, dict) or type(k.get('f')) is not int or not 0 <= k['f'] < 2**53 for k in keys)
            or any(b['f'] <= a['f'] for a,b in zip(keys, keys[1:]))):
        raise ValueError('keys 需要至少两个按非负整数帧 f 递增的控制姿势')
    # The solver, JSON snapshots and viewer each allocate a full clip in memory.
    if keys[-1]['f'] - keys[0]['f'] >= MAX_FRAMES:
        raise ValueError(f'本地人偶单次最多模拟 {MAX_FRAMES} 帧，请按动作分段并保留衔接')
    if not isinstance(rig, dict) or rig.keys() - LENGTHS.keys() or any(not _finite(x) or x <= 0 for x in rig.values()):
        raise ValueError('rig 需要有效的米制正数骨长')
    if 'sword' in spec and (not isinstance(sword, dict) or not sword):
        raise ValueError('sword 应为非空对象，徒手动作请省略')
    curves = _controls(keys, sword)
    r = dict(LENGTHS, **rig)
    return [dict(f=f, p=_pose(f, {k: curve(f) for k,curve in curves.items()}, r, sword))
            for f in range(keys[0]['f'], keys[-1]['f']+1)]
