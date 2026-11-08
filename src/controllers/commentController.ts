import { Request, Response } from 'express';
import { UAParser } from 'ua-parser-js';
import prisma from '../utils/prisma';

/** 去掉 HTML 标签和控制字符，防止存储型 XSS 与怪异内容 */
function sanitizeText(input: unknown, maxLength: number): string {
  return String(input ?? '')
    .replace(/<[^>]*>/g, '')
    // eslint-disable-next-line no-control-regex
    .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]/g, '')
    .trim()
    .slice(0, maxLength);
}

function clientIp(req: Request): string {
  // 只有在配置了 TRUST_PROXY 时才信任 X-Forwarded-For（由 express 的 trust proxy 处理）
  return (req.ip || req.socket.remoteAddress || '127.0.0.1').replace('::ffff:', '');
}

export const commentController = {
  // 获取评论列表：组装成树状结构
  getList: async (req: Request, res: Response) => {
    try {
      const articleId = parseInt(req.params.articleId);
      if (!Number.isInteger(articleId)) {
        return res.status(400).json({ success: false, message: '文章 ID 不正确' });
      }
      const allComments = await prisma.comment.findMany({
        where: { articleId, status: 'APPROVED' },
        orderBy: { createdAt: 'asc' },
      });

      const commentMap = new Map<number, any>();
      const rootComments: any[] = [];

      allComments.forEach((comment) => {
        // 不把 IP 之类的敏感字段发给前台
        const { ip: _ip, ...safe } = comment;
        commentMap.set(comment.id, { ...safe, replies: [] });
      });

      allComments.forEach((comment) => {
        const item = commentMap.get(comment.id);
        if (comment.parentId && commentMap.has(comment.parentId)) {
          commentMap.get(comment.parentId).replies.push(item);
        } else {
          rootComments.push(item);
        }
      });

      return res.json({ success: true, data: rootComments.reverse() });
    } catch (error) {
      console.error(error);
      return res.status(500).json({ success: false, message: '获取评论失败' });
    }
  },

  // 创建评论：长度限制 + 冷却 + UA 解析
  create: async (req: Request, res: Response) => {
    try {
      const articleId = parseInt(req.params.articleId);
      if (!Number.isInteger(articleId)) {
        return res.status(400).json({ success: false, message: '文章 ID 不正确' });
      }

      const guestName = sanitizeText(req.body?.guestName, 30);
      const content = sanitizeText(req.body?.content, 2000);
      const guestEmail = sanitizeText(req.body?.guestEmail, 120);
      const replyTo = sanitizeText(req.body?.replyTo, 30) || null;
      const parentId = req.body?.parentId ? parseInt(req.body.parentId) : null;

      if (!guestName || !content) {
        return res.status(400).json({ success: false, message: '昵称和内容不能为空' });
      }
      if (guestEmail && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(guestEmail)) {
        return res.status(400).json({ success: false, message: '邮箱格式不正确' });
      }

      const article = await prisma.article.findUnique({
        where: { id: articleId },
        select: { id: true, status: true },
      });
      if (!article || article.status !== 'PUBLISHED') {
        return res.status(404).json({ success: false, message: '文章不存在' });
      }

      if (parentId !== null) {
        const parent = await prisma.comment.findUnique({
          where: { id: parentId },
          select: { articleId: true },
        });
        if (!parent || parent.articleId !== articleId) {
          return res.status(400).json({ success: false, message: '回复的评论不存在' });
        }
      }

      const ip = clientIp(req);

      // --- 🛡️ 同一 IP 10 秒冷却 ---
      const last = await prisma.comment.findFirst({
        where: { ip, createdAt: { gte: new Date(Date.now() - 10_000) } },
        orderBy: { createdAt: 'desc' },
      });
      if (last) {
        return res.status(429).json({ success: false, message: '请不要连续刷评论，休息一下再来～' });
      }

      // --- ⚙️ 解析设备信息 ---
      const parser = new UAParser(req.headers['user-agent']);
      const os = parser.getOS().name || '未知系统';
      const browser = parser.getBrowser().name || '浏览器';
      const device = parser.getDevice().model ? ` (${parser.getDevice().model})` : '';
      const uaString = `${os}${device} · ${browser}`.slice(0, 120);

      const avatarPath = `/touxiang/tou${(guestName.length % 8) + 1}.png`;

      const newComment = await prisma.comment.create({
        data: {
          articleId,
          guestName,
          guestEmail: guestEmail || null,
          content,
          parentId,
          replyTo,
          ip,
          ua: uaString,
          avatar: avatarPath,
          status: 'APPROVED',
        },
      });

      return res.json({ success: true, data: newComment });
    } catch (error) {
      console.error(error);
      return res.status(500).json({ success: false, message: '发送电波失败' });
    }
  },

  // 删除评论（后台，需要管理令牌）
  delete: async (req: Request, res: Response) => {
    try {
      const id = parseInt(req.params.id);
      if (!Number.isInteger(id)) {
        return res.status(400).json({ success: false, message: '评论 ID 不正确' });
      }
      await prisma.comment.delete({ where: { id } });
      return res.json({ success: true, message: '电波已被永久抹除' });
    } catch (error) {
      console.error(error);
      return res.status(500).json({ success: false, message: '抹除失败，对方结界太强' });
    }
  },

  // 全量评论（后台专用，需要管理令牌）
  getAll: async (_req: Request, res: Response) => {
    try {
      const comments = await prisma.comment.findMany({
        include: { article: { select: { title: true } } },
        orderBy: { createdAt: 'desc' },
      });
      return res.json({ success: true, data: comments });
    } catch (error) {
      console.error(error);
      return res.status(500).json({ success: false, message: '获取全量评论失败' });
    }
  },
};
