import { Request, Response } from 'express';
import prisma from '../utils/prisma';

export const categoryController = {
  // 获取全部分类（附带该分类下的文章数量）
  getList: async (req: Request, res: Response) => {
    try {
      const categories = await prisma.category.findMany({
        orderBy: { sort: 'desc' },
        include: { _count: { select: { articles: true } } } // 统计文章数
      });
      res.json({ success: true, data: categories });
    } catch (error) {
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