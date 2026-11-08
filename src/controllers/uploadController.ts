import { Request, Response } from 'express';
import multer from 'multer';
import path from 'path';
import fs from 'fs';
import { randomBytes } from 'crypto';
import { config } from '../config';

const uploadDir = path.join(__dirname, '../../public/uploads');
if (!fs.existsSync(uploadDir)) {
  fs.mkdirSync(uploadDir, { recursive: true });
}

/** 只允许真实图片类型，扩展名由 MIME 决定，忽略用户传入的后缀 */
const ALLOWED = new Map<string, string>([
  ['image/jpeg', '.jpg'],
  ['image/png', '.png'],
  ['image/webp', '.webp'],
  ['image/gif', '.gif'],
  ['image/avif', '.avif'],
]);

const storage = multer.diskStorage({
  destination: (_req, _file, cb) => cb(null, uploadDir),
  filename: (_req, file, cb) => {
    const ext = ALLOWED.get(file.mimetype) || '.bin';
    cb(null, `${Date.now()}-${randomBytes(8).toString('hex')}${ext}`);
  },
});

const uploader = multer({
  storage,
  limits: {
    fileSize: config.uploadMaxMb * 1024 * 1024,
    files: 1,
    fields: 10,
  },
  fileFilter: (_req, file, cb) => {
    if (!ALLOWED.has(file.mimetype)) {
      return cb(new Error('只允许上传 JPG / PNG / WebP / GIF / AVIF 图片'));
    }
    return cb(null, true);
  },
});

export const uploadMiddleware = uploader.single('file');

/** 包装 multer，把上传错误转成 400/413，而不是 500 */
export function uploadHandler(req: Request, res: Response) {
  uploadMiddleware(req, res, (err: unknown) => {
    if (err) {
      const isSize = err instanceof multer.MulterError && err.code === 'LIMIT_FILE_SIZE';
      return res.status(isSize ? 413 : 400).json({
        success: false,
        message: isSize ? `图片不能超过 ${config.uploadMaxMb}MB` : (err as Error).message,
      });
    }
    if (!req.file) {
      return res.status(400).json({ success: false, message: '未接收到图片魔力结晶' });
    }
    const fileUrl = `/uploads/${req.file.filename}`;
    return res.json({ success: true, message: '图片上传成功', data: { url: fileUrl } });
  });
}
