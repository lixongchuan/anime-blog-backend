# 环境变量说明（改完 `docker compose up -d` 生效）

## AI（模型淘汰时只需要改这里）
| 变量 | 说明 | 示例 |
|---|---|---|
| `AI_BASE_URL` | 服务商 OpenAI 兼容地址 | `https://api-inference.modelscope.cn/v1` |
| `AI_API_KEY` | 密钥（优先于 MODELSCOPE_API_KEY） | `ms-xxxx` |
| `AI_MODEL` | ⭐ 主对话模型 | `Qwen/Qwen3.5-27B` |
| `AI_SUMMARY_MODEL` | 摘要专用模型，留空=复用主模型 | `deepseek-ai/DeepSeek-V4.1-Flash` |
| `AI_TEMPERATURE` | 随机度 | `0.8` |
| `AI_MAX_TOKENS` | 回复上限，留空=服务商默认 | `512` |
| `AI_TIMEOUT_MS` | 超时毫秒 | `60000` |
| `AI_SYSTEM_PROMPT` | 覆盖「樱」的人设提示词 | 长文本 |
| `AI_SUMMARY_PROMPT` | 覆盖摘要提示词 | 长文本 |

换服务商示例（DeepSeek 官方）：
```
AI_BASE_URL=https://api.deepseek.com/v1
AI_API_KEY=sk-xxxx
AI_MODEL=deepseek-chat
```

自检：`curl -H "X-Admin-Token: $ADMIN_TOKEN" https://sak.bupang.site/api/ai/health`
返回 ok 说明 key + 模型名都可用。

## 管理端
| 变量 | 说明 |
|---|---|
| `ADMIN_TOKEN` | 所有写操作/管理接口的令牌。请求头 `X-Admin-Token: xxx` 或 `Authorization: Bearer xxx` |

## 安全 / 限流
| 变量 | 默认 | 说明 |
|---|---|---|
| `TRUST_PROXY` | `1` | 在 Caddy/Nginx 后必须开，否则拿不到真实 IP |
| `SITE_ORIGINS` | 空 | 跨域白名单，逗号分隔；空=只允许同源 |
| `BODY_LIMIT_MB` | `2` | 请求体上限 |
| `UPLOAD_MAX_MB` | `5` | 上传图片上限，只允许 jpg/png/webp/gif/avif |
| `RATE_LIMIT_AI` | `20` | 每分钟 AI 对话次数（按 IP） |
| `RATE_LIMIT_COMMENT` | `5` | 每分钟评论次数（按 IP），另有 10 秒冷却 |
| `RATE_LIMIT_UPLOAD` | `10` | 每分钟上传次数（按 IP） |

## 前端如何带令牌
`dist/index.html` 里注入了一小段脚本：进入 `/admin` 时会提示输入令牌，存在 `localStorage.admin_token`，
之后所有 `/api/*` 请求自动带上 `X-Admin-Token`。换令牌后清一下 localStorage 再进即可。
