"""Create a checked project branch alongside its parent without touching originals."""
import argparse
from pathlib import Path
import json
import sys
sys.dont_write_bytecode = True
from resume import digest, strings


def branch(source, target, revision):
    if any(str(p).replace('\\','/').startswith('//') for p in (source,target)):
        raise ValueError('仅接受本地项目')
    root = source.parent.resolve(strict=True)
    if target.parent.resolve(strict=True) != root or target.suffix.lower() != '.json':
        raise ValueError('新清单应与源清单同目录，使用新的 JSON 文件名')
    doc = json.loads(source.read_text(encoding='utf-8-sig'))
    parent = doc['revision']
    if not revision.strip() or parent == revision:
        raise ValueError('请为新分支指定不同的版本')
    names = {it['file'] for field in ('items', 'clips') for it in doc.get(field, [])}
    for clip in doc.get('clips', []):
        for field in ('poseChecks', 'trackChecks'):
            names.update(strings(clip.get(field, []), field))
    names.update(strings(doc.get('sources', []), 'sources'))
    for task in doc.get('tasks', []):
        if task['state'] in ('running', 'unknown'):
            raise ValueError('先核实进行中或结果未知的尝试')
        if task['state'] not in ('todo','retry'):
            names.update(task.get('files', []))
    hashes = {f:digest(root,f) for f in sorted(names)}
    if None in hashes.values():
        raise ValueError('有素材已丢失，请先找回原件')
    for k, v in doc.get('baseline', {}).items():
        if k in hashes and hashes[k] != v:
            raise ValueError('原件已改变，先核实版本或使用新素材路径：'+k)
    for task in doc.get('tasks', []):
        if task['state'] not in ('todo','retry'):
            for k, v in task.get('fingerprint', {}).items():
                if hashes.get(k) != v:
                    raise ValueError('任务文件与记录不符：'+k)
    doc.update(parent=dict(file=source.name, revision=parent),revision=revision,baseline=hashes)
    with target.open('x',encoding='utf-8') as stream:
        json.dump(doc,stream,ensure_ascii=False,indent=2)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('target', type=Path)
    parser.add_argument('revision')
    args = parser.parse_args()
    try:
        branch(args.source, args.target, args.revision)
    except (ValueError, KeyError, OSError, AttributeError, TypeError, RuntimeError) as e:
        parser.error(str(e))
