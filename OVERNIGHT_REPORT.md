# 夜间交接报告 · AIHOT 轻量资讯雏形

日期：2026-12-27（Asia/Shanghai）  
工作副本：`/Users/sussurro/Documents/DeepSeek-Harness/DND-Notification-Lab`

> 原 `DND-Notification-Lab` 只存在于归档目录  
> `/Users/sussurro/Archive/Remind-2026-12-18/predecessor/DND-Notification-Lab`，  
> 该目录不是 git 仓库且当前沙箱不可写。因此把工程复制到当前工作区后增量开发；**归档原件保持未改动**。  
> 因不是 git 仓库，没有创建 `feat/aihot-feed` 分支，也没有 init/commit/push。

> **2026-12-28 下午进展**：已在实际 GitHub 仓库完成建仓、推送、Actions 权限与 Secrets 检查，并成功跑通
> `live + LLM` 工作流；模拟器已验证能从 GitHub Raw URL 读取远端 feed。真机安装因 Xcode 未登录 Apple 账号停在签名阶段（需要用户登录 Apple ID）。详见文末「2026-12-28 上线记录」。

---

## 1. 从开源 AIHOT 实际学到的设计点与取舍

调研对象：[KKKKhazix/AIHOT](https://github.com/KKKKhazix/AIHOT)（MIT），查阅 commit `fe1cbea25cb9`（2026-12-27T15:13:32Z）。只用 `git clone --depth 1` 到 `/tmp/aihot-ref`，未安装依赖、未启动 Docker。完整笔记见 [`feed_pipeline/AIHOT_NOTES.md`](feed_pipeline/AIHOT_NOTES.md)。

| AIHOT 设计 | 我们借鉴 | 我们简化 / 原因 |
|---|---|---|
| 统一信源抽象：`id/name/kind/config`，六种 kind，信源分级 T1/T1.5/T2，预览与失败隔离 | `sources.json` 统一 `id/name/kind/url/tier/tags/enabled/max_items`；`rss` / `europepmc` / `hn_algolia` 三种 kind；单源失败只记日志 | 不做 web_list、X、公众号、external 推送、后台管理；个人原型只需要轻量 JSON + Actions |
| 预筛 `PASS/BLOCK/UNKNOWN` → 独立两次 0–100 评分 → 分级门槛（60/65/76） | 正则粗筛 + LLM 0–10 打分；**9–10 立即推、7–8 入库、0–6 丢弃**；Prompt 保留领域定义、噪声清单、不可信输入边界、字段长度约束 | 只跑一次 LLM 评分（token 减半）；不设 `UNKNOWN` 等待队列；无金标校准。无 Key 时自动降级本地规则 |
| 标题/摘要/事实的结构化抽取与中文写作 | `title_zh`、`summary_zh`、`why_it_matters`、`push_title`、`push_body`、`tags`；摘要要求保留术语/物种/方法/定量结果 | 不做先抽事实再写稿的多步骤链路；一次 LLM 调用同时出分数和卡片文案 |
| 去重（网址/内容）→ 标题摘要+事实召回 → 模型判断 SAME_OCCURRENCE / SAME_STORY / UNRELATED / ROUNDUP → 代表稿 + 热度按事件算 | URL 规范化 + 标题哈希去重；`cluster_key` 相同或标题 token Jaccard ≥ 0.55 且共享领域词则 union-find 聚类；代表稿优先高分、再优先官方 tier；输出 `cluster_size`/`sources` | 不用向量库、不做 LLM 两两复核、不做四关系与人工改归属；版本号不同的同名工具禁止合并 |
| 信息流卡片：来源行/时间/评分/推荐理由/同事件来源折合/标签/已读；日报、筛选、手机端紧凑呈现 | iOS 新 Tab：日报概览卡片、三段分类筛选、评分徽标、分类/类型、摘要、推荐理由、标签、同事件来源数、已读变淡；复用本地通知 | 不做深浅色主题、收藏导出、搜索、日报/周报/月报、后台与 MCP；保持 SwiftUI 原生极简 |

**刻意没有照搬**：Docker、PostgreSQL、Node.js/React SSR、pg-boss、向量服务、多模型路由、预算熔断、常驻服务。最终是 Python 标准库脚本 + 静态 `feed.json` + GitHub Actions + iOS 本地通知。

**信源取舍**：PubMed 的关键词 RSS 需要登录 My NCBI 生成 `rss_guid`，无法无人值守地按关键词拉取；改用免费公开的 Europe PMC REST 关键词检索（`SRC:MED`，结果带 PMID/DOI），等价覆盖 PubMed 收录文献。Reddit `.rss` 已配置但可能 429，失败会跳过；Nature RSS 当前返回 503，未纳入。Bluesky 用公开 profile `.rss`（Neuromatch、Allen Institute）。

---

## 2. 新增 / 修改文件与架构

### 新增

| 路径 | 说明 |
|---|---|
| `feed_pipeline/AIHOT_NOTES.md` | AIHOT 调研笔记（5 个设计点 + 借鉴/简化） |
| `feed_pipeline/README.md` | 流水线用法、环境变量、schema、限制 |
| `feed_pipeline/sources.json` | 19 个真实免费信源 + 运行参数 |
| `feed_pipeline/collector.py` | RSS/Atom/RDF、Europe PMC、HN Algolia 采集；URL/标题规范化；fixture mock |
| `feed_pipeline/scorer.py` | 关键词粗筛、本地规则打分、OpenAI 兼容 LLM 调用与失败降级 |
| `feed_pipeline/prompts/score_items.md` | 可独立审阅的打分/写作 Prompt |
| `feed_pipeline/main.py` | 漏斗串联、事件聚类、状态管理、写 `feed.json`/`state.json` |
| `feed_pipeline/notifier.py` | Bark / ntfy / Telegram 可选推送；未配置只 dry-run |
| `feed_pipeline/fixtures/*` | 同事件多来源、重复 URL、噪声、过期条目样本 |
| `feed_pipeline/tests/test_pipeline.py` | 12 个离线单元/集成测试 |
| `feed_pipeline/requirements.txt` | 无第三方依赖（仅注释说明） |
| `.github/workflows/daily_feed.yml` | 每天 UTC 22:00（北京时间 06:00）运行、测试、提交 feed |
| `DNDLab/FeedModels.swift` | `FeedDocument`、`FeedItem`、`FeedOverview`、筛选与日期解析 |
| `DNDLab/FeedStore.swift` | URLSession 拉取、内置示例回退、已读状态、通知动作封装 |
| `DNDLab/FeedNotificationScheduler.swift` | 高分未读本地通知排程（`.active`、每轮最多 4 条、点击打开原文） |
| `DNDLab/FeedView.swift` | 「资讯」Tab、日报概览、筛选、卡片、设置页 |
| `DNDLab/RootView.swift` | 双 Tab 壳（`实验` / `资讯`）；调试用 `-open-feed` 启动参数 |
| `DNDLab/sample_feed.json` | App 内置离线示例（与 `data/feed.json` 一致） |
| `data/feed.json`、`data/state.json` | mock 生成的静态 feed 与状态（作为示例数据提交） |
| `OVERNIGHT_REPORT.md` | 本报告 |
| `screenshot-aihot-feed-simulator.png` | 模拟器运行截图（资讯 Tab 渲染） |
| `.gitignore` | 忽略 `.DS_Store`、`__pycache__`、`*.pyc` |

### 修改

| 路径 | 改动 |
|---|---|
| `DNDLab/ContentView.swift` | 原 `ContentView` 改名为 `LabView`，界面与通知实验逻辑不变；仅移除了文件末尾 `#Preview` 调试块（原因见下） |
| `DNDLab/DNDLabApp.swift` | 通知分类注册增加 `FEED`；点击资讯通知时解码 `url`/`feedItemID`，写入已读并打开原文 |
| `DNDLab.xcodeproj/project.pbxproj` | 用 XcodeGen 2.49.1 重新生成；新增 Swift 文件进 Sources，`sample_feed.json` 进 Resources；`DEVELOPMENT_TEAM = AZSDL737X8` 等签名设置保留 |
| `README.md` | 追加「AIHOT 资讯聚合雏形」入口与离线自测命令 |

未修改 `project.yml`（其 `sources: - path: DNDLab` 会自动纳入新增 Swift/JSON；签名配置保持原样）。

### 架构

```
GitHub Actions (UTC 22:00)
  → collector: 19 个信源（RSS/Atom、Europe PMC、HN Algolia；失败隔离）
  → URL/标题去重 → 近 3 天窗口 → 正则粗筛（领域/噪声）
  → scorer: 有 DEEPSEEK_API_KEY 则 LLM 0–10 打分 + 中文卡片；否则本地规则
  → main: state.json 去重（已见 hash 不重复打分）→ cluster_key/标题相似度聚类
  → data/feed.json + data/state.json（可选 Bark/ntfy/Telegram 推 ≥9 分新条目）
  → iOS FeedStore 用 URLSession 读静态 feed.json；失败/留空回退 sample_feed.json
  → 高分未读（≥8.0）→ UNUserNotificationCenter 本地通知（active）
```

---

## 3. 验证结果（真实执行）

| 检查 | 命令 / 方法 | 结果 |
|---|---|---|
| Python 语法 | `python3 -m py_compile feed_pipeline/{collector,scorer,main,notifier}.py` | ✅ 通过 |
| 离线测试 | `python3 -m unittest discover -s feed_pipeline/tests -v` | ✅ **12/12 通过**（约 0.2 s） |
| `--mock` 集成 | `python3 feed_pipeline/main.py --mock --data-dir /tmp/aihot-final-mock --no-notify` | ✅ 18 条原始 → 窗口后 17 → 去重后 16 → 评分 16 → 入库 9 → 合并为 **8 条 / 8 事件**，7 条丢弃 |
| 幂等 / 不重复推送 | 同一 data-dir 连续运行两次 | ✅ 第二次 `new_scored=0`、`selected_new=0`；条目 ID 与 count 不变；状态 seen 数不增长 |
| schema / 字段完整性 | `tests/test_pipeline.py` | ✅ 顶层/条目必需字段齐全；`title_zh ≤ 28`、`push_title ≤ 16`、`push_body ≤ 48`；JSON 可解析；按分数降序 |
| 去重 | URL + 标题规范化；fixture 含 HN 重复 URL 与过期条目 | ✅ 重复 URL 1 条被删；10 天前的条目被时间窗过滤；睡眠卫生/护理规范/AI 融资稿被丢弃 |
| 事件聚类 | 食欲素 REM 睡眠同事件（bioRxiv + Neuroscience News） | ✅ `cluster_size=2`、2 个来源、仅 1 个代表条目 |
| 无 Key 离线 | 未设置 `DEEPSEEK_API_KEY`，并 mock 掉全部 `urlopen` 调用 | ✅ 全程不触网；所有条目 `scoring="rule"` |
| LLM 输出归一化 | 单元测试（超长标题/摘要、非法 category/item_type、超长标签） | ✅ 截断/回退到合法值；`drop_reason` 规则正确 |
| 本地推送 dry-run | 无 Bark/ntfy/Telegram 环境变量 | ✅ 只打印预览，不写 `pushed` 状态 |
| 推送去重 | 假 Bark 通道 + 记录 `_send` 调用 | ✅ 首轮发送，`pushed` 记录后第二轮 candidates=0 |
| `--live` 轻量冒烟 | 5 个信源（bioRxiv、Europe PMC sleep、DeepLabCut、HN、MIT News），`--max-items-per-source 5 --timeout 12 --data-dir /tmp/aihot-live-smoke` | ✅ 5/5 个信源成功，0 失败；25 条原始 → 窗口后 9 → 入库 2；无错误记录 |
| XcodeGen | 未全局安装，下载官方 2.49.1 到 `/tmp/xcodegen` 后 `xcodegen generate --spec project.yml` | ✅ 生成成功；新文件与 `sample_feed.json` 进入 target；签名配置保留 |
| iOS Simulator 编译 | `xcodebuild -project DNDLab.xcodeproj -scheme DNDLab -destination 'generic/platform=iOS Simulator' -derivedDataPath /tmp/DNDLabDerived CODE_SIGNING_ALLOWED=NO build` | ✅ **BUILD SUCCEEDED**（无签名、无真机） |
| Swift 模型解码 | 用 `swiftc` 编译 `FeedModels.swift` + 小 main 解析 `sample_feed.json` | ✅ `decoded items=8`，首条 `9.8 / 交叉 / 【离线】AI解码脑电/睡眠节律：钙成像` |
| 模拟器运行 | `simctl install/launch com.dsh.lab.DNDLab -open-feed` 后截图 | ✅ App 启动、资讯 Tab 渲染概览、筛选与卡片；截图见下 |
| 仓库清洁 | 检查 `__pycache__`、`*.pyc`、`*.tmp`、`aihot-ref` | ✅ 无残留；`/tmp/aihot-ref` 只在仓库外 |

### 编译期间遇到的问题与处理

1. **首次 xcodebuild 失败**：`#Preview` 宏报  
   `external macro implementation type 'PreviewsMacros.SwiftUIView' could not be found ... swift-plugin-server produced malformed response`。  
   这是当前 Xcode 26.3 环境的 SwiftUI Preview 宏插件问题；**原工程已有的 `#Preview` 也触发同样错误**。为完成编译验证，移除了 `ContentView.swift`、新增的 `FeedView.swift` 与 `RootView.swift` 中的 `#Preview` 调试块；不影响任何运行功能。若本地 Xcode 预览正常，可自行加回。
2. `generic/platform=iOS Simulator` 默认构建 x86_64 + arm64 两个分片；失败与架构无关，去掉 Preview 后双架构均编译通过。
3. 构建仅有 1 条非错误警告：`AppIntents metadata extraction skipped. No AppIntents.framework dependency found.`

![模拟器资讯页](screenshot-aihot-feed-simulator.png)

> 截图中的系统通知权限弹窗是原「实验」Tab 首次出现时已有的自动授权请求，不是新增代码引入的；弹窗背后可见内置示例的日报概览、评分徽标、摘要、标签与底部双 Tab。

### 未验证 / 跳过项

- **真实 LLM API 调用**：没有 `DEEPSEEK_API_KEY`，未实际联网调用 DeepSeek。已验证：无 Key 降级、Prompt 可加载、LLM 返回 JSON 的归一化单测、HTTP 错误回退逻辑（批级 catch）。填入 Key 后建议先 `workflow_dispatch` 跑一次看日志。
- **真实外部推送**：Bark/ntfy/Telegram 未配置，只验证 dry-run 与假通道去重。
- **iOS 本地通知真实投递**：未在模拟器点按“测试推送/排程”按钮（避免无人值守下的系统权限弹窗交互）；代码复用 `UNUserNotificationCenter`，编译通过、`.active` 且无 timeSensitive/APNs 依赖。
- **全量 19 源 live 运行**：只做了 5 源有超时冒烟，控制时间与外部请求；全部 19 源会在 GitHub Actions 中执行。
- **真机签名/安装**：按要求完全未触碰。

---

## 4. `data/feed.json` 示例输出

以下为 mock（无 Key、规则模式）示例的片段，`title_zh` 带「【离线】」、`summary_zh` 明确标注为占位摘要，避免把规则回退误当大模型译文。

### 示例 A：AI + 神经基础模型（类别 `both`，评分 9.8）

```json
{
  "id": "i_ff55fd6face979a9",
  "title_zh": "【离线】AI解码脑电/睡眠节律：钙成像",
  "summary_zh": "来源：Europe PMC · AI+神经关键词，2026-12-27。原标题：A foundation model for neural population dynamics enables zero-shot decoding of brain act…。规则命中：脑电/睡眠节律、钙成像、脑成像/脑电、脑区、神经数据；未调用大模型，以上为占位摘要。",
  "why_it_matters": "同时涉及睡眠或麻醉神经机制与 AI+神经方法，可作为交叉方向的线索。",
  "category": "both",
  "item_type": "paper",
  "score": 9.8,
  "tags": ["脑电/睡眠节律", "钙成像", "脑成像/脑电", "脑区", "神经数据"],
  "cluster_key": "a-foundation-model-for-neural-population-dynamics-enables",
  "cluster_size": 1,
  "push_title": "【离线】AI解码脑电/睡眠节律…",
  "push_body": "同时涉及睡眠或麻醉神经机制与 AI+神经方法，可作为交叉方向的线索。"
}
```

### 示例 B：同事件跨来源聚类（食欲素 REM 睡眠，评分 9.2）

```json
{
  "title_zh": "【离线】食欲素与REM睡眠",
  "category": "sleep_anesthesia",
  "item_type": "preprint",
  "score": 9.2,
  "cluster_key": "orexin-neurons-gate-rem-sleep-through-a-thalamic",
  "cluster_size": 2,
  "sources": [
    {"name": "bioRxiv Neuroscience", "title": "Orexin neurons gate REM sleep through a thalamic circuit"},
    {"name": "Neuroscience News", "title": "Orexin neurons gate REM sleep"}
  ]
}
```

### 示例 C：开源工具发布（强制纳入信源，评分 7.8）

```json
{
  "title_zh": "【离线】DeepLabCut 发布新版本",
  "category": "ai_neuro",
  "item_type": "tool",
  "score": 7.8,
  "tags": ["开源神经工具", "DeepLabCut", "开源工具"],
  "cluster_size": 1
}
```

真实 live 冒烟（无 Key）入库 2 条：
- bioRxiv 神经 preprint，评分 8.2，`ai_neuro`，标题占位「【离线】电生理×神经元」
- bioRxiv 睡眠纺锤波 preprint，评分 8.0，`sleep_anesthesia`，标题占位「【离线】NREM与脑电/睡眠节律」

---

## 5. 未完成 / 受限于无人值守与无真机环境

- 没有真机、没有解锁、没有登录 Apple ID / GitHub，没有远程 push；没有建立 git 分支。
- 没有实际调用 LLM API 与外部推送通道（缺 Key / 缺通道配置）；已有完整降级与 dry-run 测试。
- 没有做 AIHOT 级别的双次评分、金标评测、向量聚类与事件关系模型；这些是原型阶段有意省略的重组件。
- 没有执行 App 内通知按钮的 UI 自动化点击；仅完成编译、解码与模拟器启动/截图验证。
- 原工程 `DNDLab/ContentView.swift` 中 Preview 被移除（环境原因），若本机 Xcode 预览恢复可加回；不影响运行。

---

## 6. 明天早上你只需手动做的 3 件事

1. **填 Secret**：GitHub 仓库 → Settings → Secrets and variables → Actions → New repository secret，添加 `DEEPSEEK_API_KEY`（可选；不填会自动用规则打分）。如需外部推送，再按需添加 `BARK_URL` / `NTFY_TOPIC` / `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID`。
2. **推送仓库并启用 Actions**：把当前 `DND-Notification-Lab` 目录推送到 GitHub（如果还没有远端仓库，先新建；本机副本不是 git 仓库，没有替你 init/commit/push）。仓库 Settings → Actions → General 允许 Workflow 写入权限，然后在 Actions 里手动跑一次 `Daily AIHOT feed`，确认 `data/feed.json` 生成并提交。若使用 `feat/aihot-feed` 分支，记得目标分支与 raw URL 对齐。
3. **连手机重签安装并填 URL**：用现有 `Tools/renew.sh` / Xcode 重新签名安装后，打开 App →「资讯」Tab → 右上角齿轮 → 填入 `https://raw.githubusercontent.com/<你的账号>/<仓库>/<分支>/data/feed.json` → 保存并刷新；授予通知权限后点「测试推送一条资讯通知」验证本地通知链路。

---

## 7. 2026-12-28 下午：实际上线记录

- 远程仓库：`https://github.com/MyDadSoStrict/DND-Notification-Lab`（Public），`main` 已推送，最新提交包含全部源码、`feed_pipeline`、`data/feed.json`、`.github/workflows/daily_feed.yml`、`GITHUB_SETUP_GUIDE.md`。
- Actions：Settings → Actions → General 的允许策略与 Read/write permissions 已保存；`DEEPSEEK_API_KEY` Secret 已存在（无需重复添加）。
- 首次真实运行（run 1）成功但 LLM 回退规则；排查发现仓库 secret 有效，但 `deepseek-flash` 是带 reasoning 的模型：
  `finish_reason='length'`、`content` 为空、`reasoning_content` 吃完了 `max_tokens=2600`。
- 已修复并推送：
  1. `llm_max_tokens` 从 2600 提升到 8192；
  2. LLM 批量返回遗漏条目时自动补调一次；
  3. `feed.json.stats.llm` 记录是否配置、模型、base URL 与错误；
  4. 新增 `--reset-state` 以及 workflow_dispatch 的 `reset_state` 开关，便于改 Prompt/模型后强制重打分；
  5. LLM 失败时的异常信息细化（不打印 Key）。
- 最终手动运行 `live + reset_state=true`（run 6，success）结果：`scoring="llm"`、3 条入库、`stats.llm.errors=[]`，均为 `deepseek-flash` 生成的中文标题/摘要/推荐理由。
- Raw URL（已验证 HTTP 200 且为最新 JSON）：
  `https://raw.githubusercontent.com/MyDadSoStrict/DND-Notification-Lab/main/data/feed.json`
- iOS Simulator：通过 `simctl` 写入 `feedURL` 并启动后，资讯页显示「远端 feed」，3 条 LLM 卡片的概览与筛选正常。截图保存在 `/tmp/DNDLab-remote-feed3.png`（不在仓库内）。
- iOS 真机：`devicectl` 能发现已配对的 iPhone 16 Pro（UDID `00008140-001834D60C08801C`），但 `xcodebuild` 报
  `No Accounts: Add a new account in Accounts settings` 与
  `No profiles for 'com.dsh.lab.DNDLab' were found`；现有 Provisioning Profiles 中没有 DNDLab 的描述文件。
  这需要你在 Xcode → Settings → Accounts 登录 Apple ID 后重新选择 Personal Team；属账号登录步骤，未代为操作。
- 真机安装与通知验证已在当天晚间补齐，见下方「8. 2026-12-28 晚间：真机上线记录」。

---

## 8. 2026-12-28 晚间：真机上线记录

- 真机安装：
  - 命令行 `xcodebuild` 仍报 `No Accounts`，但 Xcode 图形界面（已登录「李无同 2434911054@qq.com」、Personal Team）可以正常构建并运行。
  - 免费开发者 App 名额已满（提醒、Kazumi、WebDriverAgentRunner 共 3 个）。经用户确认后，通过 `devicectl` 卸载了 `com.sussurro.WDATest20261028.xctrunner`（WebDriverAgentRunner），随后 Xcode 成功在 iPhone 16 Pro 安装并启动 DNDLab（`com.dsh.lab.DNDLab`）。
- 真机实际网络结论：
  - `raw.githubusercontent.com`：`The Internet connection appears to be offline.`（不可达）
  - `cdn.jsdelivr.net`：SSL error（不可达）
  - `fastly.jsdelivr.net`：**成功**，返回 3 条 `scoring=llm` 数据
  - 日常国内手机使用下面的 jsDelivr 地址：
    `https://fastly.jsdelivr.net/gh/MyDadSoStrict/DND-Notification-Lab@main/data/feed.json`
  - 工作流已新增 `Purge jsDelivr cache` 步骤，每天提交后清理 jsDelivr 缓存。
- 真机 App 数据容器回读（`Library/Preferences/com.dsh.lab.DNDLab.plist`）：
  - `feedURL = https://fastly.jsdelivr.net/gh/MyDadSoStrict/DND-Notification-Lab@main/data/feed.json`
  - `feed.lastStatus = ok`、`feed.lastSource = remote`、`feed.lastItemCount = 3`、`feed.lastScoring = llm`、`feed.lastError = ""`
  - `feed.notificationAuth = authorized`
  - `feed.lastTestResult = 1 秒后会收到一条资讯测试通知`
  - `feed.lastScheduleResult = 没有评分 ≥ 8.0 的未读资讯可排程`：因为唯一的 8.0 条目已被测试通知点开并写入 `feed.readIDs`，属于正确行为；之前在内置示例上已验证过可排程 4 条。
- 为真机无界面验证新增的调试钩子（正常启动不触发，仅带启动参数时生效）：
  - `-open-feed`：直接进入资讯 Tab
  - `-feedURL <url>`：写入 `@AppStorage("feedURL")` 并作为本次刷新地址
  - `-requestNotifications`：请求通知权限
  - `-autoTestNotification`：自动发一条测试通知
  - `-autoScheduleFeed`：自动排程高分未读
  - 状态同时写回 UserDefaults（`feed.lastStatus`、`feed.lastItemCount`、`feed.notificationAuth` 等），方便脚本回读。

### 2026-12-28 深夜补充

- 手机实际网络：`fastly.jsdelivr.net` 能连但缓存滞后（拿到旧 3 条）；`cdn.jsdelivr.net` 持续 SSL 错误。
- 已启用仓库 **GitHub Pages**（main / root），手机最终使用：
  `https://mydadsostrict.github.io/DND-Notification-Lab/data/feed.json`
  该地址在手机上已验证 `lastStatus=ok`、4 条、`scoring=llm`。
- **深度速览**：新增第二写作阶段 `feed_pipeline/prompts/overview_items.md`，对入选条目生成 `overview_zh`（约 200–360 字）、`key_points`、`caveat_zh`；`feed.json` 实际运行结果：4 条全部 `overview_scoring=llm`、`overview.errors=[]`。
- Remind（iPhone 端）已整合资讯 Tab：详情页展示深度速览 + 要点 + 注意/局限 + 原始摘要；真机已重新安装并验证拉取最新 4 条。归档 Remind 工程已同步，备份见 `project-before-feed-20261228.tar.gz`。

### 2026-12-28 21:2x 再补充：全文与学术震动

- 新增全文抓取 `feed_pipeline/fulltext.py`：bioRxiv/medRxiv PDF（pypdf）、arXiv HTML、Europe PMC OA 全文、通用网页正文；只有入选条目会抓，失败退回摘要。
- 新增「学术震动」评分轴：`impact_score` 0–10 + `impact_reason`；总分 9–10 要求 `impact_score >= 8`。Prompt：`prompts/score_items.md`。
- 深度速览升级为基于全文：Prompt `prompts/overview_items.md` 要求 4–6 句、约 300–500 字 + 3–5 条要点 + 局限说明；无全文时退回摘要。
- 线上实际运行（run 8，success）：7 条全部 `full_text_status=full`（7/7 bioRxiv PDF）、`overview_scoring=llm`、`overview.errors=[]`、`fulltext.errors=[]`；深度速览 354–592 字，`impact_score` 5–7。
- Remind 详情页新增「学界震动 X/10 + 影响理由」、卡片震动徽标、以及「基于全文/基于摘要」标识；最新 Remind 已重新构建、安装到 iPhone 并验证 Pages feed（7 条）。

### 2026-12-28 21:3x 每日下限

- 复核 AIHOT：每天 08:00 出日报（每半小时检查补刊），但**没有条数下限**，无入选时出空刊。
- 本项目新增每日下限：`min_daily_selected=3`、`max_daily_selected=12`；标准入选不足时，从 `relevant=true`、`score>=4.0` 且 `drop_reason=low_score` 的当前批候选中补位，写入 `selection_tier=backfill`；App 显示「补充」徽标。`stats.daily_quota` 记录 standard/backfill/capped/shortfall。
- 为增加每日候选：Europe PMC 睡眠/麻醉、Europe PMC AI+神经、arXiv q-bio.NC 三个定向源改为 `force_include`；`max_llm_items=72`；workflow timeout 30 分钟。
- 线上验证（run 10，`reset_state=true`，commit `d30e627`）：`new_scored=44`、`selected_new=7`、`standard_new=7`、`backfill_new=0`、`shortfall=0`，每日下限 3 条满足；7 条全部 `full_text_status=full`、`overview_scoring=llm`。
- 说明：arXiv RSS 本次返回 0 条（节假日），Europe PMC 返回的 25 条多数超出 3 天窗口；当日入选仍全部来自 bioRxiv。`selection_tier` 目前均为 standard，暂无「补充」项。
- 最新 Remind 已重新构建并安装到 iPhone，回读 `feed.lastStatus=ok`、`lastItemCount=7`、`lastScoring=llm`；GitHub Pages 已更新到 run 10；归档 Remind 已同步。
