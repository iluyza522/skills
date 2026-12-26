"""Finite differences and shortest rotations over a single sampled interval."""
import math
from fractions import Fraction


WIDTH = {'speed': 2, 'acceleration': 3, 'jerk': 4, 'turn_rate': 3,
         'axis_rate': 2, 'axis_acceleration': 3, 'twist_rate': 2}
_DEGENERATE_SINE = 1e-9


def units(kind, unit):
    if kind in ('distance', 'offset', 'drift'):
        return unit
    base = unit if kind in ('speed', 'acceleration', 'jerk', 'rate') else 'deg'
    power = {'acceleration': '^2', 'axis_acceleration': '^2', 'jerk': '^3'}.get(kind, '')
    return base + '/s' + power


def _relative(a, b):
    # Preserve the supplied decimal differences through higher derivatives.
    return tuple(Fraction(str(x)) - Fraction(str(y)) for x, y in zip(a, b))


def _unit(v, reason, minimum=0):
    # Identical directions of different lengths must stay identical even
    # with a zero angular tolerance. Scale before rounding rational inputs.
    scale = max(map(abs, v))
    if not scale:
        raise ValueError(reason)
    ratios = tuple(float(x / scale) for x in v)
    norm = math.hypot(*ratios)
    if minimum is not None:
        length = float(scale) * norm
        if not 0 < length < math.inf:
            raise ArithmeticError
        if length < minimum and not math.isclose(length, minimum, rel_tol=1e-12):
            raise ValueError(reason)
    return tuple(x / norm for x in ratios) + (0.,) * (3 - len(v))


def _dot(a, b):
    return math.fsum(x * y for x, y in zip(a, b))


def _cross(a, b):
    x, y, z = a
    u, v, w = b
    return y*w - z*v, z*u - x*w, x*v - y*u


def _project(axis, direction, limit=0):
    # Crossing rotates both planar projections by 90 degrees, preserving
    # their angle. Cross before rounding to discard axial motion exactly.
    p = _cross(axis, direction)
    denom = sum(x*x for x in axis) * sum(x*x for x in direction)
    ratio = math.sqrt(sum(x*x for x in p) / denom) if denom else 0
    if ratio <= _DEGENERATE_SINE:
        raise ValueError('方向接近法线或侧向点接近轴线，投影退化')
    if ratio < limit and not math.isclose(ratio, limit, rel_tol=1e-12):
        raise ValueError('投影比例低于 min_projection')
    return _unit(p, '投影退化', minimum=None)


def _angle(a, b, unique=False):
    sine, cosine = math.hypot(*_cross(a, b)), _dot(a, b)
    if unique and cosine < 0 and sine <= _DEGENERATE_SINE:
        raise ValueError('接近反向，无法唯一确定旋转方向')
    return math.degrees(math.atan2(sine, cosine))


def _linear(rule, times, positions):
    # k! times each kth divided difference, valid on uneven subframes.
    for k in range(1, len(times)):
        positions = [tuple((y - x) * k / (times[i+k] - times[i]) for x, y in zip(a, b))
                     for i, (a, b) in enumerate(zip(positions, positions[1:]))]
        if rule['kind'] == 'turn_rate':
            directions = [_unit(v, '相对速度为零或低于 min_speed', rule.get('min_speed', 0))
                          for v in positions]
            return _angle(*directions) / float((times[2] - times[0]) / 2)
    return math.hypot(*positions[0])


def _omega(a, b, dt):
    rate = _angle(a, b, unique=True) / dt
    if rate == 0:
        return 0., 0., 0.
    return tuple(rate * x for x in _unit(_cross(a, b), '转轴无法确定'))


def _twist(axes, sides):
    # Transport the first side vector by the shortest swing (Rodrigues),
    # then measure only the residual angle around the second axis.
    a, b = axes
    p, q = sides
    if _angle(a, b, unique=True):
        cross = _cross(a, b)
        n = _unit(cross, '转轴无法确定')
        sine, cosine = math.hypot(*cross), _dot(a, b)
        parallel = _dot(n, p) * (1 - cosine)
        p = tuple(x*cosine + y*sine + z*parallel
                  for x, y, z in zip(p, _cross(n, p), n))
    return _angle(p, q, unique=True)


def _angular(rule, times, points):
    raw = [_relative(p[1], p[0]) for p in points]
    axes = [_unit(v, '轴的两端重合或长度无法确定') for v in raw]
    gaps = [float(y - x) for x, y in zip(times, times[1:])]
    if rule['kind'] == 'axis_acceleration':
        u, v = [_omega(a, b, dt) for a, b, dt in zip(axes, axes[1:], gaps)]
        return math.dist(u, v) / float((times[2] - times[0]) / 2)
    if rule['kind'] == 'twist_rate':
        sides = [_project(v, _relative(c, a)) for v, (a, _, c) in zip(raw, points)]
        return _twist(axes, sides) / gaps[0]
    if 'normal' in rule:
        n = tuple(Fraction(str(x)) for x in rule['normal'])
        axes = [_project(n, v, rule.get('min_projection', 0)) for v in raw]
    return _angle(*axes) / gaps[0]


def measure(rule, frames, points, fps):
    """Return a scalar or a reason for missing evidence in a validated window."""
    try:
        hz = Fraction(str(fps))
        times = [Fraction(str(f)) / hz for f in frames]
        if any(not 0 < float(y - x) < math.inf for x, y in zip(times, times[1:])):
            return None, '采样间隔超出数值范围'
        if rule['kind'] in ('speed', 'acceleration', 'jerk', 'turn_rate'):
            value = _linear(rule, times, [_relative(a, b) for a, b in points])
        else:
            value = _angular(rule, times, points)
        if math.isfinite(value):
            return value, None
    except ValueError as error:
        return None, str(error)
    except ArithmeticError:
        pass
    return None, '测量值超出数值范围'
