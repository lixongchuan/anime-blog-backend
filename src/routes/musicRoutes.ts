import { Router } from 'express';
import { musicController } from '../controllers/musicController';
import { scanMusicLibrary } from '../services/musicScanner';
import prisma from '../utils/prisma';
import { requireAdmin } from '../middleware/auth';

const router = Router();

// 1. 获取公开的音乐列表
router.get('/list', async (_req, res) => {
  try {
    const tracks = await prisma.track.findMany({
      where: { isPublic: true },
      orderBy: { sort: 'asc' },
    });
    res.json({ success: true, data: tracks });
  } catch (error) {
    res.status(500).json({ success: false, message: '获取列表失败' });
  }
});

// 2. 手动触发扫描音乐库（管理员）
router.post('/scan', requireAdmin, async (_req, res) => {
  try {
    const result = await scanMusicLibrary();
    res.json({ success: true, message: '扫描完成', data: result });
  } catch (error) {
    console.error(error);
    res.status(500).json({ success: false, message: '扫描失败' });
  }
});

// 3. 获取单首歌曲的音频流
router.get('/stream/:id', musicController.streamAudio);

// 4. 获取单首歌曲的解析后歌词
router.get('/lyric/:id', musicController.getLyrics);

export default router;
