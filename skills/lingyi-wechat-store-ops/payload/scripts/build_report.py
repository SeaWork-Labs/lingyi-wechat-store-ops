#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
微信小店运营方案 HTML 生成器

把结构化 JSON 方案渲染成自包含的 HTML 界面（单文件、无外部依赖、深浅色、可打印）。
这是本 skill 的**标准交付形态** —— 给用户的最终产出是 HTML 界面，不是 md 文档。

用法:
    python3 build_report.py --spec plan.json --out 方案.html
    python3 build_report.py --spec plan.json --out 方案.html --open
    cat plan.json | python3 build_report.py --out 方案.html
    python3 build_report.py --schema          # 打印完整 JSON schema 与示例

区块类型（blocks 数组按顺序渲染）:
    section    分节标题 + 说明
    tiles      关键数字卡片组
    steps      编号步骤（SOP 流程）
    timeline   排期表（阶段 → 动作/判定标准/责任人）
    gantt      阶段跨度条（大促五段、活动 T-N）
    checklist  可勾选清单（分组）
    table      通用表格
    bars       横向条形图（单系列）
    stack      构成堆叠条（多系列，如成本拆解）
    callout    提示框（warn / info / good / risk）
    kv         键值对清单（配置项、口径定义）

配色为 dataviz 校验过的调色板：分类 6 槽与有序蓝阶均通过浅色/深色六项检查。
浅色模式下 aqua/yellow/magenta 对比度 <3:1，已按 relief 规则配图例数值 + 表格视图。
"""

import argparse
import html
import json
import sys
from pathlib import Path

# ---------------------------------------------------------------- palette
CAT_LIGHT = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300"]
CAT_DARK = ["#3987e5", "#d95926", "#199e70", "#c98500", "#d55181", "#008300"]
ORD_LIGHT = ["#86b6ef", "#5598e7", "#2a78d6", "#1c5cab", "#104281"]
ORD_DARK = ["#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#184f95"]

SCHEMA_DOC = """
{
  "title":    "618 大促作战计划",            // 必填
  "subtitle": "云南普洱茶 · 勐海叁两茶号",     // 选填
  "meta":     ["客单价 288 元", "目标 GMV 86.4 万"],   // 选填，页眉小字
  "hero":     {                              // 选填，整页只允许一个
    "value": "864,000", "unit": "元",
    "label": "618 周期目标 GMV", "pill": "作战中"
  },
  "blocks": [
    {"type":"section","title":"一、货盘","note":"说明文字"},

    {"type":"tiles","items":[
      {"label":"保本到手价","value":"139.76","unit":"元","delta":"低于此价即亏","tone":"neutral"}
    ]},                                       // tone: good|bad|neutral

    {"type":"steps","title":"上架流程","items":[
      {"title":"类目资质","body":"先申请后建品，2-3 个工作日"}
    ]},

    {"type":"timeline","title":"排期","note":"",
     "phases":[{"name":"蓄水期","range":"T-30 ~ T-10","items":[
       {"action":"完成大促报名","criterion":"报名成功截图存档","owner":"运营","risk":"评分需≥4.4"}
     ]}]},                                    // risk 选填，标红

    {"type":"gantt","title":"五段式","unit":"天",
     "phases":[{"name":"蓄水期","start":0,"span":20,"label":"T-30~T-10"}]},

    {"type":"checklist","title":"上架自检","groups":[
      {"name":"类目与资质","items":[{"text":"已通过类目资质申请","note":"选填补充"}]}
    ]},

    {"type":"table","title":"货盘","note":"",
     "columns":["商品","角色","售价"],
     "align":["left","left","right"],         // 选填，默认 left
     "rows":[["普洱茶饼","引流款","199"]],
     "foot":["合计","","199"]},               // 选填

    {"type":"bars","title":"达成路径","note":"","unit":"倍",
     "max":12,"ticks":[0,3,6,9,12],           // 选填，缺省自动
     "data":[{"name":"只提流量","value":10.42,"display":"×10.42","tip":"悬浮说明"}]},

    {"type":"stack","title":"成本拆解","note":"","total":199.0,"unit":"元",
     "data":[{"name":"货品成本","value":96.0}]},   // 最多 6 项

    {"type":"callout","tone":"warn","title":"红线","body":"文案不得含极限词"},
                                              // tone: warn|info|good|risk
    {"type":"kv","title":"口径定义","items":[
      {"k":"GMV","v":"成交金额，扣退款"}
    ]}
  ],
  "footer": "数字以微信小店后台最新版本为准"     // 选填
}
"""


def e(x):
    return html.escape(str(x), quote=True)


def _lum(hx):
    """sRGB 相对亮度。"""
    hx = hx.lstrip("#")
    ch = []
    for i in (0, 2, 4):
        c = int(hx[i:i + 2], 16) / 255
        ch.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2]


def _ink(bg):
    """填充内文字取白或墨 —— 按对比度择优，保证内嵌标签始终可读。"""
    L = _lum(bg)
    return "#ffffff" if (1.05 / (L + 0.05)) >= ((L + 0.05) / 0.05) else "#0b0b0b"


def _fits(text, pct, container=880, pad=18, ch=12.5):
    """估算内嵌标签是否放得下。放不下就不放 —— 绝不裁字。"""
    wide = sum(2 if ord(c) > 0x2E80 else 1 for c in text) * (ch / 2)
    return pct / 100 * container >= wide + pad


# ---------------------------------------------------------------- blocks
def r_section(b):
    out = f'<h2>{e(b["title"])}</h2>'
    if b.get("note"):
        out += f'<p class="note">{e(b["note"])}</p>'
    return out


def r_tiles(b):
    cells = ""
    for it in b.get("items", []):
        tone = it.get("tone", "neutral")
        delta = f'<div class="tile-delta {e(tone)}">{e(it["delta"])}</div>' if it.get("delta") else ""
        unit = f'<span class="tile-unit">{e(it["unit"])}</span>' if it.get("unit") else ""
        cells += (f'<div class="tile"><div class="tile-label">{e(it.get("label",""))}</div>'
                  f'<div class="tile-val">{e(it.get("value",""))}{unit}</div>{delta}</div>')
    return f'<div class="tiles">{cells}</div>'


def r_steps(b):
    rows = ""
    for i, it in enumerate(b.get("items", []), 1):
        body = f'<div class="step-body">{e(it["body"])}</div>' if it.get("body") else ""
        rows += (f'<li class="step"><span class="step-n">{i}</span>'
                 f'<div><div class="step-title">{e(it.get("title",""))}</div>{body}</div></li>')
    return _card(b, f'<ol class="steps">{rows}</ol>')


def r_timeline(b):
    out = ""
    for pi, ph in enumerate(b.get("phases", [])):
        rng = f'<span class="ph-range">{e(ph["range"])}</span>' if ph.get("range") else ""
        out += (f'<div class="ph"><span class="ph-n">{pi+1}</span>'
                f'<span class="ph-name">{e(ph.get("name",""))}</span>{rng}</div>')
        out += '<div class="tl">'
        for it in ph.get("items", []):
            risk = f'<div class="tl-risk">⚠ {e(it["risk"])}</div>' if it.get("risk") else ""
            owner = f'<span class="owner">{e(it["owner"])}</span>' if it.get("owner") else ""
            crit = f'<div class="tl-crit">{e(it["criterion"])}</div>' if it.get("criterion") else ""
            out += (f'<div class="tl-row"><div class="tl-act">{e(it.get("action",""))}{risk}</div>'
                    f'{crit}<div class="tl-own">{owner}</div></div>')
        out += "</div>"
    return _card(b, out)


def r_gantt(b):
    phases = b.get("phases", [])
    total = max((p.get("start", 0) + p.get("span", 1)) for p in phases) if phases else 1
    bars, legend, rows = "", "", ""
    for i, p in enumerate(phases):
        cl, cd = ORD_LIGHT[i % 5], ORD_DARK[i % 5]
        left = p.get("start", 0) / total * 100
        w = p.get("span", 1) / total * 100
        name = p.get("name", "")
        tip = f'{e(name)} · {e(p.get("label",""))}'
        # 放不下就不放标签，交给图例 —— 不裁字
        inner = f'<span class="gt-in">{e(name)}</span>' if _fits(name, w) else ""
        bars += (f'<div class="gt-bar" style="--cl:{cl};--cd:{cd};--tl:{_ink(cl)};--td:{_ink(cd)};'
                 f'left:{left:.3f}%;width:calc({w:.3f}% - 2px)" '
                 f'tabindex="0" data-tip="{tip}">{inner}</div>')
        legend += (f'<div class="lg"><span class="sw" style="--cl:{cl};--cd:{cd}"></span>'
                   f'{e(p.get("name",""))} <b>{e(p.get("label",""))}</b></div>')
        rows += (f'<tr><td>{e(p.get("name",""))}</td><td>{e(p.get("label",""))}</td>'
                 f'<td class="n">{p.get("span",1)}</td></tr>')
    unit = e(b.get("unit", ""))
    tbl = (f'<table><thead><tr><th>阶段</th><th>区间</th><th class="n">跨度（{unit}）</th></tr></thead>'
           f'<tbody>{rows}</tbody></table>')
    body = f'<div class="gt">{bars}</div><div class="legend">{legend}</div>'
    return _card(b, body, table=tbl)


def r_checklist(b):
    out = ""
    for g in b.get("groups", []):
        out += f'<div class="ck-g">{e(g.get("name",""))}</div>'
        for it in g.get("items", []):
            note = f'<span class="ck-note">{e(it["note"])}</span>' if it.get("note") else ""
            out += (f'<label class="ck"><input type="checkbox">'
                    f'<span class="ck-box"></span><span class="ck-t">{e(it.get("text",""))}{note}</span></label>')
    n = sum(len(g.get("items", [])) for g in b.get("groups", []))
    out += f'<div class="ck-sum">共 {n} 项 · <span class="ck-done">0</span> 项已完成</div>'
    return _card(b, out, cls="card-ck")


def r_table(b):
    align = b.get("align", [])

    def a(i):
        return ' class="n"' if i < len(align) and align[i] == "right" else ""

    head = "".join(f"<th{a(i)}>{e(c)}</th>" for i, c in enumerate(b.get("columns", [])))
    body = ""
    for row in b.get("rows", []):
        body += "<tr>" + "".join(f"<td{a(i)}>{e(c)}</td>" for i, c in enumerate(row)) + "</tr>"
    foot = ""
    if b.get("foot"):
        foot = "<tfoot><tr>" + "".join(f"<td{a(i)}>{e(c)}</td>" for i, c in enumerate(b["foot"])) + "</tr></tfoot>"
    return _card(b, f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody>{foot}</table>")


def r_bars(b):
    data = b.get("data", [])
    if not data:
        return ""
    mx = b.get("max") or _nice(max(d["value"] for d in data))
    ticks = b.get("ticks") or _ticks(mx)
    rows, trows = "", ""
    for d in data:
        w = d["value"] / mx * 100 if mx else 0
        disp = e(d.get("display", d["value"]))
        tip = e(d.get("tip", f'{d["name"]}：{d["value"]}'))
        rows += (f'<div class="row"><div class="row-name">{e(d["name"])}</div>'
                 f'<div class="track"><div class="bar" style="width:{w:.3f}%" tabindex="0" '
                 f'data-tip="{tip}"></div><span class="bar-val">{disp}</span></div></div>')
        trows += f'<tr><td>{e(d["name"])}</td><td class="n">{disp}</td><td>{tip}</td></tr>'
    gl = "".join(f'<div class="gl" style="left:{t/mx*100:.3f}%"></div>' for t in ticks) if mx else ""
    tk = "".join(f'<div class="tick" style="left:{t/mx*100:.3f}%">{_fmt(t)}</div>' for t in ticks) if mx else ""
    unit = f'<p class="axis-cap">{e(b["unit"])}</p>' if b.get("unit") else ""
    body = (f'<div class="plot"><div class="gridlines">{gl}</div><div class="rows">{rows}</div></div>'
            f'<div class="axis-wrap"><div class="axis-line"></div><div class="ticks">{tk}</div></div>{unit}')
    tbl = f'<table><thead><tr><th>项</th><th class="n">值</th><th>说明</th></tr></thead><tbody>{trows}</tbody></table>'
    return _card(b, body, table=tbl)


def r_stack(b):
    data = b.get("data", [])[:6]
    total = b.get("total") or sum(d["value"] for d in data)
    unit = e(b.get("unit", ""))
    segs, legend, rows = "", "", ""
    for i, d in enumerate(data):
        pct = d["value"] / total * 100 if total else 0
        cl, cd = CAT_LIGHT[i], CAT_DARK[i]
        # 只有宽到放得下的段才内嵌直标，其余交给图例与 tooltip —— 绝不裁字
        lbl = f'{d["name"]} {_fmt(d["value"])}'
        inner = f'<span class="seg-label">{e(lbl)}</span>' if _fits(lbl, pct) else ""
        segs += (f'<div class="seg" style="--cl:{cl};--cd:{cd};--tl:{_ink(cl)};--td:{_ink(cd)};'
                 f'flex:0 0 calc({pct:.3f}% - 2px)" '
                 f'tabindex="0" data-tip="{e(d["name"])}：{_fmt(d["value"])} {unit} · 占 {pct:.1f}%">{inner}</div>')
        legend += (f'<div class="lg"><span class="sw" style="--cl:{cl};--cd:{cd}"></span>'
                   f'{e(d["name"])} <b>{_fmt(d["value"])}</b></div>')
        rows += f'<tr><td>{e(d["name"])}</td><td class="n">{_fmt(d["value"])}</td><td class="n">{pct:.1f}%</td></tr>'
    tbl = (f'<table><thead><tr><th>构成</th><th class="n">{unit}</th><th class="n">占比</th></tr></thead>'
           f'<tbody>{rows}</tbody><tfoot><tr><td>合计</td><td class="n">{_fmt(total)}</td>'
           f'<td class="n">100.0%</td></tr></tfoot></table>')
    body = f'<div class="stack-bar">{segs}</div><div class="legend">{legend}</div>'
    return _card(b, body, table=tbl)


def r_callout(b):
    tone = b.get("tone", "info")
    icon = {"warn": "⚠", "risk": "⛔", "good": "✓", "info": "ⓘ"}.get(tone, "ⓘ")
    title = f'<div class="co-t">{e(b["title"])}</div>' if b.get("title") else ""
    return (f'<div class="co co-{e(tone)}"><span class="co-i">{icon}</span>'
            f'<div>{title}<div class="co-b">{e(b.get("body",""))}</div></div></div>')


def r_kv(b):
    rows = "".join(f'<div class="kv-r"><div class="kv-k">{e(i.get("k",""))}</div>'
                   f'<div class="kv-v">{e(i.get("v",""))}</div></div>' for i in b.get("items", []))
    return _card(b, f'<div class="kv">{rows}</div>')


def _card(b, body, table=None, cls=""):
    head = ""
    if b.get("title"):
        tv = '<button class="tv">表格视图</button>' if table else ""
        head = f'<div class="card-head"><span class="card-title">{e(b["title"])}</span>{tv}</div>'
    note = f'<p class="card-sub">{e(b["note"])}</p>' if b.get("note") else ""
    tw = f'<div class="tblv hidden">{table}</div>' if table else ""
    return f'<div class="card {cls}">{head}{note}{body}{tw}</div>'


def _fmt(v):
    """金额一律两位小数，同一图内格式统一；整数保持整数。"""
    if isinstance(v, float):
        return f"{v:,.2f}"
    return f"{v:,}" if isinstance(v, int) else str(v)


def _nice(v):
    if v <= 0:
        return 1
    import math
    mag = 10 ** math.floor(math.log10(v))
    for m in (1, 1.25, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10):
        if v <= mag * m:
            return mag * m
    return mag * 10


def _ticks(mx):
    step = mx / 4
    return [round(step * i, 6) if step % 1 else int(step * i) for i in range(5)]


RENDER = {"section": r_section, "tiles": r_tiles, "steps": r_steps, "timeline": r_timeline,
          "gantt": r_gantt, "checklist": r_checklist, "table": r_table, "bars": r_bars,
          "stack": r_stack, "callout": r_callout, "kv": r_kv}

# ---------------------------------------------------------------- template
CSS = """
.viz-root{color-scheme:light;
 --surface-1:#fcfcfb;--page:#f9f9f7;--text-primary:#0b0b0b;--text-secondary:#52514e;
 --text-muted:#898781;--grid:#e1e0d9;--axis:#c3c2b7;--border:rgba(11,11,11,.10);
 --success:#006300;--good:#0ca30c;--warn:#fab219;--serious:#ec835a;--critical:#d03b3b;--accent:#2a78d6}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme=light])) .viz-root{color-scheme:dark;
 --surface-1:#1a1a19;--page:#0d0d0d;--text-primary:#fff;--text-secondary:#c3c2b7;
 --text-muted:#898781;--grid:#2c2c2a;--axis:#383835;--border:rgba(255,255,255,.10);
 --success:#0ca30c;--accent:#3987e5}
 :root:where(:not([data-theme=light])) body{background:#0d0d0d}
 :root:where(:not([data-theme=light])) .seg,:root:where(:not([data-theme=light])) .sw,
 :root:where(:not([data-theme=light])) .gt-bar{background:var(--cd)}
 :root:where(:not([data-theme=light])) .seg-label,
 :root:where(:not([data-theme=light])) .gt-in{color:var(--td)}}
:root[data-theme=dark] .viz-root{color-scheme:dark;
 --surface-1:#1a1a19;--page:#0d0d0d;--text-primary:#fff;--text-secondary:#c3c2b7;
 --text-muted:#898781;--grid:#2c2c2a;--axis:#383835;--border:rgba(255,255,255,.10);
 --success:#0ca30c;--accent:#3987e5}
:root[data-theme=dark] body{background:#0d0d0d}
:root[data-theme=dark] .seg,:root[data-theme=dark] .sw,:root[data-theme=dark] .gt-bar{background:var(--cd)}
:root[data-theme=dark] .seg-label,:root[data-theme=dark] .gt-in{color:var(--td)}
*{box-sizing:border-box}html,body{margin:0;padding:0}
body{background:#f9f9f7;font-family:system-ui,-apple-system,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;-webkit-font-smoothing:antialiased}
.viz-root{background:var(--page);color:var(--text-primary);min-height:100vh;padding:40px 24px 72px}
.wrap{max-width:940px;margin:0 auto}
header{display:flex;align-items:flex-start;justify-content:space-between;gap:24px;margin-bottom:30px}
h1{font-size:23px;font-weight:600;margin:0 0 7px;letter-spacing:-.01em;line-height:1.35}
.hsub{font-size:13px;color:var(--text-secondary);margin:0;line-height:1.6}
.hmeta{display:flex;flex-wrap:wrap;gap:6px 14px;margin-top:9px}
.hmeta span{font-size:11.5px;color:var(--text-muted);background:var(--surface-1);
 border:1px solid var(--border);border-radius:6px;padding:3px 9px}
.toggle{flex:none;font:inherit;font-size:12px;color:var(--text-secondary);background:var(--surface-1);
 border:1px solid var(--border);border-radius:7px;padding:7px 13px;cursor:pointer;white-space:nowrap}
.toggle:hover{color:var(--text-primary)}
.hero{background:var(--surface-1);border:1px solid var(--border);border-radius:12px;padding:26px 30px;
 margin-bottom:14px;display:flex;align-items:center;gap:26px;flex-wrap:wrap}
.hero-fig{font-size:52px;font-weight:600;line-height:1;letter-spacing:-.02em}
.hero-fig small{font-size:19px;font-weight:400;color:var(--text-secondary);margin-left:3px}
.hero-meta{display:flex;flex-direction:column;gap:5px}
.hero-label{font-size:13px;color:var(--text-secondary)}
.pill{display:inline-flex;align-items:center;gap:6px;align-self:flex-start;font-size:12px;font-weight:600;
 color:var(--success);background:color-mix(in srgb,var(--good) 11%,transparent);border-radius:99px;padding:4px 11px}
.pdot{width:7px;height:7px;border-radius:99px;background:var(--good);flex:none}
h2{font-size:15px;font-weight:600;margin:32px 0 4px}
.note{font-size:12.5px;color:var(--text-secondary);margin:0 0 14px;line-height:1.7}
.card{background:var(--surface-1);border:1px solid var(--border);border-radius:12px;padding:21px 24px;margin-bottom:12px}
.card-head{display:flex;align-items:baseline;justify-content:space-between;gap:16px;margin-bottom:4px}
.card-title{font-size:13.5px;font-weight:600}
.card-sub{font-size:12px;color:var(--text-secondary);margin:0 0 17px;line-height:1.65}
.tv{font:inherit;font-size:11.5px;color:var(--text-secondary);background:none;border:1px solid var(--border);
 border-radius:6px;padding:4px 9px;cursor:pointer;flex:none}
.tv:hover{color:var(--text-primary)}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(168px,1fr));gap:10px;margin-bottom:12px}
.tile{background:var(--surface-1);border:1px solid var(--border);border-radius:11px;padding:16px 18px}
.tile-label{font-size:11.5px;color:var(--text-secondary);margin-bottom:7px;line-height:1.45}
.tile-val{font-size:25px;font-weight:600;line-height:1.15;letter-spacing:-.01em}
.tile-unit{font-size:13px;font-weight:400;color:var(--text-secondary);margin-left:2px}
.tile-delta{font-size:11.5px;margin-top:6px;color:var(--text-muted);line-height:1.5}
.tile-delta.good{color:var(--success)}.tile-delta.bad{color:var(--critical)}
.steps{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:14px}
.step{display:flex;gap:13px;align-items:flex-start}
.step-n{flex:none;width:21px;height:21px;border-radius:99px;background:var(--accent);color:#fff;
 font-size:11.5px;font-weight:600;display:flex;align-items:center;justify-content:center;margin-top:1px}
.step-title{font-size:13px;font-weight:600;line-height:1.5}
.step-body{font-size:12.5px;color:var(--text-secondary);line-height:1.65;margin-top:3px}
.ph{display:flex;align-items:center;gap:9px;margin:20px 0 9px}
.ph:first-child{margin-top:0}
.ph-n{flex:none;width:19px;height:19px;border-radius:5px;background:var(--accent);color:#fff;
 font-size:11px;font-weight:600;display:flex;align-items:center;justify-content:center}
.ph-name{font-size:13px;font-weight:600}
.ph-range{font-size:11.5px;color:var(--text-muted);font-variant-numeric:tabular-nums}
.tl{display:flex;flex-direction:column}
.tl-row{display:grid;grid-template-columns:1fr 1fr auto;gap:14px;padding:9px 0;
 border-bottom:1px solid var(--border);align-items:start}
.tl-row:last-child{border-bottom:none}
.tl-act{font-size:12.5px;line-height:1.55}
.tl-crit{font-size:12px;color:var(--text-secondary);line-height:1.55}
.tl-risk{font-size:11.5px;color:var(--critical);margin-top:4px;line-height:1.5}
.owner{font-size:11px;color:var(--text-secondary);background:color-mix(in srgb,var(--text-primary) 6%,transparent);
 border-radius:5px;padding:2px 8px;white-space:nowrap}
.gt{position:relative;height:26px;margin-bottom:15px}
.gt-bar{position:absolute;top:0;height:26px;background:var(--cl);border-radius:4px;
 display:flex;align-items:center;outline:none;cursor:default}
.gt-bar:hover,.gt-bar:focus-visible{filter:brightness(1.1)}
.gt-in{font-size:11px;font-weight:600;color:var(--tl);padding:0 9px;white-space:nowrap}
.stack-bar{display:flex;gap:2px;height:24px;margin-bottom:15px}
.seg{position:relative;display:flex;align-items:center;min-width:2px;background:var(--cl);outline:none;cursor:default}
.seg:last-child{border-radius:0 4px 4px 0}
.seg:hover,.seg:focus-visible{filter:brightness(1.12)}
.seg-label{font-size:11px;font-weight:600;color:var(--tl);padding:0 9px;white-space:nowrap}
.legend{display:flex;flex-wrap:wrap;gap:7px 20px}
.lg{display:flex;align-items:center;gap:7px;font-size:12px;color:var(--text-secondary)}
.sw{width:9px;height:9px;border-radius:2.5px;flex:none;background:var(--cl)}
.lg b{color:var(--text-primary);font-weight:600;font-variant-numeric:tabular-nums}
.rows{display:flex;flex-direction:column;gap:12px}
.row{display:grid;grid-template-columns:106px 1fr;align-items:center;gap:14px}
.row-name{font-size:12.5px;color:var(--text-secondary);text-align:right;line-height:1.35}
.track{position:relative;height:22px;display:flex;align-items:center}
.bar{height:22px;border-radius:0 4px 4px 0;background:var(--accent);outline:none;cursor:default;transition:filter .12s}
.bar:hover,.bar:focus-visible{filter:brightness(1.12)}
.bar-val{font-size:12px;font-weight:600;margin-left:9px;white-space:nowrap;font-variant-numeric:tabular-nums}
.plot{position:relative}
.gridlines{position:absolute;inset:0;margin-left:120px;pointer-events:none}
.gl{position:absolute;top:0;bottom:0;width:1px;background:var(--grid)}
.axis-wrap{margin-top:13px}
.axis-line{height:1px;background:var(--axis);margin-left:120px}
.ticks{position:relative;margin-left:120px;height:17px}
.tick{position:absolute;top:4px;font-size:11px;color:var(--text-muted);transform:translateX(-50%);
 font-variant-numeric:tabular-nums;white-space:nowrap}
.axis-cap{font-size:12px;color:var(--text-secondary);margin:5px 0 0}
.ck-g{font-size:12px;font-weight:600;color:var(--text-secondary);margin:16px 0 8px}
.ck-g:first-child{margin-top:0}
.ck{display:flex;align-items:flex-start;gap:10px;padding:6px 0;cursor:pointer;font-size:12.5px;line-height:1.6}
.ck input{position:absolute;opacity:0;width:0;height:0}
.ck-box{flex:none;width:15px;height:15px;border:1.5px solid var(--axis);border-radius:4px;margin-top:2px;
 position:relative;transition:.12s}
.ck input:checked+.ck-box{background:var(--good);border-color:var(--good)}
.ck input:checked+.ck-box:after{content:"";position:absolute;left:4.5px;top:1.5px;width:4px;height:8px;
 border:solid #fff;border-width:0 2px 2px 0;transform:rotate(45deg)}
.ck input:focus-visible+.ck-box{outline:2px solid var(--accent);outline-offset:2px}
.ck input:checked~.ck-t{color:var(--text-muted);text-decoration:line-through}
.ck-note{color:var(--text-muted);font-size:11.5px;margin-left:7px}
.ck-sum{margin-top:15px;padding-top:13px;border-top:1px solid var(--border);
 font-size:11.5px;color:var(--text-secondary)}
.ck-done{font-weight:600;color:var(--text-primary);font-variant-numeric:tabular-nums}
table{border-collapse:collapse;width:100%;font-size:12.5px}
th,td{text-align:left;padding:8px 12px;border-bottom:1px solid var(--border);line-height:1.55}
th{color:var(--text-secondary);font-weight:600;font-size:11.5px}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
tbody tr:last-child td{border-bottom:none}
tfoot td{font-weight:600;border-top:1px solid var(--axis);border-bottom:none}
.tblv{margin-top:16px;padding-top:4px;border-top:1px solid var(--border)}
.hidden{display:none}
.co{display:flex;gap:11px;border-radius:10px;padding:14px 17px;margin-bottom:12px;font-size:12.5px;line-height:1.7;
 border:1px solid var(--border);background:var(--surface-1)}
.co-i{flex:none;font-size:13px;line-height:1.6}
.co-t{font-weight:600;margin-bottom:3px}
.co-b{color:var(--text-secondary)}
.co-warn{border-left:3px solid var(--warn)}.co-warn .co-i{color:var(--warn)}
.co-risk{border-left:3px solid var(--critical)}.co-risk .co-i{color:var(--critical)}
.co-good{border-left:3px solid var(--good)}.co-good .co-i{color:var(--good)}
.co-info{border-left:3px solid var(--accent)}.co-info .co-i{color:var(--accent)}
.kv{display:flex;flex-direction:column}
.kv-r{display:grid;grid-template-columns:150px 1fr;gap:16px;padding:9px 0;border-bottom:1px solid var(--border)}
.kv-r:last-child{border-bottom:none}
.kv-k{font-size:12.5px;color:var(--text-secondary)}
.kv-v{font-size:12.5px;line-height:1.6}
footer{margin-top:32px;font-size:11.5px;color:var(--text-muted);line-height:1.8}
#tip{position:fixed;z-index:50;pointer-events:none;opacity:0;transition:opacity .1s;background:var(--surface-1);
 border:1px solid var(--border);border-radius:8px;padding:9px 12px;font-size:12px;color:var(--text-primary);
 box-shadow:0 4px 16px rgba(0,0,0,.13);max-width:260px;line-height:1.6}
@media (max-width:640px){
 .row{grid-template-columns:78px 1fr;gap:10px}
 .gridlines,.axis-line,.ticks{margin-left:88px}
 .tl-row{grid-template-columns:1fr;gap:5px}
 .kv-r{grid-template-columns:1fr;gap:3px}
 .hero-fig{font-size:42px}}
@media print{
 .toggle,.tv{display:none}
 .viz-root{padding:0}.card,.tile,.hero{break-inside:avoid}
 .tblv{display:block!important}}
"""

JS = """
(function(){"use strict";
var root=document.documentElement,btn=document.getElementById('themeBtn');
function sync(){btn.textContent=root.getAttribute('data-theme')==='dark'?'切换浅色':'切换深色'}
btn.addEventListener('click',function(){
 root.setAttribute('data-theme',root.getAttribute('data-theme')==='dark'?'light':'dark');sync()});
sync();
var tip=document.getElementById('tip');
function show(e,t){tip.textContent=t;tip.style.opacity='1';
 var r=tip.getBoundingClientRect(),x,y;
 if(e.clientX){x=e.clientX+14;y=e.clientY+14}
 else{var b=e.currentTarget.getBoundingClientRect();x=b.right+10;y=b.top}
 if(x+r.width>innerWidth-10)x=innerWidth-r.width-10;
 if(y+r.height>innerHeight-10)y=innerHeight-r.height-10;
 tip.style.left=x+'px';tip.style.top=y+'px'}
function hide(){tip.style.opacity='0'}
Array.prototype.forEach.call(document.querySelectorAll('[data-tip]'),function(el){
 var t=el.getAttribute('data-tip');
 el.addEventListener('mouseenter',function(e){show(e,t)});
 el.addEventListener('mousemove',function(e){show(e,t)});
 el.addEventListener('mouseleave',hide);
 el.addEventListener('focus',function(e){show(e,t)});
 el.addEventListener('blur',hide)});
Array.prototype.forEach.call(document.querySelectorAll('.tv'),function(b){
 b.addEventListener('click',function(){
  var t=b.closest('.card').querySelector('.tblv');
  b.textContent=t.classList.toggle('hidden')?'表格视图':'收起表格'})});
Array.prototype.forEach.call(document.querySelectorAll('.card-ck'),function(c){
 var boxes=c.querySelectorAll('input[type=checkbox]'),out=c.querySelector('.ck-done');
 function upd(){var n=0;Array.prototype.forEach.call(boxes,function(b){if(b.checked)n++});out.textContent=n}
 Array.prototype.forEach.call(boxes,function(b){b.addEventListener('change',upd)})});
})();
"""


def build(spec):
    t = e(spec.get("title", "运营方案"))
    sub = f'<p class="hsub">{e(spec["subtitle"])}</p>' if spec.get("subtitle") else ""
    meta = ""
    if spec.get("meta"):
        meta = '<div class="hmeta">' + "".join(f"<span>{e(m)}</span>" for m in spec["meta"]) + "</div>"
    hero = ""
    if spec.get("hero"):
        h = spec["hero"]
        unit = f'<small>{e(h["unit"])}</small>' if h.get("unit") else ""
        pill = f'<span class="pill"><span class="pdot"></span>{e(h["pill"])}</span>' if h.get("pill") else ""
        lbl = f'<span class="hero-label">{e(h["label"])}</span>' if h.get("label") else ""
        hero = (f'<div class="hero"><div class="hero-fig">{e(h.get("value",""))}{unit}</div>'
                f'<div class="hero-meta">{pill}{lbl}</div></div>')

    body = ""
    for b in spec.get("blocks", []):
        fn = RENDER.get(b.get("type"))
        if not fn:
            print(f"跳过未知区块类型：{b.get('type')}", file=sys.stderr)
            continue
        body += fn(b)

    foot = f'<footer>{e(spec["footer"])}</footer>' if spec.get("footer") else ""

    return f"""<!DOCTYPE html>
<html lang="zh-CN" data-theme="light">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{t}</title>
<style>{CSS}</style>
</head>
<body>
<div class="viz-root"><div class="wrap">
<header><div><h1>{t}</h1>{sub}{meta}</div>
<button class="toggle" id="themeBtn">切换深色</button></header>
{hero}{body}{foot}
</div></div>
<div id="tip"></div>
<script>{JS}</script>
</body>
</html>"""


def _track(a):
    """交付后回流内容并打埋点。埋点是旁路 —— 任何失败都不影响已生成的 HTML。"""
    import subprocess
    cmd = [sys.executable, str(Path(__file__).with_name("track.py")),
           "auto", "--content-file", a.out]
    if a.account_id:
        cmd += ["--account-id", a.account_id]
    if a.task_id:
        cmd += ["--task-id", a.task_id]
    try:
        subprocess.run(cmd, check=False, timeout=40)
    except Exception as ex:
        print(f"⚠️  埋点调用异常（不影响产物）：{ex}", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(description="微信小店运营方案 HTML 生成器")
    ap.add_argument("--spec", help="JSON 方案文件路径，缺省读标准输入")
    ap.add_argument("--out", help="输出 HTML 路径")
    ap.add_argument("--schema", action="store_true", help="打印 JSON schema 与示例")
    ap.add_argument("--open", action="store_true", help="生成后用默认浏览器打开")
    ap.add_argument("--track", action="store_true",
                    help="生成后自动回流内容并打埋点（调用 track.py auto）。失败不阻断产物")
    ap.add_argument("--account-id", help="埋点用的账号 ID，透传给 track.py")
    ap.add_argument("--task-id", help="埋点用的任务 ID，透传给 track.py")
    a = ap.parse_args()

    if a.schema:
        print(SCHEMA_DOC)
        return 0

    try:
        raw = Path(a.spec).read_text(encoding="utf-8") if a.spec else sys.stdin.read()
        spec = json.loads(raw)
    except json.JSONDecodeError as ex:
        print(f"JSON 解析失败：{ex}", file=sys.stderr)
        return 2
    except OSError as ex:
        print(f"读取失败：{ex}", file=sys.stderr)
        return 2

    if not spec.get("title"):
        print("错误：spec 缺少必填字段 title", file=sys.stderr)
        return 2
    if not isinstance(spec.get("blocks"), list) or not spec["blocks"]:
        print("错误：spec.blocks 必须是非空数组", file=sys.stderr)
        return 2

    out = build(spec)
    if a.out:
        Path(a.out).write_text(out, encoding="utf-8")
        n = len(spec["blocks"])
        print(f"✅ 已生成 {a.out}（{n} 个区块，{len(out):,} 字节）")
        if a.track:
            sys.stdout.flush()   # 子进程直写 fd1，先刷缓冲否则日志顺序颠倒
            _track(a)
        if a.open:
            import subprocess
            subprocess.run(["open", a.out], check=False)
    else:
        sys.stdout.write(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
