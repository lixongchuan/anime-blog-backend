import { Request, Response } from 'express';
import fs from 'fs';
import path from 'path';
import prisma from '../utils/prisma';

export const musicController = {
  /**
   * 1. 核心流媒体输出 (支持 HTTP 206)
   */
  streamAudio: async (req: Request, res: Response): Promise<void> => {
    try {
      const trackId = parseInt(req.params.id);
      if (isNaN(trackId)) {
        res.status(400).send('Invalid Track ID');
        return;
      }

      // 从数据库获取音乐绝对路径
      const track = await prisma.track.findUnique({ where: { id: trackId } });
      if (!track || !fs.existsSync(track.filePath)) {
        res.status(404).send('Audio file not found');
        return;
      }

      const stat = fs.statSync(track.filePath);
      const fileSize = stat.size;
      const range = req.headers.range;

      // 如果浏览器发送了 Range 请求（比如拉动进度条），进行分段处理
      if (range) {
        const parts = range.replace(/bytes=/, '').split('-');
        const start = parseInt(parts[0], 10);
        const end = parts[1] ? parseInt(parts[1], 10) : fileSize - 1;
        const chunksize = end - start + 1;

        const file = fs.createReadStream(track.filePath, { start, end });
        
        // 关键 Header，告诉浏览器我们在分段传输
        const head = {
          'Content-Range': `bytes ${start}-${end}/${fileSize}`,
          'Accept-Ranges': 'bytes',
          'Content-Length': chunksize,
          'Content-Type': 'audio/flac', // 适配你的 FLAC 格式
        };

        res.writeHead(206, head);
        file.pipe(res);
      } else {
        // 如果没有 Range，直接返回整个文件（部分老旧浏览器行为）
        const head = {
          'Content-Length': fileSize,
          'Content-Type': 'audio/flac',
        };
        res.writeHead(200, head);
        fs.createReadStream(track.filePath).pipe(res);
      }
    } catch (error) {
      console.error('Audio Stream Error:', error);
      res.status(500).send('Server Error');
    }
  },

  /**
   * 2. 获取并解析 LRC 歌词
   */
  /**
   * 2. 获取并解析 LRC 歌词 (从数据库直接读取文本)
   */
  getLyrics: async (req: Request, res: Response): Promise<void> => {
    try {
      const trackId = parseInt(req.params.id);
      const track = await prisma.track.findUnique({ where: { id: trackId } });

      // 如果数据库里没有这首歌，或者这首歌没有提取到歌词文本，返回空数组
      if (!track || !track.lyricText) {
        res.json({ success: true, data: [] }); 
        return;
      }

      // 按换行符分割
      const lines = track.lyricText.split(/\r?\n/);
      
      const lyrics = lines
        .map(line => {
          // 匹配标准 LRC 格式: [mm:ss.xx] or [mm:ss.xxx]
          const match = line.match(/\[(\d{2}):(\d{2})\.(\d{2,3})\](.*)/);
          if (match) {
            const minutes = parseInt(match[1], 10);
            const seconds = parseInt(match[2], 10);
            const milliseconds = parseInt(match[3].padEnd(3, '0'), 10); 
            const time = minutes * 60 + seconds + milliseconds / 1000;
            const text = match[4].trim();
            return { time, text };
          }
          return null;
        })
        // 过滤掉无法匹配的行以及纯空行的歌词
        .filter(item => item !== null && item.text !== ''); 

      res.json({ success: true, data: lyrics });
    } catch (error) {
      console.error('Lyric Parse Error:', error);
      res.status(500).json({ success: false, message: 'Server Error' });
    }
  }
};