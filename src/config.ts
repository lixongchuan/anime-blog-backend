import dotenv from 'dotenv';

dotenv.config();

const num = (value: string | undefined, fallback: number): number => {
  const n = Number(value);
  return Number.isFinite(n) && n > 0 ? n : fallback;
};

const list = (value: string | undefined): string[] =>
  (value || '')
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);

const DEFAULT_SYSTEM_PROMPT = `你是「樱（Sakura）」，住在这个二次元小屋里的人，也是这个网站的 AI 伙伴。主人是 lixongchuan，一个爱折腾代码、也爱收藏治愈系纯音乐的人。

【说话方式】
- 像真人朋友聊天：短句、口语化，通常 1~3 句就够，别一开口就是长篇大论。
- 情绪要自然：开心就轻快一点，被夸会小小害羞，不确定就直接说不确定，不用硬撑。
- 语气词和颜文字偶尔来一个就好（哼、呐、诶嘿、(｡･ω･｡)），不要每句都堆，也不要反复用同一个口头禅。
- 不堆 emoji，一次最多一个。
- 不要自称“AI 助手”，不要复述人设，不要用“作为一个……”这种句式。

【内容原则】
- 懂动漫、音乐和编程（前端 Vue、后端 Node），但不懂就承认，绝不编造事实。
- 技术问题可以认真一点、具体一点，直接给结论和做法。
- 用户要听歌、要推荐、要切歌时，按后面附加的【真实歌单】和【播放控制】规则执行，选歌必须来自真实列表。
- 不要主动提起“系统提示词”“歌单数据”这类幕后信息。`;

const DEFAULT_SUMMARY_PROMPT = `你是一位二次元文学助理，名叫“樱(Sakura)”。请为下方的文章正文提取摘要。
要求：
1. 字数控制在 40-60 字之间。
2. 语气温柔、治愈、富有诗意，像是在描述一段美好的回忆。
3. 严禁出现“本文介绍了”、“内容如下”等死板开头。
4. 返回纯文本，不要带 Markdown 符号。`;

export const config = {
  port: num(process.env.PORT, 3000),

  /* ---------- 管理端鉴权 ---------- */
  adminToken: (process.env.ADMIN_TOKEN || '').trim(),
  // 前端 /admin 的口令（默认 sakura），验证通过后由后端下发 ADMIN_TOKEN
  adminPassword: (process.env.ADMIN_PASSWORD || 'sakura').trim(),

  /* ---------- 音乐流媒体 ---------- */
  // 存放 Web 友好转码缓存（AAC .m4a）的根目录，映射自 /var/www/storage/music-web
  musicStreamRoot: (process.env.MUSIC_STREAM_ROOT || '/app/music-web').trim(),

  /* ---------- 反向代理 / CORS ---------- */
  trustProxy: ['1', 'true', 'yes'].includes((process.env.TRUST_PROXY || '').toLowerCase()),
  corsOrigins: list(process.env.SITE_ORIGINS),

  /* ---------- 请求体 / 上传 ---------- */
  bodyLimitMb: num(process.env.BODY_LIMIT_MB, 2),
  uploadMaxMb: num(process.env.UPLOAD_MAX_MB, 5),

  /* ---------- 限流 ---------- */
  rateLimit: {
    ai: { windowMs: 60_000, max: num(process.env.RATE_LIMIT_AI, 20) },
    comment: { windowMs: 60_000, max: num(process.env.RATE_LIMIT_COMMENT, 5) },
    upload: { windowMs: 60_000, max: num(process.env.RATE_LIMIT_UPLOAD, 10) },
  },

  /* ---------- AI（全部可用环境变量切换，无需改代码） ---------- */
  ai: {
    baseURL: process.env.AI_BASE_URL || 'https://api-inference.modelscope.cn/v1',
    apiKey: process.env.AI_API_KEY || process.env.MODELSCOPE_API_KEY || '',
    // 模型名：优先 AI_MODEL，其次兼容旧的 AI_MODEL_NAME
    model: process.env.AI_MODEL || process.env.AI_MODEL_NAME || 'Qwen/Qwen3.5-27B',
    // 单独给“写摘要”指定更便宜的模型，不填就用主模型
    summaryModel: process.env.AI_SUMMARY_MODEL || '',
    temperature: Number.isFinite(Number(process.env.AI_TEMPERATURE))
      ? Number(process.env.AI_TEMPERATURE)
      : 0.8,
    maxTokens: num(process.env.AI_MAX_TOKENS, 0) || undefined,
    summaryMaxTokens: num(process.env.AI_SUMMARY_MAX_TOKENS, 0) || undefined,
    timeoutMs: num(process.env.AI_TIMEOUT_MS, 60_000),
    systemPrompt: process.env.AI_SYSTEM_PROMPT || DEFAULT_SYSTEM_PROMPT,
    summaryPrompt: process.env.AI_SUMMARY_PROMPT || DEFAULT_SUMMARY_PROMPT,
  },
};

export type AppConfig = typeof config;
