import { Request, Response } from 'express';
import prisma from '../utils/prisma';

export const tagController = {
  // 获取全部标签
  getList: async (req: Request, res: Response) => {
    try {
      const [tags, rows] = await Promise.all([
        prisma.tag.findMany({ orderBy: { name: 'asc' } }),
        prisma.$queryRaw<Array<{ tagId: number; count: number | bigint }>>`
          SELECT at.B AS tagId, COUNT(DISTINCT at.A) AS count
          FROM "_ArticleToTag" at
          INNER JOIN "Article" a ON a.id = at.A
          WHERE a.status = 'PUBLISHED'
          GROUP BY at.B
        `,
      ]);
      const countMap = new Map<number, number>();
      for (const row of rows) {
        countMap.set(Number(row.tagId), Number(row.count));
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