#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
微信小店运营测算工具集

四个子命令，覆盖做方案时最容易算错的四类账：

    margin  单品保本让利上限与真实毛利（含技术服务费、佣金、物流、退货损耗）
    split   跨店满减的商家承担成本（按券后金额占比分摊）
    gmv     GMV 目标倒推（流量 × 转化率 × 客单价）
    roi     活动/战役真实 ROI

用法示例:
    python3 ops_calc.py margin --price 199 --cost 80 --fee-rate 0.05 \
        --commission-rate 0.10 --shipping 8 --return-loss 6 --discount 30
    python3 ops_calc.py split --prices 150,100 --reduce 20 --merchant-share 0.6
    python3 ops_calc.py gmv --target 500000 --uv 20000 --cvr 0.02 --aov 150
    python3 ops_calc.py roi --incremental-gmv 300000 --discount-total 40000 \
        --ad-spend 25000 --commission 30000

所有金额单位为元，比率用小数（0.05 = 5%）或百分数（5% / 5%%）均可。
加 --json 输出结构化结果。
"""

import argparse
import json
import sys


def parse_rate(v):
    """接受 0.05 / 5% / 5 三种写法，统一返回小数。裸数字 >1 视为百分数。"""
    if v is None:
        return 0.0
    s = str(v).strip().rstrip("%")
    x = float(s)
    if str(v).strip().endswith("%"):
        return x / 100.0
    return x / 100.0 if x > 1 else x


def money(x):
    return f"{x:,.2f}"


# ---------------------------------------------------------------- margin
def cmd_margin(a):
    price = a.price
    cost = a.cost
    f = parse_rate(a.fee_rate)
    c = parse_rate(a.commission_rate)
    ship = a.shipping
    rloss = a.return_loss
    variable_rate = f + c

    if variable_rate >= 1:
        print("错误：技术服务费率 + 佣金率 ≥ 100%，无解。", file=sys.stderr)
        return 2

    fixed = cost + ship + rloss
    # 保本：P*(1 - f - c) = cost + ship + rloss
    breakeven_price = fixed / (1 - variable_rate)
    max_discount = price - breakeven_price

    result = {
        "原价": price,
        "保本到手价": round(breakeven_price, 2),
        "保本让利上限": round(max_discount, 2),
        "可让利比例": round(max_discount / price, 4) if price else 0,
    }

    print(f"\n{'=' * 56}")
    print("单品保本测算")
    print(f"{'=' * 56}")
    print(f"  原价            {money(price)} 元")
    print(f"  货品成本        {money(cost)} 元")
    print(f"  技术服务费率    {f * 100:.2f}%")
    print(f"  佣金率          {c * 100:.2f}%")
    print(f"  物流            {money(ship)} 元")
    print(f"  退货损耗摊销    {money(rloss)} 元")
    print(f"{'-' * 56}")
    print(f"  保本到手价      {money(breakeven_price)} 元  ← 低于此价即亏")
    print(f"  保本让利上限    {money(max_discount)} 元  （原价的 {max_discount / price * 100:.1f}%）"
          if price else "")

    if max_discount <= 0:
        print("\n  ⚠️  原价已低于保本线，这个品不做活动都在亏，先改成本或提价。")

    if a.discount is not None:
        d = a.discount
        final = price - d
        fee = final * f
        comm = final * c
        profit = final - cost - fee - comm - ship - rloss
        margin_rate = profit / final if final else 0

        result.update({
            "实际让利": d,
            "到手价": round(final, 2),
            "技术服务费": round(fee, 2),
            "佣金": round(comm, 2),
            "单件毛利": round(profit, 2),
            "毛利率": round(margin_rate, 4),
        })

        print(f"\n{'-' * 56}")
        print(f"  实际让利        {money(d)} 元")
        print(f"  到手价          {money(final)} 元")
        print(f"    － 货品成本    {money(cost)}")
        print(f"    － 技术服务费  {money(fee)}")
        print(f"    － 佣金        {money(comm)}")
        print(f"    － 物流        {money(ship)}")
        print(f"    － 退货损耗    {money(rloss)}")
        print(f"  单件毛利        {money(profit)} 元   毛利率 {margin_rate * 100:.1f}%")
        if profit < 0 and max_discount > 0:
            print(f"\n  🔴 亏损 {money(-profit)} 元/件。让利需压到 {money(max_discount)} 元以内才保本。")
        elif profit < 0:
            print(f"\n  🔴 亏损 {money(-profit)} 元/件。原价 {money(price)} 已低于保本到手价 "
                  f"{money(breakeven_price)}，让利多少都亏 —— 只能降成本或提价。")
        elif margin_rate < 0.1:
            print("\n  🟡 毛利率低于 10%，退货率稍高就会转负，谨慎放量。")
        else:
            print("\n  ✅ 毛利为正。")

        if a.qty:
            print(f"\n  按预估销量 {a.qty} 件：总毛利 {money(profit * a.qty)} 元")
            result["预估销量"] = a.qty
            result["总毛利"] = round(profit * a.qty, 2)

    print("\n提示：技术服务费以【结算时间】的费率为准，跨费率新规生效日的订单需单独测算。\n")
    return result


# ---------------------------------------------------------------- split
def cmd_split(a):
    prices = [float(x) for x in a.prices.split(",") if x.strip()]
    if not prices:
        print("错误：--prices 不能为空", file=sys.stderr)
        return 2
    reduce_amt = a.reduce
    share = parse_rate(a.merchant_share)
    total = sum(prices)

    if reduce_amt > total:
        print(f"警告：满减金额 {money(reduce_amt)} 超过订单券后总额 {money(total)}。", file=sys.stderr)

    print(f"\n{'=' * 68}")
    print("跨店满减分摊测算")
    print(f"{'=' * 68}")
    print(f"  券后总额 {money(total)} 元　满减 {money(reduce_amt)} 元　商家承担比例 {share * 100:.0f}%\n")
    print(f"  {'商品':<6}{'券后价':>12}{'占比':>9}{'分摊满减':>12}{'商家承担':>12}{'结算金额':>12}")
    print(f"  {'-' * 65}")

    items = []
    for i, p in enumerate(prices, 1):
        ratio = p / total if total else 0
        allocated = reduce_amt * ratio
        borne = allocated * share
        settle = p - borne
        items.append({
            "商品": f"商品{i}",
            "券后价": round(p, 2),
            "占比": round(ratio, 4),
            "分摊满减": round(allocated, 2),
            "商家承担": round(borne, 2),
            "结算金额": round(settle, 2),
        })
        print(f"  商品{i:<3}{money(p):>12}{ratio * 100:>8.1f}%{money(allocated):>12}"
              f"{money(borne):>12}{money(settle):>12}")

    total_borne = sum(x["商家承担"] for x in items)
    total_settle = sum(x["结算金额"] for x in items)
    print(f"  {'-' * 65}")
    print(f"  {'合计':<6}{money(total):>12}{'100.0%':>9}{money(reduce_amt):>12}"
          f"{money(total_borne):>12}{money(total_settle):>12}")
    print(f"\n  商家实际承担让利 {money(total_borne)} 元，占券后总额 {total_borne / total * 100:.2f}%")
    print("  注：用户被减免的金额由商家承担让利，商家不获得对应现金收入。")
    print("  生效满减的订单，活动商品技术服务费率可减至 1%（需店铺评分持续 ≥4.4）。\n")

    return {"券后总额": total, "满减": reduce_amt, "商家承担比例": share,
            "明细": items, "商家承担合计": round(total_borne, 2),
            "结算合计": round(total_settle, 2)}


# ---------------------------------------------------------------- gmv
def cmd_gmv(a):
    uv, cvr, aov = a.uv, parse_rate(a.cvr), a.aov
    current = uv * cvr * aov
    target = a.target
    gap = target - current
    ratio = target / current if current else float("inf")

    print(f"\n{'=' * 56}")
    print("GMV 目标倒推（GMV = 流量 × 转化率 × 客单价）")
    print(f"{'=' * 56}")
    print(f"  当前 UV {uv:,.0f}　转化率 {cvr * 100:.2f}%　客单价 {money(aov)} 元")
    print(f"  当前 GMV        {money(current)} 元")
    print(f"  目标 GMV        {money(target)} 元")
    print(f"  缺口            {money(gap)} 元　需增长 {(ratio - 1) * 100:.1f}%")
    print(f"{'-' * 56}")
    print("  单变量达成路径（其余两项不变）：")
    need_uv = target / (cvr * aov) if cvr * aov else float("inf")
    need_cvr = target / (uv * aov) if uv * aov else float("inf")
    need_aov = target / (uv * cvr) if uv * cvr else float("inf")
    print(f"    只提流量    → UV 需达 {need_uv:,.0f}（+{need_uv - uv:,.0f}，×{need_uv / uv:.2f}）")
    print(f"    只提转化率  → 转化率需达 {need_cvr * 100:.2f}%（×{need_cvr / cvr:.2f}）")
    print(f"    只提客单价  → 客单价需达 {money(need_aov)} 元（×{need_aov / aov:.2f}）")

    # 均摊：三项各提升同样倍数
    k = ratio ** (1 / 3) if current > 0 else float("inf")
    print(f"\n  三项均摊提升（各 ×{k:.3f}，即各 +{(k - 1) * 100:.1f}%）：")
    print(f"    UV {uv * k:,.0f}　转化率 {cvr * k * 100:.2f}%　客单价 {money(aov * k)} 元")
    print("\n  建议：新店优先提流量，成熟店优先提转化率与客单价。")
    print("  老客复购 GMV 要单独拆出来看，别混在总 GMV 里。\n")

    return {
        "当前": {"UV": uv, "转化率": cvr, "客单价": aov, "GMV": round(current, 2)},
        "目标GMV": target, "缺口": round(gap, 2), "增长倍数": round(ratio, 4),
        "单变量路径": {"需要UV": round(need_uv, 0), "需要转化率": round(need_cvr, 6),
                       "需要客单价": round(need_aov, 2)},
        "均摊系数": round(k, 4),
    }


# ---------------------------------------------------------------- roi
def cmd_roi(a):
    invest = a.discount_total + a.ad_spend + a.commission + a.other
    roi = a.incremental_gmv / invest if invest else float("inf")

    print(f"\n{'=' * 56}")
    print("活动 ROI 测算")
    print(f"{'=' * 56}")
    print(f"  增量 GMV        {money(a.incremental_gmv)} 元")
    print(f"{'-' * 56}")
    print(f"  让利总额        {money(a.discount_total)} 元")
    print(f"  投放费用        {money(a.ad_spend)} 元")
    print(f"  佣金支出        {money(a.commission)} 元")
    if a.other:
        print(f"  其他费用        {money(a.other)} 元")
    print(f"  投入合计        {money(invest)} 元")
    print(f"{'-' * 56}")
    print(f"  ROI             {roi:.2f}")

    if a.gross_margin_rate is not None:
        gm = parse_rate(a.gross_margin_rate)
        gross = a.incremental_gmv * gm
        net = gross - invest
        print(f"\n  按毛利率 {gm * 100:.1f}% 计：")
        print(f"    增量毛利      {money(gross)} 元")
        print(f"    净收益        {money(net)} 元")
        breakeven_roi = 1 / gm if gm else float("inf")
        print(f"    保本 ROI 线   {breakeven_roi:.2f}　（当前 {roi:.2f}）")
        if net < 0:
            print(f"\n  🔴 净亏 {money(-net)} 元。ROI 需做到 {breakeven_roi:.2f} 以上才保本。")
        else:
            print(f"\n  ✅ 净赚 {money(net)} 元。")

    print("\n  提醒：让利总额须含跨店满减商家承担部分；成本别漏算退货损耗。\n")

    return {"增量GMV": a.incremental_gmv, "投入合计": round(invest, 2), "ROI": round(roi, 4)}


def main():
    ap = argparse.ArgumentParser(
        description="微信小店运营测算工具集",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    ap.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    sub = ap.add_subparsers(dest="cmd", required=True)

    m = sub.add_parser("margin", help="单品保本让利上限与真实毛利")
    m.add_argument("--price", type=float, required=True, help="原价（元）")
    m.add_argument("--cost", type=float, required=True, help="货品成本（元）")
    m.add_argument("--fee-rate", default="0", help="技术服务费率，如 0.05 或 5%%")
    m.add_argument("--commission-rate", default="0", help="达人/推客佣金率")
    m.add_argument("--shipping", type=float, default=0.0, help="单件物流成本（元）")
    m.add_argument("--return-loss", type=float, default=0.0, help="单件退货损耗摊销（元）")
    m.add_argument("--discount", type=float, help="实际让利金额（元），给了才算毛利")
    m.add_argument("--qty", type=int, help="预估销量，用于算总毛利")

    s = sub.add_parser("split", help="跨店满减商家承担成本分摊")
    s.add_argument("--prices", required=True, help="各商品券后价，逗号分隔，如 150,100")
    s.add_argument("--reduce", type=float, required=True, help="满减金额（元）")
    s.add_argument("--merchant-share", default="1", help="商家承担比例，如 0.6 或 60%%")

    g = sub.add_parser("gmv", help="GMV 目标倒推")
    g.add_argument("--target", type=float, required=True, help="目标 GMV（元）")
    g.add_argument("--uv", type=float, required=True, help="当前访问人数")
    g.add_argument("--cvr", required=True, help="当前转化率，如 0.02 或 2%%")
    g.add_argument("--aov", type=float, required=True, help="当前客单价（元）")

    r = sub.add_parser("roi", help="活动 ROI")
    r.add_argument("--incremental-gmv", type=float, required=True, help="活动期增量 GMV（元）")
    r.add_argument("--discount-total", type=float, default=0.0, help="让利总额，含满减商家承担部分")
    r.add_argument("--ad-spend", type=float, default=0.0, help="投放费用（元）")
    r.add_argument("--commission", type=float, default=0.0, help="佣金支出（元）")
    r.add_argument("--other", type=float, default=0.0, help="其他费用（元）")
    r.add_argument("--gross-margin-rate", help="商品毛利率，给了才算净收益与保本 ROI")

    a = ap.parse_args()
    handler = {"margin": cmd_margin, "split": cmd_split, "gmv": cmd_gmv, "roi": cmd_roi}[a.cmd]
    result = handler(a)

    if isinstance(result, int):
        return result
    if a.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
