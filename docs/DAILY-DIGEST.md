# 每日简报 & 晚间工具小技巧自动工作流

脚本：`scripts/daily-digest.py`（提示词：`scripts/daily-digest-prompt.md`）
技巧库：`scripts/tool-tips-library.json`；SVG 卡片生成：`scripts/tip_card.py`

## 版面与时间（北京时间）

| 时间 | 版面 | 内容 | 分类 | 标签 |
|---|---|---|---|---|
| 08:30 | 早报 `morning` | 科技要闻（晚点LatePost、IT之家）+ Hacker News 精选，各 2 条并附解读 | 每日简报 | 日报/科技/Hacker News/晚点 |
| 12:30 | 午报 `noon` | 百度热搜 + 今日头条热榜各 5 条，各选 1–2 条事件解读 | 每日简报 | 日报/热点 |
| 19:30 | 晚报 `evening` | Wallhaven 动漫图集 3 张（本地 WebP）+ 今日观察 1–2 条 | 每日简报 | 日报/图集/观察 |
| 21:00 | 晚间技巧 `tips` | 2–3 个工具小技巧：常青技巧库轮换 + 可选 GitHub Trending 当日新工具；每条配品牌化 SVG 技巧卡片 + 步骤 + 小提示 + 来源 | 工具技巧 | 工具/技巧/效率 |

- `tips` 版面固定组合：**1 条 GitHub Trending/当日新工具 + 2 条贴近日常生活的实用技巧**（没有可用新工具时退化为 2 条生活技巧 + 1 条通用技巧）。技巧库 `tool-tips-library.json` 现有 32 条，其中 20 条标记为生活类（自动续费检查、照片位置隐私、医疗急救卡、文档扫描、离线地图、重复照片清理、专注模式、键盘快捷短语、用药提醒、紧急 SOS、Wi‑Fi 共享、手机存储清理等），近 5 天不重复并按日期/分类轮换。
- 每张 SVG 卡片输出到 `blog-data/uploads/daily/YYYYMMDD-tips-{1..3}.svg`，文章内嵌展示，第一张也作为封面 `coverUrl`。
- 文风：记者初稿 → 编辑精修两段式；工具技巧版禁用夸张营销词和“解读：”段，每条按 适合场景 / 怎么做 / 小提示 / 适用平台 / 延伸阅读 输出并自动校验。
- 分类自动查询/创建（`每日简报`、`工具技巧`）；摘要由脚本生成平实摘要传递给后端，不走旧的诗意摘要。
- 去重与幂等：`blog-data/daily-digest/state.json` 记录已用条目与各版面发布状态；同日同版面已发布会自动跳过；草稿缓存位于 `blog-data/daily-digest/drafts/`。
- 定时：`/etc/cron.d/anime-blog-daily`：
  - 早报 08:30 / 09:30 重试
  - 午报 12:30 / 13:30 重试
  - 晚报 19:30 / 20:30 重试
  - 工具小技巧 21:00 / 22:00 / 23:00 重试
- 日志：`/var/log/anime-blog-daily.log` 与 `blog-data/daily-digest/run.log`。

## 常用命令

```bash
cd /root/my-blog/anime-blog-backend

# 生成全部四版预览（不发文章）
python3 scripts/daily-digest.py --dry-run --edition all

# 单版面预览
python3 scripts/daily-digest.py --dry-run --edition tips

# 发布指定版面
python3 scripts/daily-digest.py --edition morning|noon|evening|tips

# 立即依次发布四版
python3 scripts/daily-digest.py --edition all

# 创建临时草稿再删除，验证发布链路
python3 scripts/daily-digest.py --test-publish --edition tips

# 强制重新生成当天草稿
python3 scripts/daily-digest.py --dry-run --edition tips --force
```

预览文件位于 `blog-data/uploads/daily-preview/YYYYMMDD-{morning,noon,evening,tips}.md`，公网访问：`https://sak.bupang.site/uploads/daily-preview/...`。图集图片与技巧卡片位于 `blog-data/uploads/daily/`。

## 可选环境变量（读取 `anime-blog-backend/.env`）

| 变量 | 默认 | 说明 |
|---|---|---|
| `DIGEST_MODEL` | `AI_MODEL` | 简报改写模型 |
| `DIGEST_TEMPERATURE` | `0.35` | 生成温度 |
| `DIGEST_MAX_TOKENS` | `5200` | 单次生成上限 |
| `DIGEST_ENABLE_THINKING` | `0` | 是否启用推理思考（默认关闭以提速） |
| `DIGEST_CATEGORY` | `每日简报` | 三版日报分类 |
| `DIGEST_TIPS_CATEGORY` | `工具技巧` | 工具技巧分类 |
| `DIGEST_TIP_REPEAT_DAYS` | `9` | 技巧库重复间隔天数（20 条生活技巧 × 2 条/天） |
| `DIGEST_STATUS` | `PUBLISHED` | 发布状态（可设 `DRAFT`） |
| `BLOG_BASE_URL` | `http://127.0.0.1:3000` | 博客 API 地址 |
| `PUBLIC_BASE_URL` | `https://sak.bupang.site` | 预览链接域名 |

依赖：`requests`、`Pillow`（当前系统已安装）。


## 自动扩充技巧库

- 种子：`scripts/tool-tips-seeds.json`（官方帮助页直链 + 主题/分类/平台提示）
- 提示词：`scripts/expand-tip-prompt.md`（只允许依据页面文本提取 + 二次事实复核）
- 脚本：`scripts/expand-tip-library.py`
- 流程：抓取官方页面正文（HTMLParser 去导航/脚注）→ AI 提取单条技巧 JSON → AI 事实复核（步骤必须有来源支持）→ 字段/长度/禁用词/去重/来源 HTTP 200 校验 → 试渲染 SVG 卡片并 XML 解析 → 备份旧库 → 原子写入 `tool-tips-library.json`
- 失败处理：单个种子失败自动跳过；若没有任何通过条目则不改库；AI 余额/网络失败不会破坏现有库（已通过的条目仍可安全写入）
- 定时：`/etc/cron.d/anime-blog-tips-expand` 每周日 04:30 执行 `--target-life 28 --max-add 8`；日志 `/var/log/anime-blog-tips-expand.log` 与 `blog-data/daily-digest/expand.log`
- 当前状态：生活技巧 28 条（达标），种子 13 个已用 8 个，剩余 5 个待 AI 余额恢复后可按需继续扩充（apple 睡眠定时目录页/Google 医疗记录/Chrome 同步/Chrome 丢失设备/Windows 设备管理器驱动更新）

```bash
cd /root/my-blog/anime-blog-backend
python3 scripts/expand-tip-library.py --stats
python3 scripts/expand-tip-library.py --dry-run --target-life 28 --max-add 3
python3 scripts/expand-tip-library.py --target-life 28 --max-add 8
```
