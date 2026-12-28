# feed_pipeline — 轻量 AIHOT 风格资讯流水线

为「提醒」/DNDLab 的「资讯」Tab 生成静态 `data/feed.json`。以 Python 标准库为主，仅额外使用 `pypdf` 提取 bioRxiv/medRxiv 的 PDF 全文；不依赖 Docker、PostgreSQL 或常驻服务。

设计来源与取舍见 [AIHOT_NOTES.md](AIHOT_NOTES.md)。核心漏斗：

```
sources.json → collector（RSS/Atom/Europe PMC/HN，失败隔离）
→ URL/标题去重 → 时间窗口 → 正则粗筛 → LLM 或本地规则打分（含学术震动 impact_score）
→ 仅对入选条目抓全文（bioRxiv PDF / arXiv HTML / Europe PMC / 网页正文）
→ LLM 深度速览（基于全文，失败降级摘要） → cluster_key + 标题相似度聚类
→ data/feed.json + data/state.json → 可选推送
```

## 目录

| 路径 | 作用 |
|---|---|
| `sources.json` | 19 个公开信源与运行参数（窗口、阈值、模型、推送上限） |
| `collector.py` | 采集 RSS/Atom/RDF、Europe PMC 关键词 API、HN Algolia；URL/标题规范化与去重 |
| `scorer.py` | 领域/噪声关键词规则、本地规则打分、OpenAI 兼容 LLM 打分与降级 |
| `fulltext.py` | 入选条目全文抓取：bioRxiv/medRxiv PDF（pypdf）、arXiv HTML、Europe PMC OA XML、通用网页正文 |
| `prompts/score_items.md` | LLM 筛选/打分/中文卡片 Prompt（可独立审阅） |
| `prompts/overview_items.md` | LLM 深度速览 Prompt（基于全文，生成 overview/key_points/caveat） |
| `main.py` | 状态合并、聚类、输出 `feed.json` / `state.json`、调用推送 |
| `notifier.py` | 可选 Bark / ntfy / Telegram；未配置时只打印 dry-run 预览 |
| `fixtures/` | 离线样本：同事件多来源、重复 URL、噪声、过期条目 |
| `tests/test_pipeline.py` | 12 个离线单元/集成测试 |

数据输出到仓库根目录的 `data/feed.json` 与 `data/state.json`；iOS 端内置 `DNDLab/sample_feed.json`（由 mock 输出复制而来）。

## 无 Key 离线跑通

```bash
cd DND-Notification-Lab

# 语法检查
python3 -m py_compile feed_pipeline/collector.py feed_pipeline/scorer.py feed_pipeline/main.py feed_pipeline/notifier.py

# 12 个离线测试
python3 -m unittest discover -s feed_pipeline/tests -v

# mock 流水线（固定时钟 2026-12-28 06:00 +08，不联网、不调 LLM）
python3 feed_pipeline/main.py --mock --no-notify

# 写入别处，避免覆盖仓库的 data/
python3 feed_pipeline/main.py --mock --data-dir /tmp/aihot-data --no-notify
```

mock 模式下日期是固定的，所以重复运行得到相同条目与相同 `generated_at`；同目录第二次运行 `stats.new_scored` 为 0，状态里 `seen` 不会增长。

## 在线运行

```bash
# 不带 DEEPSEEK_API_KEY：自动降级为本地规则打分
python3 feed_pipeline/main.py --live --no-notify

# 带 Key：调用 OpenAI 兼容接口（默认 DeepSeek / deepseek-flash）
DEEPSEEK_API_KEY=xxx python3 feed_pipeline/main.py --live

# 限定少量信源做冒烟
python3 feed_pipeline/main.py --live \
  --only-source biorxiv-neuroscience --only-source europepmc-sleep \
  --only-source deeplabcut-releases --only-source hn-neuroai \
  --only-source mit-news-neuroscience \
  --max-items-per-source 5 --timeout 12 \
  --data-dir /tmp/aihot-live-smoke --no-notify
```

单个信源请求失败会记录到日志和 `feed.json.stats.errors`，不会中断其它信源。`--no-llm` 可强制本地规则；`--now` 可覆盖时钟；`--window-days` 可覆盖时间窗。

## 环境变量

| 变量 | 作用 |
|---|---|
| `DEEPSEEK_API_KEY` | 存在且非空时启用 LLM；缺失/调用失败自动回退规则 |
| `LLM_MODEL` / `DEEPSEEK_MODEL` | 默认 `deepseek-flash` |
| `LLM_BASE_URL` / `DEEPSEEK_BASE_URL` | 默认 `https://api.deepseek.com/v1` |
| `LLM_TIMEOUT` | LLM 请求超时秒数（默认 45） |
| `BARK_URL` | 配置后通过 Bark 推送 |
| `NTFY_TOPIC`、`NTFY_URL` | 配置 topic 后通过 ntfy 推送（默认 `https://ntfy.sh`） |
| `TELEGRAM_BOT_TOKEN`、`TELEGRAM_CHAT_ID` | 配置后通过 Telegram Bot 推送 |
| `PUSH_MIN_SCORE` | 可选，默认取 `sources.json` 的 `score_push = 9.0` |

LLM 只用于通过粗筛且未在 `state.json` 出现过的候选，单条只送标题 + 截断摘要（≤700 字符）；默认每轮最多 48 条、每批 8 条。可在 `sources.json.settings` 调整。若 API 调用失败，当前批自动回退本地规则；已见条目不会重复调用。

## 数据文件

`data/feed.json` 主要字段：

- 顶层：`generated_at`、`version`、`mode`、`scoring`、`window_days`、`overview`、`items`、`clusters`、`stats`
- `overview`：`title`、`date`、`summary`、`total`、`counts`（`sleep_anesthesia` / `ai_neuro` / `both`）、`top_tags`、`headline_ids`
- 条目基础字段：`id`、`hash`、`title`、`title_zh`、`url`、`published_at`、`source`、`summary_original`、`summary_zh`、`why_it_matters`、`push_title`、`push_body`、`category`、`item_type`、`score`、`relevant`、`tags`、`cluster_key`、`cluster_size`、`sources`、`drop_reason`、`scoring`、`scorer_model`、`matched_terms`
- 学术震动：`impact_score`（0–10）、`impact_reason`（依据）
- 深度速览：`overview_zh`、`key_points`、`caveat_zh`、`overview_scoring`、`overview_model`、`overview_version`
- 全文状态：`full_text_status`（`full` / `abstract`）、`full_text_source`、`full_text_chars`

`data/state.json`：`seen` 记录每个处理过的 hash（`selected` / `dropped`，选中项缓存完整 item 供后续日报重建），`pushed` 记录已成功推送的 hash。保留 14 天。

## 阈值与降级

- `score_select = 7.0`：`relevant && score >= 7` 进入资讯流；`9–10` 为「立即推」档。总分 9–10 必须 `impact_score >= 8`（Prompt 与解析器双重约束）。
- `impact_score = 0–10`：单独的「学术震动」轴；9–10 范式级、7–8 子领域重要推进、5–6 扎实但较窄、3–4 增量、0–2 无影响。
- `score_push = 9.0`：可选外部推送只推 ≥9 且未推过的条目，每轮最多 3 条。
- iOS 端对「未读且 ≥8.0」的条目排程序列本地通知，每轮最多 4 条。
- **每日下限**：`min_daily_selected = 3`。标准入选不足 3 条时，从 `relevant=true`、`score >= backfill_min_score(4.0)` 且 `drop_reason=low_score` 的当前批候选中按分数补足，补位项标记 `selection_tier=backfill`（App 显示「补充」徽标）；单轮最多 `max_daily_selected = 12` 条。`stats.daily_quota` 记录 standard/backfill/capped/shortfall。
- **扩大每日候选**：Europe PMC 睡眠/麻醉、Europe PMC AI+神经、arXiv q-bio.NC 设为 `force_include`（这些定向查询本身就是目标领域，交给 LLM 做噪声过滤）；`max_llm_items = 72`。

## GitHub Actions

工作流 [`.github/workflows/daily_feed.yml`](../.github/workflows/daily_feed.yml)：

- 每天 `0 22 * * *` UTC（北京时间 06:00）运行，也可手动 `workflow_dispatch`。
- 自动运行离线测试，再跑 `--live`，把 `data/feed.json` / `data/state.json` 变更提交回当前分支。
- 需要的 Secrets：`DEEPSEEK_API_KEY`（可选）、`BARK_URL`（可选）、`NTFY_TOPIC`（可选）、`TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID`（可选）。
- 所需 Variables：`LLM_MODEL`、`LLM_BASE_URL`（均可选）。
- 仓库 Settings → Actions → General 需允许 Workflow 写入权限；如分支有保护规则，需放行 GitHub Actions bot。
- 推送 HTML/JSON 可直接用 `https://raw.githubusercontent.com/<user>/<repo>/<branch>/data/feed.json` 作为 iOS 端的 `feedURL`。

## 已知取舍与限制

- **PubMed 关键词 RSS**：PubMed 的 RSS 需要登录 My NCBI 生成 `rss_guid`，无法用关键词 URL 无人值守拉取。这里改用 Europe PMC 关键词检索 API（`SRC:MED`，结果带 PMID/DOI），等价覆盖 PubMed 收录文献，并在 `feed.json.source.kind` 中标记为 `europepmc`。
- **Reddit**：`rss` 源已配置，但 Reddit 对部分出口会返回 429；失败只记录、不影响其它源。需要稳定社区输入时可改用 Bluesky 或 HN。
- **Nature/ScienceDaily**：Nature RSS 在本环境返回 503，未纳入；ScienceDaily 使用可用的 `mind_brain/neuroscience.xml` 与 `health_medicine/sleep_disorders.xml`。
- **LLM 质量**：没有 AIHOT 的双次评分、金标校准与事件关系复核；离线规则标题带「【离线】」前缀且摘要为占位提取，只用于保证无 Key 时全流程可运行。
- **聚类**：`cluster_key` + 标题 Jaccard；没有向量库。版本号不同的同名工具不会合并。
- **时区**：`generated_at` 为 UTC；`overview.date` 按北京时间（UTC+8）生成。
