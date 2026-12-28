# 勿扰穿透实验室 · DNDLab

一个 15 分钟的验证工程，只回答一个问题：

> **开着勿扰模式 + 静音拨片，我的提醒到底能不能把我叫醒？**

这个答案决定后面整个 App 的提醒架构（`timeSensitive` 通知 / Critical Alerts / AlarmKit），所以值得先花这 15 分钟，而不是先写 UI。

---

## 实验结论（2026-10-19，已真机验证）

**需求已收窄：只需要通知条目在勿扰下可见，不需要声音、不需要亮屏。**

| 问题 | 结论 |
|---|---|
| 免费账号能否用 `timeSensitive` | ❌ 不能。`Personal development teams do not support the Time Sensitive Notifications capability` |
| 没有 entitlement 时的表现 | `timeSensitive` 被静默降级为 `active`，通知落入锁屏「勿扰模式期间」分区，不亮屏 |
| 免费方案下如何穿透勿扰 | ✅ **把 App 加入专注模式的「允许的通知」名单**（设置 → 专注模式 → 勿扰 → 允许的通知 → App） |
| 静音拨片 | 不可穿透（也不影响本需求） |
| Mac 端通知 | ✅ iPhone 通知镜像到 Mac 正常工作 |

### 因此确定的技术选型

- 提醒：`UNUserNotificationCenter` 本地通知，`interruptionLevel = .active` 即可
- 勿扰穿透：依赖用户在专注模式里放行本 App（每个专注模式各配一次）
- Mac 端：只做数据副本 + 编辑，**不排本地通知**（避免双响，且 iPhone 会镜像过来）
- 不需要：Critical Alerts、AlarmKit、自定义铃声（除非将来要"叫醒"）

### 已知遗留问题

- 免费账号签名 **7 天过期**，日常使用需要每 7 天重新 ⌘R
- 每新增一个专注模式都要手动放行一次
- 通知不会亮屏（用户接受）

---

## 当前状态

| 项目 | 状态 |
|---|---|
| 环境 | Xcode 26.3（17C529），iOS 26.2 SDK，Swift 6.2.4 |
| 工程 | 已生成 `DNDLab.xcodeproj`（由 `project.yml` 经 XcodeGen 2.46 生成） |
| 编译 | ✅ `BUILD SUCCEEDED`，无警告，iOS 17.0 deployment target |
| 模拟器 | ✅ 已在 iPhone 17 Pro / iOS 26.3 上安装并启动，界面渲染正常 |
| 真机 | ✅ 构建 + 安装成功（iOS 18.5），**待手机上信任证书后启动** |
| 勿扰结论 | ⬜ 待真机测试 |

---

## 跑起来

### 模拟器（已验证可用）

```bash
open DNDLab.xcodeproj     # 或者直接命令行：
xcodebuild -project DNDLab.xcodeproj -scheme DNDLab \
  -destination 'generic/platform=iOS Simulator' build
```

### 真机（已验证可构建、可安装）

签名已配好：`DEVELOPMENT_TEAM = AZSDL737X8`（Personal Team），自动签名 + 自动申请证书。

一条命令构建、安装：

```bash
xcodebuild -project DNDLab.xcodeproj -scheme DNDLab \
  -destination 'id=00008140-001834D60C08801C' \
  -configuration Debug -derivedDataPath /tmp/dndlab_device \
  build -allowProvisioningUpdates

xcrun devicectl device install app --device 00008140-001834D60C08801C \
  /tmp/dndlab_device/Build/Products/Debug-iphoneos/DNDLab.app
```

**首次运行前必须信任证书**（Apple 的硬性要求，无法用命令行绕过）：

> iPhone → 设置 → 通用 → VPN 与设备管理 → 开发者 App → 选择你的 Apple ID → 信任

然后点桌面上的 DNDLab 图标即可。免费证书 7 天过期，到期重新执行上面的构建命令并重新信任。

### 改了 `project.yml` 后重新生成

```bash
# 当前可用的临时二进制（重启后 /tmp 可能被清，届时重下即可）
/tmp/xcodegen_dl/xcodegen/bin/xcodegen generate
```

工程结构（`project.yml` 是本项目的唯一事实源）：

```yaml
DND-Notification-Lab/
├── project.yml          # xcodegen 配置
├── DNDLab.xcodeproj     # 生成产物，不要手改
└── DNDLab/
    ├── DNDLabApp.swift  # App 入口 + 通知代理
    ├── ContentView.swift# 权限面板 / 排程面板 / 日志
    └── alarm_test.wav   # 25 秒闹钟铃声（已确认进包）
```

---

## 测试流程

### A. 先看权限面板（第 1 段）

| 项目 | 要求 |
|---|---|
| 授权状态 | 已授权 |
| **时效性通知** | **必须「开启」**——关着的话 `timeSensitive` 会被降级成 `active`，测了也白测 |
| Critical Alerts | 大概率「不支持」。显示「不支持」= 没有 entitlement，**critical 路线直接出局** |

时效性开关位置：设置 → 通知 → DNDLab → 时效性通知。

### B. 四象限测试

每次操作：回到 App 排程 → **立刻锁屏** → 数 10 秒 → 观察。

| # | 勿扰 | 静音拨片 | 级别 | 预期 | 实际 |
|---|---|---|---|---|---|
| 1 | 关 | 关 | active | 亮屏 + 响 | |
| 2 | 关 | 开 | active | 亮屏，不响 | |
| 3 | 开 | 关 | timeSensitive | 亮屏 + 响（若系统允许） | |
| 4 | 开 | 开 | timeSensitive | **最关键的一行** | |
| 5 | 开 | 开 | critical | 必响（前提是授权成功） | |
| 6 | 开 | 开 | timeSensitive + 连发 3 条 | 能否连续叫醒而不是响一声就没了 | |

### C. 再测两种状态

- **App 在前台**时收到通知：看日志里 `level=` 是 `timeSensitive` 还是被降级成 `active`。
- 点通知上的 **「稍后提醒」**：5 秒后应该再来一条（验证 snooze 链路）。
- 看第 3 段「待处理通知」的数字，顺便确认 64 条上限的存在感。

---

## 结果怎么读

| 观测 | 结论 | 后续路线 |
|---|---|---|
| #4 能响 | `timeSensitive` 就够用 | 按 UN 通知做 M1，成本最低，Mac 端也能共用 |
| #4 亮屏但不响，#3 会响 | 静音拨片是唯一瓶颈 | 要么上 AlarmKit（iOS 26），要么引导用户关静音 |
| #4 完全不出现，只进通知中心 | 时效性被关了，或被专注模式拦 | 先修权限/名单，重测 |
| #5 能响 | 你居然拿到了 critical entitlement | 可走 critical 路线，但上架审核有风险 |
| 前台日志 `level=active` | 系统降级了 | 检查时效性开关 |

---

## 测之前先排除这些干扰

- **专注模式的「允许的 App」**：设置 → 专注模式 → 勿扰 → App。如果 DNDLab 在允许名单里，测出来的"能响"是假的。
- **定时推送摘要**：设置 → 通知 → 定时推送摘要，把 DNDLab 排除。
- **低电量模式**会影响投递时机。
- **同 thread 去重**：连发测试之间隔 6 秒，否则可能被合并成一条。

---

## 这份实验不能证明什么

- **AlarmKit 的行为**：那是另一套 API，需要 iOS 26 SDK，后面单独验证。
- **Mac 端**：macOS 的专注模式表现不同，需要另测。
- **长期可靠性**：重启、时区变化、App 被杀之后的表现，要等 M2 的滚动排程做完才谈得上。

---

## 测完把这些发我

1. 上面六行的「实际」列（截图或打字都行）
2. 第 1 段权限面板截图
3. 第 4 段日志截图（尤其前台那几条 `level=`）
4. iPhone 机型 + iOS 版本

---

## 文件说明

| 文件 | 作用 |
|---|---|
| `DNDLab/DNDLabApp.swift` | App 入口 + 通知代理（前台投递、按钮回调） |
| `DNDLab/RootView.swift` | 双 Tab 壳：「实验」+「资讯」 |
| `DNDLab/ContentView.swift` | 原「勿扰穿透实验」页面（现为 `LabView`，功能未改） |
| `DNDLab/alarm_test.wav` | 25 秒闹钟式铃声（880Hz/1320Hz 急促双音） |
| `DNDLab/FeedModels.swift` | `FeedItem` / `FeedOverview` / 分类筛选 / 日期解析 |
| `DNDLab/FeedStore.swift` | URLSession 拉取 feed、内置示例回退、已读状态 |
| `DNDLab/FeedNotificationScheduler.swift` | 高分未读资讯的本地通知排程（`UNUserNotificationCenter`，`.active`） |
| `DNDLab/FeedView.swift` | 「资讯」Tab：日报概览、分类筛选、卡片、设置与通知按钮 |
| `DNDLab/sample_feed.json` | 离线预览用内置示例（由 `feed_pipeline --mock` 生成） |

---

## 新增：AIHOT 资讯聚合雏形（2026-12-27 夜间）

在原勿扰穿透实验之上新增了第二个 Tab「资讯」，用于聚合两类内容：

1. 睡眠与麻醉神经生物学（环路/分子、NREM/REM、稳态、全麻机制、意识、双光子/钙成像/电生理/EEG）
2. AI + 神经生物学（NeuroAI、脑机接口、神经数据基础模型、编解码、连接组、开源工具、博客/新闻/讲座/社区）

### 快速入口

- 设计调研与 AIHOT 借鉴/取舍：[`feed_pipeline/AIHOT_NOTES.md`](feed_pipeline/AIHOT_NOTES.md)
- 流水线说明：[`feed_pipeline/README.md`](feed_pipeline/README.md)
- 夜间交接报告：[`OVERNIGHT_REPORT.md`](OVERNIGHT_REPORT.md)
- 生成结果：[`data/feed.json`](data/feed.json)

### 离线自测命令

```bash
cd DND-Notification-Lab

# 12 个离线测试
python3 -m unittest discover -s feed_pipeline/tests -v

# 固定样本、固定时钟、无网络、无 API Key
python3 feed_pipeline/main.py --mock --data-dir /tmp/aihot-data --no-notify

# iOS 模拟器编译（无需签名）
xcodebuild -project DNDLab.xcodeproj -scheme DNDLab \
  -destination 'generic/platform=iOS Simulator' \
  -derivedDataPath /tmp/DNDLabDerived CODE_SIGNING_ALLOWED=NO build
```

### 使用方式

1. 在 App 的「资讯」Tab 右上角齿轮里填入静态 `feed.json` 地址（`@AppStorage("feedURL")` 保存）；留空或拉取失败时显示内置 `sample_feed.json`。国内手机网络若 `raw.githubusercontent.com` 不可达，推荐使用 GitHub Pages 地址：`https://mydadsostrict.github.io/DND-Notification-Lab/data/feed.json`；也可以使用 `https://fastly.jsdelivr.net/gh/MyDadSoStrict/DND-Notification-Lab@main/data/feed.json`，但 jsDelivr 缓存可能滞后（工作流会在每天提交后尝试 purge）。
2. 列表支持「全部 / 睡眠与麻醉 / AI + 神经」筛选，展示中文标题、摘要、推荐理由、评分、标签、来源；点击标题或「原文」跳转。
3. 设置页可「排程高分未读（≥8.0）」本地通知、发送一条测试通知；点击通知会打开原文并记为已读。仅用普通 `active` 本地通知，不引入 APNs 或 `timeSensitive` entitlement。
4. 运行 `.github/workflows/daily_feed.yml`（每天 UTC 22:00 / 北京时间 06:00）可自动采集并提交 `data/feed.json`。未配置 `DEEPSEEK_API_KEY` 时自动使用规则打分。
