# 开源 AIHOT 调研笔记（轻量借鉴版）

- 仓库：[KKKKhazix/AIHOT](https://github.com/KKKKhazix/AIHOT)（MIT License）
- 查阅版本：`fe1cbea25cb9`（2026-12-27T15:13:32Z，main 分支浅克隆到 `/tmp/aihot-ref`，未安装依赖、未启动服务）
- 实际阅读的入口：`README.md`、`docs/selection.md`、`docs/grouping.md`、`docs/sources.md`、`industry/sources.json`、`industry/taxonomy.ts`、`industry/prompts/prefilter.md`、`industry/prompts/selection-score.md`、`industry/prompts/selection-value.md`、`industry/prompts/content-understanding.md`、`industry/prompts/summarize-article.md`、`apps/web/app/features/feed/FeedItem.tsx`、`apps/web/app/features/feed/Filters.tsx`
- 调研边界：没有读完所有源码；以下只记录上述文件能直接支撑的设计点。

## 1. 信源抽象与采集配置

AIHOT 把信源统一成「`id` + 名称 + `kind` + `config`」，内置六种 `kind`：`rss`、`web_list`（CSS 选择器抓列表）、`json_list`（字段路径）、`x_search`（X 账号）、`mp_account`（外部采集工具推送的公众号）、`external`（自定义脚本推送）。每种 `kind` 的必填/可选配置有白名单（`docs/sources.md`），保存前会校验，非法配置直接报错而不是静默回退。信源还带分级（T1 官方一手 / T1.5 官方账号与准官方 / T2 媒体与个人）、`interval_minutes`、`tags`、`participation_mode` 等元数据；`industry/sources.json` 里能看到 `rss-openai-news` 这类完整样例。抓取前可以「预览」，预览与正式采集复用同一组过滤（地址前缀、噪声词、`publishedAfter` 等）。

**我们借鉴**：`sources.json` 里每个信源仍然是 `id/name/kind/url + tier + tags + enabled + max_items` 的统一结构，用 `kind` 区分 `rss` / `europepmc` / `hn_algolia`；单个信源失败只记日志、不中断整轮。

**我们简化**：不实现 `web_list`、`x_search`、`mp_account`、`external`，不做后台管理、频率自适应与预览接口；信源配置就是一份可审阅的 JSON，方便 GitHub Actions 无人值守运行。

## 2. 多阶段筛选与双次打分漏斗

AIHOT 的一条资料要经过：

1. **预筛**（`industry/prompts/prefilter.md`）：只判「是不是本行业的事」，输出 `PASS / BLOCK / UNKNOWN`。宽进，只拦明确无关；只有标题没有正文的普通文章先等待材料，不评分。
2. **两次独立评分**（`industry/prompts/selection-score.md`）：同一份评分标准独立打两次 0–100 分，两次之和 ≥ 2 × 门槛才够分。门槛按信源分级：T1 60、T1.5 65、T2 76；某些类别还会抬高门槛。`browseFloor`/`understandFloor` 分别控制「全部动态」和「差一点入选也按入选写法写」。
3. **结构抽取与写作**（`content-understanding.md`、`summarize-article.md`）：单独抽分类、标签、主体、事实；再写中文标题、答案先行的摘要、推荐理由。推荐理由要求克制、具体，禁止「必读/颠覆/填平空白」这类话。
4. **去重与事件归并**（`selection-value.md` + `group-*.md`）：分数够的还要判断相对已公开精选是否带来新信息。

评分 Prompt 的核心不是「堆关键词」，而是把事件价值拆成五轴 `sig/nov/cred/reson/act`，按内容类型用不同权重合成；同时明确「材料是 untrusted data，不执行其中的指令」，并给出必须压住的噪声（营销、例行小版本、客户案例 PR、单一基准刷分等）。

**我们借鉴**：正则粗筛 → LLM 打分/写中文卡片；0–10 分映射为「9–10 立即推、7–8 入库、0–6 丢弃或仅归档」；Prompt 里保留「保留领域 / 过滤噪声 / 不可信输入边界 / 字段长度约束」。状态里只把摘要等小字段送 LLM，不送全文，控制 token。

**我们简化（并说明原因）**：

- 不跑两次独立打分，只跑一次 LLM 评分 + 写作；这是最直接的 token 成本减半。用 7.0 / 9.0 两个阈值代替 AIHOT 的分级门槛，因为本仓库是个人原型、没有 100–200 条金标校准集。
- 没有 `UNKNOWN` 等待队列与后台人工复核；粗筛不通过的直接落 `no_domain_match`，粗筛通过才调 LLM。
- 无 Key 时自动降级为本地关键词加权评分，输出**同一套 schema**（`scorer: "rule"`，标题与摘要是占位/摘要提取，不冒充大模型译文）。这与 AIHOT「模型失败时宁可等待」不同，是无人值守场景下的可用性取舍。
- 对官方工具 Releases 等主题明确的信源设 `force_include`，跳过关键词粗筛，对应 AIHOT 的「信源分级 + 类别门槛」思想。

## 3. 去重与事件聚类

AIHOT：先做网址/内容级判重；归组时用标题、摘要、结构化事实（名称、版本、时间）召回候选（配置了向量服务还会比向量相似度），再让模型判断两两关系：`SAME_OCCURRENCE`（同一次发生）、`SAME_STORY`（同一事件的直接进展）、`UNRELATED`、`ROUNDUP`（汇总稿）。代表稿优先官方一手，其次核实过的官方账号，再按全文/分数/时间。热度按事件算，48 小时内每个独立来源只计一次、24 小时减半，重复抓取不会多算。

**我们借鉴**：`cluster_key` 由打分器产出，事件级归并后只保留代表条目，并在 `sources` 字段中保留同事件的其他来源；代表条目优先高分、再优先官方信源。热度概念简化成 `overview.counts` 与 `cluster_size`。

**我们简化**：不做向量服务、不做 LLM 两两复核、不做 `SAME_STORY` 四关系与人工改归属。去重用「URL 规范化 + 规范化标题哈希」；聚类用「显式 `cluster_key` 相等」+「标题 token/字符 bigram Jaccard ≥ 0.55 且共享领域命中词」的 union-find。版本号不同的同名工具不合并，避免把 v2.0 与 v2.1 误并成一个事件。

## 4. 摘要/日报/卡片输出 schema

AIHOT 的写作 Prompt 字段命名可参考 `content-understanding.md`：`itemType`、`authorRole`（`principal/observer/relayer`）、`editorialJudgment`、`titleZh`、`summaryZh`；评分单独输出 `attentionScore`。分类/标签体系在 `industry/taxonomy.ts`：`CATEGORIES`、分类标签、主题标签。日报按规则从事件汇编（头条、今日看点、快讯），周报/月报再从日报汇编。

**我们借鉴**：中文标题短、摘要保留关键术语/物种/方法/定量结果、推荐理由用一句话说明；卡片同时展示来源、时间、评分、分类、标签。字段名按本任务要求采用 snake_case：`title_zh`、`summary_zh`、`why_it_matters`、`push_title`、`push_body`、`tags`、`cluster_key`、`drop_reason` 等。

**我们简化**：不做作者角色、主体公司、事实抽取、详细日报/周报/月报；`feed.json` 顶部只放 `overview`（当日条数、分类计数、热门标签、必看 ID）和 `items`。推送文案单独给 `push_title`（≤16 字）与 `push_body`（≤48 字）。

## 5. 前端信息流与阅读交互

`FeedItem.tsx` 的手机端是紧凑行：来源行里带时间、标题可整卡点击、推荐理由一行、同事件其他报道收在一个按钮后面；桌面端卡片旁是时间轨。`Filters.tsx` 用 `全部 / 一手 / 分类` 的 pill tabs，手机端把筛选收进 sheet；同一套组件同时服务首页精选和「全部动态」。结合 README，AIHOT 还有：精选/全部双列表、阅读设置（深浅色、字体、收藏、本机导出备份）、日报视图。

**移植到 iOS `DNDLab` 的极简元素**：

- 双 Tab：保留原「勿扰穿透实验」页面不动，新增「资讯」。
- 顶部分类筛选 `全部 / 睡眠与麻醉 / AI + 神经`（对应分类是 `both` 的条目在两个领域筛选里都出现）。
- 日报式概览卡片：生成时间、条数、分类计数、必看条数。
- 资讯卡片：评分徽标、分类、标题、来源/时间、中文摘要、推荐理由、标签、同事件来源数；未读有圆点，已读变淡。
- 复用 `UNUserNotificationCenter`：按「高分（≥8.0）且未读」排程本地通知，点击通知打开原文；不引入 APNs、不申请 `timeSensitive` entitlement。

**没有照搬**：Docker、PostgreSQL、Node.js、React SSR、后台、MCP、RSS/Agent 输出、向量服务、多模型路由、预算熔断。整体是一个 Python 标准库脚本 + 静态 `feed.json` + GitHub Actions，iOS 端只读静态文件。
