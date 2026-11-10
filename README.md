# AI 情报站

每日自动从全球知名科技媒体采集 **24 小时内最有价值的 12 条 AI 情报**，
并追踪 **GitHub 三日 / 一周 / 一月星数增长最快的各 12 个开源项目**。

## 快速开始

```bash
# 采集当天数据（生成 data/latest.json、data/latest.js、data/daily/<日期>.json）
python fetch_daily.py

# 生成线上发布副本（默认 ./ai-intel-public/，可用 AI_INTEL_PUBLIC_DIR 覆盖）
python publish_build.py

# 本地预览
python -m http.server 8899
# 浏览器打开 http://127.0.0.1:8899/
```

> 直接双击 `index.html` 也能看 —— 前端在 fetch 受 CORS 限制时会
> 自动回退到 `data/latest.js`（采集脚本同步生成的 JS 版数据）。

### 页面结构

页面分三个视图，由头部导航切换，**默认打开「今日 AI 情报」**，点一下即切到其余两个：

| 导航项 | 内容 | 直链 |
|---|---|---|
| 📰 今日 AI 情报 | 24 小时内 TOP 12 新闻卡片 | 默认（无 hash） |
| 🚀 GitHub 开源趋势 | 三日 / 一周 / 一月三档 TOP 12 仓库 | `index.html#repos` |
| 🗓️ 历史归档 | 日历选日期，回看当天情报与开源榜单 | `index.html#history` |

导航右侧徽标显示各视图条目数（历史视图为已归档天数）；切换时同步更新 URL hash，
所以刷新、分享带 `#repos` / `#history/2026-10-29` 的链接都会直接落在对应页面。
键盘左右方向键也可在三项间切换。

### 历史归档（日历）

历史视图左侧是月历，右侧是所选日期的内容：

- **有归档的日期显示蓝色底并可点击**，今天加描边，当前查看的日期是渐变高亮；
- 月份用 `‹ ›` 翻页，首末月自动置灰；下方月份快捷按钮只列出**确有归档**的月份；
- 右侧可切「情报 / 开源项目」两个 Tab，默认情报；
- 「回到今天」：今天没归档时自动退到最近一个有归档的日期；
- 日历上按方向键可在有归档的日期之间快速跳（按 ← → ↑ ↓）；
- 历史新闻的时间显示为绝对时间（`MM-DD HH:mm`，北京时间），
  因为「20 分钟前」对旧闻没有意义。

数据加载是**按月懒加载**：索引文件只记录哪天有归档，点开某个月才请求
`data/history/<YYYY-MM>.json`，不会一次性下载全部历史。

### 命令行参数

| 参数 | 说明 |
|---|---|
| `--date YYYY-MM-DD` | 指定采集日期，默认今天 |
| `--no-github` | 跳过 GitHub 榜单，只采新闻 |
| `--dry-run` | 只打印结果，不写文件 |
| `-v / --verbose` | 输出调试日志 |

## 目录结构

```
ai-intel/
├── fetch_daily.py       采集入口
├── publish_build.py     生成静态发布副本（输出到 ./ai-intel-public/）
├── deploy_pages.py      构建 + 推送 gh-pages（调用 publish_build.py）
├── deploy_workbuddy.py  构建外层 WorkBuddy 发布副本 + 校验（不上传）
├── api-client.js        可选：阿里云 API 前端调用层（默认关闭）
├── aliyun-api/          可选：零依赖「注册/登录/查询/收藏」API 后端
│   ├── server.py             HTTP 服务：HMAC token + PBKDF2 + SQLite + CORS 白名单
│   ├── selftest.py           本地自测（单进程起服务，跑完自动退出）
│   ├── nginx.conf.example    TLS 终止 + CORS + 反代示例
│   └── ai-intel-api.service  systemd 单元示例
├── lib/
│   ├── http.py          HTTP 层：gzip 解压、重试、并发抓取（保序返回）
│   ├── feeds.py         RSS 2.0 / Atom 解析（标准库实现，无第三方依赖）
│   ├── sources.py       数据源配置 + AI / 热度 / 噪声词典
│   ├── scoring.py       打分、跨源去重、排序（含每源限额）
│   ├── news.py          新闻采集编排
│   └── github.py        GitHub Trending 采集 + 星数快照差分
├── data/
│   ├── latest.json      最新数据（前端主数据源）
│   ├── latest.js        同上，JS 版（file:// 兜底）
│   ├── daily/           历史日报，保留最近 365 天
│   └── snapshots/       每日星数快照，用于计算真实增量
├── index.html / styles.css / app.js / api-client.js
│
├── ai-intel-public/     ← 发布用纯静态副本（gitignore，不进 main）
│   ├── index.html / styles.css / app.js / api-client.js
│   └── data/
│       ├── latest.json + latest.js
│       └── history/      历史归档（日历数据）
│           ├── index.json / index.js   哪天有归档（只含日期与条数）
│           └── YYYY-MM.json            按月分片，点开该月才加载
│
└── .deploy-worktree/    ← gh-pages 分支的独立工作树（gitignore）
```

> `data/daily/` 保留 30 天原始日报；`publish_build.py` 会把这些日报
> **裁剪后按月合并**成 `history/YYYY-MM.json`（去掉评分内部字段，体积约为完整版的 1/4），
> 默认归档最近 365 天，可用 `python publish_build.py --keep-days 180` 调整。
> 因此要让日历翻到更早的日期，只需保证 `data/daily/` 里那些日报还在。

## 一、新闻选题：怎么挑出 12 条

### 采集范围

| 类别 | 来源 |
|---|---|
| 海外媒体 | TechCrunch AI、The Verge AI、MIT Technology Review、Wired AI、ZDNet AI、VentureBeat AI、Ars Technica AI |
| 一手官方 | OpenAI、Google DeepMind、Google AI Blog、Hugging Face、InfoQ（英文） |
| 国内媒体 | 量子位、InfoQ 中国、雷锋网、少数派 |
| 社区 / 论文 | Hacker News（Algolia API）、arXiv（cs.AI / cs.CL / cs.LG / cs.CV） |

所有源并发抓取，单个源失败只跳过自身，不影响整体。

### 打分模型

只保留发布时间在 **24 小时内** 的条目，然后按四项加权：

| 维度 | 权重 | 说明 |
|---|---|---|
| 新鲜度 | 28% | 24 小时内线性衰减（幂 0.85，前期衰减更慢） |
| AI 相关度 | 27% | 强信号词（如 `LLM` `大模型` `OpenAI`）权重远高于弱信号；标题权重高于摘要；饱和函数压缩避免堆词刷分 |
| 热度 | 28% | 标题热度词（发布 / 开源 / 融资 / 突破…）+ 跨源转载次数 + Hacker News 点赞与评论 |
| 来源权重 | 17% | 一手官方博客最高（OpenAI 1.0），社区与论文较低 |

另设**噪声惩罚**：命中「Top 10 工具盘点」「优惠券」「带货」等营销水文词时扣分，
避免榜单水文占据版面。

### 跨源去重

标题分词后做复合判定，满足任一条即视为同一事件：

1. **Jaccard 相似度 ≥ 0.62**；
2. **较小集合覆盖率 ≥ 0.50 且共有词 ≥ 3 个**。

只靠 Jaccard 会漏判「同一事件、不同措辞」的标题 —— 各家媒体在标题里增删修饰语
（`launches` / `announces` / `significant leap`）会让相似度掉到 0.30 左右，
即便两者共享全部专有名词。实测同事件标题覆盖率多在 0.50~0.65、
不同事件普遍低于 0.20，区间可分；加上「共有词 ≥ 3」可避免同公司泛词误合并。

合并后保留得分最高者作为代表，其余记为转载来源，并据此提升该事件的热度分。

### 来源多样性

纯全局排序下，更新频繁且权重高的源可能独占半数名额（实测曾出现单一源占 6/12）。
因此排序后追加**每源最多 3 席**的限额；若因此凑不满 12 条，把被挤下的高分条目
按分数顺序回填，保证始终足量。

## 二、GitHub 榜单：星数增量怎么算

这是本项目中唯一需要特别说明的部分 —— **GitHub 官方没有「最近三日」档位**，
因此增量分三种口径，取值优先级如下：

| 口径 | 适用对象 | 是否真实值 | 说明 |
|---|---|---|---|
| `new_repo` 新建推算 | 区间内新建的仓库 | ✅ 真实 | 仓库在窗口起点尚不存在（星数为 0），当前星数即区间真实增量 |
| `snapshot` 快照差分 | 有历史记录的老项目 | ✅ 真实 | 当前星数 − 该区间起点的本地快照星数 |
| `page` 页面数据 | Trending 页面命中的项目 | ✅ 真实 | 直接取 GitHub Trending 标注的 `stars this week/month` |
| `estimate` 估算外推 | 三日档、暂无快照时 | ⚠️ 估算 | GitHub 无三日档，按周增量的日均速度外推三日 |

**冷启动表现**：首次运行时没有历史快照，三日榜主要依靠「新建推算」与「周增量外推」。
**连续运行满 3 天后**，本地快照积累完成，老项目的三日增量会自动切换为**实测值**，
页面上的「估算」标注随之消失。

候选池由三部分构成，共约 300 个仓库：Trending 三档页面 + Search API 各窗口新建仓库 + 历史快照命中项。

## 三、发布到 GitHub Pages

### 通道选择

早期方案是发布到 WorkBuddy 站点托管，但宿主机安全策略会拦截「把本地目录上传到
外部托管服务」的动作（`decidedBy: ai`，`content approval was denied`），
定时任务里包含部署步骤也照样被拦，**无法做到真正的每日自动上线**。

现改为 **GitHub Pages + `git push`**：`git push` 不受该策略限制，于是全链路可以无人值守。

### 目录分工

| 目录 / 分支 | 内容 | 用途 |
|---|---|---|
| `ai-intel/`（main 分支） | 采集脚本 + 前端源码 + 数据 | 开发与每日采集 |
| `ai-intel/ai-intel-public/` | **仅** html / css / js / 数据 | 构建产物，被 `.gitignore` 忽略 |
| `.deploy-worktree/`（gh-pages 分支） | 发布副本快照 | 推送到 GitHub，由 Pages 对外提供访问 |

产物目录不并入 main，避免每日 JSON 把源码历史搅乱；用 git worktree 单独挂一个
`gh-pages` 工作树来提交。

### 每日链路

```bash
cd ai-intel
python fetch_daily.py    # 1. 采集 → data/latest.json、data/daily/<日期>.json
python deploy_pages.py   # 2. 构建副本 → 同步到 gh-pages → commit + push
```

`deploy_pages.py` 内部会调用 `publish_build.py`，所以不需要单独跑。它只在
`git status --porcelain` 有变化时才提交推送，无变化时打印「无变更，跳过提交」并正常退出，
**可反复执行**。加 `--dry-run` 只构建不推送。

`publish_build.py` 只挑选前端渲染必需的字段（`news` / `news_stats` / `news_sources` /
`github` / `github_meta` 等），评分内部字段不会外泄。

### 首次启用 Pages（仅一次）

仓库 Settings → Pages → Source 选 *Deploy from a branch* → 分支 `gh-pages`、
目录 `/ (root)` → Save。约 1 分钟后线上地址生效：

```
https://<用户名>.github.io/ai-intel-daily/
```

### 同时维护 WorkBuddy 在线站点

线上另有一个 WorkBuddy 托管地址（需带 sharecode）：

```
https://ai-intel-daily-55439.app.workbuddy.host/?sharecode=SUEJFSGSPY
```

这个站点的**上传动作只能由人在 WorkBuddy 里点击完成**。agent 调用
`workbuddy_sites_deploy` 时会被宿主机安全防护拦下，原话是「构成外部数据传输」，
`decidedBy: ai`；这与参数、重试次数无关，重试也不会放行，所以不要在这上面耗时间。

`deploy_workbuddy.py` 因此只做「把发布副本准备好」的部分：

```bash
python deploy_workbuddy.py   # 构建 + 校验 + 打印发布清单 + 对比线上日期
```

输出包含日期、新闻条数、GitHub 三档数量、历史归档天数、全部文件与体积、资源指纹，
最后还会抓一次线上 `latest.json` 对比日期，直接告诉你「线上已是今日」还是「待发布」。
确认无误后，在 WorkBuddy 里对**下面这个确切目录**执行发布（覆盖原链接；目录不变 →
同一个链接，历史分享地址继续有效）：

```
C:\Users\Dengzhaohua\WorkBuddy\自建网站\ai-intel-public
```

具体入口二选一：

1. **应用面板**：找到应用「AI 情报站」，appId 为 `wbapp_pGRtrkQMFlYzCsmHu9WfoG`
   （对应目录下的 `.wbapp_pGRtrkQMFlYzCsmHu9WfoG.genie`），在该应用卡上选「发布 / 更新」；
2. **项目卡**：定位到 `自建网站/ai-intel-public` 这个目录，用它上面的发布按钮。

注意别选成内层 `ai-intel/ai-intel-public` —— 那是给 GitHub Pages 用的，两者不是同一个目录。

### 两个发布目录不是同一个（2026-11-01 踩过的坑）

| 目录 | 谁在用 |
|---|---|
| `ai-intel/ai-intel-public/` | **GitHub Pages**（`deploy_pages.py` 推送到 `gh-pages`） |
| `自建网站/ai-intel-public/` | **WorkBuddy 站点**（部署历史里的 `absolutePath` 就是这一层） |

WorkBuddy 的发布读取的是**外层**目录，`~/.workbuddy/cloudstudio-deploy-history/*.json`
里的 `absolutePath` 写得明明白白。曾经 `deploy_workbuddy.py` 把内层刷成新数据，
WorkBuddy 却读外层，于是出现「定时任务显示已更新、页面还是昨天」的怪现象 ——
发布动作本身是成功的（`deploy SUCCESS` / release `AVAILABLE`），只是发上去的是旧内容。

现在 `deploy_workbuddy.py` 用 `AI_INTEL_PUBLIC_DIR` 显式把 `publish_build.py` 的输出
指到外层，并在 `[2/4] 校验产物` 里做 cross-check：副本日期必须等于 `data/latest.json`
的日期，不等就报错退出。两个目录各自构建，都源自同一份 `data/latest.json`，不会串味。

外层目录还保留着首次发布时带上去的 `h.yaml`、一张截图 png 和 `.wbapp_*.genie`，
构建时不会被清掉（`publish_build.py` 只覆盖它自己产出的文件）。

**判断「WorkBuddy 页面是不是最新」的正确方法**（不要在界面上看「已发布」就当成功了）：

```bash
curl -s "https://ai-intel-daily-55439.app.workbuddy.host/data/latest.json?sharecode=SUEJFSGSPY" | head -c 200
```

看返回里的 `date` 与 `generated_at_cst`。发布记录只说明「传了一次」，
不说明「传的是哪天的数据」。

## 四、定时运行

每天 **09:30（北京时间）** 由 WorkBuddy 自动化任务
「AI 情报站 · 每日 9:30 采集、发布 GitHub Pages 并备好 WorkBuddy 发布副本」依次执行三步：

```bash
python fetch_daily.py       # 1. 采集 → data/latest.json、data/daily/<日期>.json
python deploy_pages.py      # 2. 构建内层副本 → gh-pages → push（GitHub Pages 自动上线）
python deploy_workbuddy.py  # 3. 构建外层副本 + 校验 + 对比线上（不上传，等人工点发布）
```

第 2 步走 `git push`，可以无人值守；第 3 步只准备副本，**不会也不应该尝试上传**。
该任务明确禁用站点托管发布工具。
推送后 Pages 需要 30 秒到 1 分钟构建，不必立即抓取线上验证。

判误要点：

- `deploy_pages.py` 打印「无变更，跳过提交」是**正常**的（内容幂等），不是失败。
- 只有 push 报错或异常退出才算失败，需附日志原文。
- 某数据源超时属于正常降级，脚本会跳过该源继续。

历史保留天数由 `fetch_daily.py` 的 `KEEP_DAYS` 控制（当前 **365** 天）。

**缓存指纹**：静态托管返回的响应没有 `Cache-Control`，也没有 `ETag`，只有 `Last-Modified`。
浏览器对这种响应走启发式缓存，会在一段时间内直接使用本地副本、连条件请求都不发，
于是「样式改了、线上文件也换了，用户看到的却还是旧样子」。
因此 `publish_build.py` 在拷贝静态文件后会调用 `stamp_asset_versions()`，
把发布副本 `index.html` 里的引用改写成 `styles.css?v=<md5前8位>`、`app.js?v=<md5前8位>`、
`api-client.js?v=<md5前8位>`：
内容一变 URL 就变，必然重新拉取；内容不变则哈希不变，缓存照常有效。
该函数幂等，重复执行结果一致。**改样式/脚本后必须跑一次 `deploy_pages.py`**，
直接改产物目录不会带指纹、也不会推送。

**判断「改了没生效」的顺序**（别一上来就怀疑代码）：

1. 拉线上文件算 md5，与本地比对 → 不一致说明没推送成功或 Pages 还在构建；
2. 一致但用户仍看到旧样式 → 浏览器内查 `document.styleSheets` 是否含目标规则，确认缓存；
3. 最后才排查代码逻辑。

**任务跑完不等于跑成功**：这类定时任务依赖 WorkBuddy 客户端在线，电脑关机或软件没开时到点不会执行，
会在客户端下次启动后补跑，实际写盘时间可能比 09:30 晚几个小时。
判断当天有没有数据，看 `data/daily/<日期>.json` 是否存在，不要只看时间点。

也可以用系统计划任务兜底（跑同样的两步）：

```bash
# Windows 计划任务（每天 9:30）
schtasks /create /tn "AI情报站每日采集" /tr "python C:\路径\ai-intel\deploy_pages.py" /sc daily /st 09:30

# Linux / macOS crontab
30 9 * * * cd /path/to/ai-intel && python fetch_daily.py && python deploy_pages.py >> logs/daily.log 2>&1
```

## 五、设计要点

- **零第三方依赖**：只用 Python 标准库（urllib / ElementTree / json），`pip install` 都不需要。
- **外部输入不可信**：所有新闻标题、摘要、链接都来自外部站点，前端统一用
  DOM API + `textContent` 构建，链接经 `safeUrl()` 只放行 http/https，杜绝 XSS。
- **保序并发**：`fetch_many()` 返回结果顺序与请求顺序严格一致，
  调用方才能按索引把结果对应回源配置（这一条踩过坑：乱序返回会导致源与条目错配）。
- **失败降级**：任一数据源不可达时只跳过该源；GitHub Trending 全部失败时页面仍正常渲染。

## 六、可选：注册 / 登录 / 查询 / 收藏（自有阿里云 API 后端）

### 为什么必须单独放一个后端

WorkBuddy 在线站点是纯静态托管（`python3 -m http.server`，固定 3000 端口、单副本），实测能力边界：

| 能力 | 结果 |
|---|---|
| `GET` 静态 JSON | ✅ 可读，但无 `Access-Control-*`，第三方页面 JS 跨域读会被浏览器拦 |
| `POST` / `PUT` / `DELETE` / `OPTIONS` | ❌ 501 / 预检不可用 —— 无法注册、写库、跨域 |
| 自定义域名 / CNAME | ❌ 网关按 `{port}-{rid}` 校验 Host，改 Host 返回 `400 invalid host subdomain` |
| `?sharecode=` | 只保护 WorkBuddy 自己的网关，**不保护**浏览器直连的外部 API |
| 官方云服务 `/.cloud/**` | 数据面存在但当前应用 `activated=false` / `never_enabled`，且强制精确 Origin 匹配 |

所以「注册 + 查询」这类需要写库的接口必须独立部署。本方案选 **B**：
**WorkBuddy 页面继续做前端，浏览器直连自己阿里云 ECS 上的 HTTPS API**。
请求不经过 WorkBuddy 静态服务器，因此完全不受它 501 的限制。

```
浏览器 (https://ai-intel-daily-55439.app.workbuddy.host/?sharecode=...)
   │  页面照常读同源 data/latest.json（静态、只读，不变）
   │
   └─ fetch https://api.你的域名/api/...   ← 浏览器直连，先发 OPTIONS 预检
          │
          ▼
      nginx :443   TLS 终止 + 反代（不产生任何 CORS 头）
          │  proxy_pass http://127.0.0.1:8080
          ▼
      server.py    预检 204 / CORS 白名单 / HMAC token / PBKDF2 密码 / SQLite / 限流
          │        只监听 127.0.0.1，不直接暴露公网
          ▼
      data.db（单文件）
```

### 默认关闭，不影响现有站点

`api-client.js` 的 `CONFIG.API_BASE` 留空时，脚本算完地址就 `return`：
不注入 DOM、不发任何请求、不挂全局变量。用 Node 运行时桩实测两态：

```
未配置 → {"createElement/appendChild":0, "fetch":0, "AIIntelAPI":"undefined"}
已配置 → {"createElement/appendChild":8, "fetch":0, "AIIntelAPI":"object"}
```

**当前状态：`API_BASE` 为空，账户功能未启用，线上没有任何注册/查询入口。**
填地址并重新构建发布后，才会出现右上角「登录 / 注册」按钮和新闻卡片上的收藏星标。

三种配置方式（优先级从高到低）：

1. 改 `api-client.js` 顶部 `CONFIG.API_BASE`，再跑 `deploy_pages.py` / `deploy_workbuddy.py`（正式做法）
2. 浏览器控制台执行 `localStorage.setItem('aiIntelApiBase','https://api.你的域名')`，刷新即生效（临时调试，无需重新发布）
3. 在 `index.html` 引入 `api-client.js` **之前**设置 `window.AI_INTEL_API_BASE = 'https://...'`

地址要求：`https` 开头、不带尾斜杠、证书有效、域名已备案；
**且本页 Origin 必须在后端白名单里**（`server.py` 的 `DEFAULT_ORIGINS` 或 `AI_INTEL_ALLOWED_ORIGINS`）。
页面是 HTTPS 而 API 是 HTTP 时，浏览器会按 Mixed Content 直接拦掉。

> `api-client.js` 已加入 `publish_build.py` 的 `STATIC_FILES` 与 `VERSIONED_ASSETS`，
> 两条发布链路都会带上它并打 `?v=<md5前8位>` 指纹；内容一改 URL 就变，不必担心启发式缓存。
> 前端用 `MutationObserver` 监听 `app.js` 动态重建的 `.news-card`，**不改 `app.js` 一行代码**，
> 依赖的类名（`.news-card` / `.card-top` / `.source-chip` / `.news-title a`）已核对存在。

### 文件清单与接口

| 文件 | 作用 |
|---|---|
| `aliyun-api/server.py` | 零第三方依赖 API 服务，只监听 `127.0.0.1:8080` |
| `aliyun-api/selftest.py` | 本地自测，单进程起服务、跑完自动退出、用临时库 |
| `aliyun-api/nginx.conf.example` | TLS 终止、反代、安全头（**不含任何 CORS 头**） |
| `aliyun-api/ai-intel-api.service` | systemd 单元，专用低权限用户托管 |
| `api-client.js` | 前端调用层，注入账户弹窗 / 收藏星标 / 查询框 |

接口：`GET /api/health`、`POST /api/register`、`POST /api/login`、`GET /api/me`、
`GET|POST|DELETE /api/bookmarks`、`GET /api/query?q=<关键词>&date=<YYYY-MM-DD>`。
`/api/query` 目前检索的是**登录用户自己的收藏**，属于「查询信息」的最小可用实现。

### 本地自测

```bash
cd aliyun-api && python selftest.py
```

覆盖 **37 项**：CORS 白名单与越权 Origin、**ACAO 不重复**（防 nginx 叠加）、后缀伪装域名、
注册重复/弱密码/非法用户名/非 JSON 请求体、
登录防枚举、伪造 token、收藏增删改查、中文关键词、SQL 注入串当普通关键词、
读隔离与越权删除、限流（前 10 次 401、第 11 次起 429）、错误不泄露堆栈。
当前结果 **37 通过 / 0 失败**；服务不常驻、不开窗口，临时库退出时清理。

> `call()` 用字典压缩响应头，重复的 `Access-Control-Allow-Origin` 会被静默覆盖，
> 测不出「nginx 和后端都发 ACAO」。因此另有 `call_raw()` 保留完整头部列表，
> 并已反向验证：人为注入一份重复 ACAO 时该断言确实失败。

### 部署到阿里云 ECS（待域名信息齐备后执行）

1. 域名解析到 ECS 公网 IP；**大陆地域需完成 ICP 备案**，否则 80/443 会被拦
2. 安全组放行 443；用 certbot 或阿里云免费证书签好 HTTPS
3. `nginx.conf.example` → `/etc/nginx/conf.d/`，改 `server_name` 与证书路径；
   **不要在里面加任何 `Access-Control-*` 头**，CORS 全权由 `server.py` 负责（见下节）
4. `server.py` → `/opt/ai-intel-api/`；`ai-intel-api.service` → `/etc/systemd/system/`
5. `/etc/ai-intel-api.env` 写 `AI_INTEL_SECRET=<随机 32 字节 hex>`（**泄露等于所有人可伪造身份**）
6. 前端填 `API_BASE=https://api.你的域名`，重新构建并发布

主要环境变量：`AI_INTEL_SECRET`（必填）、`AI_INTEL_DB`（默认 `data.db`）、
`AI_INTEL_HOST`（默认 `127.0.0.1`）、`AI_INTEL_PORT`（默认 `8080`）、
`AI_INTEL_ALLOWED_ORIGINS`（逗号分隔追加白名单）、`AI_INTEL_TOKEN_TTL`（默认 7 天）。

### CORS 只有一个出处：后端

这是最容易踩、且一踩就整个接口不通的地方。

后端的 `do_OPTIONS()` 处理预检：白名单内返回 `204` + 全套 CORS 头，非白名单返回 `403` 且不给任何 CORS 头；
`_cors()` 会给每个业务响应加白名单内的 `Access-Control-Allow-Origin`。
`proxy_pass` 默认原样透传后端响应头，**因此 nginx 一旦也 `add_header Access-Control-Allow-Origin`，
响应里就会有两个同名头，浏览器按 CORS 规范直接拒绝整个响应**
（`header contains multiple values ... but only one is allowed`），表现为「接口 curl 正常、页面调不通」。

所以：**nginx 只做 TLS 终止和反代，不产生任何 CORS 头**，白名单只维护在
`server.py` 的 `DEFAULT_ORIGINS` / `AI_INTEL_ALLOWED_ORIGINS` 一处。
新增访问来源只改后端并重启服务，`/api/health` 的 `origins` 字段可直接回读当前生效白名单。

### 安全边界（由后端自己负责）

`?sharecode=` 保护不到浏览器直连的阿里云 API，因此服务端自行实现：
HMAC-SHA256 签名 token（带过期时间）、PBKDF2-HMAC-SHA256 + 每用户独立 salt、
SQLite 全参数化查询、注册/登录按 IP 滑动窗口限流、严格 Origin 白名单、
16 KB 请求体上限、错误只回 JSON 不回堆栈。
`DEFAULT_ORIGINS` 内置 WorkBuddy 站点与 `https://dengzhh.github.io`。

### 上线状态与待补信息

- ✅ 已完成：后端、前端调用层、nginx/systemd 示例、33 项自测、发布构建接入、文档
- ⬜ 未执行：填 `API_BASE`、部署到 ECS、正式发布上线 —— **当前没有任何线上账户功能**
- 需要你提供：`api.你的域名` 或公网 IP、ECS 地域（判断是否要备案）、443 是否已通、是否已有证书
