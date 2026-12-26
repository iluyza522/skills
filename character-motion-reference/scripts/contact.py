"""Rigid contact targets in one right-handed world space. All vectors are xyz.

    pose = frame(target, local_contact, long_axis, velocity=relative_velocity)
    hand_target = to_world(pose, local_grip)
    anchor = to_local(support_at_engagement, actual_world_point)  # capture once
    next_target = to_world(moving_support, anchor)                # while held

For a general pose pass facing=desired_x instead of velocity. Inspect the
evaluated motion separately with offset(actual_point, target) and
edge_angle(actual_axis, actual_edge, actual_relative_velocity).
"""
from collections import namedtuple
from math import atan2, degrees, dist, hypot, isfinite


Frame = namedtuple("Frame", "origin x y z")
_EPS = 1e-6  # Unit-vector roundoff in evaluated single-precision transforms.


def _vec(values):
    try:
        x, y, z = values
        if all(isfinite(c) for c in (x, y, z)):
            return float(x), float(y), float(z)
    except (TypeError, ValueError, OverflowError):
        pass
    raise ValueError("expected three finite coordinates")


def _dot(a, b):
    return sum(u * v for u, v in zip(a, b))


def _cross(a, b):
    x, y, z = a
    u, v, w = b
    return y*w - z*v, z*u - x*w, x*v - y*u


def _unit(direction):
    v = _vec(direction)
    scale = max(map(abs, v))
    if not scale:
        raise ValueError("zero direction")
    scaled = tuple(c / scale for c in v)
    length = hypot(*scaled)
    return tuple(c / length for c in scaled)


def _transverse(z, direction):
    # Double cross projects off +Z without subtracting large axial components.
    normal = _cross(z, _unit(direction))
    if hypot(*normal) <= _EPS:
        raise ValueError("axial direction has no reliable transverse component")
    return _unit(_cross(normal, z))


def frame(target, local, axis, facing=None, *, velocity=None):
    """Place local at target. +Z follows axis, +X follows projected facing
    or the cutting point's velocity relative to the contacted surface.
    Supply exactly one. Zero and axial directions raise ValueError.
    """
    if (facing is None) == (velocity is None):
        raise ValueError("supply either facing or velocity")
    z = _unit(axis)
    x = _transverse(z, facing if velocity is None else velocity)
    y = _cross(z, x)
    target, local = _vec(target), _vec(local)
    origin = _vec(t - _dot(row, local) for t, row in zip(target, zip(x, y, z)))
    return Frame(origin, x, y, z)


def _basis(pose):
    try:
        origin, x, y, z = map(_vec, pose)
    except (ValueError, TypeError) as exc:
        raise ValueError("expected an origin and three finite axes") from exc
    if (any(abs(hypot(*v) - 1) > _EPS for v in (x, y, z))
            or abs(_dot(x, y)) > _EPS or dist(_cross(x, y), z) > _EPS):
        raise ValueError("expected a right-handed orthonormal frame")
    return origin, (x, y, z)


def to_world(pose, local):
    """Transform a local contact point to a world target."""
    origin, axes = _basis(pose)
    point = _vec(local)
    return _vec(o + _dot(row, point) for o, row in zip(origin, zip(*axes)))


def to_local(pose, world):
    """Capture a world point in the object's or support's local space."""
    origin, axes = _basis(pose)
    delta = tuple(w - o for w, o in zip(_vec(world), origin))
    return _vec(_dot(axis, delta) for axis in axes)


def edge_angle(axis, edge, velocity):
    """Unsigned degrees between evaluated edge and relative point motion
    projected off the evaluated long axis. Flat is 90, reversed is 180.
    Zero or axial inputs raise ValueError because the angle is undefined.
    """
    z = _unit(axis)
    a, b = _transverse(z, edge), _transverse(z, velocity)
    return degrees(atan2(hypot(*_cross(a, b)), _dot(a, b)))


def offset(actual, target):
    """Distance from an evaluated world point to its independent target."""
    distance = dist(_vec(actual), _vec(target))
    if not isfinite(distance):
        raise ValueError("distance out of range")
    return distance
