# 二次元数字小屋 · 后端

Vue 前端 + Node/Express + Prisma(SQLite) 的个人博客后端，含：
- 文章 / 分类 / 标签 / 评论 / 音乐库 API
- AI 聊天（SSE 流式）+ 文章摘要
- 真实歌单点歌：AI 按「风格/情绪/场景/语种/能量」标签选歌，并下发播放指令
- 管理令牌鉴权、上传白名单、限流等安全措施

## 快速开始

```bash
cp .env.example .env      # 填入 ADMIN_TOKEN 与 AI_API_KEY
docker compose up -d --build
```

- 站点：由 Caddy 反代到 `127.0.0.1:3000`
- 管理端：`/admin`，首次进入会提示输入 `ADMIN_TOKEN`
- AI 自检：`curl -H "X-Admin-Token: $ADMIN_TOKEN" http://127.0.0.1:3000/api/ai/health`

## 环境变量
见 [`docs/ENV.md`](docs/ENV.md)。换模型只改 `AI_MODEL` 后 `docker compose up -d`。

## 歌单标签
见 [`docs/MUSIC-TAGS.md`](docs/MUSIC-TAGS.md)。给新歌打标：

```bash
docker exec magic-anime-blog npx tsx scripts/tag-tracks.ts
```

## 说明
- `dist/` 是前端构建产物（当前前端源码暂缺，线上直接使用该产物，含少量运行时注入脚本）
- `blog-data/` 是运行时数据，已加入 `.gitignore`
- 数据库结构与迁移以 `prisma/schema.prisma` 为准，容器启动时执行 `prisma db push`
