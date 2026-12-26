"""Estimate a sampling floor and propose transition poses from measured metre tracks."""
from bisect import bisect_left, bisect_right
from decimal import Decimal
from heapq import heappop, heappush

if __package__:
    from . import pose_check as pose
else:
    import pose_check as pose


def _dec(x):
    return Decimal(str(x))


def _pins(frames, times, tracks, warnings):
    # Best-first subdivision. A pin splits every probe at the same instant.
    queue, pins = [], []

    def inspect(left, right):
        best, pin = 1, None
        for points, tolerance in tracks:
            start = left
            for stop in range(left, right + 2):
                if stop <= right and points[stop] is not None:
                    continue
                end = stop - 1  # last valid reading before this gap
                if end > start + 1:
                    dt = times[end] - times[start]
                    a, b = points[start], points[end]
                    for i in range(start + 1, end):
                        t = times[i] - times[start]
                        # Squared interpolation error / squared tolerance, in actual time.
                        score = sum(((p-x)*dt - (y-x)*t)**2
                                    for x, y, p in zip(a, b, points[i])) / (dt*tolerance)**2
                        if score > best or (score == best and pin is not None and i < pin):
                            best, pin = score, i
                start = stop + 1
        if pin is not None:
            heappush(queue, (-best, pin, left, right))

    inspect(0, len(frames)-1)
    budget = 16 * len(frames)
    while queue:
        _, i, left, right = heappop(queue)
        pins.append(frames[i])
        budget -= right - left + 2
        if budget < 0 or len(pins) == 64:
            warnings.append('过渡细分达到预算，仍有区间未复核，请分段重测')
            break
        inspect(left, i)
        inspect(i, right)
    return pins


def _measure(frames, data, probes, fps, warnings):
    times = list(map(_dec, frames))
    if any(b <= a for a, b in zip(times, times[1:])):
        raise ValueError('采样帧号精度不足')
    peak, tracks = 0, []
    for probe in probes:
        keys, step = probe['points'], _dec(probe['step'])
        label = ' 相对 '.join(k[:64] for k in keys)
        points, missing, run, longest = [], 0, 0, 0
        for i, frame in enumerate(frames):
            coords = data[frame]
            reason = pose.missing_points(keys, coords, 3)
            if reason:
                if not missing:
                    first_gap = f'{label} 第 {frame} 帧{reason[:160]}'
                last_gap = frame
                missing += 1
                points.append(None)
                run = 0
                continue
            a, b = (coords[key] for key in keys)
            delta = tuple(_dec(x)-_dec(y) for x, y in zip(a, b))
            if run:
                d2 = sum((x-y)**2 for x, y in zip(delta, points[-1]))
                peak = max(peak, d2 / ((times[i]-times[i-1])*step)**2)
            points.append(delta)
            run += 1
            longest = max(run, longest)
        if missing:
            detail = f'，共缺 {missing} 帧，最后缺测在第 {last_gap} 帧' if missing > 1 else ''
            warnings.append(first_gap + detail + '，缺测处断开')
        if longest < 3:
            warnings.append(f'{label} 缺少连续有效的起点、中间和终点采样，无法判断过渡')
        else:
            tracks.append((points, _dec(probe['error'])))
    hz = float(_dec(fps)*peak.sqrt()) if peak else 0
    if not pose.number(hz) or (peak and not hz):
        raise ValueError('实测建议频率超出数值范围')
    return dict(hz=hz, pins=_pins(frames, times, tracks, warnings), warnings=warnings)


def analyse(samples, probes, segments, fps):
    """Return one {hz, pins, warnings} per segment. Never lower a prior rate using hz."""
    if not pose.number(fps) or fps <= 0:
        raise ValueError('fps 需要正数')
    if not isinstance(probes, list) or not 1 <= len(probes) <= 64:
        raise ValueError('probes 需要 1 至 64 组观测点')
    for probe in probes:
        keys = probe.get('points') if isinstance(probe, dict) else None
        if (not isinstance(keys, list) or len(keys) != 2
                or not all(isinstance(k, str) and k.strip() for k in keys) or keys[0] == keys[1]
                or len(probe) != 3
                or not all(pose.number(probe.get(k)) and probe[k] > 0 for k in ('step', 'error'))):
            raise ValueError('每组观测需要两个不同的点名 points 和正数 step、error（米）')
    if not isinstance(segments, list) or not segments or not isinstance(samples, list):
        raise ValueError('需要非空分段数组和采样数组')
    if (len(samples) + len(segments)) * len(probes) > 200_000:
        raise ValueError('采样与观测组合过多，请分批检查')
    data = pose.index_samples(samples)
    frames, results = sorted(data), []
    previous = None
    for seg in segments:
        if not isinstance(seg, dict) or not all(pose.number(seg.get(k)) for k in ('start', 'end')):
            raise ValueError('分段需要有效 start 与 end 帧号')
        start, end = seg['start'], seg['end']
        if end <= start or (previous is not None and start < previous):
            raise ValueError('分段需要按时间排列且不重叠')
        previous = end
        subset = frames[bisect_left(frames, start):bisect_right(frames, end)]
        warnings = [f'缺少端点第 {f} 帧的实测采样' for f in (start, end) if f not in data]
        results.append(_measure(subset, data, probes, fps, warnings))
    return results
