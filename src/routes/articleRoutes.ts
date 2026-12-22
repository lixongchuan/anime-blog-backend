import { Router } from 'express';
import { articleController } from '../controllers/articleController';
import { categoryController } from '../controllers/categoryController';
import { tagController } from '../controllers/tagController';
import { commentController } from '../controllers/commentController';
import { uploadHandler } from '../controllers/uploadController';
import { optionalAdmin, requireAdmin, verifyAdminPassword } from '../middleware/auth';
import { rateLimit } from '../middleware/security';
import { config } from '../config';

const router = Router();

// === 管理端登录：校验口令（默认 sakura），通过后下发管理令牌 ===
router.post('/admin/login', rateLimit('login', 60_000, 10), (req, res) => {
  const password = typeof req.body?.password === 'string' ? req.body.password : '';
  if (!verifyAdminPassword(password)) {
    return res.status(401).json({ success: false, message: '口令错误，结界拒绝了你的请求' });
  }
  if (!config.adminToken) {
    return res.status(503).json({ success: false, message: '请在 .env 中配置 ADMIN_TOKEN 后重启服务' });
  }
  return res.json({ success: true, data: { token: config.adminToken } });
});

// === 管理端令牌校验（供前端登录使用）===
router.get('/admin/verify', requireAdmin, (_req, res) => {
  res.json({ success: true, data: { ok: true } });
});

// === 文章相关 ===
router.get('/articles', optionalAdmin, articleController.getList);
router.get('/articles/:id', optionalAdmin, articleController.getDetail);
router.post('/articles', requireAdmin, articleController.create);
router.put('/articles/:id', requireAdmin, articleController.update);
router.delete('/articles/:id', requireAdmin, articleController.delete);

// 图片上传：仅管理员，限流 + 类型/大小限制
router.post(
  '/upload',
  requireAdmin,
  rateLimit('upload', config.rateLimit.upload.windowMs, config.rateLimit.upload.max),
  uploadHandler,
);

// === 评论 ===
router.get('/articles/:articleId/comments', commentController.getList);
router.post(
  '/articles/:articleId/comments',
  rateLimit('comment', config.rateLimit.comment.windowMs, config.rateLimit.comment.max),
  commentController.create,
);
router.get('/comments/all', requireAdmin, commentController.getAll);
router.delete('/comments/:id', requireAdmin, commentController.delete);

// === 分类 ===
router.get('/categories', categoryController.getList);
router.post('/categories', requireAdmin, categoryController.create);
router.delete('/categories/:id', requireAdmin, categoryController.delete);

// === 标签 ===
router.get('/tags', tagController.getList);

export default router;
