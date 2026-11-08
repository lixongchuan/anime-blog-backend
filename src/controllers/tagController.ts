import { Request, Response } from 'express';
import prisma from '../utils/prisma';

export const tagController = {
  // 获取全部标签
  getList: async (req: Request, res: Response) => {
    try {
      const tags = await prisma.tag.findMany({
        include: { _count: { select: { articles: true } } }
      });
      res.json({ success: true, data: tags });
    } catch (error) {
      res.status(500).json({ success: false, message: '获取标签失败' });
    }
  }
};