import { Request, Response } from 'express';
import prisma from '../utils/prisma';
import { generateSummary } from '../services/aiClient';

// 🛠️ 提取 Markdown 中第一张图片的工具函数
const extractFirstImageFromMarkdown = (markdown: string): string | null => {
  if (!markdown) return null;
  const match = markdown.match(/!\[.*?\]\((.*?)\)/);
  if (match && match[1]) {
    let imageUrl = match[1];
    const mediaBase = process.env.MEDIA_BASE || 'http://localhost:3000';
    if (imageUrl.startsWith(mediaBase)) {
      imageUrl = imageUrl.replace(mediaBase, '');
    }
    return imageUrl;
  }
  return null;
};

const clampInt = (value: unknown, fallback: number, min: number, max: number): number => {
  const n = parseInt(String(value), 10);
  if (!Number.isFinite(n)) return fallback;
  return Math.min(Math.max(n, min), max);
};

const isAdmin = (req: Request): boolean => Boolean((req as Request & { isAdmin?: boolean }).isAdmin);

/** AI 摘要失败时的兜底，保证文章仍能保存 */
const safeSummary = async (content: string): Promise<string> => {
  try {
    const summary = await generateSummary(content);
    if (summary) return summary;
  } catch (error) {
    console.warn('⚠️ AI 摘要生成失败，使用正文截断兜底:', error instanceof Error ? error.message : error);
  }
  return content.replace(/<[^>]*>/g, '').replace(/[#*`>\-]/g, '').trim().slice(0, 80) + '...';
};

export const articleController = {
  /** 1. 获取文章列表（草稿仅管理员可见） */
  getList: async (req: Request, res: Response) => {
    try {
      const page = clampInt(req.query.page, 1, 1, 10_000);
      const pageSize = clampInt(req.query.pageSize, 10, 1, 50);
      const categoryId = req.query.categoryId ? parseInt(String(req.query.categoryId), 10) : undefined;
      const q = String(req.query.q || '').trim().slice(0, 60);
      const tag = String(req.query.tag || '').trim().slice(0, 30);

      // 普通访客强制只能看已发布文章，避免草稿泄露
      const status = isAdmin(req) ? String(req.query.status || 'PUBLISHED') : 'PUBLISHED';
      if (!['PUBLISHED', 'DRAFT'].includes(status)) {
        return res.status(400).json({ success: false, message: '状态参数不正确' });
      }

      const where: any = {
        status,
        categoryId: Number.isInteger(categoryId) ? categoryId : undefined,
      };
      if (tag) {
        where.tags = { some: { name: tag } };
      }
      if (q) {
        where.OR = [
          { title: { contains: q } },
          { summary: { contains: q } },
          { tags: { some: { name: { contains: q } } } },
        ];
      }

      const [total, viewsAgg, articles] = await Promise.all([
        prisma.article.count({ where }),
        prisma.article.aggregate({ where, _sum: { views: true } }),
        prisma.article.findMany({
          where,
          skip: (page - 1) * pageSize,
          take: pageSize,
          orderBy: [{ isTop: 'desc' }, { createdAt: 'desc' }],
          select: {
            id: true,
            title: true,
            coverUrl: true,
            summary: true,
            views: true,
            isTop: true,
            createdAt: true,
            category: { select: { id: true, name: true } },
            tags: { select: { id: true, name: true, color: true } },
          },
        }),
      ]);

      return res.json({
        success: true,
        data: { total, totalViews: viewsAgg._sum.views || 0, page, pageSize, list: articles },
      });
    } catch (error) {
      console.error(error);
      return res.status(500).json({ success: false, message: '获取文章列表失败' });
    }
  },

  /** 2. 获取文章详情（草稿仅管理员可见） */
  getDetail: async (req: Request, res: Response) => {
    try {
      const id = parseInt(req.params.id);
      if (!Number.isInteger(id)) {
        return res.status(400).json({ success: false, message: '文章 ID 不正确' });
      }
      const exists = await prisma.article.findUnique({ where: { id }, select: { status: true } });
      if (!exists || (exists.status !== 'PUBLISHED' && !isAdmin(req))) {
        return res.status(404).json({ success: false, message: '文章不存在' });
      }
      const article = await prisma.article.update({
        where: { id },
        data: { views: { increment: 1 } },
        include: { category: true, tags: true },
      });
      return res.json({ success: true, data: article });
    } catch (error) {
      return res.status(404).json({ success: false, message: '文章不存在' });
    }
  },

  /** 3. 创建文章（管理员） */
  create: async (req: Request, res: Response) => {
    try {
      const { title, content, coverUrl, categoryId, isTop, status, tags, summary } = req.body || {};
      const cleanTitle = String(title || '').trim().slice(0, 200);
      const cleanContent = String(content || '');
      if (!cleanTitle || !cleanContent) {
        return res.status(400).json({ success: false, message: '标题和正文不能为空' });
      }
      if (cleanContent.length > 500_000) {
        return res.status(413).json({ success: false, message: '正文太长了' });
      }
      if (status && !['PUBLISHED', 'DRAFT'].includes(status)) {
        return res.status(400).json({ success: false, message: '状态参数不正确' });
      }

      const finalCoverUrl = coverUrl || extractFirstImageFromMarkdown(cleanContent);
      const cleanSummary = typeof summary === 'string' ? summary.replace(/\s+/g, ' ').trim().slice(0, 240) : '';
      const aiSummary = cleanSummary || (await safeSummary(cleanContent));
      const tagArray: string[] = Array.isArray(tags) ? tags.slice(0, 10).map((t) => String(t).slice(0, 30)) : [];
      const catId = categoryId ? parseInt(String(categoryId), 10) : undefined;

      const article = await prisma.article.create({
        data: {
          title: cleanTitle,
          content: cleanContent,
          coverUrl: finalCoverUrl,
          summary: aiSummary,
          categoryId: Number.isInteger(catId) ? catId : undefined,
          isTop: Boolean(isTop),
          status: status || 'PUBLISHED',
          tags: {
            connectOrCreate: tagArray.filter(Boolean).map((tagName) => ({
              where: { name: tagName },
              create: { name: tagName },
            })),
          },
        },
        include: { tags: true, category: true },
      });

      return res.json({ success: true, message: '发布成功', data: article });
    } catch (error) {
      console.error(error);
      return res.status(500).json({ success: false, message: '发布文章失败' });
    }
  },

  /** 4. 更新文章（管理员） */
  update: async (req: Request, res: Response) => {
    try {
      const id = parseInt(req.params.id);
      if (!Number.isInteger(id)) {
        return res.status(400).json({ success: false, message: '文章 ID 不正确' });
      }
      const { title, content, coverUrl, categoryId, isTop, status, tags, summary } = req.body || {};

      let finalCoverUrl = coverUrl;
      let finalSummary: string | undefined = typeof summary === 'string' && summary.trim() ? summary.replace(/\s+/g, ' ').trim().slice(0, 240) : undefined;

      if (content) {
        if (String(content).length > 500_000) {
          return res.status(413).json({ success: false, message: '正文太长了' });
        }
        if (!finalCoverUrl) finalCoverUrl = extractFirstImageFromMarkdown(String(content));
        if (!finalSummary) finalSummary = await safeSummary(String(content));
      }

      const hasTags = Array.isArray(tags);
      const tagArray: string[] = hasTags
        ? tags.slice(0, 10).map((t: unknown) => String(t).slice(0, 30))
        : [];
      const catId = categoryId ? parseInt(String(categoryId), 10) : undefined;
      if (status && !['PUBLISHED', 'DRAFT'].includes(status)) {
        return res.status(400).json({ success: false, message: '状态参数不正确' });
      }

      const article = await prisma.article.update({
        where: { id },
        data: {
          title: title ? String(title).trim().slice(0, 200) : undefined,
          content,
          coverUrl: finalCoverUrl,
          ...(finalSummary && { summary: finalSummary }),
          categoryId: Number.isInteger(catId) ? catId : undefined,
          isTop: isTop === undefined ? undefined : Boolean(isTop),
          status,
          ...(hasTags && {
            tags: {
              set: [],
              connectOrCreate: tagArray.filter(Boolean).map((tagName) => ({
                where: { name: tagName },
                create: { name: tagName },
              })),
            },
          }),
        },
        include: { tags: true, category: true },
      });

      return res.json({ success: true, message: '更新成功', data: article });
    } catch (error) {
      console.error(error);
      return res.status(500).json({ success: false, message: '更新文章失败' });
    }
  },

  /** 5. 删除文章（管理员） */
  delete: async (req: Request, res: Response) => {
    try {
      const id = parseInt(req.params.id);
      if (!Number.isInteger(id)) {
        return res.status(400).json({ success: false, message: '文章 ID 不正确' });
      }
      await prisma.article.delete({ where: { id } });
      return res.json({ success: true, message: '文章已永久删除' });
    } catch (error) {
      console.error(error);
      return res.status(500).json({ success: false, message: '删除文章失败，可能是文章不存在' });
    }
  },
};
