# 每日简报自动工作流

脚本：`scripts/daily-digest.py`（提示词：`scripts/daily-digest-prompt.md`）

每天三个独立版面（北京时间）：

| 时间 | 版面 | 内容 | 标签 |
|---|---|---|---|
| 08:30 | 早报 | 科技要闻（晚点LatePost、IT之家）+ Hacker News 精选，各 2 条并附解读 | 日报/科技/Hacker News/晚点 |
| 12:30 | 午报 | 百度热搜 + 今日头条热榜各 5 条，各选 1–2 条事件解读 | 日报/热点 |
| 19:30 | 晚报 | Wallhaven 动漫图集 3 张 + 今日观察 1–2 条 | 日报/图集/观察 |

- 文风：记者初稿 → 编辑精修两段式，专业平实、报社语气；禁用词与结构自动校验，失败自动重试。
- 分类：`每日简报`（自动创建）；内容/摘要/封面/标签自动发布到博客。
- 去重与幂等：`blog-data/daily-digest/state.json` 记录近 14 天已用条目；同日同版面已发布会自动跳过；草稿缓存位于 `blog-data/daily-digest/drafts/`。
- 定时：`/etc/cron.d/anime-blog-daily`，每个版面失败后隔 1 小时重试；日志 `/var/log/anime-blog-daily.log` 与 `blog-data/daily-digest/run.log`。

## 常用命令

```bash
cd /root/my-blog/anime-blog-backend

# 生成三版预览（不发文章）
python3 scripts/daily-digest.py --dry-run --edition all

# 单版面预览
python3 scripts/daily-digest.py --dry-run --edition morning

# 发布指定版面
python3 scripts/daily-digest.py --edition morning|noon|evening

# 立即依次发布三版
python3 scripts/daily-digest.py --edition all

# 创建临时草稿再删除，验证发布链路
python3 scripts/daily-digest.py --test-publish --edition morning

# 强制重新生成当天草稿
python3 scripts/daily-digest.py --dry-run --edition all --force
```

预览文件位于 `blog-data/uploads/daily-preview/YYYYMMDD-{morning,noon,evening}.md`，公网访问：`https://sak.bupang.site/uploads/daily-preview/...`。图集图片保存到 `blog-data/uploads/daily/`。

## 可选环境变量（读取 `anime-blog-backend/.env`）

| 变量 | 默认 | 说明 |
|---|---|---|
| `DIGEST_MODEL` | `AI_MODEL` | 简报改写模型 |
| `DIGEST_TEMPERATURE` | `0.35` | 生成温度 |
| `DIGEST_MAX_TOKENS` | `5200` | 单次生成上限 |
| `DIGEST_ENABLE_THINKING` | `0` | 是否启用推理思考（默认关闭以提速） |
| `DIGEST_CATEGORY` | `每日简报` | 发布分类 |
| `DIGEST_STATUS` | `PUBLISHED` | 发布状态（可设 `DRAFT`） |
| `BLOG_BASE_URL` | `http://127.0.0.1:3000` | 博客 API 地址 |
| `PUBLIC_BASE_URL` | `https://sak.bupang.site` | 预览链接域名 |

依赖：`requests`、`Pillow`（当前系统已安装）。
