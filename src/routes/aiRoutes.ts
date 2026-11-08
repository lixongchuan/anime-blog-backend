// src/routes/aiRoutes.ts
import express from 'express';
import { aiHealth, aiInfo, chatWithAI } from '../controllers/aiController';
import { requireAdmin } from '../middleware/auth';
import { rateLimit } from '../middleware/security';
import { config } from '../config';

const router = express.Router();

// 公开：当前使用的服务商/模型（不含 key）
router.get('/info', aiInfo);

// 管理员：真实打一次模型，验证 key 与模型名是否可用
router.get('/health', requireAdmin, aiHealth);

// 对话：限流，防止被当成免费 API 刷
router.post(
  '/chat',
  rateLimit('ai', config.rateLimit.ai.windowMs, config.rateLimit.ai.max),
  chatWithAI,
);

export default router;
