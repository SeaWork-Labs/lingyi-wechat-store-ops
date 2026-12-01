#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
微信小店文案合规扫描器

扫描商品标题、详情页、直播话术、推客素材中的违禁词/极限词，输出命中位置与合规替代写法。

用法:
    python3 check_banned_words.py <文件路径> [<文件路径> ...]
    python3 check_banned_words.py --text "全网最低价 买二送一"
    echo "文案内容" | python3 check_banned_words.py -
    python3 check_banned_words.py --scope shopname --text "XX旗舰店"

参数:
    --text TEXT      直接扫描一段文本
    --scope SCOPE    扫描范围: all(默认) / product(商品文案) / shopname(店铺命名) / live(直播话术)
    --json           以 JSON 输出，便于程序处理
    --quiet          只输出命中项，不输出统计摘要

退出码:
    0 = 无命中
    1 = 命中 high 级（必改，会导致驳回或处罚）
    2 = 仅命中 medium/low 级（建议改）

说明:
    本词库基于《广告法》《微信小店命名规则》《微信小店「发布违禁信息」实施细则》公开条款整理，
    不等同于平台完整清单。未命中不代表一定合规，最终以平台审核结果为准。
"""

import argparse
import json
import re
import sys

# (关键词, 分类, 严重度, 替代写法建议)
# scope: p=商品文案 s=店铺命名 l=直播话术；多个 scope 用组合字符串
RULES = [
    # ---------- 绝对化用语（广告法，高危） ----------
    ("最好", "绝对化用语·最字类", "high", "psl", "改为「较受欢迎」「本店热销」"),
    ("最佳", "绝对化用语·最字类", "high", "psl", "改为「推荐款」「适合…的选择」"),
    ("最优", "绝对化用语·最字类", "high", "psl", "改为「优选」"),
    ("最低价", "绝对化用语·最字类", "high", "psl", "删除，改为具体价格或「本店活动价」"),
    ("最高级", "绝对化用语·最字类", "high", "psl", "删除"),
    ("最便宜", "绝对化用语·最字类", "high", "psl", "删除"),
    ("最先进", "绝对化用语·最字类", "high", "psl", "改为「新一代」"),
    ("最新技术", "绝对化用语·最字类", "high", "psl", "改为「新技术」"),
    ("全网最低", "绝对化用语+虚假促销", "high", "psl", "删除，无法举证且属极限词"),
    ("史上最", "绝对化用语·最字类", "high", "psl", "删除"),
    ("第一品牌", "绝对化用语·一字类", "high", "psl", "删除或改为「热销品牌」"),
    ("排名第一", "绝对化用语·一字类", "high", "psl", "删除，除非有权威出处并可举证"),
    ("销量第一", "绝对化用语·一字类", "high", "psl", "改为「热销款」「多人回购」"),
    ("独一无二", "绝对化用语·一字类", "high", "psl", "改为「独特设计」"),
    ("唯一", "绝对化用语·一字类", "high", "psl", "删除或改为「少见的」"),
    ("国家级", "绝对化用语·级字类", "high", "psl", "删除，除非有对应认证"),
    ("世界级", "绝对化用语·级字类", "high", "psl", "删除"),
    ("顶级", "绝对化用语·级字类", "high", "psl", "改为「精选」「高规格」"),
    ("殿堂级", "绝对化用语·级字类", "high", "psl", "删除"),
    ("极品", "绝对化用语·级字类", "high", "psl", "改为「优选」"),
    ("王牌", "绝对化用语·级字类", "medium", "psl", "改为「主推款」"),
    ("史无前例", "绝对化用语·首字类", "high", "psl", "删除"),
    ("绝无仅有", "绝对化用语·首字类", "high", "psl", "删除"),
    ("填补空白", "绝对化用语·首字类", "high", "psl", "删除，除非可举证"),
    ("首选", "绝对化用语·首字类", "medium", "psl", "改为「推荐」"),
    ("国家免检", "权威暗示", "high", "psl", "删除，该制度已废止"),
    ("驰名商标", "权威暗示", "high", "psl", "删除，不得用于商业宣传"),
    ("领导品牌", "权威暗示", "high", "psl", "删除"),
    ("专家推荐", "权威暗示", "high", "psl", "删除，除非有可举证的具体背书"),
    ("永久", "绝对化用语·时间类", "high", "psl", "改为明确期限，如「质保 2 年」"),
    ("终身保修", "绝对化用语·时间类", "high", "psl", "改为「质保 X 年」"),
    ("一辈子", "绝对化用语·时间类", "medium", "psl", "改为具体期限"),
    ("100%有效", "效果绝对化", "high", "psl", "删除"),
    ("百分百", "效果绝对化", "high", "psl", "删除或改为具体数据并注明出处"),
    ("包治", "效果绝对化", "high", "psl", "删除"),

    # ---------- 虚假促销与价格 ----------
    ("历史最低", "虚假促销", "high", "psl", "删除"),
    ("史上最低", "虚假促销", "high", "psl", "删除"),
    ("跳楼价", "虚假促销", "medium", "psl", "改为「活动价」"),
    ("清仓甩卖", "虚假促销", "low", "psl", "改为「清仓」并确保真实"),
    ("亏本", "虚假促销", "medium", "psl", "删除，难以举证"),
    ("秒杀全网", "虚假促销", "high", "psl", "删除"),
    ("限时抢购最后", "虚假促销·虚假紧迫", "medium", "l", "确保倒计时真实，否则删除"),
    ("仅剩最后", "虚假促销·虚假库存", "medium", "l", "确保库存数字真实"),
    ("马上就没了", "虚假促销·虚假紧迫", "medium", "l", "确保真实，否则改为「库存有限」"),

    # ---------- 功效与宣称 ----------
    ("治疗", "功效宣称·疾病", "high", "psl", "删除，非药品不得宣称治疗"),
    ("治愈", "功效宣称·疾病", "high", "psl", "删除"),
    ("根治", "功效宣称·疾病", "high", "psl", "删除"),
    ("断根", "功效宣称·疾病", "high", "psl", "删除"),
    ("抗癌", "功效宣称·疾病", "high", "psl", "删除"),
    ("防癌", "功效宣称·疾病", "high", "psl", "删除"),
    ("降血压", "功效宣称·疾病", "high", "psl", "删除"),
    ("降血糖", "功效宣称·疾病", "high", "psl", "删除"),
    ("消炎", "功效宣称·疾病", "high", "psl", "删除"),
    ("杀菌", "功效宣称·疾病", "high", "psl", "需消毒产品资质，否则改为「清洁」"),
    ("药用", "功效宣称·医疗术语", "high", "psl", "删除"),
    ("处方", "功效宣称·医疗术语", "high", "psl", "删除"),
    ("临床验证", "功效宣称·医疗术语", "high", "psl", "删除，除非有可公示的报告"),
    ("减肥", "功效宣称·保健", "high", "psl", "需保健食品批号并按批准功能表述"),
    ("丰胸", "功效宣称·保健", "high", "psl", "删除"),
    ("壮阳", "功效宣称·保健", "high", "psl", "删除"),
    ("排毒", "功效宣称·保健", "high", "psl", "删除"),
    ("延年益寿", "功效宣称·保健", "high", "psl", "删除"),
    ("祛斑", "功效宣称·化妆品越界", "high", "psl", "需特殊化妆品注册证"),
    ("美白", "功效宣称·化妆品越界", "high", "psl", "需特殊化妆品注册证，否则改为「提亮」"),
    ("生发", "功效宣称·化妆品越界", "high", "psl", "需特证"),
    ("除皱", "功效宣称·化妆品越界", "high", "psl", "改为「紧致」等非医美表述"),
    ("有机", "认证类宣称", "high", "ps", "需有机认证证书，否则删除"),
    ("纯天然", "认证类宣称", "high", "psl", "删除，无法定标准"),
    ("零添加", "认证类宣称", "high", "psl", "删除或改为具体「不添加XX」并可举证"),
    ("无添加", "认证类宣称", "high", "psl", "同上"),
    ("医生推荐", "功效宣称·婴幼儿等", "high", "psl", "删除"),
    ("宝宝专用", "功效宣称·婴幼儿等", "medium", "ps", "需资质，否则改为「适合婴幼儿」"),

    # ---------- 店铺命名专属（《微信小店命名规则》） ----------
    ("旗舰", "店铺命名禁用·权威暗示", "high", "s", "删除，命名规则明令禁止"),
    ("官旗", "店铺命名禁用·权威暗示", "high", "s", "删除"),
    ("专卖", "店铺命名禁用·权威暗示", "high", "s", "删除"),
    ("专营", "店铺命名禁用·权威暗示", "high", "s", "删除"),
    ("官方", "店铺命名禁用·权威暗示", "high", "s", "删除"),
    ("直营", "店铺命名禁用·权威暗示", "high", "s", "删除"),
    ("官方认证", "店铺命名禁用·权威暗示", "high", "s", "删除"),
    ("官方授权", "店铺命名禁用·权威暗示", "high", "s", "删除"),
    ("特批", "店铺命名禁用·权威暗示", "high", "s", "删除"),
    ("特许经营", "店铺命名禁用·权威暗示", "high", "s", "删除"),
    ("特约经销", "店铺命名禁用·权威暗示", "high", "s", "删除"),
    ("满减", "店铺命名禁用·促销词", "high", "s", "店铺名不得含促销字样"),
    ("打折", "店铺命名禁用·促销词", "high", "s", "店铺名不得含促销字样"),
    ("折扣", "店铺命名禁用·促销词", "high", "s", "店铺名不得含促销字样"),
    ("满赠", "店铺命名禁用·促销词", "high", "s", "店铺名不得含促销字样"),

    # ---------- 诱导与站外 ----------
    ("加微信", "站外引流", "high", "psl", "删除，商品/详情/话术中露出即违规"),
    ("加V", "站外引流", "high", "psl", "删除"),
    ("私聊", "站外引流", "high", "psl", "删除"),
    ("私下转账", "站外引流", "high", "psl", "删除"),
    ("站外", "站外引流", "medium", "psl", "检查上下文，勿引导脱离平台交易"),
    ("好评返现", "操纵评价", "high", "psl", "删除，属操纵评价"),
    ("五星好评送", "操纵评价", "high", "psl", "删除"),
    ("扫码加群", "站外引流", "high", "p", "商品图/详情不得含二维码与联系方式"),

    # ---------- 其他高风险 ----------
    ("专利产品", "无依据宣称", "medium", "psl", "需注明专利号，否则删除"),
    ("获奖", "无依据宣称", "low", "psl", "需可出示证书"),
    ("原装进口", "无依据宣称", "medium", "ps", "需报关单与中文标签支撑"),
    ("代言", "肖像与代言", "medium", "psl", "需授权，禁止名人代言暗示"),
    ("比同行", "贬低竞争对手", "medium", "psl", "删除，禁止贬低竞品"),
]

SCOPE_MAP = {"product": "p", "shopname": "s", "live": "l"}
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}
SEVERITY_LABEL = {"high": "必改", "medium": "建议改", "low": "留意"}


def scan(text, scope="all"):
    """返回命中列表，每项含 word/category/severity/suggestion/line/col/context。"""
    hits = []
    lines = text.split("\n")
    scope_flag = SCOPE_MAP.get(scope)

    for word, category, severity, applies, suggestion in RULES:
        if scope_flag and scope_flag not in applies:
            continue
        for lineno, line in enumerate(lines, 1):
            for m in re.finditer(re.escape(word), line):
                start, end = m.start(), m.end()
                ctx_from = max(0, start - 12)
                ctx_to = min(len(line), end + 12)
                context = line[ctx_from:ctx_to].strip()
                hits.append({
                    "word": word,
                    "category": category,
                    "severity": severity,
                    "suggestion": suggestion,
                    "line": lineno,
                    "col": start + 1,
                    "context": context,
                })

    hits.sort(key=lambda h: (SEVERITY_ORDER[h["severity"]], h["line"], h["col"]))
    return hits


def dedupe_report(hits):
    """按 词+严重度 聚合，便于阅读。"""
    grouped = {}
    for h in hits:
        key = (h["severity"], h["word"])
        grouped.setdefault(key, {
            "word": h["word"],
            "category": h["category"],
            "severity": h["severity"],
            "suggestion": h["suggestion"],
            "count": 0,
            "locations": [],
        })
        grouped[key]["count"] += 1
        if len(grouped[key]["locations"]) < 5:
            grouped[key]["locations"].append(
                {"line": h["line"], "col": h["col"], "context": h["context"]}
            )
    return sorted(grouped.values(), key=lambda g: (SEVERITY_ORDER[g["severity"]], -g["count"]))


def print_report(source, groups, quiet=False):
    if not groups:
        if not quiet:
            print(f"✅ {source}：未命中词库中的违禁词/极限词")
        return

    print(f"\n{'=' * 60}")
    print(f"扫描对象：{source}")
    print(f"{'=' * 60}")

    for g in groups:
        mark = {"high": "🔴", "medium": "🟡", "low": "⚪"}[g["severity"]]
        print(f"\n{mark} [{SEVERITY_LABEL[g['severity']]}] 「{g['word']}」 × {g['count']}  —— {g['category']}")
        print(f"   改法：{g['suggestion']}")
        for loc in g["locations"]:
            print(f"   · 第 {loc['line']} 行第 {loc['col']} 列：…{loc['context']}…")
        if g["count"] > len(g["locations"]):
            print(f"   · （另有 {g['count'] - len(g['locations'])} 处未列出）")

    if not quiet:
        high = sum(g["count"] for g in groups if g["severity"] == "high")
        med = sum(g["count"] for g in groups if g["severity"] == "medium")
        low = sum(g["count"] for g in groups if g["severity"] == "low")
        print(f"\n{'-' * 60}")
        print(f"合计：必改 {high} 处 / 建议改 {med} 处 / 留意 {low} 处")
        if high:
            print("⚠️  存在必改项，提交审核前务必修改，否则大概率驳回或触发违规处罚。")


def main():
    ap = argparse.ArgumentParser(
        description="微信小店文案合规扫描器",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("files", nargs="*", help="待扫描的文件路径，用 - 表示标准输入")
    ap.add_argument("--text", help="直接扫描一段文本")
    ap.add_argument("--scope", default="all",
                    choices=["all", "product", "shopname", "live"],
                    help="扫描范围，默认 all")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出")
    ap.add_argument("--quiet", action="store_true", help="只输出命中项")
    args = ap.parse_args()

    targets = []
    if args.text:
        targets.append(("--text", args.text))
    for path in args.files:
        if path == "-":
            targets.append(("<stdin>", sys.stdin.read()))
        else:
            try:
                with open(path, "r", encoding="utf-8") as f:
                    targets.append((path, f.read()))
            except OSError as e:
                print(f"读取失败 {path}: {e}", file=sys.stderr)
                return 2

    if not targets:
        ap.print_help()
        return 0

    all_results = []
    worst = None
    for source, text in targets:
        hits = scan(text, args.scope)
        groups = dedupe_report(hits)
        all_results.append({"source": source, "findings": groups})
        for g in groups:
            if worst is None or SEVERITY_ORDER[g["severity"]] < SEVERITY_ORDER[worst]:
                worst = g["severity"]
        if not args.json:
            print_report(source, groups, args.quiet)

    if args.json:
        print(json.dumps(all_results, ensure_ascii=False, indent=2))

    if not args.json and not args.quiet:
        print("\n注：词库基于公开规则整理，非平台完整清单。未命中不代表一定合规，以平台审核结果为准。")

    if worst == "high":
        return 1
    if worst in ("medium", "low"):
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
