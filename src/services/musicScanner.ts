import fs from 'fs';
import path from 'path';
import crypto from 'crypto';
import * as mm from 'music-metadata';
import sharp from 'sharp';
import prisma from '../utils/prisma';

// 定义扫描目标路径
const MUSIC_DIR = process.env.MUSIC_DIR || path.join(process.cwd(), 'public/music'); 
const COVERS_DIR = path.join(process.cwd(), 'public/covers');

// ---在扫描函数开始前增加一个“文件夹检查”，防止报错 ---
if (!fs.existsSync(MUSIC_DIR)) {
  fs.mkdirSync(MUSIC_DIR, { recursive: true });
}
if (!fs.existsSync(COVERS_DIR)) {
  fs.mkdirSync(COVERS_DIR, { recursive: true });
}

/**
 * 递归获取目录下所有的 FLAC 文件
 */
function getFlacFiles(dir: string, fileList: string[] = []): string[] {
  if (!fs.existsSync(dir)) return fileList;
  
  const files = fs.readdirSync(dir);
  for (const file of files) {
    const filePath = path.join(dir, file);
    if (fs.statSync(filePath).isDirectory()) {
      getFlacFiles(filePath, fileList);
    } else if (filePath.toLowerCase().endsWith('.flac')) {
      fileList.push(filePath);
    }
  }
  return fileList;
}

/**
 * 核心：执行全量/增量扫描任务
 */
export async function scanMusicLibrary() {
  console.log(`🎵 开始扫描音乐库: ${MUSIC_DIR}`);
  
  // 确保封面目录存在
  if (!fs.existsSync(COVERS_DIR)) {
    fs.mkdirSync(COVERS_DIR, { recursive: true });
  }

  const flacFiles = getFlacFiles(MUSIC_DIR);
  console.log(`🔍 共发现 ${flacFiles.length} 首 FLAC 曲目，准备解析...`);

  let addedCount = 0;
  let updatedCount = 0;

  // 使用 for...of 串行处理
  for (const filePath of flacFiles) {
    try {
      // 1. 解析 FLAC 元数据
      const metadata = await mm.parseFile(filePath);
      const { title, artist, album } = metadata.common;
      const duration = Math.floor(metadata.format.duration || 0);
      
      // 2. 提取歌词文本 
      let lyricText = null;
      // music-metadata 会将内嵌的 SYLT / UNSYNCEDLYRICS 统一解析到 common.lyrics 数组中
      if (metadata.common.lyrics && metadata.common.lyrics.length > 0) {
        lyricText = metadata.common.lyrics[0]; // 获取内嵌的歌词文本
      } else {
        const lyricPath = filePath.replace(/\.flac$/i, '.lrc');
        if (fs.existsSync(lyricPath)) {
          lyricText = fs.readFileSync(lyricPath, 'utf-8');
        }
      }


      // 3. 处理封面图 
      let coverUrl = null;
      const picture = metadata.common.picture?.[0];
      
      if (picture) {
        // 使用文件路径的 MD5 作为图片名，确保唯一且不含特殊字符
        const hash = crypto.createHash('md5').update(filePath).digest('hex');
        const coverFilename = `${hash}.webp`;
        const coverPath = path.join(COVERS_DIR, coverFilename);

        // 如果该封面还未生成过，则进行处理
        if (!fs.existsSync(coverPath)) {
          await sharp(picture.data)
            .resize(300, 300, { fit: 'cover' }) // 裁切成正方形，非常适合播放器 UI
            .webp({ quality: 80 })              // 高质量 WebP 压缩
            .toFile(coverPath);
        }
        coverUrl = `/covers/${coverFilename}`;
      }

      // 4. 写入/更新数据库 
      const trackName = title || path.basename(filePath, '.flac');
      const trackData = {
        title: trackName,
        artist: artist || 'Unknown',
        album: album || 'Unknown',
        duration,
        coverUrl,
        lyricText, // 直接存入歌词文本
        scannedAt: new Date(),
      };

      const existingTrack = await prisma.track.findUnique({ where: { filePath } });

      if (existingTrack) {
        await prisma.track.update({ where: { filePath }, data: trackData });
        updatedCount++;
      } else {
        await prisma.track.create({ data: { filePath, ...trackData } });
        addedCount++;
      }

    } catch (error) {
      console.error(`❌ 解析失败: ${filePath}`, error);
    }
  }

  console.log(`扫描完成！新增: ${addedCount} 首，更新: ${updatedCount} 首。`);
  return { addedCount, updatedCount, total: flacFiles.length };
}