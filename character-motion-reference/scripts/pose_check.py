"""Compare selected landmark relations with a design made before posing.

Usage: python pose_check.py design.json [samples.json]
No samples: validate and show the plan. No image recognition or occlusion test.
Inputs use screen x right, y down, or an orthographic basis in model coordinates.
"""
import argparse
import json
import math
from pathlib import Path
import sys

EPS = 1e-9


def number(x):
    return type(x) in (int, float) and -sys.float_info.max <= x <= sys.float_info.max


def vector(value, n):
    return isinstance(value, list) and len(value) == n and all(number(x) for x in value)


def dot(u, v):
    return sum(x*y for x, y in zip(u, v))


def sub(a, b):
    return tuple(x-y for x, y in zip(a, b))


def text(obj, key):
    value = obj.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'缺少有效的 {key}')
    return value.strip()


def camera_basis(view):
    """The two-angle shorthand shares the player's coordinate system."""
    if not isinstance(view,list):
        return view
    if not vector(view,2) or abs(view[0])>360 or abs(view[1])>90:
        raise ValueError('工作台正交视角需要 [方位角, 俯角]')
    az, el = map(math.radians,view)
    s, c, u, v = math.sin(az), math.cos(az), math.sin(el), math.cos(el)
    return dict(right=[s,0,-c],up=[-c*u,v,-s*u])


def validate(spec):
    if not isinstance(spec, dict):
        raise ValueError('需要姿势设计对象')
    text(spec, 'name')
    text(spec, 'basis')
    fs, camera = spec.get('frames'), camera_basis(spec.get('camera'))
    if (not isinstance(fs, list) or not fs or not all(number(f) for f in fs)
            or any(b <= a for a, b in zip(fs, fs[1:]))):
        raise ValueError('frames 需要指定按时间严格递增的采样帧')
    if camera != 'image':
        if not isinstance(camera, dict) or set(camera) != {'right', 'up'}:
            raise ValueError('camera 需要 image 或正交相机的 right 与 up')
        a, b = camera['right'], camera['up']
        if (not all(vector(v, 3) and abs(math.hypot(*v)-1) < 1e-6 for v in (a,b))
                or abs(dot(a,b)) > 1e-6):
            raise ValueError('相机基向量必须正交且为单位向量')
    rules, names = spec.get('rules'), set()
    if not isinstance(rules, list) or not rules:
        raise ValueError('至少需要一条预定的可见关系')
    for r in rules:
        if not isinstance(r, dict):
            raise ValueError('每条关系需要独立对象')
        name, kind, keys = text(r,'name'), text(r,'kind'), r.get('points')
        if name in names:
            raise ValueError(f'关系名称重复 {name}')
        names.add(name)
        size = {'direction':2, 'projection':2, 'ratio':4, 'cross':4}.get(kind)
        if (not size or not isinstance(keys, list) or len(keys)!=size
                or not all(isinstance(k,str) and k.strip() for k in keys)
                or any(a==b for a,b in zip(keys[::2],keys[1::2]))):
            raise ValueError(f'{name} 的 kind 或 points 无效')
        allowed = {'name','kind','points'}
        if kind == 'direction':
            allowed.update(('toward','max_degrees'))
            vec, limit = r.get('toward'), r.get('max_degrees')
            if (not vector(vec,2) or not EPS < math.hypot(*vec) < math.inf
                    or not number(limit) or not 0 <= limit < 180):
                raise ValueError(f'{name} 需要非零屏幕方向和有效角度容差')
        elif kind == 'cross':
            allowed.add('expected')
            if type(r.get('expected')) is not bool or len(set(keys))!=4:
                raise ValueError(f'{name} 需要四个不同点和布尔值 expected')
        else:
            allowed.update(('min','max'))
            if kind=='projection' and camera=='image':
                raise ValueError('二维坐标无法判断三维投影缩短程度')
            bound = 1 if kind=='projection' else sys.float_info.max
            lo, hi = r.get('min',0),r.get('max',bound)
            if not (('min' in r or 'max' in r) and number(lo) and number(hi) and 0<=lo<=hi<=bound):
                raise ValueError(f'{name} 需要有效范围')
        if set(r)-allowed:
            raise ValueError(f'{name} 有无法识别的参数 {sorted(set(r)-allowed)}')
    return spec


def cross(a,b):
    return a[0]*b[1]-a[1]*b[0]


def has_sword(coords):
    # A lone tip can also be a fingertip, paintbrush or stylus.
    return 'guard' in coords or 'pommel' in coords or ('edge' in coords and 'tip' in coords)


def missing_points(keys, coords, size):
    missing = [k for k in keys if not vector(coords.get(k),size)]
    if size == 3 and 'edge' in keys:
        return 'edge 表示刃向，需使用实际刃口的位置点'
    # In earlier armed player clips wrist names can denote grip centres.
    if size == 3 and has_sword(coords):
        for side in 'LR':
            wrist, palm = 'wrist'+side,'palm'+side
            if wrist in keys and wrist not in missing and (
                    not vector(coords.get(palm),3) or math.dist(coords[wrist],coords[palm])<=EPS):
                return '持剑片段需要独立的腕骨与掌心 ' + side
    if missing:
        return '缺少可信坐标 ' + ', '.join(sorted(set(missing)))
    return None


def relation(rule, coords, camera):
    keys = rule['points']
    size = 2 if camera=='image' else 3
    reason = missing_points(keys, coords, size)
    if reason:
        return None, reason
    raw = [coords[k] for k in keys]
    screen = raw if size==2 else [(dot(p,camera['right']), -dot(p,camera['up'])) for p in raw]
    if not all(math.isfinite(x) for point in screen for x in point):
        return None, '投影数值超出范围'
    kind = rule['kind']
    a,b = screen[:2]
    length = math.dist(a,b)
    if not math.isfinite(length):
        return None, '长度超出范围'
    if kind=='projection':
        space = math.dist(*raw)
        if not EPS < space < math.inf:
            return None, '三维骨段长度无法确定'
        value = min(1.,length/space)
    elif kind=='ratio':
        denom = math.dist(*screen[2:])
        if not EPS < denom < math.inf:
            return None, '参照长度无法确定'
        value = length/denom
    elif kind=='direction':
        if length <= EPS:
            return None, '屏幕端点重合，无法确定方向'
        u, v = sub(b,a),rule['toward']
        u = tuple(x/length for x in u)
        v = tuple(x/math.hypot(*v) for x in v)
        angle = math.degrees(math.atan2(abs(cross(u,v)),dot(u,v)))
        return angle <= rule['max_degrees']+EPS, angle
    else:
        c,d = screen[2:]
        other = math.dist(c,d)
        if min(length,other)<=EPS or not math.isfinite(other):
            return None, '线段退化'
        def side(u,v,w):
            # Signed perpendicular distance in units of the longer segment.
            t = sub(v,u)
            return cross(tuple(x/math.hypot(*t) for x in t),sub(w,u))/max(length,other)
        pairs = [(side(a,b,c),side(a,b,d)),(side(c,d,a),side(c,d,b))]
        if not all(math.isfinite(x) for pair in pairs for x in pair):
            return None, '无法确定交叠关系'
        if any(min(u,v)>EPS or max(u,v)<-EPS for u,v in pairs):
            value = False
        elif any(abs(x)<=EPS for pair in pairs for x in pair):
            return None, '相切、共线或端点接近，需查看原图'
        else:
            value = True
        return value==rule['expected'], value
    if not math.isfinite(value):
        return None, '比值超出范围'
    return rule.get('min',0)-EPS <= value <= rule.get('max',math.inf)+EPS, value


def index_samples(samples, *, armed=False):
    by_frame = {}
    if not isinstance(samples,list):
        raise ValueError('姿势采样应为数组')
    for sample in samples:
        if (not isinstance(sample,dict) or not number(sample.get('f'))
                or not isinstance(sample.get('p'),dict) or sample['f'] in by_frame):
            raise ValueError('每帧需要唯一帧号 f 和点集 p')
        by_frame[sample['f']] = sample['p']
    # A marker lost together with the hand cannot turn a sword clip into an
    # unarmed one. None signals missing evidence, never an inferred coordinate.
    if armed or any(has_sword(p) for p in by_frame.values()):
        for f, points in by_frame.items():
            if not has_sword(points):
                by_frame[f] = dict(points, guard=None)
    return by_frame


def evaluate(spec, samples):
    validate(spec)
    return evaluate_indexed(spec, index_samples(samples))


def evaluate_indexed(spec, by_frame, reuse=None):
    """Evaluate a validated design on an existing frame index."""
    camera = camera_basis(spec['camera'])
    rows = []
    for f in spec['frames']:
        for rule in spec['rules']:
            if reuse is not None:
                known = reuse(rule, (f,))
                if known is not None:
                    rows.append(known)
                    continue
            valid, value = relation(rule,by_frame[f],camera) if f in by_frame else (None,'缺少指定帧')
            row = dict(f=f, rule=rule, status={None:'unverified',True:'met',False:'revise'}[valid])
            if valid is None:
                row['reason'] = value
            else:
                row['value'] = round(value,6) if type(value) is float else value
            rows.append(row)
    flags = {r['status'] for r in rows}
    status = next(k for k in ('revise','unverified','met') if k in flags)
    return dict(name=spec['name'],basis=spec['basis'],status=status,results=rows)


def run_cli(description, validate_design, run_evaluation):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument('design',type=Path)
    parser.add_argument('samples',type=Path,nargs='?')
    args = parser.parse_args()
    if hasattr(sys.stdout,'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    try:
        spec = validate_design(json.loads(args.design.read_text(encoding='utf-8-sig')))
        if args.samples is None:
            report = dict(status='planned',design=spec)
        else:
            report = run_evaluation(spec,json.loads(args.samples.read_text(encoding='utf-8-sig')))
        print(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False))
        return int(report['status'] in ('unverified','revise'))
    except (ValueError,OSError,OverflowError,TypeError) as error:
        parser.error(str(error))


def main():
    return run_cli(__doc__, validate, evaluate)


if __name__=='__main__':
    sys.exit(main())
