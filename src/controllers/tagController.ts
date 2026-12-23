import { Request, Response } from 'express';
import prisma from '../utils/prisma';

export const tagController = {
  // 获取全部标签
  getList: async (req: Request, res: Response) => {
    try {
      const tags = await prisma.tag.findMany({ orderBy: { name: 'asc' } });
      // 按已发布文章的标签关联数量统计
      const published = await prisma.article.findMany({
        where: { status: 'PUBLISHED' },
        select: { tags: { select: { id: true } } },
      });
      const countMap = new Map<number, number>();
      for (const article of published) {
        for (const t of article.tags) {
          countMap.set(t.id, (countMap.get(t.id) || 0) + 1);
        }
      }
      const data = tags.map((tag) => ({
        ...tag,
        articleCount: countMap.get(tag.id) || 0,
      }));
      res.json({ success: true, data });
    } catch (error) {
      console.error(error);
      res.status(500).json({ success: false, message: '获取标签失败' });
    }
  }
};