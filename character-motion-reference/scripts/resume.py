"""Inspect local task evidence and dependencies. No mutation or job submission."""
import argparse
from graphlib import TopologicalSorter, CycleError
import hashlib
import json
from pathlib import Path
import re
import sys


STATES = {"todo", "running", "review", "approved", "delegated", "done", "retry", "unknown"}
LABELS = dict(ready="可继续", reusable="可复用", blocked="待前置", review="待选择",
              verify="待核实", outdated="待复查")
PREREQUISITE = {"concept": None, "preflight": "concept", "batch": "preflight"}
EMPTY_FILE = hashlib.sha256(b"").hexdigest()


def image_kind(data):
    """Identify the image formats supported by the review board."""
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'png'
    if data.startswith(b'\xff\xd8\xff'):
        return 'jpeg'
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'webp'
    return None


def recorded(value):
    return isinstance(value, str) and bool(value.strip())


def check_motion_stage(task, inputs, seen, images, root, guides):
    """Validate recorded decisions, never infer approval or anatomy from a file."""
    stage = task["motionStage"]
    if not seen:
        return "verify", "缺少可展示的概念图" if stage == "concept" else "缺少试摆或检查记录"
    if stage == "concept":
        if not seen.keys() <= images:
            return "verify", "请核实可展示的 PNG、JPEG 或 WebP 概念图"
        if task["state"] != "approved" or not recorded(task.get("confirmation")):
            return "review", "展示当前概念图，等用户明确确认这一版"
        if len(seen) != 1:
            return "review", "每个角色只登记用户选定的那一张原图"
    if not task.get("fingerprint"):
        return "verify", "缺少校验记录，先核实原件"
    if stage == "concept":
        return "reusable", "已记录用户对当前造型的确认，原图一致"
    if EMPTY_FILE in seen.values() or set(inputs.values()).intersection(seen.values()):
        return "verify", "须另附本次试摆或检查记录，不能用空文件或造型图副本"
    if task["state"] != "done" or not recorded(task.get("basis")):
        return "verify", "需记录本次试摆、检查结论和依据"
    if task.get("joints") != "pass":
        return "verify", "骨骼关节尚未通过，修正或补证后复查"
    grip = task.get("requiresGrip")
    if type(grip) is not bool or task.get("grip") != ("pass" if grip else "n/a"):
        return "verify", "核实是否持械或抓握，适用时须通过握持检查"
    if type(task.get("requires3D")) is not bool:
        return "verify", "先按动作风险标明 requires3D，不能沿用未分类的旧检查"
    if task["requires3D"] or "simulation" in task:
        if not task["requires3D"] or task.get("continuity") != "pass":
            return "verify", "三维模拟需复核过渡和接触，确认连续性后才可出图"
        try:
            from previs import read_guide
            _, shots = read_guide(root, task, inputs, seen, images)
            guides[task['id']] = [s['id'] for s in shots]
        except (ValueError, KeyError, TypeError, OSError, AttributeError, ArithmeticError) as exc:
            return "verify", "三维模拟或关键帧待核实，" + str(exc)
        return "reusable", "三维模拟、关键帧及适用的关节和握持检查均已核实"
    return "reusable", "关节检查通过，" + ("握持检查通过" if grip else "握持不适用")


def batch_problem(task, upstream, guides, inputs, seen, images):
    if not task.get('requires3D') and not any(d in guides for d in upstream):
        return None
    if len(upstream) != 1 or upstream[0] not in guides:
        return "blocked", "本批需直接依赖对应的三维模拟检查，每段预演分别出图"
    available = guides[upstream[0]]
    wanted = strings(task.get("shots", available), task["id"] + ".shots")
    if not wanted or not set(wanted).issubset(available):
        return "blocked", "所选编号缺少已检查的三维关键帧"
    if task["state"] in {"done", "approved"}:
        if not images.intersection(seen) or set(inputs.values()).intersection(seen.values()):
            return "verify", "需实际动作成图，概念图与模拟关键帧不能充作成品"
        if task.get("deliveredShots") != wanted or not recorded(task.get("comparison")):
            return "verify", "核实交付编号及成图与原机位关键帧的对照结论"
    return None


def strings(values, key):
    if (not isinstance(values, list)
            or any(not isinstance(v, str) or not v.strip() for v in values)
            or len(set(values)) != len(values)):
        raise ValueError(f"{key} 应是无重复的非空字符串列表")
    return values


def local_file(root, name):
    # Check each component before entering it, including Windows junctions.
    parts = name.replace("\\", "/").split("/")
    for part in parts:
        if (not part or part in {".", ".."} or ":" in part or "\0" in part
                or part.endswith((" ", "."))
                or re.fullmatch(r"CON|NUL|AUX|PRN|(?:LPT|COM)[0-9¹²³]", part.split(".")[0].rstrip().upper())):
            raise ValueError(f"需要项目内的相对文件路径：{name}")
    path = root
    for part in parts:
        path /= part
        try:
            st = path.lstat()
        except FileNotFoundError:
            return None
        if path.is_symlink() or getattr(st, "st_file_attributes", 0) & 0x400:
            raise ValueError(f"不跟随链接或重解析点：{name}")
    if root not in path.resolve().parents:
        raise ValueError(f"文件不在项目内：{name}")
    return path


def digest(root, name, images=None):
    path = local_file(root, name)
    if path is None:
        return None
    if not path.is_file():
        raise ValueError(f"需要普通文件：{name}")
    h = hashlib.sha256()
    with path.open("rb") as stream:
        if images is not None:
            header = stream.read(12)
            h.update(header)
            if image_kind(header):
                images.add(name)
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def assess(project, root, changed=()):
    """Return an audit dict. To render a board use result['progress']."""
    if str(root).replace("\\", "/").startswith("//"):
        raise ValueError("只接受本地项目目录")
    root = Path(root).resolve(strict=True)
    if not isinstance(project, dict) or not isinstance(project.get("tasks", []), list):
        raise ValueError("项目应为 JSON 对象，tasks 应为列表")
    tasks = {}
    deps = {}
    for t in project.get("tasks", []):
        k = t.get("id") if isinstance(t, dict) else None
        if not isinstance(k, str) or not k.strip() or k in tasks:
            raise ValueError(f"无效或重复任务：{k}")
        if (not isinstance(t.get("state"), str) or t["state"] not in STATES
                or not isinstance(t.get("gate", False), bool)):
            raise ValueError(f"{k} 的 state 或 gate 无效")
        if "motionStage" in t and (not isinstance(t["motionStage"], str)
                                   or t["motionStage"] not in PREREQUISITE):
            raise ValueError(f"{k} 的 motionStage 应为 concept、preflight 或 batch")
        tasks[k] = t
        deps[k] = strings(t.get("depends", []), k + ".depends")
    changed = set(changed) | set(strings(project.get("changed", []), "changed"))
    unknown = (changed | {d for links in deps.values() for d in links}) - tasks.keys()
    if unknown:
        raise ValueError("未知任务：" + ", ".join(sorted(unknown)))
    try:
        order = list(TopologicalSorter(deps).static_order())
    except CycleError as e:
        raise ValueError("依赖环：" + " → ".join(e.args[1])) from e

    result = {s: [] for s in LABELS}
    guides = {}
    fingerprints, states, hashes, affected, images = {}, {}, {}, set(), set()
    for k in order:
        t = tasks[k]
        state = t["state"]
        files = strings(t.get("files", []), k + ".files")
        saved = t.get("fingerprint", {})
        if not isinstance(saved, dict) or any(not isinstance(x, str) or not re.fullmatch("[0-9a-f]{64}", x)
                                              for x in saved.values()):
            raise ValueError(f"{k} 需要文件路径与小写 SHA-256 的映射")
        for f in files:
            if f not in hashes:
                try:
                    hashes[f] = digest(root, f, images)
                except OSError as e:
                    raise ValueError(f"无法核实 {f}：{e}") from e
        seen = {f: hashes[f] for f in files if hashes[f] is not None}
        waiting = [d for d in deps[k] if states[d][0] != "reusable"]
        stage = t.get("motionStage")
        required = PREREQUISITE.get(stage)
        upstream = [d for d in deps[k] if required and tasks[d].get("motionStage") == required]
        # Bind evidence to the selected artwork and finished batches to that
        # evidence. Only this stage's own files count as work already done.
        inputs = {f: h for d in upstream for f, h in fingerprints[d].items()}
        current = fingerprints[k] = {**inputs, **seen} if seen else {}
        missing = [f for f in files if f not in seen]
        if k in changed or any(d in affected for d in deps[k]) or (saved and saved != current):
            affected.add(k)
        if state in {"unknown", "running"}:
            status = "verify", "进行中或结果未明，先核对执行记录，勿重复提交"
        elif required and not upstream:
            status = "blocked", "缺少直接依赖的" + ("造型确认" if required == "concept" else "出图前检查")
        elif missing and state not in {"todo", "retry"}:
            status = "verify", "缺少文件 " + "、".join(missing)
        elif saved and saved != current:
            status = "verify", "文件清单或内容已变，核对后重新验收"
        elif k in affected and state not in {"todo", "retry"}:
            status = "outdated", "要求或上游成果变化，复查本项"
        elif waiting:
            status = "blocked", "等待 " + "、".join(waiting)
        elif stage == "batch" and (problem := batch_problem(t, upstream, guides, inputs, seen, images)):
            status = problem
        elif state in {"todo", "retry"}:
            status = ("verify", "发现已有文件，核对后再安排") if seen else ("ready", "仅在本次范围内继续")
        elif stage in {"concept", "preflight"}:
            status = check_motion_stage(t, inputs, seen, images, root, guides)
        elif stage == "batch" and state == "delegated":
            status = "verify", "代选不能代替实际制作与验收"
        elif state == "review" or (t.get("gate") and state == "done"):
            status = ("review", "展示后等用户选择") if seen else ("verify", "缺少可展示的样例")
        elif state == "delegated" and t.get("gate") and not files:
            status = "reusable", "用户已明确委托或跳过本项确认"
        elif not seen or not saved:
            status = "verify", "缺少成果或校验记录，先查验原件"
        else:
            status = "reusable", {"approved":"已确认", "done":"已完成", "delegated":"已代选"}[state] + "，文件一致"
        states[k] = status
        result[status[0]].append(k)
    result["progress"] = [
        dict(name=t.get("name") or k, status=LABELS[states[k][0]], note=states[k][1])
        for k, t in tasks.items()
    ]
    result["affected"] = [k for k in order if k in affected]
    result["fingerprints"] = fingerprints
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--changed", nargs="+", default=[], metavar="ID")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        if str(args.project).replace("\\", "/").startswith("//"):
            raise ValueError("只接受本地项目文件")
        data = json.loads(args.project.read_text(encoding="utf-8-sig"))
        print(json.dumps(assess(data, args.project.parent, args.changed), ensure_ascii=False, indent=2))
    except (OSError, TypeError, ValueError, RuntimeError) as error:
        parser.error(str(error))
