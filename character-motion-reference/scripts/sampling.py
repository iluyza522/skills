"""Plan explicit source-frame times for a timed motion, using only the standard library."""
import heapq
import math
import sys
from decimal import Decimal


# Bound allocations for the materialized frame list, independently of animation rates.
_MAX_POINTS = 1_000_000


def _number(x, name, zero=False):
    if type(x) not in (int, float) or not 0 <= x <= sys.float_info.max or (not zero and x == 0):
        raise ValueError(f'{name} 需要有限的' + ('非负数' if zero else '正数'))
    return x


def _same(a, b):
    # A subtraction such as 0.3 - 0.2 can be several ULPs away from 0.1.
    return a == b or abs(a - b) <= 4 * math.ulp(max(a, b)) < 1


def _cuts(start, end, pins):
    cuts = []
    for p in sorted(_number(p, 'pin', True) for p in pins):
        if _same(p, start) or _same(p, end):
            continue
        if not start < p < end:
            raise ValueError('pin 必须在所属段内')
        if cuts and _same(cuts[-1], p):
            cuts[-1] = min(cuts[-1], p, key=lambda x: len(str(x)))
        else:
            cuts.append(p)
    cuts.append(end)
    return cuts


def _snap(x):
    # Avoid adding or losing an interval due to rounding at an integer.
    return round(x) if abs(x - round(x)) <= 4 * math.ulp(x) else x


def schedule(segments, fps, loop=False, limit=None, ceiling=None):
    """Keep all boundaries and pins. The loop endpoint is virtual but its gap counts.

    minimum counts distinct anchors and required counts all points needed without
    constraints. A ceiling applies to every gap, including forced ones. Infeasible
    plans carry warnings and sufficient=False. Invalid inputs raise ValueError.
    """
    _number(fps, 'fps')
    if not isinstance(segments, list) or not segments or type(loop) is not bool:
        raise ValueError('需要非空 segments 数组和布尔值 loop')
    if limit is not None and (type(limit) is not int or limit < 1):
        raise ValueError('limit 需要正整数')
    if ceiling is not None:
        _number(ceiling, 'ceiling')

    bands, gaps, warnings, forced = [], [], [], set()
    required = int(not loop)
    for i, seg in enumerate(segments):
        if not isinstance(seg, dict):
            raise ValueError('每段需要 start、end 和 hz')
        start = _number(seg.get('start'), 'start', True)
        end = _number(seg.get('end'), 'end', True)
        hz = _number(seg.get('hz'), 'hz')
        priority, pins = seg.get('priority', 1), seg.get('pins', [])
        if type(priority) is not int or not 1 <= priority <= 5 or not isinstance(pins, list):
            raise ValueError('priority 需要 1–5 的整数，pins 需要数组')
        if end <= start or (bands and end <= bands[-1]['end']):
            raise ValueError('每段 end 必须大于 start')
        if bands:
            if not _same(start, bands[-1]['end']):
                raise ValueError('相邻段必须首尾相接')
            start = bands[-1]['end']
        if len(gaps) + len(pins) + 1 > _MAX_POINTS:
            raise ValueError('分段或固定时刻过多，请分批规划')
        bands.append(dict(start=start, end=end, hz=hz, actual_hz=0, peak_hz=0, intervals=0))
        left = start
        for right in _cuts(start, end, pins):
            # Use integer ticks for decimal times so a computed 0.3 matches frame 0.3.
            a, u = Decimal(str(left)).as_integer_ratio()
            b, v = Decimal(str(right)).as_integer_ratio()
            grid = (a * v, b * u - a * v, u * v)
            seconds = _number((grid[1] / grid[2]) / fps, '区间秒数')
            target = _snap(_number(seconds * hz, '目标间隔数'))
            n = max(1, math.ceil(target))
            required += n
            if ceiling is not None and seconds * ceiling < n:
                cap = math.floor(_snap(seconds * ceiling))
                if cap < 1 and i not in forced:
                    warnings.append(f'强制帧 {left} 和 {right} 过近，超过 {ceiling} Hz 上限')
                    forced.add(i)
                n = min(n, max(1, cap))
            gaps.append((i, right, grid, (priority / 5) * target, n))
            left = right

    minimum = len(gaps) + int(not loop)
    result = dict(count=0, frames=[], bands=bands, warnings=warnings, sufficient=False,
                  minimum=minimum, required=required)
    if limit is not None and limit < minimum:
        warnings.append(f'预算不足，仅保留边界和固定帧就至少需要 {minimum} 个点')
        return result
    counts = [gap[-1] for gap in gaps]
    available = sum(counts) + int(not loop)
    if available < required or (ceiling is not None and any(b['hz'] > ceiling for b in bands)):
        warnings.append(f'{ceiling} Hz 上限与目标密度冲突，部分区间无法按目标加密')
    if min(available, limit or available) > _MAX_POINTS:
        raise ValueError(f'单次最多展开 {_MAX_POINTS} 个点，请分段或设置 limit')
    if limit is not None and limit < available:
        warnings.append(f'预算 {limit} 个点不足，达到全部目标至少需要 {required} 个点')
        # Split the largest priority-weighted gap measured in target intervals.
        heap = [(-gap[3], j) for j, gap in enumerate(gaps) if gap[-1] > 1]
        heapq.heapify(heap)
        counts = [1] * len(gaps)
        for _ in range(limit - minimum):
            _, j = heapq.heappop(heap)
            counts[j] += 1
            if counts[j] < gaps[j][-1]:
                heapq.heappush(heap, (-gaps[j][3] / counts[j], j))

    frames = result['frames']
    frames.append(bands[0]['start'])
    for (i, right, (origin, span, scale), _, _), n in zip(gaps, counts):
        band = bands[i]
        shortest, longest = math.inf, 0
        origin, scale = origin * n, scale * n
        for k in range(1, n + 1):
            f = right if k == n else (origin + span * k) / scale
            step = f - frames[-1]
            if step <= 0:
                raise ValueError('帧号精度不足以区分相邻采样点')
            shortest, longest = min(shortest, step), max(longest, step)
            frames.append(f)
        band['intervals'] += n
        band['actual_hz'] = min(band['actual_hz'] or math.inf, _number(fps / longest, '实际频率'))
        band['peak_hz'] = max(band['peak_hz'], _number(fps / shortest, '峰值频率'))
    if loop:
        frames.pop()
    for i, band in enumerate(bands):
        hz, actual, peak = band['hz'], band['actual_hz'], band['peak_hz']
        if actual < hz and not math.isclose(actual, hz):
            warnings.append(f"{band['start']}–{band['end']} 帧最低仅 {actual:g} Hz，目标 {hz} Hz")
        if i not in forced and ceiling is not None and peak > ceiling and not math.isclose(peak, ceiling):
            warnings.append(f"{band['start']}–{band['end']} 帧峰值超过 {ceiling} Hz 上限")
    result.update(count=len(frames), sufficient=not warnings)
    return result


def _union(ranges):
    """Merge closed ranges only at a shared instant, never across an unobserved gap."""
    out = []
    for a, b in sorted(ranges):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def capture(plan, action=None, full=False):
    """Collect one action's planned times once, without changing any test's coverage."""
    try:
        return _capture(plan, action, full)
    except (KeyError, IndexError, TypeError, AttributeError, OverflowError) as exc:
        raise ValueError('需要 plan.py --prepare --action 生成的完整动作排程') from exc


def _capture(plan, action, full):
    from bisect import bisect_left, bisect_right

    def one(rows, key, error):
        matches = [row for row in rows if key is None or row['id'] == key]
        if len(matches) != 1:
            raise ValueError(error)
        return matches[0]

    def frame(value):
        return _number(value, '帧号', True)

    p = one(plan.get('allocations', []), action, '需要唯一的动作排程，多招请指定动作 id')
    scope = plan.get('workflow', {}).get('scope')
    if type(full) is not bool or (not full and scope not in ('selection', 'preview', 'atlas', 'action')):
        raise ValueError('需要 --prepare 排程，确认复查全招时可指定 full=True')
    local = not full and scope in ('selection', 'preview')
    d, checks = p['detection'], p['checks']
    times = d['frames']
    warnings = p['warnings'] + d['warnings']
    if (not isinstance(times, list) or len(times) != d['count'] or len(times) > _MAX_POINTS
            or any(type(v) is not bool for v in [p['loop'], p['estimated'], d['sufficient']])
            or (d['sufficient'] and (d['warnings'] or len(times) < d['required']))
            or not isinstance(warnings, list) or not all(isinstance(s, str) for s in warnings)):
        raise ValueError('检测计划的时刻数、标记或提示不符')
    events = {e['key'].rsplit('-', 1)[-1]: frame(e['f']) for e in p['events']}
    poses = list(events.values())
    first, end = poses[0], frame(d['seam_frame']) if p['loop'] else poses[-1]
    if (len(events) != len(p['events']) or any(a >= b for a,b in zip(poses,poses[1:]))
            or (p['loop'] and end <= poses[-1])
            or (times and (frame(times[0]) != first or times[-1] != end))
            or any(frame(times[i]) <= times[i-1] for i in range(1,len(times)))):
        raise ValueError('采样时刻须严格递增并覆盖起止帧')

    def slices(ranges):
        return [(bisect_left(times, a), bisect_right(times, b)) for a, b in ranges]

    def count(ranges):
        return sum(j - i for i, j in slices(ranges))

    focus = [[first, end]]
    if local:
        item = one(plan['workflow']['focus'], p['id'], '该动作在本次任务中没有待复查的区间')
        focus = _union(item['ranges'])
        if (not focus or any(not first <= frame(a) <= frame(b) <= end for a, b in item['ranges'])
                or item['samples'] != count(focus)):
            raise ValueError('局部复查范围与检测排程不符')

    # A wrapped check ends on a later, independently observed cycle. Its first
    # instant is already the seam. Shift exactly as adaptive.check_windows does.
    def shift(t):
        return frame(float(Decimal(str(end)) + (Decimal(str(t)) - Decimal(str(first)))))

    wrapped = [events[c['through']] for c in checks if c['wrap']]
    extended = focus
    if wrapped:
        last = max(wrapped)
        extended = _union(focus + [[shift(a), shift(min(b, last))] for a, b in focus if a <= last])
        n = len(times)
        times = times + [shift(t) for t in times[1:bisect_right(times, last)]]
        if any(times[i] <= times[i-1] for i in range(n,len(times))):
            raise ValueError('跨圈时刻精度不足，无法区分独立采样')

    windows, covered, names = [], [], set()
    for c in checks:
        name = c['name']
        a, b = events[c['from']], events[c['through']]
        if (not isinstance(name, str) or not name.strip() or name in names or
                c['wrap'] is not (b < a or c.get('next_cycle', False)) or c['wrap'] and not p['loop']):
            raise ValueError('检查名称重复或跨圈标记不符')
        names.add(name)
        if c['wrap']:
            b = shift(b)
        if (frame(c['start']), frame(c['end'])) != (a, b) or count([[a, b]]) != c['samples']:
            raise ValueError(f'{name} 的检查时刻与排程不符')
        ranges = [[max(a, lo), min(b, hi)] for lo, hi in (extended if c['wrap'] else focus)
                  if lo <= b and hi >= a]
        if ranges:
            windows.append(dict(name=name, ranges=ranges, samples=count(ranges)))
            covered.extend(ranges)

    chosen = _union(focus + covered)
    if chosen != focus:
        warnings.append('跨圈检查已加入下一圈的时刻，须按实际位移独立采样')
    frames = [t for i, j in slices(chosen) for t in times[i:j]]
    visits = sum(w['samples'] for w in windows)
    counts = dict(unique=len(frames), visits=visits, shared=visits - count(_union(covered)))
    return dict(action=p['id'], fps=_number(p['fps'], '帧率'), scope='local' if local else 'full',
                estimated=p['estimated'], sufficient=bool(frames) and d['sufficient'],
                warnings=warnings, frames=frames, windows=windows, counts=counts)
