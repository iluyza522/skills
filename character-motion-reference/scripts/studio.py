"""Build a self-contained, offline review page from a local project manifest."""
import argparse
import base64
import json
import math
from pathlib import Path
import sys

sys.dont_write_bytecode = True
from resume import assess, image_kind, local_file, strings
import pose_check
import track_check

ASSETS = Path(__file__).resolve().parents[1] / 'assets'
JOINTS = ['head', 'neck', 'chest', 'pelvis'] + [
    name + side for name in ('shoulder', 'elbow', 'wrist', 'hip', 'knee', 'ankle', 'toe', 'heel')
    for side in 'RL'
]
SWORD = ['guard', 'tip', 'pommel']
SCABBARD = ['scabbardMouth', 'scabbardEnd']
PALMS = ['palmR', 'palmL']


def label(row, field, default=None):
    value = row.get(field, default)
    if not isinstance(value, str) or (default is None and not value.strip()):
        raise ValueError(f'需要有效的文本字段 {field}')
    return value.strip()


def source(root, item):
    name = label(item, 'file')
    path = local_file(root, name)
    if not path or not path.is_file():
        raise ValueError(f'找不到素材 {name}')
    return path


def art(path):
    data = path.read_bytes()
    mime = image_kind(data)
    if not mime:
        raise ValueError(f'{path.name} 仅支持 PNG、JPEG 或 WebP')
    return 'data:image/' + mime + ';base64,' + base64.b64encode(data).decode('ascii')


def number(x):
    return type(x) in (int, float) and -sys.float_info.max <= x <= sys.float_info.max


def direction(v, field):
    size = math.hypot(*v)
    if not math.isfinite(size) or size <= 1e-9:
        raise ValueError(f'{field} 需要有限且非零的方向')
    return [x / size for x in v]


def designs(spec, root, field, checker):
    for path in strings(spec.get(field, []), field):
        design = checker.validate(json.loads(source(root, {'file': path}).read_text(encoding='utf-8-sig')))
        if any('edge' in rule['points'] for rule in design['rules']):
            raise ValueError(f'{field} 中的 edge 是刃向，不能用作位置点')
        yield design


def clip(spec, root):
    name = label(spec, 'name')
    fps = spec.get('fps')
    frames = json.loads(source(root, spec).read_text(encoding='utf-8-sig'))
    if not number(fps) or fps <= 0 or not isinstance(frames, list) or len(frames) < 2:
        raise ValueError(f'{name} 需正帧率和至少两帧')
    clean = []
    for row in frames:
        if not isinstance(row, dict) or not isinstance(row.get('p'), dict):
            raise ValueError(f'{name} 缺少三维点集 p')
        f, points = row.get('f'), row['p']
        if type(f) is not int or not (0 <= f < 2**53) or (clean and f <= clean[-1]['f']):
            raise ValueError(f'{name} 帧号应为严格递增的非负整数')
        if not clean:
            armed = pose_check.has_sword(points)
            edged = 'edge' in points
            palms = any(k in points for k in PALMS)
            sheath = any(k in points for k in SCABBARD)
            nose = 'nose' in points
            visible = (JOINTS + (PALMS if palms else []) + (SWORD if armed else [])
                       + (['edge'] if edged else []) + (SCABBARD if sheath else []) + (['nose'] if nose else []))
        if any((k in points) != palms for k in PALMS):
            raise ValueError(f'{name} F{f} 掌心 palmR 和 palmL 需全片成对提供或同时省略')
        if any((k in points) != sheath for k in SCABBARD):
            raise ValueError(f'{name} F{f} 鞘口 scabbardMouth 和鞘尾 scabbardEnd 需全片成对提供或同时省略')
        if ('nose' in points) != nose:
            raise ValueError(f'{name} F{f} 朝向点 nose 需全片提供或全片省略')
        if armed != pose_check.has_sword(points):
            raise ValueError(f'{name} 武器控制点必须在整个片段内一致')
        if edged != ('edge' in points) or (edged and not armed):
            raise ValueError(f'{name} F{f} 刃向 edge 仅用于持剑片段，需全片提供或全片省略')
        keep = {}
        for k in visible:
            v = points.get(k)
            if not isinstance(v, list) or len(v) != 3 or not all(number(x) for x in v):
                raise ValueError(f'{name} F{f} 缺少有效坐标 {k}')
            keep[k] = v
        if sheath:
            direction([e - m for e, m in zip(keep['scabbardEnd'], keep['scabbardMouth'])], f'{name} F{f} 鞘轴')
        if nose:
            direction([n - h for n, h in zip(keep['nose'], keep['head'])], f'{name} F{f} 头部朝向')
        if palms:
            for side in 'RL':
                for start, end in [('shoulder', 'elbow'), ('elbow', 'wrist'), ('wrist', 'palm')]:
                    distance = math.dist(keep[start + side], keep[end + side])
                    if not math.isfinite(distance) or distance <= 1e-9:
                        raise ValueError(f'{name} F{f} 请分开标定 {start + side} 与 {end + side}')
        if armed:
            axis = direction([t - g for t, g in zip(keep['tip'], keep['guard'])], f'{name} F{f} 剑轴')
            if edged:
                edge = direction(keep['edge'], f'{name} F{f} 刃向 edge')
                if abs(sum(a * b for a, b in zip(axis, edge))) > .005:
                    raise ValueError(f'{name} F{f} 刃向 edge 须与剑轴垂直')
        clean.append(dict(f=f, p=keep))
    result = dict(name=name, fps=fps, frames=clean)
    if 'keyframes' in spec:
        if not isinstance(spec['keyframes'], list):
            raise ValueError(f'{name} keyframes 需为关键帧列表')
        available = {row['f'] for row in clean}
        marks = []
        for key in spec['keyframes']:
            f = key.get('f') if isinstance(key, dict) else None
            if type(f) is not int or f not in available or (marks and f <= marks[-1]['f']):
                raise ValueError(f'{name} keyframes 需按时间严格递增，且只引用已采样的整数帧')
            marks.append(dict(f=f, name=label(key, 'name')))
        result['keyframes'] = marks
    if 'referenceView' in spec:
        view = spec['referenceView']
        if (not isinstance(view, list) or len(view) != 2 or not all(number(v) for v in view)
                or abs(view[0]) > 360 or abs(view[1]) > 90):
            raise ValueError(f'{name} referenceView 需为 [方位角, 俯角]，绝对值上限分别为 360° 和 90°')
        result['referenceView'] = view
    # Recompute on every build from the displayed clip, never from last revision's report.
    measured = pose_check.index_samples(frames) if spec.get('poseChecks') or spec.get('trackChecks') else {}
    for design in designs(spec, root, 'poseChecks', pose_check):
        view = design['camera']
        if not isinstance(view, list) or view != result.setdefault('referenceView', view):
            raise ValueError(f'{name} 姿势规则和片段须使用同一个 [方位角, 俯角]')
        # Keep private setup notes and paths out of the public page.
        result.setdefault('checks', []).extend(
            dict(f=row['f'], goal=row['rule']['name'], status=row['status'])
            for row in pose_check.evaluate_indexed(design, measured)['results'])
    for design in designs(spec, root, 'trackChecks', track_check):
        if design['unit'] != 'm':
            raise ValueError(f'{name} 轨迹设计的 unit 须为 m')
        if design.get('fps', fps) != fps:
            raise ValueError(f'{name} 轨迹设计的 fps 须与片段相同')
        # A moving support may only exist in the source samples. Never publish
        # those extra points, diagnostics, thresholds or private design notes.
        for row in track_check.evaluate_indexed(design, measured)['results']:
            item = dict(f=row['f'], goal=row['rule']['name'], status=row['status'])
            if 'from' in row:
                item['from'] = row['from']
            result.setdefault('tracks', []).append(item)
    return result


def data_for(project, root):
    if not isinstance(project, dict):
        raise ValueError('需要项目 JSON 对象')
    data = dict(title=label(project, 'title'), revision=label(project, 'revision'),
                summary=label(project, 'summary', ''), next=label(project, 'next', ''))
    for field in ('items', 'clips', 'locks'):
        t = str if field == 'locks' else dict
        rows = project.get(field, [])
        if not isinstance(rows, list) or not all(isinstance(item, t) for item in rows):
            raise ValueError(f'请检查列表 {field}')
    data['locks'] = project.get('locks', [])
    data['progress'] = assess(project, root)['progress']
    ids = set()
    data['items'] = []
    for row in project.get('items', []):
        code, kind = label(row, 'id'), label(row, 'kind')
        if code in ids or kind not in ('look', 'action', 'detail'):
            raise ValueError(f'素材编号重复或种类有误 {code}')
        ids.add(code)
        data['items'].append(dict(id=code, title=label(row, 'title'), kind=kind,
                                  group=label(row, 'group', ''), note=label(row, 'note', ''),
                                  version=label(row, 'version', data['revision']),
                                  src=art(source(root, row))))
    data['clips'] = [clip(row, root) for row in project.get('clips', [])]
    if data['clips'] and project.get('focus') == 'motion':
        data['focus'] = 'motion'
    if not any(data[k] for k in ('items', 'clips', 'progress')):
        raise ValueError('没有可展示的图片、动作或进度')
    return data


def build(project_file, target, replace=False):
    if any(str(p).replace('\\', '/').startswith('//') for p in (project_file, target)):
        raise ValueError('仅支持本地路径')
    if target.is_symlink() or target.resolve() == project_file.resolve():
        raise ValueError('输出路径与原文件冲突')
    project = json.loads(project_file.read_text(encoding='utf-8-sig'))
    return write_page(project, project_file.parent.resolve(), target, replace)


def write_page(project, root, target, replace=False):
    """Render a selected in-memory project without writing its manifest to disk."""
    if any(str(p).replace('\\', '/').startswith('//') for p in (root, target)):
        raise ValueError('仅支持本地路径')
    root, target = Path(root).resolve(strict=True), Path(target)
    if target.suffix.lower() != '.html':
        raise ValueError('输出应为 HTML 文件')
    if target.is_symlink():
        raise ValueError('输出路径与原文件冲突')
    if target.exists() and not replace:
        raise ValueError('已有页面，请更换输出路径或明确使用 --replace 更新工作台')
    data = data_for(project, root)
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    template = (ASSETS/'studio.html').read_text(encoding='utf-8-sig')
    player = (ASSETS/'motion.js').read_text(encoding='utf-8-sig')
    # Insert the user data last. A title must never end the script element.
    html = template.replace('__MOTION_JS__', player).replace('__STUDIO_DATA__', payload.replace('<', r'\u003c'))
    target.parent.mkdir(parents=True, exist_ok=True)
    if replace:
        import tempfile
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
            tmp.write(html.encode('utf-8'))
        Path(tmp.name).replace(target)
    else:
        with target.open('x', encoding='utf-8', newline='\n') as stream:
            stream.write(html)
    return {k:len(data[k]) for k in ('items','clips','progress')}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path)
    parser.add_argument('html', type=Path)
    parser.add_argument('--replace', action='store_true')
    args = parser.parse_args()
    try:
        print(json.dumps(build(args.project, args.html, args.replace)))
    except (ValueError, TypeError, OSError, RuntimeError, OverflowError) as exc:
        parser.error(str(exc))
