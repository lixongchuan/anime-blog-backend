// src/controllers/aiController.ts
import { Request, Response } from 'express';
import { config } from '../config';
import { aiHealthCheck, createChatStream, describeAI, type ChatMessage } from '../services/aiClient';
import {
  buildPlaylistPrompt,
  detectPlayIntent,
  getPublicTracks,
  matchTrack,
  pickSimilarTrack,
  type TrackLite,
} from '../services/playlist';
import { getRecentTrackIds, rememberTrack } from '../services/sessionMemory';

/** 限制历史记录长度，避免被拿来当免费 API 刷上下文 */
function sanitizeHistory(input: unknown): ChatMessage[] {
  if (!Array.isArray(input)) return [];
  return input
    .filter((m): m is ChatMessage => Boolean(m) && typeof m === 'object' && 'role' in m && 'content' in m)
    .filter((m) => m.role === 'user' || m.role === 'assistant')
    .slice(-10)
    .map((m) => ({ role: m.role, content: String(m.content).slice(0, 2000) }));
}

type Action = { type: 'play'; trackId: number; title?: string } | { type: 'next' } | { type: 'pause' };

const MARKER = /\[\[\s*(PLAY|NEXT|PAUSE)\s*(?::\s*(\d+))?\s*\]\]/gi;

function parseAction(type: string, id: string | undefined, tracks: TrackLite[]): Action | null {
  const t = type.toUpperCase();
  if (t === 'NEXT') return { type: 'next' };
  if (t === 'PAUSE') return { type: 'pause' };
  if (t === 'PLAY') {
    const trackId = Number(id);
    const track = tracks.find((x) => x.id === trackId);
    if (track) return { type: 'play', trackId: track.id, title: track.title };
  }
  return null;
}

export const chatWithAI = async (req: Request, res: Response) => {
  try {
    const { message } = req.body || {};
    if (!message || typeof message !== 'string') {
      return res.status(400).json({ success: false, error: 'Message is required' });
    }
    if (message.length > 4000) {
      return res.status(413).json({ success: false, error: '消息太长了，请分段发送～' });
    }

    const ip = req.ip || req.socket.remoteAddress || 'unknown';
    const tracks = await getPublicTracks();

    // 最近听过的歌：用于“换一首”去重
    const recentIds = getRecentTrackIds(ip);
    const recentTracks = recentIds
      .map((id) => tracks.find((t) => t.id === id))
      .filter((t): t is TrackLite => Boolean(t));
    const recentTitles = recentTracks.map((t) => t.title);

    const systemPrompt = `${config.ai.systemPrompt}\n\n${buildPlaylistPrompt(tracks, recentTitles)}`;

    const messages: ChatMessage[] = [
      { role: 'system', content: systemPrompt },
      ...sanitizeHistory(req.body?.history),
      { role: 'user', content: message },
    ];

    const stream = await createChatStream(messages);

    res.setHeader('Content-Type', 'text/event-stream; charset=utf-8');
    res.setHeader('Cache-Control', 'no-cache');
    res.setHeader('Connection', 'keep-alive');
    res.setHeader('X-Accel-Buffering', 'no');

    let buffer = '';
    const queued: Action[] = [];

    const sendContent = (content: string) => {
      if (content) res.write(`data: ${JSON.stringify({ content })}\n\n`);
    };

    for await (const chunk of stream) {
      const delta = chunk.choices[0]?.delta?.content || '';
      if (!delta) continue;
      buffer += delta;

      // 1. 提取完整控制标记（先入队，等全部生成完再做去重校验）
      let out = '';
      let last = 0;
      MARKER.lastIndex = 0;
      let m: RegExpExecArray | null;
      while ((m = MARKER.exec(buffer)) !== null) {
        out += buffer.slice(last, m.index);
        last = m.index + m[0].length;
        const action = parseAction(m[1], m[2], tracks);
        if (action) queued.push(action);
      }
      buffer = buffer.slice(last);

      // 2. 处理可能被切断的标记（例如只收到 "[[PLA"）
      const cut = buffer.lastIndexOf('[[');
      if (cut !== -1 && buffer.length - cut <= 24) {
        out += buffer.slice(0, cut);
        buffer = buffer.slice(cut);
      } else {
        out += buffer;
        buffer = '';
      }

      sendContent(out);
    }

    if (buffer) {
      sendContent(buffer.replace(MARKER, '').replace(/\[\[[^\]]*$/, ''));
    }

    /* ------------------------------------------------------------------ */
    /* 决定最终动作：去重 + “换一首”语义                                    */
    /* ------------------------------------------------------------------ */
    const intent = detectPlayIntent(message);
    const finalActions: Action[] = [];

    for (const action of queued) {
      if (action.type === 'play') {
        if (finalActions.some((a) => a.type === 'play')) continue; // 只保留一个播放动作
        if (recentIds.includes(action.trackId)) {
          // 模型又挑了刚放过的歌 → 换一首同风格的
          const base = tracks.find((t) => t.id === action.trackId) || null;
          const alt = pickSimilarTrack(tracks, base, recentIds);
          if (alt) {
            finalActions.push({ type: 'play', trackId: alt.id, title: alt.title });
            continue;
          }
        }
        finalActions.push(action);
      } else {
        finalActions.push(action);
      }
    }

    // 明确的“下一首 / 暂停”意图优先于模型给的动作
    if (intent === 'next' || intent === 'pause') {
      finalActions.length = 0;
      finalActions.push(intent === 'next' ? { type: 'next' } : { type: 'pause' });
    }

    // 模型没给动作时的兜底
    if (finalActions.length === 0 && intent) {
      if (intent === 'play') {
        const matched = matchTrack(tracks, message);
        const track = matched && !recentIds.includes(matched.id)
          ? matched
          : pickSimilarTrack(tracks, recentTracks[0] || null, recentIds) || tracks[0] || null;
        if (track) finalActions.push({ type: 'play', trackId: track.id, title: track.title });
      } else if (intent === 'another') {
        const track = pickSimilarTrack(tracks, recentTracks[0] || null, recentIds);
        if (track) finalActions.push({ type: 'play', trackId: track.id, title: track.title });
      } else if (intent === 'next') {
        finalActions.push({ type: 'next' });
      } else if (intent === 'pause') {
        finalActions.push({ type: 'pause' });
      }
    }

    for (const action of finalActions) {
      if (action.type === 'play') rememberTrack(ip, action.trackId);
      res.write(`data: ${JSON.stringify({ action })}\n\n`);
    }

    res.write('data: [DONE]\n\n');
    res.end();
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    console.error('AI Chat Error:', message);
    if (!res.headersSent) {
      const hint = /no provider|not exist|model/i.test(message)
        ? '当前模型不可用，请在 .env 里修改 AI_MODEL 后重启服务。'
        : /verification|403/i.test(message)
          ? 'AI 服务商拒绝请求：账号可能未完成验证或额度不足。'
          : 'AI 思考时出现了问题，请稍后再试。';
      res.status(502).json({ success: false, error: hint, detail: message });
    } else {
      res.end();
    }
  }
};

/** 公开的健康信息（不泄露 key） */
export const aiInfo = (_req: Request, res: Response) => {
  res.json({ success: true, data: describeAI() });
};

/** 真正打一次模型，验证 key 与模型名（需要管理令牌） */
export const aiHealth = async (req: Request, res: Response) => {
  try {
    const model = typeof req.query.model === 'string' ? req.query.model : undefined;
    const result = await aiHealthCheck(model);
    res.json({ success: true, data: result });
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    res.status(502).json({ success: false, error: message });
  }
};
