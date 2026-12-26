"""Render orthographic 3-D pose guides with NumPy. All geometry is in metres."""
import math
import struct
import zlib

import numpy as np

if __package__:
    from .pose_check import camera_basis, has_sword
else:
    from pose_check import camera_basis, has_sword


_BODY = ['head', 'neck', 'chest', 'pelvis'] + [
    key + s for s in 'RL' for key in ('shoulder', 'elbow', 'wrist', 'hip', 'knee', 'ankle', 'toe', 'heel')]
_BLADE = ['guard', 'pommel', 'tip']
_SHEATH = ['scabbardMouth', 'scabbardEnd']
_PAD = dict(neck=.14, chest=.14, pelvis=.14, pommel=.04, tip=.04, scabbardMouth=.04, scabbardEnd=.04)
_WHITE, _STEEL, _DARK, _GOLD = (225, 232, 235), (141, 169, 189), (56, 78, 99), (236, 166, 64)
_SIDES = {'R': (61, 183, 161), 'L': (92, 143, 224)}


def _points(p):
    keys = _BODY + [k for k in ('nose', 'palmR', 'palmL') if k in p]
    if has_sword(p):
        keys += _BLADE + (['edge'] if 'edge' in p else [])
    if any(k in p for k in _SHEATH):
        keys += _SHEATH
    if any(k not in p for k in keys):
        raise ValueError('三维姿势缺少 ' + '、'.join(k for k in keys if k not in p))
    out = {k: np.asarray(p[k], dtype=float) for k in keys}
    if any(v.shape != (3,) or not np.isfinite(v).all() for v in out.values()):
        raise ValueError('三维点需要三个有限数值')
    return out


def _unit(v):
    length = math.hypot(*v)
    if length < 1e-9 or not math.isfinite(length):
        raise ValueError('三维姿势方向退化，请检查关节点或道具端点')
    return v / length


def _side(axis, hint=None):
    if hint is None or abs(axis @ hint) >= .99999 * math.hypot(*hint):
        hint = np.eye(3)[np.argmin(abs(axis))]
    return _unit(hint - axis * (axis @ hint))


def make_camera(frames, view, size):
    """Fit the entire clip once. Do not include direction vectors or private probes."""
    w, h = size
    if not all(type(n) is int and n > 0 for n in size) or w*h > 16777216:
        raise ValueError('正交导出长宽须为正整数，总像素不超过 16777216')
    basis = camera_basis(list(view))
    right, up = np.array(basis['right']), np.array(basis['up'])
    axes = np.array([right, -up, np.cross(right, up)])
    positions, markers, lengths, heads = [], [], [], []
    for frame in frames:
        p = _points(frame['p'])
        heads.append(math.dist(p['head'], p['neck']))
        for side in 'RL':
            a, b, c = (p[k+side] for k in ('hip', 'knee', 'ankle'))
            lengths.append(math.dist(a, b) + math.dist(b, c))
        for key, point in p.items():
            if key == 'edge':
                continue
            positions.append(point)
            markers.append(key)
            if key.startswith(('heel', 'toe')):
                positions.append([point[0], 0, point[2]])
                markers.append('floor')
    if not lengths or min(lengths) <= 0:
        raise ValueError('取景需要有效三维人体姿势')
    unit = float(np.median(lengths) / .84)
    head = float(np.median(heads) / .105)
    screen = np.array(positions) @ axes[:2].T
    pad = np.array([.125*head if key == 'head' else _PAD.get(key, .095)*unit
                    for key in markers])[:, None]
    lo, hi = (screen - pad).min(axis=0), (screen + pad).max(axis=0)
    return dict(size=[w, h], axes=axes.tolist(), center=((lo+hi)/2).tolist(),
                scale=.91*float(min(np.array(size) / (hi-lo))), unit=unit, head=head)


class _Scene:
    """Cast parallel rays at convex elliptical sections, keeping the nearest surface."""
    def __init__(self, camera):
        w, h = camera['size']
        self.aa = 2 if w*h <= 4194304 else 1
        self.size = np.array([w, h]) * self.aa
        self.rot = np.array(camera['axes'])
        self.scale = camera['scale'] * self.aa
        self.center = np.array(camera['center'])
        self.unit = camera['unit']
        self.head = camera['head']
        self.depth = np.full(tuple(self.size[::-1]), -1e20, np.float32)
        self.rgb = np.empty((*self.depth.shape, 3), np.uint8)
        self.rgb[:] = (248, 249, 249)

    def _box(self, a, b, r):
        first = (np.minimum(a[:2], b[:2])-self.center-r)*self.scale + self.size/2
        last = (np.maximum(a[:2], b[:2])-self.center+r)*self.scale + self.size/2
        x0, y0 = np.clip(np.floor(first), 0, self.size).astype(int)
        x1, y1 = np.clip(np.ceil(last), 0, self.size).astype(int)
        offset = (self.center-a[:2]) + (.5-self.size/2) / self.scale
        x = np.arange(x0, x1, dtype=np.float32) / self.scale + float(offset[0])
        y = np.arange(y0, y1, dtype=np.float32)[:, None] / self.scale + float(offset[1])
        return (slice(y0, y1), slice(x0, x1)), x, y

    def shadow(self, point):
        height = max(0, point[1] / self.unit)
        if height > .55:
            return
        center = self.rot @ [point[0], 0, point[2]]
        w = (.083 + .15*height) * self.unit
        h = w * max(.18, abs(self.rot[2, 1]))
        box, x, y = self._box(center, center, 2.5*w)
        alpha = .145 * math.exp(-7*height) * np.exp(-((x/w)**2+(y/h)**2))
        self.rgb[box] = np.rint(self.rgb[box] * (1-alpha[..., None]))

    def body(self, a, b, r0, r1, color, swell=0., side=None, aspect=1.):
        # Along t from a to b the squared section radius is
        # (1-t)*r0² + t*r1² + 4*swell²*t*(1-t). Zero ends give an ellipsoid.
        a, b = self.rot @ a, self.rot @ b
        axis = _unit(b-a)
        u = _side(axis, self.rot @ side if side is not None else None)
        v = np.cross(axis, u) / aspect
        t = axis / math.dist(a, b)
        bound = math.hypot(max(r0, r1), swell) * max(1., aspect)
        box, x, y = self._box(a, b, bound)
        ux, vx, tx = (float(n[0])*x + float(n[1])*y for n in (u, v, t))
        uz, vz, tz = map(float, (u[2], v[2], t[2]))
        curve = 4*swell*swell
        slope = r1*r1-r0*r0 + curve
        # Intersect each ray with the side wall and the camera-facing end cap.
        A = uz*uz + vz*vz + curve*tz*tz
        B = ux*uz + vx*vz + (curve*tx - .5*slope)*tz
        C = ux*ux + vx*vx + (curve*tx - slope)*tx - r0*r0
        if A > 1e-12:
            d = B*B - A*C
            z = (np.sqrt(np.maximum(d, 0))-B) / A
            visible = d >= 0
        else:
            # Looking straight down a taper makes this a linear intersection.
            visible = B > 1e-12
            z = np.divide(-C, 2*B, out=np.zeros_like(C), where=visible)
        along = tx + z*tz
        visible &= (along >= 0) & (along <= 1)
        cap = None
        if abs(tz) > 1e-8 and (r1 if tz > 0 else r0):
            stop = ((1 if tz > 0 else 0) - tx)/tz
            cap = (ux+stop*uz)**2 + (vx+stop*vz)**2 <= (r1 if tz > 0 else r0)**2
            z[cap], visible[cap] = stop[cap], True
        visible &= (z + float(a[2]) > self.depth[box])
        if not visible.any():
            return
        depth = z[visible]
        self.depth[box][visible] = depth + float(a[2])
        nx = ux[visible] + depth*uz
        ny = vx[visible] + depth*vz
        nt = curve*along[visible] - .5*slope
        normals = np.empty((len(depth), 3), np.float32)
        for i in range(3):
            normals[:, i] = nx*float(u[i]) + ny*float(v[i]) + nt*float(t[i])
        if cap is not None:
            normals[cap[visible]] = axis * np.sign(tz)
        normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-10)
        right, down, front = normals.T
        light = np.clip(-.39*right - .69*down + .61*front, 0., 1.)
        shine = np.maximum(0., -.22*right-.38*down+.898*front)**22
        brightness = .54 + .47*light - .085*down
        rim = 27*(1-np.clip(front, 0, 1))**3
        tint = np.asarray(color, np.float32)
        lit = brightness[:, None]*tint + (rim+35*shine+4)[:, None]
        self.rgb[box][visible] = np.clip(lit, 0, 255)

    def oval(self, point, axis, length, width, color, **kwargs):
        delta = length * _unit(axis)
        self.body(point-delta, point+delta, 0., 0., color, swell=width, **kwargs)

    def pixels(self):
        # Thin separation at true depth discontinuities, including occlusions.
        near = self.depth
        edge = np.zeros_like(near, dtype=bool)
        for dim in (0, 1):
            d = np.diff(near, axis=dim)
            cut = max(.015*self.unit, 2.8/self.scale)
            mask = edge if dim == 0 else edge.T
            d = d if dim == 0 else d.T
            mask[1:] |= d > cut
            mask[:-1] |= d < -cut
        rgb = self.rgb
        rgb[edge] = rgb[edge]*.72
        if self.aa == 1:
            return rgb
        out = rgb[::2, ::2].astype(np.uint16)
        out += rgb[1::2, ::2]
        out += rgb[::2, 1::2]
        out += rgb[1::2, 1::2]
        return ((out+2)//4).astype(np.uint8)


def _figure(scene, p):
    k = scene.unit
    oval, body = scene.oval, scene.body
    side = p['shoulderR'] - p['shoulderL']
    hips = p['hipR'] - p['hipL']
    base, chest = p['pelvis'], p['chest']
    shoulders = (p['shoulderR'] + p['shoulderL'])/2
    up = _unit(shoulders-base)
    shoulder_width = math.hypot(*side) * .46
    hip_width = math.hypot(*hips) * .50 + .054*k
    waist = base + .39*(chest-base)
    oval(base, up, .127*k, hip_width, _STEEL, side=hips, aspect=.70)
    body(base, waist, hip_width*.87, .116*k, _DARK, side=hips, aspect=.78)
    body(waist, shoulders, .113*k, shoulder_width, _WHITE, .047*k, side, .73)
    oval(shoulders, up, .073*k, shoulder_width, _WHITE, side=side, aspect=.73)
    body(shoulders, p['head'], .058*k, .048*k, _DARK)

    # Neutral head with a shallow brow, oriented by the optional face landmark.
    head, h = p['head'], scene.head
    face = _unit(p.get('nose', head + np.cross(up, side))-head)
    vertical = _side(face, _unit(head-p['neck']))
    lateral = np.cross(face, vertical)
    oval(head+.013*h*vertical, vertical, .109*h, .087*h, _WHITE, side=lateral, aspect=1.07)
    oval(head+h*(.018*face-.045*vertical), vertical, .063*h, .068*h, _WHITE, side=lateral, aspect=1.06)
    oval(head+h*(.029*face+.009*vertical), vertical, .018*h, .082*h, _DARK, side=lateral, aspect=.85)
    oval(head+h*(.088*face-.014*vertical), vertical, .020*h, .011*h, _WHITE, side=lateral, aspect=1.45)

    for s, tint in _SIDES.items():
        shoulder, elbow, wrist, hip, knee, ankle, heel, toe = [
            p[n+s] for n in ('shoulder', 'elbow', 'wrist', 'hip', 'knee', 'ankle', 'heel', 'toe')]
        for a, b, r0, r1, bulge in [
                (shoulder, elbow, .062, .037, .019), (elbow, wrist, .041, .025, .020),
                (hip, knee, .082, .049, .031), (knee, ankle, .050, .032, .030)]:
            body(a+.075*(b-a), b-.075*(b-a), r0*k, r1*k, tint, bulge*k)
        for point, radius in [(elbow, .047), (wrist, .031), (knee, .061), (ankle, .048)]:
            oval(point, up, radius*k, radius*k, _DARK)
        oval(shoulder, elbow-shoulder, .078*k, .070*k, tint)
        oval(hip, knee-hip, .089*k, .080*k, tint)
        foot = toe-heel
        top = _side(_unit(foot), ankle-heel)
        across = np.cross(_unit(foot), top)
        sole = (heel+toe)/2
        span = math.hypot(*foot)/2
        body(sole, sole+.022*k*top, span, span+.005*k, _DARK, side=foot, aspect=.053*k/span)
        oval(heel+.48*foot+.033*k*top, foot, span+.003*k,
             .053*k, tint, side=across, aspect=.93)
        if 'palm'+s in p:
            palm = p['palm'+s]
            body(wrist, palm, .028*k, .036*k, tint)
            # Only orient the proxy when the measured palm lies on a grip.
            # Never snap a missed contact to the prop or infer individual fingers.
            for start, end in (_BLADE[:2], _SHEATH):
                if start not in p:
                    continue
                axis = _unit(p[end]-p[start])
                d = axis @ (palm-p[start])
                if 0 < d < math.dist(p[start], p[end]) and math.dist(palm, p[start]+axis*d) < .005*k:
                    oval(palm, axis, .041*k, .047*k, tint)
                    break
            else:
                oval(palm, palm-wrist, .053*k, .045*k, tint)


def _equipment(scene, p):
    k, body = scene.unit, scene.body
    if 'scabbardMouth' in p:
        start, end = (p[x] for x in _SHEATH)
        along = _unit(end-start)
        body(start+.002*k*along, end, .027*k, .021*k, _DARK)
        body(start+.001*k*along, start+.014*k*along, .031*k, .031*k, _GOLD)
        body(start, start+.001*k*along, .022*k, .022*k, _DARK)
        body(end-.030*k*along, end+.001*k*along, .022*k, .022*k, _GOLD)
    if 'guard' in p:
        guard, pommel, tip = (p[x] for x in _BLADE)
        axis = _unit(tip-guard)
        body(guard, pommel, .016*k, .014*k, _DARK)
        body(pommel-.001*k*axis, pommel+.019*k*axis, .021*k, .021*k, _GOLD)
        body(guard-.009*k*axis, guard+.009*k*axis, .052*k, .052*k, _GOLD)
        edge = _side(axis, p.get('edge'))
        end = tip - .063*(tip-guard)
        flat = .46 if 'edge' in p else 1.
        body(guard, end, .020*k, .016*k, _STEEL, side=edge, aspect=flat)
        body(end, tip, .016*k, 0., _STEEL, side=edge, aspect=flat)
        if 'edge' in p:
            body(guard+.019*k*edge, end+.015*k*edge, .0026*k, .002*k, _GOLD)


def render_png(p, camera):
    """Return one clean RGB PNG from an actual sample, using the common clip camera."""
    p = _points(p)
    scene = _Scene(camera)
    for side in 'RL':
        for t in (.15, .5, .85):
            scene.shadow((1-t)*p['heel'+side] + t*p['toe'+side])
    _figure(scene, p)
    _equipment(scene, p)
    rgb = scene.pixels()

    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind+data))

    header = struct.pack('>IIBBBBB', *camera['size'], 8, 2, 0, 0, 0)
    pixels = b''.join(b'\0'+row.tobytes() for row in rgb)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header) +
            chunk(b'IDAT', zlib.compress(pixels)) + chunk(b'IEND', b''))
