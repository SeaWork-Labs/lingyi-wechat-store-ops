# 交付形态：HTML 界面

**本 skill 的最终产出是 HTML 界面，不是 md 文档。** 用户拿到的应该是一个可以直接打开、深浅色自适应、能勾选、能悬浮看细节、能打印的方案界面。

md 只是中间产物。任何"我给你写一份方案文档"的结尾都是不合格的交付。

## 流程

```
读 references/ 定内容 → 用 scripts/ops_calc.py 算数 → 写 spec.json → build_report.py 渲染 → 报告文件路径
```

```bash
python3 scripts/build_report.py --spec /tmp/plan.json --out "618大促作战计划.html"
python3 scripts/build_report.py --schema     # 忘了字段就看这个
```

产物是单文件、零依赖、可直接发给店主的 HTML。

## 什么场景配什么区块

| 场景 | 推荐区块顺序 |
|---|---|
| **日常运营 SOP** | tiles(核心指标) → steps(一天节奏) → checklist(日清单) → checklist(周/月) → callout(红线) → kv(内控阈值) |
| **商品上架** | steps(上架全流程) → table(货盘角色与毛利) → stack(单件成本拆解) → checklist(上架自检) → callout(驳回排查顺序) |
| **活动策划** | hero(活动目标) → tiles(保本数字) → table(货盘) → stack(成本) → timeline(T-N 排期) → checklist(上线前实测) → callout(叠加规则) |
| **大促战役** | hero(周期 GMV) → tiles(三道闸) → callout(报名顺序) → table(货盘) → stack(成本) → gantt(五段式) → timeline(分段动作) → bars(渠道拆分) → checklist(T-1 自检) → kv(口径) |
| **会员/私域** | tiles(沉淀率等) → steps(五步走) → table(四层分层与动作) → bars(各触点贡献) → checklist(沉淀动作) → kv(指标口径) |
| **冷启动** | hero(30天目标) → callout(认知纠正) → steps(三条路径) → gantt(前四周) → timeline(周动作) → checklist(开店四件事) |
| **数据复盘** | hero(达成率) → tiles(核心指标) → bars(渠道贡献) → stack(成本与毛利) → table(商品表现) → timeline(下期3件事) → callout(结论) |

## 区块速查

> **单一事实源：字段定义以 `scripts/build_report.py --schema` 为准。**
> 本表只讲用途与约束，不重复定义字段；两者冲突时以 `--schema` 为准。

| 区块 | 用途 | 关键约束 |
|---|---|---|
| `section` | 分节标题 | 用它把长方案切成 3–6 节 |
| `tiles` | 关键数字卡 | 一组 3–4 个；`tone` 用 good/bad 标好坏 |
| `steps` | 编号流程 | 顺序有意义时用，否则用 table |
| `timeline` | 排期 | 每条必须有 `criterion`(判定标准) 和 `owner`(责任人)；有风险的加 `risk` 会标红 |
| `gantt` | 阶段跨度 | 最多 5 段（有序色阶只有 5 级）；`start`/`span` 用同一单位 |
| `checklist` | 可勾选清单 | 交互式，勾选有计数；分组不超过 5 组 |
| `table` | 通用表 | 数字列在 `align` 里标 `right` |
| `bars` | 横向条形 | 单系列单一颜色；`max` 留出余量，别让最长条顶到轴末端 |
| `stack` | 构成拆解 | **最多 6 项**（分类色板 6 槽）；超了就合并成「其他」 |
| `callout` | 提示框 | `warn` 注意 / `risk` 红线 / `good` 结论 / `info` 补充 |
| `kv` | 键值清单 | 放指标口径、配置项 —— 让方案可复核 |

## 硬规则

- **hero 整页只允许一个。** 它是这个方案的主数字（目标 GMV、达成率）。没有明确主数字就不要 hero。
- **stack 最多 6 项。** 分类色板只有 6 个校验过的槽位，第 7 个颜色不安全。合并成「其他」。
- **gantt 最多 5 段。** 有序蓝阶 5 级。
- **timeline 每条都要有判定标准。** 写不出"做到什么算完成"的动作，说明这条没想清楚，删掉或重写。
- **数字必须来自 `ops_calc.py`，不要手填。** 保本价、满减分摊、ROI、GMV 倒推全部脚本算。
- **文案入 spec 前先扫。** 方案里给店主的商品文案、直播话术，先过 `check_banned_words.py`。
- **footer 写时效声明。** 平台规则高频修订，注明"以后台/规则中心最新版本为准"。

## 生成器自己保证的事（不用操心）

- 深浅色双模式，配色经 `validate_palette.js` 六项检查
- 图表内嵌标签按填充亮度自动取白字或墨字
- 标签放不下就不放，交给图例和 tooltip —— 不会裁字
- 每个图表都有 tooltip、键盘 focus 态、表格视图
- 打印时自动展开所有表格、隐藏按钮

## 反面例子

```
❌ 只输出一段 md 方案，末尾问"需要我整理成文档吗"
❌ 输出 HTML 但数字是估的
❌ timeline 里写"加强内容运营"这种没有判定标准的动作
❌ stack 塞 9 个成本项
❌ 整页放 3 个 hero
```

## 完整示例

`references/example-spec.json` 是一份跑通的 618 大促作战计划，18 个区块，覆盖全部 11 种类型。改它比从零写快。
