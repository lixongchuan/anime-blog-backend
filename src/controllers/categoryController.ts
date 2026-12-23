import { Request, Response } from 'express';
import prisma from '../utils/prisma';

export const categoryController = {
  // 获取全部分类（附带该分类下的文章数量）
  getList: async (req: Request, res: Response) => {
    try {
      const [categories, counts] = await Promise.all([
        prisma.category.findMany({ orderBy: { sort: 'desc' } }),
        prisma.article.groupBy({
          by: ['categoryId'],
          where: { status: 'PUBLISHED' },
          _count: { _all: true },
        }),
      ]);
      const countMap = new Map<number, number>();
      for (const row of counts) {
        if (row.categoryId != null) countMap.set(row.categoryId, row._count._all);
      }
      const data = categories.map((cat) => ({
        ...cat,
        articleCount: countMap.get(cat.id) || 0,
        _count: { articles: countMap.get(cat.id) || 0 },
      }));
      res.json({ success: true, data });
    } catch (error) {
      console.error(error);
      res.status(500).json({ success: false, message: '获取分类失败' });
    }
  },

  // 创建新分类
  create: async (req: Request, res: Response) => {
    try {
      const name = String(req.body?.name || '').trim().slice(0, 30);
      const desc = req.body?.desc ? String(req.body.desc).trim().slice(0, 200) : null;
      const sort = Number.isFinite(Number(req.body?.sort)) ? Number(req.body.sort) : 0;
      if (!name) {
        return res.status(400).json({ success: false, message: '分类名称不能为空' });
      }
      const category = await prisma.category.create({
        data: { name, desc, sort }
      });
      res.json({ success: true, data: category });
    } catch (error) {
      res.status(400).json({ success: false, message: '分类已存在或参数错误' });
    }
  },

  // 删除分类
  delete: async (req: Request, res: Response) => {
    try {
      const id = parseInt(req.params.id);
      // Prisma 支持直接删除，但如果有文章关联这个分类，会报错（外键保护）
      // 我们这里做个软处理：把该分类下的文章设为“未分类”（categoryId: null）
      await prisma.article.updateMany({
        where: { categoryId: id },
        data: { categoryId: null }
      });
      await prisma.category.delete({ where: { id } });
      res.json({ success: true, message: '分类已删除' });
    } catch (error) {
      res.status(500).json({ success: false, message: '删除失败' });
    }
  }
};