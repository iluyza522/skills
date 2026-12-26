"""Build a self-contained, offline schedule from plan.py JSON."""
import argparse
import json
import math
from pathlib import Path
import re
import tempfile

TEMPLATE = Path(__file__).resolve().parents[1] / 'assets' / 'planning.html'


def number(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError('排程数据需要非负的有限数字')
    return value


def text(value, default):
    # Keep display labels only. A path in a label or warning is not a page asset.
    if (not isinstance(value, str) or not value.strip() or
            re.search(r'[/\\@\r\n]|\.[a-zA-Z][\w-]*\b', value)):
        return default
    return value.strip()


def label(value, default):
    name = text(value, default)
    return name if len(name) <= 32 else default


def warning(value):
    # Probe warnings can include authored event names and private point labels.
    if ' · ' in value:
        value = value.split(' · ', 1)[1]
        if '缺测处断开' in value:
            return '有观测点缺测，已在缺测处断开。请检查原排程。'
        if '缺少连续有效' in value:
            return '缺少连续有效的起点、中间和终点采样，无法判断过渡。'
    if '静持段有实测相对运动' in value:
        value = value[value.index('静持段有实测相对运动'):]
    return text(value, '另有规划提示，请在本地排程中查看。')


def summary(row, index):
    # Project only the schedule. Drop source paths, design text, camera IDs,
    # measurements and the potentially very large list of sample times.
    check, counts = row['detection'], row['counts']
    result = dict(name=label(row['name'], f'动作 {index}'), fps=number(row['fps']),
                  reused=len(row['reused']), omitted=len(row['omitted']),
                  warnings=[warning(w) for w in row['warnings'] + check['warnings']],
                  segments=[])
    for field, src in [('estimated', row), ('feedback', row), ('loop', row), ('sufficient', check)]:
        if type(src[field]) is not bool:
            raise ValueError('排程标志需要布尔值')
        result[field] = src[field]
    for key in ('keyframes', 'breakdowns', 'holds'):
        result[key] = [number(p['f']) for p in row[key]]
    for key in ('views', 'images', 'samples'):
        result[key] = number(counts[key])
    for key in ('minimum', 'required'):
        result[key] = number(check[key])
    events = {ev['key']: dict(f=number(ev['f']), name=label(ev['name'], '事件'))
              for ev in row['events']}
    if not events or not result['fps']:
        raise ValueError('排程需要至少一个事件和正帧率')
    for band in check['bands']:
        part = {k: number(band[k]) for k in ('start', 'end', 'hz', 'actual_hz', 'peak_hz')}
        if part['start'] >= part['end'] or not part['hz']:
            raise ValueError('检测段需要正时长和正频率')
        part['why'] = '、'.join(text(w, '见原排程') for w in band['why'])
        part['wrap'] = band.get('wrap') is True
        part['events'] = [events[band[k]] for k in ('source', 'target')]
        result['segments'].append(part)
    if not result['segments']:
        if len(events) != 1 or len(result['keyframes']) != 1:
            raise ValueError('排程缺少检测段或单帧姿势')
        result['pose'] = next(iter(events.values()))['name']
    return result


def pages(plan):
    if isinstance(plan, dict) and 'brief' in plan:
        if __package__:
            from . import plan_read
        else:
            import sys
            sys.dont_write_bytecode = True
            import plan_read
        plan = plan_read.expand(plan)
    rows = plan.get('allocations', []) if isinstance(plan, dict) else None
    if not isinstance(rows, list):
        raise ValueError('需要 plan.py 生成的完整 JSON 动作规划')
    data = [summary(row, i) for i, row in enumerate(rows, 1)]
    if 'workflow' not in plan:
        if not data:
            raise ValueError('缺少 allocations，请用 plan.py --prepare --action 生成动作规划')
        return data
    work = plan['workflow']
    scope = work['scope']
    if scope not in ('selection', 'preview', 'action', 'atlas') or not isinstance(work['steps'], list):
        raise ValueError('无法识别制作范围或步骤')
    steps = [s for s in (text(x, '') for x in work['steps']) if 0 < len(s) <= 120]
    targets = {entry['id']: entry for entry in work['focus']}
    if not data:
        # A base atlas can have art and layout work but no timed action.
        if scope == 'action' or targets:
            raise ValueError('缺少动作排程')
        return [dict(scope=scope, steps=steps, requested=number(plan['requested']),
                     images=number(plan['first_pass_requests']), reused=len(plan['reused']),
                     layouts=len(plan['layout_only']), missing=len(plan['check_existing_inputs']))]
    for row, item in zip(rows, data):
        item.update(scope=scope, steps=steps)
        focus = targets.get(row['id'])
        if not focus:
            continue
        ranges = [[number(a), number(b)] for a, b in focus['ranges']]
        count = number(focus['samples'])
        if (not ranges or any(a > b for a, b in ranges) or type(count) is not int
                or count > item['samples'] or type(focus['estimated']) is not bool
                or type(focus['review_limits']) is not bool):
            raise ValueError('复核范围或检测时刻数无效')
        item['focus'] = dict(ranges=ranges, samples=count, estimated=focus['estimated'],
                             review_limits=focus['review_limits'])
    return data


def build(source, output):
    if (output.suffix.lower() not in ('.htm', '.html') or output.is_symlink()
            or output.resolve() in (source.resolve(), TEMPLATE)):
        raise ValueError('请选择独立的 HTML 输出文件')
    if output.exists():
        if not output.is_file() or output.samefile(source) or output.samefile(TEMPLATE):
            raise ValueError('不能覆盖输入或模板')
        with output.open('rb') as stream:
            if not re.match(rb'(?:\xef\xbb\xbf)?\s*<(?:!doctype\s+html\b|html\b)', stream.read(512), re.I):
                raise ValueError('不能覆盖已有的非 HTML 文件')
    # json.loads on bytes detects UTF-8 (including BOM) and Windows UTF-16.
    data = pages(json.loads(source.read_bytes()))
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    payload = payload.replace('&', r'\u0026').replace('<', r'\u003c').replace('>', r'\u003e')
    page = TEMPLATE.read_text(encoding='utf-8').replace('@@DATA@@', payload)
    with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as tmp:
        path = Path(tmp.name)
    try:
        path.write_text(page, encoding='utf-8')
        path.replace(output)
    finally:
        path.unlink(missing_ok=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    try:
        build(args.plan, args.output)
    except (KeyError, TypeError, AttributeError, OverflowError, UnicodeError, json.JSONDecodeError):
        parser.error('需要 plan.py 生成的完整 JSON 动作规划')
    except OSError:
        parser.error('无法读取排程或写入页面，请检查文件和目录')
    except ValueError as err:
        parser.error(str(err))
