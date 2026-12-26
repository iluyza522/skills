"""Measure selected landmarks at explicit times in a motion.

Usage: python track_check.py design.json [samples.json]
"""
import math
import sys
from decimal import Decimal

if __package__:
    from . import kinematics, pose_check as pose
else:
    sys.dont_write_bytecode = True
    import kinematics
    import pose_check as pose


_WIDTH = {'distance': 1, 'offset': 1, 'drift': 2, 'rate': 2, **kinematics.WIDTH}


def validate(spec):
    if not isinstance(spec, dict):
        raise ValueError('需要动作测量设计对象')
    pose.text(spec, 'name')
    pose.text(spec, 'basis')
    if set(spec) - {'name', 'basis', 'unit', 'frames', 'fps', 'rules'}:
        raise ValueError('动作测量设计含未知字段')
    if spec.get('unit') not in ('m', 'cm', 'mm', 'px'):
        raise ValueError('unit 需要 m、cm、mm 或 px')
    axes = 'xy' if spec['unit'] == 'px' else 'xyz'
    fs = spec.get('frames')
    if (not isinstance(fs, list) or not fs or not all(pose.number(f) for f in fs)
            or any(b <= a for a, b in zip(fs, fs[1:]))):
        raise ValueError('frames 需要按时间严格递增的采样帧')
    if 'fps' in spec and (not pose.number(spec['fps']) or spec['fps'] <= 0):
        raise ValueError('fps 需要正数')
    rules, names = spec.get('rules'), set()
    if not isinstance(rules, list) or not rules:
        raise ValueError('至少需要一条测量规则')
    for rule in rules:
        if not isinstance(rule, dict):
            raise ValueError('每条规则需要独立对象')
        name = pose.text(rule, 'name')
        if name in names:
            raise ValueError(f'规则名称重复 {name}')
        names.add(name)
        kind, keys = rule.get('kind'), rule.get('points')
        if not isinstance(kind, str) or kind not in _WIDTH:
            raise ValueError(f'{name} 的 kind 无效')
        count = 3 if kind == 'twist_rate' else 2
        if (not isinstance(keys, list) or len(keys) != count
                or not all(isinstance(k, str) and k.strip() for k in keys) or len(set(keys)) != count):
            raise ValueError(f'{name} 需要{count}个不同的点名')
        width = _WIDTH[kind]
        if len(fs) < width:
            raise ValueError(f'{name} 至少需要{width}个指定帧')
        if (kind == 'rate' or kind in kinematics.WIDTH) and 'fps' not in spec:
            raise ValueError(f'{name} 需要 fps')
        allowed = {'name', 'kind', 'points', 'min', 'max'}
        signed = kind in ('offset', 'rate')
        if signed:
            allowed.add('axis')
            if rule.get('axis') not in tuple(axes):
                raise ValueError(f'{name} 需要指定 {axes} 中的一条坐标轴')
        if kind in ('axis_acceleration', 'twist_rate') and axes == 'xy':
            raise ValueError(f'{name} 需要三维坐标')
        if kind == 'turn_rate' and 'min_speed' in rule:
            allowed.add('min_speed')
            if not pose.number(rule['min_speed']) or rule['min_speed'] <= 0:
                raise ValueError(f'{name} 的 min_speed 需要正数')
        if kind == 'axis_rate' and 'normal' in rule:
            allowed.update(('normal', 'min_projection'))
            n, limit = rule['normal'], rule.get('min_projection', 0)
            if axes == 'xy' or not pose.vector(n, 3) or abs(math.hypot(*n) - 1) >= 1e-6:
                raise ValueError(f'{name} 的 normal 需要三维坐标下的单位法线')
            if not pose.number(limit) or not 0 <= limit <= 1:
                raise ValueError(f'{name} 的 min_projection 需要在 0 到 1 之间')
        if set(rule) - allowed:
            raise ValueError(f'{name} 有无法识别的参数 {sorted(set(rule) - allowed)}')
        bounds = [rule[k] for k in ('min', 'max') if k in rule]
        if (not bounds or not all(pose.number(v) for v in bounds)
                or bounds[0] > bounds[-1] or (not signed and bounds[0] < 0)):
            raise ValueError(f'{name} 需要有效范围')
    return spec


def measure(rule, frames, by_frame, size, fps):
    kind, keys = rule['kind'], rule['points']
    points, deltas = [], []
    for f in frames:
        if f not in by_frame:
            return None, f'缺少指定帧 {f}'
        coords = by_frame[f]
        reason = pose.missing_points(keys, coords, size)
        if reason:
            return None, f'第 {f} 帧{reason}'
        if kind in kinematics.WIDTH:
            points.append([coords[k] for k in keys])
            continue
        # Subtract the supplied decimal readings before converting to binary.
        # A constant gap such as 0.3-0.2 then 0.4-0.3 must not create motion.
        delta = tuple(float(Decimal(str(a)) - Decimal(str(b)))
                      for a, b in zip(coords[keys[0]], coords[keys[1]]))
        if not all(pose.number(v) for v in delta):
            return None, f'第 {f} 帧相对位置超出数值范围'
        deltas.append(delta)
    if kind in kinematics.WIDTH:
        return kinematics.measure(rule, frames, points, fps)
    if kind == 'distance':
        value = math.hypot(*deltas[0])
    elif kind == 'drift':
        value = math.hypot(*pose.sub(*deltas))
    else:
        axis = 'xyz'.index(rule['axis'])
        value = deltas[-1][axis]
        if kind == 'rate':
            seconds = (frames[1] - frames[0]) / fps
            if not 0 < seconds < math.inf:
                return None, '采样间隔超出数值范围'
            value = (value - deltas[0][axis]) / seconds
    if not pose.number(value):
        return None, '测量值超出数值范围'
    return value, None


def evaluate(spec, samples):
    validate(spec)
    return evaluate_indexed(spec, pose.index_samples(samples))


def requests(spec, active=None):
    """Keep original temporal dependencies even when only a few poses changed."""
    fs = spec['frames']
    for i, f in enumerate(fs):
        for rule in spec['rules']:
            kind = rule['kind']
            width = _WIDTH[kind]
            if i + 1 < width:
                continue
            frames = (fs[0], f) if kind == 'drift' else tuple(fs[i+1-width:i+1])
            if active is None or not active.isdisjoint(frames):
                yield rule, frames


def evaluate_indexed(spec, by_frame, reuse=None, active=None):
    """Evaluate a validated design with the same origins and gaps as a fresh run."""
    size = 2 if spec['unit'] == 'px' else 3
    rows = []
    for rule, frames in requests(spec, active):
        row = dict(f=frames[-1], rule=rule)
        if len(frames) >= 2:
            row['from'] = frames[0]
        if rule['kind'] in kinematics.WIDTH:
            row.update(context=list(frames), unit=kinematics.units(rule['kind'], spec['unit']))
        if reuse is not None:
            known = reuse(rule, frames)
            if known is not None:
                rows.append(known)
                continue
        try:
            value, reason = measure(rule, frames, by_frame, size, spec.get('fps'))
        except OverflowError:
            value, reason = None, '测量值超出数值范围'
        if reason:
            row.update(status='unverified', reason=reason)
        else:
            lo, hi = rule.get('min', -math.inf), rule.get('max', math.inf)
            # A fixed epsilon would change the physical tolerance when switching units.
            met = lo <= value <= hi or any(math.isclose(value, bound, rel_tol=1e-12)
                                           for bound in (lo, hi))
            row.update(status='met' if met else 'revise', value=value)
        rows.append(row)
    if not rows:
        raise ValueError('选定区间内没有可测的关系')
    flags = {r['status'] for r in rows}
    status = next(k for k in ('revise', 'unverified', 'met') if k in flags)
    report = {k: spec[k] for k in ('name', 'basis', 'unit', 'fps') if k in spec}
    return dict(report, status=status, results=rows)


if __name__ == '__main__':
    sys.exit(pose.run_cli(__doc__, validate, evaluate))
