import crypto from 'crypto';
import type { Request, Response, NextFunction } from 'express';
import { config } from '../config';

/** 从请求里取出管理令牌：Authorization: Bearer xxx 或 X-Admin-Token: xxx */
function readToken(req: Request): string {
  const auth = req.get('authorization') || '';
  if (auth.toLowerCase().startsWith('bearer ')) return auth.slice(7).trim();
  return (req.get('x-admin-token') || '').trim();
}

function safeEqual(a: string, b: string): boolean {
  const ab = Buffer.from(a);
  const bb = Buffer.from(b);
  if (ab.length !== bb.length) return false;
  return crypto.timingSafeEqual(ab, bb);
}

/** 校验管理口令（前端 /admin 登录使用），恒定时间比较 */
export function verifyAdminPassword(input: string): boolean {
  if (!input) return false;
  const a = Buffer.from(input);
  const b = Buffer.from(config.adminPassword);
  if (a.length !== b.length) return false;
  return crypto.timingSafeEqual(a, b);
}

export function isAdminRequest(req: Request): boolean {
  if (!config.adminToken) return false;
  const supplied = readToken(req);
  return Boolean(supplied) && safeEqual(supplied, config.adminToken);
}

/** 强制鉴权：写操作 / 管理接口必须带令牌 */
export function requireAdmin(req: Request, res: Response, next: NextFunction) {
  if (!config.adminToken) {
    return res.status(503).json({
      success: false,
      message: '管理端未启用：请在 .env 中配置 ADMIN_TOKEN 后重启服务',
    });
  }
  if (!isAdminRequest(req)) {
    return res.status(401).json({ success: false, message: '未授权：缺少或错误的管理令牌' });
  }
  return next();
}

/** 可选鉴权：用于「管理员能看到草稿，普通访客只能看已发布」这类场景 */
export function optionalAdmin(req: Request, _res: Response, next: NextFunction) {
  (req as Request & { isAdmin?: boolean }).isAdmin = isAdminRequest(req);
  next();
}
