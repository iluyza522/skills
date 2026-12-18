"""Build a self-contained project progress page from a verified JSON snapshot."""
import argparse
import hashlib
import json
import os
import tempfile
from html import escape
from pathlib import Path
from urllib.parse import quote, urlsplit

STATES = ("未开始", "进行中", "已实现", "待验证", "待体验", "受阻", "已验收", "待核实")
MARK = "<!-- wish-to-delivery board "
CSS = """
*{box-sizing:border-box}body{background:#f4f5f1;color:#182e2a;margin:0;font:16px/1.65 system-ui,"Microsoft YaHei",sans-serif;overflow-wrap:anywhere}
main{max-width:990px;margin:auto;padding:42px 26px}header,nav,summary,footer{display:flex;align-items:center;gap:14px}
header,footer,nav{justify-content:space-between;flex-wrap:wrap}header,footer{font-size:13px;color:#47635d}
h1{margin:26px 0 20px;font-size:clamp(28px,5vw,44px);line-height:1.22}h2{font-size:20px;margin:0}
a{color:inherit;text-underline-offset:4px}b{font-weight:650}p{margin:5px 0 0}
article{display:grid;grid-template-columns:1fr 1fr;gap:1px;border-radius:16px;overflow:hidden;border:1px solid #dbe3dc;background:#dbe3dc}
section{background:white;padding:21px 25px}section:first-child{background:#16493f;color:#fff}
section:first-child p{font-size:22px;font-weight:600}section:first-child small{color:#c4efe2}
section:nth-child(3){background:#fff7e5}small{color:#4f645e;font-size:13px;font-weight:600}
nav{margin:34px 0 14px}nav span{font-size:14px;color:#51645e}
label{display:inline-flex;align-items:center;gap:6px;cursor:pointer;font-size:14px;padding:4px}
input{accent-color:#116b56;width:17px;height:17px}
details{border-top:1px solid #ced8d0}summary{padding:17px 5px;cursor:pointer;list-style:none}
summary::-webkit-details-marker{display:none}summary:hover{color:#08705b}summary b{flex:1;min-width:0}
summary:after{content:"＋";font-size:20px}details[open] summary:after{content:"−"}
details p{color:#405851;margin:0 34px 17px 41px;white-space:pre-line}
details p+p{margin-top:-8px}summary b small{display:block;font-weight:400}
i{font:normal 14px monospace;color:#5f746d}em{font:normal 13px/1.7 system-ui;background:#e3e9e6;border-radius:6px;padding:3px 10px}
.s6{color:#155e49;background:#d0ebdb}.s1,.s2{color:#124977;background:#dceafa}.s3,.s4,.s7{color:#835012;background:#ffedc9}.s5{color:#90351f;background:#f9e1d7}
footer{border-top:1px solid #ced8d0;padding-top:18px}.empty{padding:16px 0}
@media(max-width:600px){main{padding:24px 16px}article{grid-template-columns:1fr}section{padding:15px 18px}summary{gap:9px}details p{margin-left:30px}nav{gap:6px}}
@media print{label,button{display:none}main{padding:0}}
"""
def text(obj, key):
    v = obj.get(key)
    if not isinstance(v, str) or not v.strip():
        raise ValueError(f"缺少有效文本 {key}")
    return escape(v.strip())

def preview_link(val, output, label="打开体验版"):
    if val is None:
        return ""
    if not isinstance(val, str) or not val or any(ord(c)<32 or c in "\\?#%" for c in val):
        raise ValueError("请使用不含密钥、查询参数或片段的展示链接")
    u = urlsplit(val)
    if u.scheme == "https" and u.hostname and not u.username and not u.password:
        href = val
    elif not u.scheme and not u.netloc and not val.startswith("/") and ":" not in val:
        root = output.parent.resolve()
        target = (root / val).resolve()
        if (not target.is_relative_to(root) or not target.is_file()
                or target.suffix.lower() not in {".html", ".htm"} or target == output.resolve()):
            raise ValueError("本地入口必须是看板目录内已有的其他 HTML 文件")
        href = quote(target.relative_to(root).as_posix())
    else:
        raise ValueError("展示链接须为 HTTPS 或相对 HTML 路径")
    return f'<a href="{escape(href)}" rel="noopener noreferrer" target="_blank">{label} ↗</a>'

def render(data, output):
    rows = data.get("stages")
    if not isinstance(rows, list) or not rows:
        raise ValueError("至少需要一项实际阶段")
    items = []
    actions = []
    release = text(data,"version")
    primary = preview_link(data.get("preview"),output,"打开 "+release)
    multiple = any("version" in row and text(row,"version") != release for row in rows)
    done = 0
    for i, row in enumerate(rows, 1):
        state = row.get("state")
        if state not in STATES or not isinstance(row.get("attention", False), bool):
            raise ValueError(f"阶段 {i} 的状态或参与标记无效")
        action = text(row, "action") if "action" in row else ""
        needed = row.get("attention", bool(action) or state == "待体验")
        if action and not needed:
            raise ValueError(f"阶段 {i} 的 action 与 attention 冲突")
        name = text(row, "name")
        version = text(row,"version") if "version" in row else ""
        trial = state == "待体验"
        if (row.get("preview") or (multiple and trial)) and not version:
            raise ValueError(f"请为阶段 {i} 标明实际试用版本")
        link = preview_link(row.get("preview"),output,"打开 "+version)
        if version and version == release and not link:
            link = primary
        access = text(row,"access") if "access" in row else ""
        if version and trial and needed and not (link or access):
            raise ValueError(f"请为阶段 {i} 提供对应入口或 access 说明")
        heading = name + (f'<small>{version}</small>' if version else "")
        task = ""
        if needed:
            actions.append((name,version,action))
            task = f'<p><b>请你参与　</b>{action}</p>' if action else ""
        extra = (f'<p>{access}</p>' if access else "") + (f'<p>{link}</p>' if link else "")
        done += state == "已验收"
        items.append(f'<details id="step-{i}" data-need="{int(needed)}"><summary><i>{i:02d}</i>'
                     f'<b>{heading}</b><em class="s{STATES.index(state)}">{state}</em>'
                     f'</summary>{task}<p>{text(row,"detail")}</p>{extra}</details>')
    focus = len(actions)
    # Legacy boards supplied one global decision. New boards derive it from rows.
    decision = text(data,"decision") if data.get("decision") else ""
    if decision in {"暂无","无","无需参与","暂无需要你参与的事项","当前没有需要你参与的阶段。"}:
        decision = ""
    if decision and not focus:
        raise ValueError("有待参与事项，请在对应阶段标明 attention 为 true，或清除已失效的 decision")
    if decision and any(action for _, _, action in actions):
        raise ValueError("请把待办统一写入阶段 action，不要同时填写旧版 decision")
    if multiple and decision:
        raise ValueError("多版本对照请在各阶段分别填写 action")
    decision = decision or ("<br>".join((f"{version} · " if version else "") + (action or name)
                                       for name, version, action in actions) if focus else "暂无")
    panel = []
    for key, title in (("current","当前阶段"),("change","最近变化"),("decision","需要你参与"),("next","下一步验证")):
        value = decision if key == "decision" else text(data,key)
        panel.append(f'<section><small>{title}</small><p>{value}</p></section>')
    project = text(data,"project")
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{project} · 项目进度</title><style>{CSS}</style></head>
<body><main>
<header><b>项目进度　/　{release}</b>{primary}</header>
<h1>{project}</h1><article>{''.join(panel)}</article>
<nav><h2>阶段与验收　<span>{done} / {len(rows)} 已验收</span></h2>
<label><input type="checkbox" id="filter">只看需要我参与的阶段（{focus}）</label></nav>
{''.join(items)}<p class="empty" hidden>当前没有需要你参与的阶段。</p>
<footer><span>进度快照 · {text(data,'updated')}</span><span>展开阶段查看依据和依赖</span></footer>
</main><script>
const filter=document.querySelector('#filter');
function refresh(){{
  let visible=0;
  document.querySelectorAll('details').forEach(row=>{{
    row.hidden=filter.checked && row.dataset.need==='0';
    if(!row.hidden) visible++;
  }});
  document.querySelector('.empty').hidden=visible!==0;
}}
filter.addEventListener('change',refresh);refresh();
</script></body></html>
"""

def seal(data):
    return data + (MARK + hashlib.sha256(data).hexdigest() + " -->\n").encode()

def update(dest, page, project, expected):
    lock=dest.with_name(dest.name+".lock")
    # Serialize cooperating writers. A failed lock acquisition must not remove another lock.
    with lock.open("xb"):
        pass
    temp=None
    try:
        old=dest.read_bytes()
        body=old.rpartition(MARK.encode())[0]
        if not body or seal(body)!=old:
            raise ValueError("不能覆盖手工修改或来源不明的看板")
        if not expected or hashlib.sha256(old).hexdigest()!=expected.lower():
            raise ValueError("看板已变化。请核对最新成果及反馈，再合并更新")
        if f'<h1>{project}</h1>'.encode("utf-8") not in body:
            raise ValueError("项目名与已有看板不一致，请另存到新路径")
        with tempfile.NamedTemporaryFile(dir=dest.parent,delete=False) as f:
            temp=Path(f.name)
            f.write(seal(page))
        if dest.is_symlink() or dest.read_bytes()!=old:
            raise ValueError("写入时看板发生变化，请重新核对")
        os.replace(temp,dest)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
        lock.unlink()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--replace", action="store_true")
    parser.add_argument("--expected-sha256", help="首次读取旧看板时记录的文件 SHA-256")
    args=parser.parse_args()
    dest=args.output
    if dest.is_symlink() or dest.suffix.lower() != ".html" or dest.resolve()==args.source.resolve():
        parser.error("输出必须是独立的 HTML 文件")
    try:
        data=json.loads(args.source.read_text(encoding="utf-8-sig"))
        page=render(data,dest).encode("utf-8")
        if args.replace != bool(args.expected_sha256):
            raise ValueError("更新时请同时提供 --replace 和首次读取时的 --expected-sha256")
        if args.replace:
            update(dest,page,text(data,"project"),args.expected_sha256)
        else:
            with dest.open('xb') as f:
                f.write(seal(page))
    except (ValueError, AttributeError, OSError) as exc:
        parser.error(str(exc))

if __name__ == "__main__":
    main()
