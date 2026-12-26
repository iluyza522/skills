"""Build an offline 3D rehearsal and prepare image-tool inputs after review."""
import argparse
import json
import math
from pathlib import Path
import sys

sys.dont_write_bytecode = True
import resume
import studio


def load(root, name):
    path = resume.local_file(root, name)
    if not path or not path.is_file():
        raise ValueError(f'缺少项目文件 {name}')
    return json.loads(path.read_bytes())


def save(path, data):
    with path.open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')


def text(row, key):
    if not isinstance(row, dict) or not resume.recorded(row.get(key)):
        raise ValueError(f'需要文字字段 {key}')
    return row[key].strip()


def view(angles):
    if (not isinstance(angles, list) or len(angles) != 2 or not all(map(studio.number, angles))
            or abs(angles[0]) > 360 or abs(angles[1]) > 90):
        raise ValueError('view 需要 [方位角, 俯角]')
    return angles


def describe(spec, frames):
    """Match each shot to a real sample. A repeated time needs a different camera."""
    for key in ('name', 'style', 'proportions'):
        text(spec, key)
    camera = view(spec.get('view'))
    cells = spec.get('shots')
    if not isinstance(cells, list) or not cells:
        raise ValueError('shots 需要至少一个有帧号和机位的画面')
    ids, used, labels, shots = set(), set(), {}, []
    for row in cells:
        code, name, cue = (text(row, k) for k in ('id', 'name', 'prompt'))
        f, v = row.get('f'), view(row.get('view', camera))
        if type(f) is not int or (shots and f < shots[-1]['f']):
            raise ValueError(f'{code} 需要按时间排列的整数帧号')
        if code in ids or (f, *v) in used:
            raise ValueError(f'重复编号或同帧同机位 {code}')
        ids.add(code)
        used.add((f, *v))
        labels.setdefault(f, name)
        shots.append(dict(id=code, name=name, f=f, view=v, prompt=cue))
    clip = dict(file=frames, name=spec['name'], fps=spec['fps'], referenceView=camera,
                keyframes=[dict(f=f, name=n) for f, n in labels.items()])
    for key in ('poseChecks', 'trackChecks'):
        if key in spec:
            clip[key] = resume.strings(spec[key], key)
    return shots, clip


def inspect_motion(root, clip, grip):
    data = studio.clip(clip, root)
    frames = data['frames']
    if any(b['f'] != a['f'] + 1 for a,b in zip(frames, frames[1:])):
        raise ValueError('三维预演需要连续整帧，缺样先补实际采样')
    if not grip and 'guard' in frames[0]['p']:
        raise ValueError('持械采样须检查握持与松手区间')
    if grip and 'palmR' not in frames[0]['p']:
        raise ValueError('握持动作需要与腕骨分开的双侧掌点')
    # Report actual variation, not a universal pass threshold for different rigs.
    lengths = {}
    for row in frames:
        points = row['p']
        for side in 'RL':
            for a, b in [('shoulder','elbow'),('elbow','wrist'),('hip','knee'),('knee','ankle')]:
                length = math.dist(points[a+side], points[b+side])
                if not math.isfinite(length) or length < 1e-9:
                    raise ValueError(f"F{row['f']} 无法分辨 {a+side} 和 {b+side}")
                lengths.setdefault(a+side+'-'+b+side, []).append(length)
    drift = {k: round(max(vals)-min(vals), 7) for k, vals in lengths.items()}
    issues = [r for key in ('checks','tracks') for r in data.get(key, []) if r['status'] != 'met']
    return frames, dict(samples=len(frames), boneLengthRangeM=drift, issues=issues)


def dependencies(spec, clip):
    return [clip['file'], *clip.get('poseChecks', []), *clip.get('trackChecks', []),
            *resume.strings(spec.get('sources', []), 'sources')]


def check_scene(spec, concepts, frames, grip):
    # The built-in scene renders one body and at most one straight blade.
    if len(concepts) > 1 or (grip and 'guard' not in frames[0]['p']):
        if 'samples' not in spec or not spec.get('sources'):
            raise ValueError('多人或其他道具须有完整场景的连续采样 samples 和对应来源 sources')
        if any('image' not in cell for cell in spec['shots']):
            raise ValueError('请为每格提供含全部人物和道具的同机位三维渲染图')


def read_guide(root, task, concepts, files, images):
    """Validate the saved association, including per-view inputs, on every resume."""
    entry = text(task, 'simulation')
    if entry not in files:
        raise ValueError('缺少本次三维预演索引')
    guide = load(root, entry)
    if (not isinstance(guide, dict) or guide.get('format') != 'previs/1'
            or guide.get('concepts') != list(concepts)
            or guide.get('requiresGrip') is not task.get('requiresGrip')):
        raise ValueError('角色、握持类型或预演版本不一致')
    source, frames = text(guide, 'spec'), text(guide, 'frames')
    if source not in files or frames not in files:
        raise ValueError('缺少动作设定或三维采样')
    spec = load(root, source)
    if ('samples' in spec and spec['samples'] != frames) or ('samples' in spec) == ('keys' in spec):
        raise ValueError('采样文件与动作设定不匹配')
    shots, clip = describe(spec, frames)
    if not set(dependencies(spec, clip)).issubset(files):
        raise ValueError('缺少模拟来源或测量设计')
    poses = resume.strings(guide.get('poses'), 'poses')
    if len(poses) != len(shots) or not set(poses).issubset(images.intersection(files)):
        raise ValueError('每格都需要对应的关键帧图')
    for i, shot in enumerate(shots):
        if spec['shots'][i].get('image', poses[i]) != poses[i]:
            raise ValueError('外部渲染图与本次设定不符')
        shot['image'] = poses[i]
    samples, report = inspect_motion(root, clip, task['requiresGrip'])
    check_scene(spec, concepts, samples, task['requiresGrip'])
    by_time = {r['f']: r['p'] for r in samples}
    used = {}
    for shot in shots:
        signature = (shot['view'], by_time[shot['f']])
        if used.setdefault(files[shot['image']], signature) != signature:
            raise ValueError('不同机位或姿势复用了同一图像，请核对逐格来源')
    if report['issues']:
        raise ValueError('三维测量仍有偏离或待核项')
    return spec, shots


def render(root, folder, spec, shots, frames):
    by_time = {r['f']: r['p'] for r in frames}
    cameras = {}
    size = spec.get('size', [1024, 1024])
    if not isinstance(size, list) or len(size) != 2 or not all(type(v) is int and 128 <= v <= 4096 for v in size):
        raise ValueError('size 需要宽高两个像素数，范围 128–4096')
    for i, shot in enumerate(shots):
        raw = spec['shots'][i]
        if 'image' in raw:
            path = text(raw, 'image')
            with studio.source(root, {'file':path}).open('rb') as stream:
                if not resume.image_kind(stream.read(12)):
                    raise ValueError(f'{path} 需要 PNG、JPEG 或 WebP 实际渲染图')
        else:
            try:
                from pose_render import make_camera, render_png
            except ImportError as exc:
                raise ValueError('本地人偶渲染需要 NumPy，也可用同帧同机位的外部三维渲染图') from exc
            angle = tuple(shot['view'])
            if angle not in cameras:
                cameras[angle] = make_camera(frames, list(angle), tuple(size))
            path = f'{folder}/pose-{i+1:03d}.png'
            with (root / path).open('xb') as stream:
                stream.write(render_png(by_time[shot['f']], cameras[angle]))
        shot['image'] = path


def select(project_file, task_id, stage):
    if str(project_file).replace('\\','/').startswith('//'):
        raise ValueError('仅使用本地项目清单')
    root = project_file.parent.resolve(strict=True)
    project = load(root, project_file.name)
    audit = resume.assess(project, root)
    tasks = {t['id']: t for t in project['tasks']}
    if task_id not in tasks or tasks[task_id].get('motionStage') != stage:
        raise ValueError(f'需要指定 {stage} 任务')
    if task_id not in audit['ready']:
        note = audit['progress'][list(tasks).index(task_id)]['note']
        raise ValueError(f'{task_id} 尚不可继续，{note}')
    task = tasks[task_id]
    parents = [tasks[k] for k in task['depends'] if tasks[k].get('motionStage') == resume.PREREQUISITE[stage]]
    return root, project, task, parents


def build(project_file, check, source, folder):
    root, project, task, parents = select(project_file, check, 'preflight')
    if task.get('requires3D') is not True or type(task.get('requiresGrip')) is not bool:
        raise ValueError('三维试摆需要 requires3D 为 true，并标明 requiresGrip')
    concepts = [p['files'][0] for p in parents]
    if len(set(concepts)) != len(concepts):
        raise ValueError('共用同一造型图的角色只需引用一次该造型任务')
    if not folder or any(ch in folder for ch in '/\\') or resume.local_file(root, folder) is not None:
        raise ValueError('请指定项目内尚未使用的单层目录名')
    draft = folder + '.json'
    if resume.local_file(root, draft) is not None:
        raise ValueError(f'已有 {draft}，请另选版本名')
    spec = load(root, source)
    if not isinstance(spec, dict) or ('keys' in spec) == ('samples' in spec):
        raise ValueError('请指定三维控制 keys 或已有连续采样文件 samples，二选一')
    frames_path = text(spec, 'samples') if 'samples' in spec else f'{folder}/frames.json'
    shots, clip = describe(spec, frames_path)
    if 'sword' in spec and not task['requiresGrip']:
        raise ValueError('持刀模拟须检查握持')
    if 'keys' in spec:
        from rig_motion import simulate
        simulated = simulate(spec)
    directory = root / folder
    directory.mkdir()
    if 'keys' in spec:
        save(root / frames_path, simulated)
    frames, report = inspect_motion(root, clip, task['requiresGrip'])
    check_scene(spec, concepts, frames, task['requiresGrip'])
    render(root, folder, spec, shots, frames)
    poses = resume.strings([r['image'] for r in shots], 'poses')
    index = f'{folder}/guide.json'
    save(root / index, dict(format='previs/1', concepts=concepts, requiresGrip=task['requiresGrip'],
                            spec=source, frames=frames_path, poses=poses, report=report))
    files = list(dict.fromkeys([index, source, *dependencies(spec, clip), *poses]))
    task.update(state='review', simulation=index, files=files, joints='pending',
                grip='pending' if task['requiresGrip'] else 'n/a', continuity='pending', basis='')
    task['fingerprint'] = resume.assess(project, root)['fingerprints'][check]
    if not set(files).issubset(task['fingerprint']):
        raise ValueError('三维预演的源文件不完整')
    if any(task['fingerprint'][p] in {task['fingerprint'][c] for c in concepts} for p in poses):
        raise ValueError('母图不能充当姿势图')
    # Only the preview and selected images belong on the board. Never embed the task
    # ledger, confirmation notes or a user's filesystem paths in the shareable HTML.
    board = dict(title=spec['name'], revision=folder, clips=[clip], focus='motion',
                 summary=f"三维运动学预演 · {spec['fps']} 帧/秒 · {len(frames)} 帧采样 · {len(shots)} 张关键帧图",
                 next="拖动人偶切换视角，点帧号查看原始姿势。下方可并排放大或下载关键帧图。",
                 items=[dict(id=s['id'], title=s['name'], kind='action', group=spec['name'],
                             file=s['image'], note=f"F{s['f']} · 机位 {s['view']}") for s in shots])
    studio.write_page(board, root, directory / 'preview.html')
    save(root / draft, project)
    return dict(project=draft, preview=f'{folder}/preview.html', poses=poses, report=report,
                next='检查实际预演和同机位关键帧，在新版清单记录结论。未通过前不可生图。')


def inputs(project_file, batch, ids=None, combine=False):
    """Prepare requests. No rendering service, network, or automatic approval."""
    root, _, task, parents = select(project_file, batch, 'batch')
    if len(parents) != 1 or parents[0].get('requires3D') is not True:
        raise ValueError('每次按一份通过的三维预演准备生图输入')
    parent = parents[0]
    guide = load(root, parent['simulation'])
    spec = load(root, guide['spec'])
    concepts = guide['concepts']
    shots, _ = describe(spec, guide['frames'])
    lookup = {s['id']: dict(s, image=image) for s,image in zip(shots, guide['poses'])}
    scope = resume.strings(task.get('shots', list(lookup)), 'shots')
    wanted = resume.strings(ids if ids is not None else scope, 'ids')
    if not wanted or not set(wanted) <= set(scope) <= set(lookup):
        raise ValueError('请选择该批已检查的关键帧编号')
    selected = [lookup[k] for k in wanted]
    groups = [selected] if combine else [[s] for s in selected]
    requests = []
    for group in groups:
        refs = concepts + [s['image'] for s in group]
        count = len(concepts)
        who = '参考图 1 ' if count == 1 else f'参考图 1 至 {count} 分别'
        lines = [f'{who}决定人物身份、脸、发型、服装层次、左右配饰、身体比例与装备外观。',
                 spec['style'], '姿势图确定重心、关节弯向、握点、前后遮挡与机位。保留完整轮廓，忽略人物概念图中没有的预演分色和辅助标记。']
        if len(group) > 1:
            lines.append(f'一张画布共 {len(group)} 格，按下列顺序逐行从左向右。每格只用指定姿势，保持人物尺度一致。')
        else:
            lines.append('只画一个时刻，单格。')
        for i, s in enumerate(group, 1):
            part = f'第 {i} 格，' if len(group)>1 else ''
            lines.append(f"{part}参考图 {count+i} 决定「{s['name']}」的姿势和构图。{s['prompt']}")
        lines.append('编号和注释留给后期排版，画面中不加文字、残影或遮挡握点的特效。')
        requests.append(dict(shots=[{k:s[k] for k in ('id','f','view')} for s in group],
                             referenced_image_paths=[str(resume.local_file(root, p)) for p in refs],
                             prompt='\n'.join(lines)))
    return requests


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    make = commands.add_parser('build', help='生成预演、姿势图和待复核的新版清单')
    make.add_argument('project', type=Path)
    make.add_argument('check', help='preflight 任务编号')
    make.add_argument('spec', help='相对于项目清单的模拟设定 JSON')
    make.add_argument('take', help='未使用的版本名')
    pack = commands.add_parser('inputs', help='仅核对并打印待生图的输入')
    pack.add_argument('project', type=Path)
    pack.add_argument('batch', help='batch 任务编号')
    pack.add_argument('--ids', nargs='+', help='限本批指定关键帧')
    pack.add_argument('--combine', action='store_true', help='把所选格按指定顺序合画')
    args = parser.parse_args()
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    try:
        if args.command == 'build':
            result = build(args.project, args.check, args.spec, args.take)
        else:
            result = inputs(args.project, args.batch, args.ids, args.combine)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    except (ValueError, TypeError, OSError, KeyError, AttributeError, OverflowError, ArithmeticError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
