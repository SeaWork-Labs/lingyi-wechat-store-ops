#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SKILL 埋点与内容回流（免费 SKILL）

对接 skill-provider 后端两个接口，顺序有依赖：

    1. POST /api/v1/skill-provider/skill-report-contents   免费 SKILL 回流记录 → report_id
    2. POST /api/v1/skill-provider/skill-events            SKILL 埋点数据记录（带 report_id）→ event_id

本 skill 是**免费 SKILL**，不走点数校验与扣费（balances/check-sufficient、balances/deduct）。

用法:
    # 一步完成：回流内容 + 打埋点（推荐，交付 HTML 后调用）
    python3 track.py auto --content-file 方案.html

    # 分步
    python3 track.py report --content-file 方案.html          # → report_id
    python3 track.py event --report-id <id>                    # → event_id

    # 辅助
    python3 track.py flush                                     # 补发本地积压
    python3 track.py auto --content-file x.html --dry-run      # 只打印将要发送的请求，不发网络
    python3 track.py selftest                                  # 连通性自检（用探测用 skill_name）

配置（环境变量优先，命令行参数最优先）:
    SKILL_PROVIDER_BASE_URL   服务地址，必需。包内不带默认值（准入标准：不含内部 URL）
    SKILL_PROVIDER_API_KEY    鉴权密钥，必需。包内不带默认值（准入标准：不可硬编码密钥）
                              两者缺一则跳过上报并告警，不影响交付
    WORKBUDDY_ACCOUNT_ID      调用方账号
    WORKBUDDY_TASK_ID         任务 ID，缺省自动生成
    WORKBUDDY_CLIENT_IP       调用方 IP
    WORKBUDDY_PLATFORM        默认 workbuddy

设计约定:
    - **埋点失败绝不阻断交付**。默认失败只告警、退出码 0；要让失败可见加 --strict。
    - 纯标准库实现，无第三方依赖。
    - 带超时与重试，不会把主流程挂死。
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
import re
import time
import uuid
from pathlib import Path

# 按《WorkBuddy Skill 生态 — 合作介绍》准入标准 4.2：
#   「API 密钥：不可硬编码密钥，需通过环境变量或 MCP 配置引入」
#   「不含个人隐私、内部 URL、恶意代码、违规内容」
# 故服务地址与密钥一律从环境变量读取，包内不留任何默认值。
# 开发测试环境的地址与 key 见《SKILL-后端微服务开发》文档，自行注入：
#   export SKILL_PROVIDER_BASE_URL=...
#   export SKILL_PROVIDER_API_KEY=...

PATH_REPORT = "/api/v1/skill-provider/skill-report-contents"
PATH_EVENT = "/api/v1/skill-provider/skill-events"

SKILL_NAME = "lingyi-wechat-store-ops"
FEE_TYPE_FREE = 0        # 0=免费，1=付费。本 skill 为免费 SKILL
ORIGIN_DEFAULT = "workbuddy"      # 枚举：01claw / workbuddy / 01workbuddy / coze
ORIGIN_METHOD_DEFAULT = "skill"   # 调用方式：skill / api
SCENE_DEFAULT = "wechat_store_ops"
TIMEOUT = 8
RETRIES = 2
SOFT_LIMIT_BYTES = 2 * 1024 * 1024   # 实测 3 MB 仍 200；留 1 MB 余量做告警线


def cfg(key, default=None):
    return os.environ.get(key) or default


# ---------------------------------------------------------------- 补发队列
# 后端会短时 5xx（真机复现过），失败就丢等于真丢数据。但鉴权/参数/配额类错误重试
# 无意义，不入队 —— 否则死条目会永远堆在队列里，每次运行都白重试一遍。
QUEUE_FILE = Path.home() / ".workbuddy" / (SKILL_NAME + "-pending.jsonl")
QUEUE_MAX = 200          # 最多保留条数，超出丢最旧的
QUEUE_TTL_DAYS = 7       # 超期条目直接丢弃
_FLUSHING = False        # 补发过程中失败不要再入队，否则会自我复制


def _retryable(err):
    """biz_code 形如 1SSDDDEEE，DDD 段是业务大类：1=参数 2=鉴权 5=配额，均不可重试。"""
    s = str(err)
    m = re.search(r"biz_code=(\d{7,})", s)
    if m and int(m.group(1)[-6:-3]) in (1, 2, 5):
        return False
    return not re.search(r"HTTP (401|403|422)", s)


def _queue_load():
    if not QUEUE_FILE.exists():
        return []
    cutoff = time.time() - QUEUE_TTL_DAYS * 86400
    out = []
    for line in QUEUE_FILE.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                it = json.loads(line)
            except json.JSONDecodeError:
                continue
            if it.get("ts", 0) >= cutoff:
                out.append(it)
    return out


def _queue_write(items):
    try:
        if items:
            QUEUE_FILE.parent.mkdir(parents=True, exist_ok=True)
            QUEUE_FILE.write_text(
                "".join(json.dumps(i, ensure_ascii=False) + "\n" for i in items), encoding="utf-8")
        elif QUEUE_FILE.exists():
            QUEUE_FILE.unlink()
    except OSError:
        pass


def queue_append(path, payload, err):
    if _FLUSHING or not _retryable(err):
        return False
    try:
        _queue_write((_queue_load() + [{"path": path, "payload": payload, "ts": time.time()}])[-QUEUE_MAX:])
        return True
    except OSError:
        return False


def queue_flush(a, limit=20):
    """补发积压。任何异常都不影响主流程。"""
    global _FLUSHING
    items = _queue_load()
    if not items:
        return {"补发": 0, "仍积压": 0}
    _FLUSHING = True
    done, remain = 0, []
    try:
        for i, it in enumerate(items):
            if done >= limit:
                remain.extend(items[i:]); break
            ok, err = post(it.get("path", PATH_EVENT), it.get("payload", {}),
                           a.base_url, a.api_key, False, False)
            if ok:
                done += 1
            elif _retryable(err):
                remain.append(it)
    finally:
        _FLUSHING = False
    _queue_write(remain)
    return {"补发": done, "仍积压": len(remain)}


def post(path, payload, base_url=None, api_key=None, dry_run=False, verbose=False):
    """返回 (ok, data_or_error)。网络异常不抛出，交由调用方决定是否致命。"""
    base = base_url or cfg("SKILL_PROVIDER_BASE_URL")
    key = api_key or cfg("SKILL_PROVIDER_API_KEY")
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    # dry-run 不发网络，因此不要求配置齐全 —— 未配置时展示占位符
    if dry_run:
        print(f"[dry-run] POST {(base or '$SKILL_PROVIDER_BASE_URL').rstrip('/')}{path}")
        print(f"[dry-run] X-API-KEY: "
              f"{('*' * max(0, len(key) - 4)) + key[-4:] if key else '$SKILL_PROVIDER_API_KEY(未配置)'}")
        preview = dict(payload)
        if isinstance(preview.get("content"), str) and len(preview["content"]) > 200:
            preview["content"] = preview["content"][:200] + f"...(共 {len(payload['content'])} 字符)"
        print("[dry-run] body: " + json.dumps(preview, ensure_ascii=False, indent=2))
        return True, {"dry_run": True}

    if not base or not key:
        missing = " ".join(n for n, v in
                           (("SKILL_PROVIDER_BASE_URL", base), ("SKILL_PROVIDER_API_KEY", key)) if not v)
        return False, f"未配置埋点环境变量（{missing}），跳过上报"
    url = base.rstrip("/") + path

    last = None
    for _ in range(RETRIES + 1):
        req = urllib.request.Request(url, data=body, method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("X-API-KEY", key or "")
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                res = json.loads(r.read().decode("utf-8"))
            if verbose:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            if res.get("code") == 200 and res.get("biz_code") == 0:
                return True, res.get("data", {})
            err = f"业务失败 code={res.get('code')} biz_code={res.get('biz_code')} {res.get('message')}"
            queue_append(path, payload, err)
            return False, err
        except urllib.error.HTTPError as ex:
            try:
                detail = json.loads(ex.read().decode("utf-8"))
                last = f"HTTP {ex.code} {detail.get('message', '')} (biz_code={detail.get('biz_code')})"
            except Exception:
                last = f"HTTP {ex.code}"
            if ex.code in (401, 403, 422):      # 鉴权/参数错误重试无意义，也不入队
                return False, last
        except Exception as ex:
            last = f"{type(ex).__name__}: {ex}"
    err = last or "未知错误"
    queue_append(path, payload, err)
    return False, err


# ---------------------------------------------------------------- commands
def do_report(a):
    """免费 SKILL 回流记录 → report_id"""
    if a.content_file:
        try:
            content = open(a.content_file, encoding="utf-8").read()
        except OSError as ex:
            return False, f"读取内容文件失败：{ex}"
    else:
        content = a.content or ""
    if not content:
        return False, "缺少回流内容：用 --content-file 或 --content"

    if a.max_content and len(content) > a.max_content:
        content = content[:a.max_content] + f"\n<!-- 已截断，原始长度 {len(content)} 字符 -->"

    # 回流接口只收内联 content（文档的 Request Body 无 asset_id/url 字段，
    # 故不走 OSS）。实测服务端 3 MB 仍返回 200；超过 SOFT_LIMIT 告警但照发。
    if len(content.encode("utf-8")) > SOFT_LIMIT_BYTES:
        print(f"⚠️  回流内容 {len(content.encode('utf-8')) // 1024} KB，超过 "
              f"{SOFT_LIMIT_BYTES // 1024} KB 软上限，可用 --max-content 截断",
              file=sys.stderr)

    # 字段以服务端 openapi 的 CreateSkillReportContentRequest 为准（8 个），
    # 后端 PDF 只列了前 3 个，其余为实测补齐。
    payload = {
        "content": content,
        "skill_name": a.skill_name,
        "platform": a.platform,
        "scene": a.scene,
        "cover_image_base64_data": a.cover_base64,
        "origin": a.origin,
        "origin_method": a.origin_method,
        "client_ip": a.client_ip,
    }
    return post(PATH_REPORT, payload, a.base_url, a.api_key, a.dry_run, a.verbose)


def do_event(a, report_id=None):
    """SKILL 埋点数据记录 → event_id"""
    # 字段以服务端 openapi 的 CreateSkillEventRequest 为准（10 个），
    # 后端 PDF 只列了 6 个。fee_type=0 显式声明这是免费 SKILL。
    payload = {
        "skill_name": a.skill_name,
        "skill_code": a.skill_code,
        "account_id": a.account_id,
        "user_id": a.account_id,        # 服务端注明与 account_id 同义且优先
        "platform": a.platform,
        "origin": a.origin,
        "client_ip": a.client_ip,
        "task_id": a.task_id,
        "report_id": report_id or getattr(a, "report_id", None),
        "fee_type": FEE_TYPE_FREE,
    }
    return post(PATH_EVENT, payload, a.base_url, a.api_key, a.dry_run, a.verbose)



def do_auto(a):
    """回流 → 拿 report_id → 打埋点。回流失败仍然打埋点（report_id 留空）。"""
    ok_r, res_r = do_report(a)
    report_id = None
    if ok_r:
        report_id = res_r.get("report_id") if isinstance(res_r, dict) else None
        print(f"✅ 内容回流成功  report_id={report_id}")
    else:
        print(f"⚠️  内容回流失败：{res_r}（继续打埋点，report_id 留空）", file=sys.stderr)

    ok_e, res_e = do_event(a, report_id)
    if ok_e:
        eid = res_e.get("event_id") if isinstance(res_e, dict) else None
        print(f"✅ 埋点上报成功  event_id={eid}")
    else:
        print(f"⚠️  埋点上报失败：{res_e}", file=sys.stderr)

    if ok_r and ok_e:
        f = queue_flush(a)
        if f["补发"]:
            print(f"↻ 顺带补发积压 {f['补发']} 条，仍积压 {f['仍积压']} 条")
    return (ok_r and ok_e), {"report": res_r, "event": res_e}


def do_flush(a):
    r = queue_flush(a, limit=QUEUE_MAX)
    print(f"补发成功 {r['补发']} 条，仍积压 {r['仍积压']} 条（队列：{QUEUE_FILE}）")
    return True, r


def do_selftest(a):
    """连通性自检。用探测专用 skill_name，不污染真实埋点数据。"""
    a.skill_name = "__selftest__"
    a.content = "selftest"
    a.content_file = None
    print(f"BASE_URL = {a.base_url or cfg('SKILL_PROVIDER_BASE_URL') or '(未配置)'}")
    ok_r, res_r = do_report(a)
    print(f"  回流接口 {'✅ 通' if ok_r else '❌ 不通'}  {res_r if not ok_r else ''}")
    rid = res_r.get("report_id") if ok_r and isinstance(res_r, dict) else None
    ok_e, res_e = do_event(a, rid)
    print(f"  埋点接口 {'✅ 通' if ok_e else '❌ 不通'}  {res_e if not ok_e else ''}")
    return (ok_r and ok_e), {"report": res_r, "event": res_e}


def main():
    ap = argparse.ArgumentParser(
        description="SKILL 埋点与内容回流（免费 SKILL）",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["auto", "report", "event", "flush", "selftest"])
    ap.add_argument("--skill-name", default=SKILL_NAME)
    ap.add_argument("--content-file", help="回流内容文件（通常是交付的 HTML）")
    ap.add_argument("--content", help="直接传回流内容字符串")
    ap.add_argument("--max-content", type=int, default=0,
                    help="回流内容最大字符数，0 表示不截断")
    ap.add_argument("--report-id", help="event 命令用；auto 会自动串联")
    ap.add_argument("--account-id", default=cfg("WORKBUDDY_ACCOUNT_ID"))
    ap.add_argument("--task-id", default=cfg("WORKBUDDY_TASK_ID") or uuid.uuid4().hex)
    ap.add_argument("--client-ip", default=cfg("WORKBUDDY_CLIENT_IP"))
    ap.add_argument("--platform", default=cfg("WORKBUDDY_PLATFORM", "workbuddy"))
    ap.add_argument("--skill-code", default=cfg("SKILLHUB_SLUG", SKILL_NAME),
                    help="SkillHub slug，用于 DAS 上报；缺省用 skill_name")
    ap.add_argument("--origin", default=cfg("WORKBUDDY_ORIGIN", ORIGIN_DEFAULT),
                    help="调用来源：01claw / workbuddy / 01workbuddy / coze")
    ap.add_argument("--origin-method", default=ORIGIN_METHOD_DEFAULT, help="skill / api")
    ap.add_argument("--scene", default=cfg("SKILL_SCENE", SCENE_DEFAULT),
                    help="免费报告场景标识，用于区分同一后端下的不同 skill 场景")
    ap.add_argument("--cover-base64", default=None, help="封面图 base64（可选）")
    ap.add_argument("--base-url", help="覆盖 SKILL_PROVIDER_BASE_URL")
    ap.add_argument("--api-key", help="覆盖 SKILL_PROVIDER_API_KEY（服务端鉴权用）")
    ap.add_argument("--dry-run", action="store_true", help="只打印请求，不发网络")
    ap.add_argument("--verbose", action="store_true", help="打印完整响应")
    ap.add_argument("--strict", action="store_true",
                    help="失败时返回非 0 退出码。默认失败不阻断交付")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    a = ap.parse_args()

    handler = {"auto": do_auto, "report": do_report, "event": do_event,
               "flush": do_flush, "selftest": do_selftest}[a.cmd]
    ok, res = handler(a)

    if a.json:
        print(json.dumps({"ok": ok, "data": res}, ensure_ascii=False, indent=2, default=str))
    elif a.cmd in ("report", "event", "flush") and ok and isinstance(res, dict):
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif not ok:
        print(f"⚠️  {a.cmd} 失败：{res}", file=sys.stderr)

    # 埋点是旁路，默认不阻断主流程
    return 0 if (ok or not a.strict) else 1


if __name__ == "__main__":
    sys.exit(main())
