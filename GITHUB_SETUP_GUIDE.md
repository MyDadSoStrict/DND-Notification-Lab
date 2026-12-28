# 从零开始：把 DNDLab 资讯雏形挂上 GitHub 并接到手机

写于 2026-12-28。面向不熟悉 GitHub 的情况，按顺序照做即可。

---

## 0. 先弄清楚：GitHub 仓库到底指哪里？

三个东西别混淆：

1. **你 Mac 上的文件夹（本地代码）**  
   `/Users/sussurro/Documents/DeepSeek-Harness/DND-Notification-Lab`  
   这是本次工作的完整副本，所有新代码都在这里。

2. **GitHub 网页上的仓库（远程代码仓库）**  
   现在**还不存在**。做完本指南后会出现，地址形如：
   `https://github.com/<你的GitHub用户名>/DND-Notification-Lab`  
   “仓库（Repository）”就是 GitHub 上保存这份项目文件、并记录每次修改历史的地方。

3. **手机上的 App**  
   本次新增的「资讯」Tab 在 **DNDLab** 这个测试 App 里，不在你已安装的「提醒（Remind）」App 里。要体验新功能，需要重新安装/运行 DNDLab。

关系图：

```
Mac 本地文件夹
/Users/sussurro/Documents/DeepSeek-Harness/DND-Notification-Lab
        │   上传（GitHub Desktop 或 git push）
        ▼
GitHub 远程仓库
https://github.com/<你的用户名>/DND-Notification-Lab
        │   Raw 地址
        ▼
DNDLab App「资讯」Tab 里的 feedURL
```

**不要上传**归档目录 `/Users/sussurro/Archive/...`，只上传上面那个工作区副本。

> 这个仓库目前不是 git 仓库，所以昨天没有创建设置项里的 `feat/aihot-feed` 分支。下面用最省事的 `main` 分支发布，不要另建分支。

---

## 1. 准备 GitHub 账号

- 已有账号：打开 <https://github.com> → Sign in。
- 没有账号：打开 <https://github.com/signup>，按提示注册并验证邮箱。记住你的**用户名**，它会出现在仓库地址里。
- 不需要 GitHub Copilot、不需要付费套餐。公开仓库的 GitHub Actions 免费。

---

## 2. 把本地文件夹变成可上传的 git 仓库

打开 Mac 的「终端」（Terminal），整段复制执行。把名字/邮箱换成你自己的（邮箱最好用 GitHub 注册邮箱；不公开也没关系）：

```bash
cd "/Users/sussurro/Documents/DeepSeek-Harness/DND-Notification-Lab"
git init -b main
git config user.name "你的名字"
git config user.email "你的邮箱"
git add -A
git commit -m "Initial commit: DNDLab with AIHOT feed prototype"
```

这一步只在本地创建 `.git` 历史和提交，**不会上传到网，也不会要求 GitHub 登录**。成功后会显示类似 `create mode ...` 和 `master`/`main` 的提交结果。

可选检查：

```bash
git status
git log --oneline -1
```

`git status` 应显示 `nothing to commit, working tree clean`。

---

## 3. 上传到 GitHub（推荐 GitHub Desktop）

### 3.1 安装并登录 GitHub Desktop

1. 下载 <https://desktop.github.com> 的 macOS 版并安装（把图标拖进「应用程序」）。
2. 打开 GitHub Desktop，点击 **Sign in to GitHub.com**，在浏览器里登录/授权。
3. 这之后 GitHub Desktop 会替你处理 git 密码，不需要手动生成 token。

### 3.2 添加本地仓库并发布

1. 菜单栏：**File → Add Local Repository…**
2. 选择文件夹：`/Users/sussurro/Documents/DeepSeek-Harness/DND-Notification-Lab`
3. 如果提示 “This directory does not appear to be a Git repository”：  
   说明第 2 步的 `git init` 没执行成功；回到终端重跑。正常情况会直接识别为仓库并显示刚才的 `Initial commit` 提交。
4. 点击右上角 **Publish repository**。
5. 弹出框里：
   - Name：`DND-Notification-Lab`
   - Description：可留空
   - **Keep this code private：取消勾选**（重要）
   - 点击 **Publish repository**

> **为什么必须公开？**  
> 手机上的 DNDLab 通过 `raw.githubusercontent.com` 拉取 `data/feed.json`，没有登录逻辑；仓库如果私有，Raw 地址会 404/需要授权，App 就读不到。  
> API Key 等敏感信息不要写进文件，第 4 步会放到 GitHub Secrets，公开仓库也安全。
>
> **公开前的隐私提醒（可选）**：`README.md` 里有旧 iPhone 的设备 ID（`00008140-...`），`OVERNIGHT_REPORT.md` 和 README 里有本机路径 `/Users/sussurro/...`。如果你介意公开，先把这些字符串删掉再发布，或者先用 GitHub Desktop 发布到私有仓库检查内容，再改 Public。删掉这些不影响任何功能。

### 3.3 确认上传成功

打开仓库网页：

`https://github.com/<你的用户名>/DND-Notification-Lab`

应该能看到这些文件和文件夹：

```
DNDLab/                    ← iOS App 源码（含 Feed*.swift、sample_feed.json）
DNDLab.xcodeproj/          ← Xcode 工程
feed_pipeline/             ← Python 流水线
data/feed.json             ← 资讯数据（App 要读的就是它）
data/state.json
.github/workflows/daily_feed.yml   ← 定时任务（注意 .github 是隐藏文件夹，但 GitHub 网页上会显示）
README.md
OVERNIGHT_REPORT.md
```

- 页面分支下拉框应该显示 **main**。
- 仓库地址栏就是你的“GitHub 仓库”：`https://github.com/<你的用户名>/DND-Notification-Lab`。

### 3.4 备选：坚持用纯命令行推送（需要 token）

如果你不想安装 GitHub Desktop：

1. 先在 GitHub 网页新建空仓库：打开 <https://github.com/new>，Repository name 填 `DND-Notification-Lab`，选 **Public**，**不要勾选 Add a README file**，点 Create repository。
2. 终端执行（把用户名换成你的）：
   ```bash
   cd "/Users/sussurro/Documents/DeepSeek-Harness/DND-Notification-Lab"
   git remote add origin https://github.com/<你的GitHub用户名>/DND-Notification-Lab.git
   git push -u origin main
   ```
3. 弹出认证时：用户名填 GitHub 用户名；**密码填 Personal Access Token，不是登录密码**。  
   Token 创建：GitHub 右上角头像 → Settings → Developer settings → Personal access tokens → Tokens (classic) → Generate new token (classic)。有效期选 30 天；勾选 **repo** 和 **workflow** 两个 scope；生成后复制（只显示一次）并粘贴到终端的 password 位置。  
   若提示 `remote origin already exists`：
   ```bash
   git remote set-url origin https://github.com/<你的GitHub用户名>/DND-Notification-Lab.git
   git push -u origin main
   ```

---

## 4. 配置 GitHub Actions（自动每天更新资讯）

### 4.1 允许 Actions 写入仓库

打开仓库网页，进入 **Settings**（顶部标签，不是右上角个人设置）：

1. 左侧 **Actions → General**
2. “Actions permissions”：选择 **Allow all actions and reusable workflows** → Save
3. “Workflow permissions”：选择 **Read and write permissions** → Save

> 第 2 项必须打开，因为定时任务最后要把新的 `data/feed.json` / `data/state.json` 提交回仓库。

### 4.2 添加 DeepSeek Key（可选，但推荐）

1. 仓库 **Settings → Secrets and variables → Actions**
2. 点 **New repository secret**
3. Name 填：`DEEPSEEK_API_KEY`
4. Secret 填：你的 DeepSeek API Key（从 DeepSeek 平台申请的 key）
5. 点 **Add secret**

说明：

- 不填也能跑，只是会进入**离线规则模式**：标题带 `【离线】`，摘要为占位提取。
- 填了以后，新的候选条目会调用 LLM 生成完整的中文标题、摘要、推荐理由。
- **不要**把 Key 写进 `sources.json`、`README` 或任何代码文件；只放在这里。Secret 名字必须严格是 `DEEPSEEK_API_KEY`。
- 可选推送通道（不需要就跳过）：同一页面可加 `BARK_URL`（Bark App 的地址）、`NTFY_TOPIC`、`TELEGRAM_BOT_TOKEN`、`TELEGRAM_CHAT_ID`。不配置时流水线只打印 dry-run 预览，不会报错。
- 可选变量：Settings → Secrets and variables → Actions → Variables 标签页，可加 `LLM_MODEL`、`LLM_BASE_URL`；不需要就不加。

### 4.3 首次运行前删掉 mock 的 state（建议）

仓库里的 `data/state.json` 是昨天 mock 演示用的，里面记录了 8 条模拟条目。如果你希望第一次正式运行只出现真实信源，不留模拟条目，请在 GitHub 网页：

1. 点进 `data` → `state.json`
2. 右上角 “…” → **Delete file**
3. Commit changes

不删也能用：模拟条目最多在时间窗里保留 3 天后自动消失。但删掉更干净。

### 4.4 手动跑一次验证

1. 点仓库顶部 **Actions**
2. 左侧选择 **Daily AIHOT feed**
3. 点右侧 **Run workflow** 下拉：
   - Branch：`main`
   - mode：`live`
   - `reset_state`（可选）：首次运行，或希望忽略旧 state、强制重新打分时勾选；日常不用勾
   - 点绿色 **Run workflow**
4. 等 1–3 分钟，点进来状态变绿色 ✅；点开 `update-feed` job 可看日志。
5. 成功后，回到仓库 Code 页面，`data/feed.json` 的提交信息会变成类似 `chore(feed): update daily AIHOT feed [skip ci]`。

常见第一次失败原因：

- 仓库里没有 `.github/workflows/daily_feed.yml`：说明上传时漏了 `.github` 隐藏文件夹。用 GitHub 网页 Add file → Create new file，路径填 `.github/workflows/daily_feed.yml`，把本地文件内容粘进去提交即可。
- 日志里出现 `Permission to ... denied` / `git push` 失败：回 4.1 检查 Workflow permissions 是否为 Read and write。
- 日志里出现 `No such file or directory`：确认 `feed_pipeline/` 和 `data/` 在仓库根目录，而不是多套了一层 `DND-Notification-Lab/DND-Notification-Lab/`。
- 没跑或没有定时触发：GitHub 的 schedule 可能延迟；公共仓库 60 天无提交时 scheduled workflow 可能被自动停用，去 Actions 页面点 **Enable workflow** 即可。

之后它会每天 **UTC 22:00（北京时间早上 06:00）** 自动跑。

---

## 5. 取 feed.json 的 Raw URL

App 要填的不是 GitHub 网页地址，而是 **Raw（原始 JSON）地址**。

1. 仓库页面点 `data` → `feed.json`
2. 点文件右上角 **Raw** 按钮
3. 复制浏览器地址栏，形如：

```
https://raw.githubusercontent.com/<你的用户名>/DND-Notification-Lab/main/data/feed.json
```

把这段留好，下一步填进 App。

> **中国大陆手机网络提示（本次真机实际踩过）**：`raw.githubusercontent.com` 和 `cdn.jsdelivr.net` 在 iPhone 的蜂窝/普通 Wi-Fi 上可能不可达。
> 推荐直接启用 GitHub Pages（仓库 Settings → Pages → Deploy from a branch → main / root），地址为：
>
> ```text
> https://mydadsostrict.github.io/DND-Notification-Lab/data/feed.json
> ```
>
> 也可用 jsDelivr 的 Fastly 节点（可能滞后）：
>
> ```text
> https://fastly.jsdelivr.net/gh/<你的用户名>/<仓库名>@main/data/feed.json
> ```
>
> 工作流末尾已加入 jsDelivr cache purge，每天更新后会主动清缓存。

常见错误：

- ❌ `https://github.com/<user>/<repo>/blob/main/data/feed.json`（这是网页地址，App 读不了）
- ❌ 仓库私有、分支不是 main、路径少了 `data/feed.json`
- ✅ 在 Mac 浏览器打开 Raw 地址应直接看到以 `{` 开头的 JSON。

---

## 6. 把 DNDLab 装到手机并打开资讯

### 6.0 先在模拟器里看看（不需要手机）

```bash
open "/Users/sussurro/Documents/DeepSeek-Harness/DND-Notification-Lab/DNDLab.xcodeproj"
```

Xcode 打开后，顶部运行目标选一个 iPhone 模拟器（例如 iPhone 17），按 ⌘R。打开后点底部 **资讯**，即使不填 URL 也会显示内置示例（`sample_feed.json`）。

### 6.1 真机安装步骤

1. 用数据线连 iPhone 和 Mac，解锁 iPhone，在手机上点“信任这台电脑”。
2. 打开工程：
   ```bash
   open "/Users/sussurro/Documents/DeepSeek-Harness/DND-Notification-Lab/DNDLab.xcodeproj"
   ```
3. 在 Xcode 顶部选择 scheme `DNDLab`，运行目标选你的 iPhone（不是模拟器）。
4. 按 **⌘R**（Run）。如果提示需要在手机上开启 Developer Mode：
   - iPhone → 设置 → 隐私与安全性 → 开发者模式 → 打开 → 重启手机。  
   （这一步只在首次需要）
5. 如果提示签名团队缺失：Xcode 左侧点项目 `DNDLab` → target `DNDLab` → Signing & Capabilities → Team 选你的 Personal Team（`AZSDL737X8` 对应的 Apple ID）。原工程的自动签名配置已经保留。
   如果报 `No Accounts: Add a new account in Accounts settings`：先在 Xcode 菜单 → Settings → Accounts 登录你的 Apple ID，再回到这里选择 Team。
6. 安装后首次打开应用前，如果提示未受信任：
   - iPhone → 设置 → 通用 → VPN 与设备管理 → 开发者 App → 选择你的 Apple ID → 信任。
7. 打开 DNDLab → 底部 **资讯** → 右上角齿轮 → 把第 5 步的 Raw URL（国内网络推荐用上面的 GitHub Pages 地址）粘贴到 `feedURL` → **保存并刷新**。
8. 首次会请求通知权限，点“允许”。然后点：
   - **测试推送一条资讯通知**：约 1 秒后收到一条测试通知；
   - **排程高分未读（≥8.0）**：把高分未读条目排成最多 4 条本地通知，间隔约 6 秒。
9. 点卡片标题或「原文」会打开链接，并标为已读。顶部可切换“全部 / 睡眠与麻醉 / AI + 神经”。

> **重要**：DNDLab 不是 `提醒.app`，`~/Archive/Remind-.../Tools/renew.sh` 只续签「提醒」和 Kazumi，**不会**自动安装/续签 DNDLab。DNDLab 免费 Personal Team 证书 7 天过期，到期需要重新在 Xcode 里 ⌘R 安装。

---

## 7. 现在这个雏形能做什么、不能做什么

- ✅ 每天自动生成 `data/feed.json`（Actions 定时）
- ✅ App 打开时拉取静态 feed；离线或首次显示内置 `sample_feed.json`
- ✅ 分类筛选、中文卡片、评分/标签/推荐理由、点击原文、已读状态
- ✅ 手动点击后发送本地通知（测试通知 / 高分未读排程）
- ⚠️ **App 目前不会在后台自动拉取 feed，也不会自动排程通知**：需要你打开 App 点刷新和“排程高分未读”。这是原型范围，不是完整的推送服务。
- ⚠️ 如果想让手机每天自动收到推送（不打开 App），两条路：
  1. 在 GitHub Secrets 配 `BARK_URL`，让 Actions 在工作流里直接推送到 iPhone 上的 Bark App（当前只推评分 ≥9 且每轮最多 3 条）；
  2. 后续给 DNDLab 增加 Background App Refresh / 推送服务 / App Intents（需要另外开发）。
- ⚠️ 没有填 `DEEPSEEK_API_KEY` 时，资讯标题会带 `【离线】`，摘要为占位提取；这是设计好的无 Key 降级，不是故障。
- ⚠️ 修改 `sources.json` 的信源或阈值后，下次 Actions 自动生效。

---

## 8. 一页检查清单

- [ ] 本地终端 `git init -b main` + `git add -A` + 首次 commit
- [ ] GitHub Desktop → Add Local Repository → Publish repository → **取消 Keep private**
- [ ] 仓库网页能看到 `.github/workflows/daily_feed.yml` 和 `data/feed.json`
- [ ] Settings → Actions → General：Allow all actions；Workflow permissions = Read and write
- [ ] Settings → Secrets → 新建 `DEEPSEEK_API_KEY`（可选但推荐）
- [ ] 删除 `data/state.json`（建议）
- [ ] Actions → Daily AIHOT feed → Run workflow（live）→ 变绿
- [ ] `data/feed.json` → Raw → 复制 `https://raw.githubusercontent.com/.../main/data/feed.json`
- [ ] Xcode 打开 `DNDLab.xcodeproj` → 选 iPhone → ⌘R → 信任开发者证书
- [ ] App「资讯」→ 齿轮 → 填 Raw URL → 保存并刷新 → 允许通知
- [ ] 测试推送一条资讯通知

---

## 9. 常见问题速查

| 现象 | 处理 |
|---|---|
| 不知道用户名是什么 | GitHub 右上角头像 → Settings → Account，或看头像旁边的 handle |
| 仓库页面只有文件但没有 Actions | `.github/workflows/daily_feed.yml` 没上传；用网页 Create new file 补上 |
| Actions 变红，push 失败 | Settings → Actions → General → Workflow permissions 改 Read and write |
| Raw 链接 404 | 仓库还是 Private；或分支不是 main；或用错成 `github.com/.../blob/...` 网页地址 |
| App 一直显示“内置示例” | 确认在齿轮里点了“保存并刷新”，标题栏显示“远端 feed”而非“内置示例”；检查 Raw URL 浏览器能否打开。国内手机网络请改用 GitHub Pages 地址（或 `fastly.jsdelivr.net`） |
| 通知没反应 | iPhone 设置 → 通知 → DNDLab → 允许通知；先点“测试推送一条资讯通知”；模拟器里通知也可能被专注模式拦截 |
| Actions 每天不自动跑 | GitHub schedule 可能延迟；公共仓库 60 天无提交可能自动禁用，去 Actions 点 Enable workflow |
| 想让标题变正常中文 | 填 `DEEPSEEK_API_KEY`，Run workflow 时勾选 `reset_state`（或删除 `data/state.json` 后重跑） |
| 手机上的「提醒」App 没变化 | 正常：新功能在 DNDLab，不在 Remind；需要重装 DNDLab 才能看到「资讯」 |
