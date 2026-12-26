"""Share scheduled samples without sharing verdicts. All inputs are local JSON, output is stdout."""
import argparse
from bisect import bisect_left, bisect_right
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys

if __package__:
    from . import continuity, plan_read, pose_check as pose, sampling, track_check as track
else:
    sys.dont_write_bytecode = True
    import continuity
    import plan_read
    import pose_check as pose
    import sampling
    import track_check as track


def _digest(data):
    encoded = json.dumps(data, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return sha256(encoded.encode('utf8')).hexdigest()


def _window(frames, row):
    return [t for a, b in row['ranges']
            for t in frames[bisect_left(frames, a):bisect_right(frames, b)]]


def _prepare(raw, check, times, source):
    # Use the existing rule types, thresholds and coordinate conventions unchanged.
    spec = deepcopy(raw)
    del spec['check']
    if set(spec) - {'name', 'basis', 'frames', 'camera', 'unit', 'fps', 'rules'}:
        raise ValueError('测量设计含未知字段')
    spec.setdefault('name', check['name'])
    spec.setdefault('basis', check['basis'])
    wanted = raw.get('frames', times)
    if 'frames' in raw and (not isinstance(wanted, list) or not wanted
            or not all(pose.number(f) for f in wanted)
            or any(a >= b for a, b in zip(wanted, wanted[1:]))
            or not set(wanted).issubset(times)):
        raise ValueError(f"{spec['name']} 指定帧须递增且属于该检查的排程")
    # Explicit frames narrow the selection, not the original drift or rate timeline.
    spec['frames'] = times
    if spec.get('unit', source['unit']) != source['unit'] or spec.get('fps', source['fps']) != source['fps']:
        raise ValueError('设计的单位、帧率与点集须一致')
    if 'camera' in spec:
        if (spec['camera'] == 'image') != (source['unit'] == 'px'):
            raise ValueError('二维画面用 px 和 image，三维采样用正交相机')
        engine = pose
    else:
        engine = track
        spec.update(unit=source['unit'], fps=source['fps'])
    engine.validate(spec)
    return engine, spec, wanted


def _seal(out):
    # One integrity check over the report, not one digest in every result.
    return _digest(['pose-track/1', {k:v for k,v in out.items() if k != 'seal'}])


def summary(report):
    """Summarize a saved report without losing the separate reason for each alert."""
    if not isinstance(report, dict) or report.get('seal') != _seal(report):
        raise ValueError('需要完整、未改动的批量测量报告')
    out = {k:report[k] for k in ('scope', 'source', 'status', 'counts', 'sufficient',
                                  'warnings', 'pending', 'outside')}
    missing = set(report['missing'])
    absent = missing.intersection(report['frames'])
    out['coverage'] = dict(scheduled=len(report['frames']), missing=len(absent),
                           sampled_without_rule=len(set(report['uncovered']) - absent),
                           support=len(report['support']), missing_support=len(missing - absent))
    if 'continuity' in report:
        out['continuity'] = report['continuity']
    out['tests'] = []
    for t in report['tests']:
        rules = {r['name']: dict(met=0, revise=0, unverified=0) for r in t['rules']}
        for row in t['results']:
            stats, status = rules[row['rule']], row['status']
            stats[status] += 1
            if 'context' in row and 'value' in row:
                if 'peak' not in stats or row['value'] > stats['peak']['value']:
                    stats['peak'] = row
            if status != 'met':
                stats.setdefault('first_' + status, row)
        out['tests'].append(dict(name=t['name'], check=t['check'], status=t['status'], rules=rules))
    return out


def _run(engine, spec, active, check, index, unchanged, prior):
    # Reuse an individual observation only if the rule, its actual input frames,
    # coordinate definition and stored result all still agree. Never fill gaps.
    meta = {k: v for k, v in spec.items() if k not in ('frames', 'rules')}
    meta.update(check=check['name'], criterion=_digest([check, meta]))
    if prior.get('criterion') != meta['criterion']:
        prior = {}
    known = {r['name']: r for r in prior.get('rules', [])}
    same = {r['name'] for r in spec['rules'] if r == known.get(r['name'])}
    def dependency(row):
        if 'context' in row:
            return tuple(row['context'])
        return (row['from'], row['f']) if 'from' in row else (row['f'],)

    old = {(r['rule'], dependency(r)): r for r in prior.get('results', [])
           if r['rule'] in same}
    reused = 0

    def find_prior(rule, fs):
        nonlocal reused
        cached = old.get((rule['name'], tuple(fs)))
        if not cached or not unchanged.issuperset(fs):
            return None
        reused += 1
        return dict(cached, rule=rule)

    reuse = find_prior if old else None
    if engine is track:
        result = track.evaluate_indexed(spec, index, reuse, active)
    else:
        targets = [f for f in spec['frames'] if f in active]
        result = pose.evaluate_indexed(dict(spec, frames=targets), index, reuse)
    for row in result['results']:
        row['rule'] = row['rule']['name']
    return dict(meta, rules=spec['rules'],
                status=result['status'], results=result['results']), reused


def run(plan, design=None, samples=None, previous=None, *, action=None, full=False):
    plan = plan_read.expand(plan)
    if design is not None:
        if not isinstance(design, dict) or set(design) != {'source', 'tests'}:
            raise ValueError('设计需要 source 和 tests')
        source = deepcopy(design['source'])
        if (not isinstance(source, dict) or set(source) - {'armed'} != {'action', 'version', 'fps', 'space', 'unit'}
                or type(source.get('armed', False)) is not bool):
            raise ValueError('source 需要动作 action、版本 version、帧率 fps、坐标依据 space 和单位 unit')
        for k in ('action', 'version', 'space'):
            pose.text(source, k)
        if source['unit'] not in ('m', 'cm', 'mm', 'px') or not pose.number(source['fps']):
            raise ValueError('source 单位或帧率无效')
        if action is None:
            action = source['action']
    out = sampling.capture(plan, action, full)
    out['status'] = 'planned'
    request = next(p for p in plan['allocations'] if p['id'] == out['action'])
    flow = request.get('continuity')
    if design is None:
        if flow:
            out['continuity'] = dict(status='planned', watch=flow.get('watch', []), gaps=flow['gaps'])
        if samples is not None or previous is not None:
            raise ValueError('实测需要指定设计')
        return out
    if (source['action'], source['fps']) != (out['action'], out['fps']):
        raise ValueError('动作与帧率须符合排程')
    if not isinstance(design['tests'], list) or not design['tests']:
        raise ValueError('至少需要一项实测设计')
    if previous is not None and samples is None:
        raise ValueError('复用结果也须提供本次实测数据')
    if samples is not None:
        if (not isinstance(samples, dict) or set(samples) != {'source', 'samples'}
                or samples['source'] != source or not pose.number(samples['source']['fps'])
                or type(samples['source'].get('armed', False)) is not bool):
            raise ValueError('本次采样的动作、版本、帧率、坐标依据和单位须与设计完全匹配')
        if out['estimated']:
            raise ValueError('时刻尚为估计，实测前先明确动作时序并重排')
        index = pose.index_samples(samples['samples'], armed=source.get('armed', False))
    if not out['frames']:
        raise ValueError('无可用检测时刻，请先解决排程的预算或采样问题')
    prior, seen, unchanged = {}, {}, set()
    if previous is not None:
        if (not isinstance(previous, dict) or not {'source', 'tests', 'evidence', 'seal'} <= previous.keys()
                or previous['seal'] != _seal(previous)):
            out['warnings'].append('旧报告不完整或已改变，已用当前采样重新测量')
        elif previous['source'] == source:
            prior = {t['name']: t for t in previous['tests']}
            seen = dict(previous['evidence'])
    whole = sampling.capture(plan, action, True) if out['scope'] == 'local' else out
    fulfilled = {}
    checks = {c['name']: c for c in request['checks']}
    windows = {w['name']: w for w in whole['windows']}
    local = {w['name']: w for w in out['windows']}
    labels, complete, required, stamps = set(), set(), set(), {}
    out.update(source=source, tests=[], outside=[])
    reused = 0
    for raw in design['tests']:
        if not isinstance(raw, dict) or raw.get('check') not in checks:
            raise ValueError('每项测量须对应排程中的一个 check 名称')
        key = raw['check']
        times = _window(whole['frames'], windows[key])
        engine, spec, wanted = _prepare(raw, checks[key], times, source)
        name = spec['name']
        if name in labels:
            raise ValueError('测量名称重复，请为同一检查下的多项测量分别命名')
        labels.add(name)
        selected = set(_window(out['frames'], local[key])) if key in local else set()
        active = selected.intersection(wanted)
        if not active:
            out['outside'].append(name)
            continue
        if active == selected:
            complete.add(key)
        needs = ({f for _, fs in track.requests(spec, active) for f in fs}
                 if engine is track else active)
        required.update(needs)
        # An unrelated static, projected or endpoint-only test must not
        # stand in for a prescribed direction change over the whole window.
        targets = {}
        if flow and flow.get('watch') and engine is track and active == selected:
            for r in spec['rules']:
                k = key, r['kind'], tuple(r['points'])
                if 'normal' not in r and 'max' in r:
                    targets[r['name']] = fulfilled.setdefault(k, set())
        if samples is None:
            out['tests'].append(dict(name=name, check=key, status='planned'))
            continue
        for f in needs:
            if f in index and f not in stamps:
                stamps[f] = _digest(index[f])
                if stamps[f] == seen.get(f):
                    unchanged.add(f)
        test, n = _run(engine, spec, active, checks[key], index, unchanged, prior.get(name, {}))
        out['tests'].append(test)
        for row in test['results']:
            if row['rule'] in targets:
                targets[row['rule']].add(row['status'])
        reused += n

    # Extra physical samples for speed and drift do not change delivery or
    # silently enlarge the authored scope. Show the dependencies explicitly.
    out['support'] = sorted(required.difference(out['frames']))
    out['pending'] = [k for k in local if k not in complete]
    # Event-only checks can leave entire transitions or the seam uncovered.
    out['uncovered'] = [f for f in out['frames'] if f not in required]
    continuity.evidence(flow, out, fulfilled, index if samples is not None else None)
    if samples is not None:
        out['missing'] = sorted(required.union(out['frames']).difference(index))
        flags = {t['status'] for t in out['tests']}
        if flow:
            flags.add(out['continuity']['status'])
        if not out['sufficient'] or not flags or out['pending'] or out['missing'] or out['uncovered']:
            flags.add('unverified')
        out['status'] = next(s for s in ('revise', 'unverified', 'met') if s in flags)
        total = sum(len(t['results']) for t in out['tests'])
        out['counts'].update(reused=reused, evaluated=total - reused)
        out['evidence'] = [[f, stamps[f]] for f in sorted(stamps)]
        out['seal'] = _seal(out)
    return out


def main():
    parser = argparse.ArgumentParser(description='合并采样时刻，逐项测量姿势和轨迹。只打印 JSON，不修改项目。')
    parser.add_argument('plan', type=Path, help='plan.py --prepare 的排程')
    parser.add_argument('design', type=Path, nargs='?', help='带来源标识的测量设计')
    parser.add_argument('samples', type=Path, nargs='?', help='本次真实采样')
    parser.add_argument('--previous', type=Path, help='可选的上一次测量报告')
    parser.add_argument('--action', help='多招计划中的一个动作 ID')
    parser.add_argument('--full', action='store_true', help='复核整招，仍按原范围交图')
    parser.add_argument('--summary', action='store_true', help='单独读取一份已保存的完整测量报告，按规则汇总')
    args = parser.parse_args()
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    try:
        source = json.loads(args.plan.read_bytes())
        if args.summary:
            if any((args.design, args.samples, args.previous, args.full, args.action)):
                parser.error('--summary 只接一份报告')
            result = summary(source)
        else:
            files = (args.design, args.samples)
            data = [json.loads(f.read_bytes()) if f else None for f in files]
            if any(f is not None and d is None for f, d in zip(files, data)):
                raise ValueError('输入文件不能是 null')
            prior = None
            if args.previous:
                try:
                    prior = json.loads(args.previous.read_bytes()) or {}
                except (OSError, ValueError, RecursionError):
                    prior = {}
            result = run(source, *data, prior, action=args.action, full=args.full)
        print(json.dumps(result, ensure_ascii=False, separators=(',', ':'), allow_nan=False))
        return int(result['status'] in ('revise', 'unverified'))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError, RecursionError) as e:
        parser.error(str(e))


if __name__ == '__main__':
    sys.exit(main())

