import express from 'express';
import cors from 'cors';
import path from 'path';
import { config } from './config';
import { securityHeaders } from './middleware/security';

// 路由
import musicRoutes from './routes/musicRoutes';
import articleRoutes from './routes/articleRoutes';
import aiRoutes from './routes/aiRoutes';

const app = express();

// 隐藏 Express 指纹
app.disable('x-powered-by');

// 只有显式配置了 TRUST_PROXY 才信任反向代理头（否则 X-Forwarded-For 可被伪造）
if (config.trustProxy) app.set('trust proxy', 1);

// 安全响应头
app.use(securityHeaders);

// CORS：默认只允许同源（不发送 CORS 头）；需要跨域时在 SITE_ORIGINS 里显式列白名单
if (config.corsOrigins.length > 0) {
  app.use(cors({ origin: config.corsOrigins }));
}

// 请求体大小限制
app.use(express.json({ limit: `${config.bodyLimitMb}mb` }));
app.use(express.urlencoded({ extended: true, limit: `${config.bodyLimitMb}mb` }));

// 所有 API 响应使用 UTF-8 编码
app.use((req, res, next) => {
  if (req.path.startsWith('/api/')) {
    res.setHeader('Content-Type', 'application/json; charset=utf-8');
  }
  next();
});

// 上传目录：禁止当作 HTML/脚本执行（防存储型 XSS）
app.use(
  '/uploads',
  express.static(path.join(process.cwd(), 'public', 'uploads'), {
    setHeaders: (res) => {
      res.setHeader('X-Content-Type-Options', 'nosniff');
      res.setHeader('Content-Security-Policy', "default-src 'none'; sandbox");
    },
  }),
);

// 开放静态目录
app.use(express.static(path.join(process.cwd(), 'public')));

// 测试接口
app.get('/api/ping', (_req, res) => {
  res.json({ success: true, message: '🌸 Anime Blog Backend is running!', status: 'ok' });
});

app.use('/api/music', musicRoutes);
app.use('/api', articleRoutes);
app.use('/api/ai', aiRoutes);

// ==========================================
// 生产环境 (Docker) 前端托管与路由兜底
// ==========================================
app.use(express.static(path.join(process.cwd(), 'dist')));

app.get('*', (req, res) => {
  if (!req.path.startsWith('/api')) {
    res.sendFile(path.join(process.cwd(), 'dist/index.html'));
  } else {
    res.status(404).json({ success: false, message: '结界传送门不存在' });
  }
});

// 统一错误处理（含 JSON 解析错误 / 请求体过大）
app.use((err: any, _req: express.Request, res: express.Response, _next: express.NextFunction) => {
  const status = err?.status || err?.statusCode || 500;
  if (status >= 500) console.error('Unhandled error:', err);
  res.status(status).json({
    success: false,
    message: status === 413 ? '请求体太大了' : status === 400 ? '请求格式不正确' : '服务器开小差了',
  });
});

export default app;
