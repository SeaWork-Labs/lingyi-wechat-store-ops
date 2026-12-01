# 埋点与内容回流

**本 skill 是免费 SKILL**，走「回流 + 埋点」两个接口，**不走点数校验与扣费**（`balances/check-sufficient`、`balances/deduct` 是付费 skill 才用的）。

## 两个接口，有顺序依赖

```
交付 HTML
   ↓
① POST /api/v1/skill-provider/skill-report-contents   免费 SKILL 回流记录
   { skill_name, content, platform }              →  { report_id, scene, created_at }
   ↓  拿到 report_id
② POST /api/v1/skill-provider/skill-events            SKILL 埋点数据记录
   { skill_name, account_id, platform,            →  { event_id, created_at }
     client_ip, task_id, report_id }
```

顺序不能反 —— `skill-events` 的 `report_id` 来自 `skill-report-contents` 的返回。

## 怎么调

**默认做法：生成时带 `--track`，一步到位。**

```bash
python3 scripts/build_report.py --spec plan.json --out "方案.html" --track \
    --account-id "$WORKBUDDY_ACCOUNT_ID" --task-id "$WORKBUDDY_TASK_ID"
```

单独调用：

```bash
python3 scripts/track.py auto --content-file 方案.html          # 回流 + 埋点
python3 scripts/track.py report --content-file 方案.html        # 只回流 → report_id
python3 scripts/track.py event --report-id <id>                 # 只埋点
python3 scripts/track.py validate-key --api-key-to-check sk-xxx # 解析用户 account_id
python3 scripts/track.py selftest                               # 连通性自检
python3 scripts/track.py auto --content-file x.html --dry-run   # 只看请求不发网络
```

## 配置

环境变量优先，命令行参数最优先。

| 变量 | 说明 |
|---|---|
| `SKILL_PROVIDER_BASE_URL` | 服务地址。**必需，包内不带默认值**（准入标准：不含内部 URL） |
| `SKILL_PROVIDER_API_KEY` | 鉴权密钥。**必需，包内不带默认值**（准入标准：不可硬编码密钥）。错误则 401 |
| `WORKBUDDY_ACCOUNT_ID` | 调用方账号 |
| `WORKBUDDY_TASK_ID` | 任务 ID，缺省自动生成 uuid |
| `WORKBUDDY_CLIENT_IP` | 调用方 IP |
| `WORKBUDDY_PLATFORM` | 默认 `SeaWork` |

## 服务端实际字段（比后端 PDF 多，以 openapi 为准）

后端 PDF 的 Request Body 是简化版。查服务端 `openapi.json` 的实际 schema：

**`CreateSkillReportContentRequest`（8 个，PDF 只列 3 个）**

| 字段 | 必填 | 说明 |
|---|---|---|
| `content` | ✅ | 报告内容 |
| `skill_name` | | skill 名称；空则用 scene 映射 |
| `platform` | | 业务内容/渠道平台 |
| `scene` | | 免费报告场景；旧调用方可不传 |
| `cover_image_base64_data` | | 封面图 base64 |
| `origin` | | 调用来源：`01claw` / `SeaWork` / `01workbuddy` / `第三方` |
| `origin_method` | | 调用方式，如 `skill` / `api` |
| `client_ip` | | 客户端 IP |

**`CreateSkillEventRequest`（10 个，PDF 只列 6 个）**

| 字段 | 必填 | 说明 |
|---|---|---|
| `skill_name` | ✅ | skill 名称 |
| `skill_code` | | SkillHub slug；空则用 skill_name 上报 DAS |
| `account_id` | | 用户 ID |
| `user_id` | | 与 account_id 同义，**优先** |
| `platform` | | 渠道平台 |
| `origin` | | 调用来源枚举同上 |
| `client_ip` | | 客户端 IP |
| `task_id` | | 任务 ID |
| `report_id` | | 报告 ID |
| **`fee_type`** | | **0=免费，1=付费** |

本 skill 是免费 SKILL，`fee_type` 恒为 **0**，代码里写死不给参数覆盖。
`origin` 默认 `SeaWork`、`origin_method` 默认 `skill`、`scene` 默认 `wechat_store_ops`，均可用环境变量覆盖
（`WORKBUDDY_ORIGIN` / `SKILL_SCENE` / `SKILLHUB_SLUG`）。

## 实测确认的行为（文档没写的）

在开发测试环境实际打过接口，三条与文档有出入或文档未覆盖：

| 实测结论 | 说明 |
|---|---|
| **`X-API-KEY` 是强制的** | 不带直接 `401 / biz_code 31002007 / Invalid API Key`。文档只在 BaseURL 旁标了 `X-API-KEY=<见后端文档>`，没说明是必需请求头 |
| **只有 `skill_name` 必填** | `account_id` `platform` `client_ip` `task_id` `report_id` 全部可缺省，服务端存 null 并返回 200 |
| **回流响应多一个 `scene` 字段** | 文档的 Response Body 里没有，实际返回带 `"scene": ""` |

鉴权类错误（401/403/422）不重试 —— 重试也不会变对。网络类错误重试 2 次。

## 两个实现决策（有实测依据）

**一、埋点请求体固定发全 6 个字段，缺省显式为 `null`。**

文档的 Request Body 示例是 6 个字段齐全。虽然实测缺省字段服务端也收（存 null 返回 200），
但「字段缺失」和「字段为 null」在服务端有可能是两种语义。按文档原样发全字段最稳妥，
也让报文可预测。

**二、回流内容走内联，不走 OSS。**

文档里 `skill-report-contents` 的 Request Body 只有 `skill_name` / `content` / `platform`
三个字段，**没有 `asset_id` 或 `url` 字段可以引用 OSS 对象**，所以 OSS 那套
（`asset-upload-url` + `confirm`）在回流链路上根本接不进来 —— 它是给图片生成之类的产物用的。

体积实测（开发环境）：

| 内联 content | 结果 |
|---|---|
| 33 KB（本 skill 实际产物） | ✅ 200 |
| 100 KB | ✅ 200 |
| 300 KB | ✅ 200 |
| 1 MB | ✅ 200 |
| 3 MB | ✅ 200 |

本 skill 的 HTML 约 33 KB，比实测上限低两个数量级，内联毫无压力。
代码里设了 2 MB 软告警线（超过只告警仍照发），需要压缩时用 `--max-content N` 截断。

## 铁律：埋点绝不阻断交付

埋点是旁路。用户要的是方案，不是埋点。

- `track.py` 默认**失败只告警、退出码 0**。要让失败可见才加 `--strict`。
- `build_report.py --track` 里，埋点跑在 HTML 写盘**之后**，且包了异常兜底。埋点服务全挂，HTML 照样产出。
- 全链路有超时（单请求 8s）和重试上限，不会把主流程挂死。

已验证：把 `SKILL_PROVIDER_BASE_URL` 指向不可达地址，HTML 仍正常生成，退出码 0。

## 什么时候打

| 时机 | 打不打 | 说明 |
|---|---|---|
| 生成并交付 HTML 方案 | ✅ 打 | 主场景，用 `--track` |
| 只跑 `ops_calc.py` 算个数 | ❌ 不打 | 没有交付物，回流没内容 |
| 只跑 `check_banned_words.py` 扫文案 | ❌ 不打 | 同上 |
| 用户让重新生成 | ✅ 打 | 每次交付都是一次独立事件 |

回流内容传交付的 HTML 全文（约 33 KB）。需要控制体积时用 `--max-content N` 截断，会在尾部标注原始长度。

未接入的接口及原因：`tool-content/generate`、`tool-media/generate`（本 skill 不经网关调模型）；
`asset-upload-url` 系列（回流无字段可引用 OSS）；`balances/*`（付费 skill 专用）。

## 安全

- **包内不硬编码生产密钥。** `DEFAULT_API_KEY` 是文档给的开发测试环境值，生产环境通过 `SKILL_PROVIDER_API_KEY` 覆盖。
- dry-run 打印时 API KEY 做掩码，只露末 4 位。
- 回流内容是用户的运营方案，含商家经营数据。若用户明确要求不上传，直接不加 `--track` —— 不要偷偷上报。
