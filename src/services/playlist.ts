import prisma from '../utils/prisma';

export type TrackLite = {
  id: number;
  title: string;
  artist: string | null;
  album: string | null;
  duration: number;
  genre: string | null;
  moods: string | null;
  scenes: string | null;
  language: string | null;
  energy: number | null;
};

/** 读取公开歌单（只取 AI 需要的最小字段） */
export async function getPublicTracks(limit = 120): Promise<TrackLite[]> {
  const tracks = await prisma.track.findMany({
    where: { isPublic: true },
    orderBy: { sort: 'asc' },
    take: limit,
    select: {
      id: true,
      title: true,
      artist: true,
      album: true,
      duration: true,
      genre: true,
      moods: true,
      scenes: true,
      language: true,
      energy: true,
    },
  });
  return tracks;
}

const mmss = (sec: number): string => {
  if (!sec || sec < 0) return '--:--';
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${String(s).padStart(2, '0')}`;
};

/** 拼成给模型看的歌单清单：紧凑但带全部标签 */
export function buildCatalogText(tracks: TrackLite[]): string {
  if (tracks.length === 0) return '（歌单目前是空的）';
  return tracks
    .map((t) => {
      const meta = [
        t.genre && `风格:${t.genre}`,
        t.moods && `情绪:${t.moods}`,
        t.scenes && `场景:${t.scenes}`,
        t.language && `语种:${t.language}`,
        t.energy && `能量:${t.energy}`,
      ]
        .filter(Boolean)
        .join(' | ');
      const head = `[${t.id}] ${t.title} - ${t.artist || '未知歌手'}${t.album ? ` (${t.album})` : ''} ${mmss(t.duration)}`;
      return meta ? `${head} | ${meta}` : head;
    })
    .join('\n');
}

/** 给模型的能力说明 */
export function buildPlaylistPrompt(tracks: TrackLite[], recentTitles: string[] = []): string {
  const recentBlock = recentTitles.length
    ? `\n【最近已经播放/推荐过】\n${recentTitles.map((t) => `《${t}》`).join('、')}\n用户说“换一首 / 换一个 / 这首不行 / 不喜欢”时，必须换一首不同的歌（优先同风格、同情绪、同场景的其它歌），绝对不要重复上面的歌。\n`
    : '';
  return `【真实歌单】
每行格式：[id] 歌名 - 歌手 (专辑) 时长 | 风格 | 情绪 | 场景 | 语种 | 能量(1最安静~5最激烈)
${buildCatalogText(tracks)}
${recentBlock}
【播放控制】
当用户想听歌、让你推荐歌、描述某种风格/心情/场景，或者要求播放、切歌时：
1. 先用一句自然的话回应（不超过 40 字，像朋友聊天，不要提“歌单里”“根据歌单”这类机械措辞）。
2. 然后另起一行，只输出一个控制标记，且必须从上面真实存在的 id 里选：
   [[PLAY:123]]  播放某一首
   [[NEXT]]      切到下一首
   [[PAUSE]]     暂停/继续当前播放
3. 只能输出一个标记，不要输出多个，不要解释这个标记，也不要在正文里念 id。
4. 如果用户只是闲聊，或者你没把握对应哪首歌，就不要输出任何标记。
5. 选歌必须依据标签匹配，而不是只看歌名：
   - 用户说“治愈/安静/睡前/看书/雨天/发呆” → 优先 情绪含 治愈/安静/温柔 或 场景含 睡前/看书/雨天 且 能量≤2
   - 用户说“想嗨/开车/运动/燃” → 优先 能量≥4 或 情绪含 燃/热血/轻快
   - 用户说“伤感/失恋/分手” → 情绪含 伤感/失恋/孤独 或 场景含 分手/深夜
   - 用户说“轻音乐/纯音乐/器乐” → 语种=纯音乐；如果没有，就选能量≤2、情绪安静的，并自然说明
   - 用户点名歌手/歌名 → 直接用对应 id
6. 如果确实没有完全匹配的，不要生硬地说“没有”，挑一首最接近的并自然带过（例如“纯器乐的不多，这首很安静，听听看？”）。
7. 用户说“随便来一首”“推荐一首”时，从歌单里挑一首合适的并输出 [[PLAY:id]]；如果用户要“几首/多首”推荐，就在正文里用《》列出 2-3 首不同风格/情绪的歌名，但只播放其中一首。
8. 用户只问“有什么歌”“歌单里有哪些”时，只列歌名和一句风格概括，不要输出标记。`;
}

const normalize = (s: string): string =>
  s
    .toLowerCase()
    .replace(/[\s\-_·.,，。！？!?、'"“”‘’()（）\[\]【】:：|/]/g, '');

/** 本地模糊匹配：标题 > 歌手 > 专辑 > 标签 */
export function matchTrack(tracks: TrackLite[], query: string): TrackLite | null {
  const q = normalize(query);
  if (!q || tracks.length === 0) return null;

  let best: { track: TrackLite; score: number } | null = null;
  for (const track of tracks) {
    const title = normalize(track.title);
    const artist = normalize(track.artist || '');
    const album = normalize(track.album || '');
    const tags = normalize(`${track.genre || ''},${track.moods || ''},${track.scenes || ''},${track.language || ''}`);
    let score = 0;

    if (title && (q.includes(title) || title.includes(q))) score += 100;
    if (artist && (q.includes(artist) || artist.includes(q))) score += 40;
    if (album && (q.includes(album) || album.includes(q))) score += 20;

    // 标签命中：把用户的话和标签做子串匹配
    if (tags) {
      const words = (track.genre || '')
        .split(',')
        .concat((track.moods || '').split(','))
        .concat((track.scenes || '').split(','))
        .concat((track.language || '').split(','))
        .filter(Boolean);
      for (const w of words) {
        if (q.includes(normalize(w))) score += 30;
      }
      if (q.includes('安静') || q.includes('治愈') || q.includes('睡前')) {
        if ((track.energy ?? 3) <= 2) score += 10;
      }
      if (q.includes('嗨') || q.includes('燃') || q.includes('运动')) {
        if ((track.energy ?? 3) >= 4) score += 10;
      }
    }

    if (score > (best?.score ?? 0)) best = { track, score };
  }

  return best && best.score >= 30 ? best.track : null;
}

/** 判断播放相关意图：play=想听歌 / another=换一首不同推荐 / next=队列下一首 / pause=暂停 */
export function detectPlayIntent(message: string): 'play' | 'another' | 'next' | 'pause' | null {
  const text = message.toLowerCase();
  if (/(暂停|停一下|别放了|关掉音乐|继续播放|接着放)/.test(text)) return 'pause';
  // “换一首 / 换一个 / 再来一首” 是对推荐不满意，要换同风格的其它歌，而不是播放队列的下一首
  if (/(换一首|换一个|换首|再来一首|再来一个|这首不行|不喜欢这首|不喜欢|不要这首|不好听|听过了|换别的)/.test(text)) {
    return 'another';
  }
  if (/(切歌|下一首|换首歌|跳过|next)/.test(text)) return 'next';
  if (/(播放|放一首|放首|来一首|来首|想听|听点|放点|推荐.*歌|随便.*首|有没有.*歌|给我.*歌|来点.*歌)/.test(text)) {
    return 'play';
  }
  return null;
}

/** 挑一首“同风格但不同”的歌：优先同情绪/同场景/同风格，排除最近听过的 */
export function pickSimilarTrack(
  tracks: TrackLite[],
  base: TrackLite | null,
  excludeIds: number[],
): TrackLite | null {
  const pool = tracks.filter((t) => !excludeIds.includes(t.id));
  if (pool.length === 0) return null;
  if (!base) return pool[0];

  const baseMoods = (base.moods || '').split(',').filter(Boolean);
  const baseScenes = (base.scenes || '').split(',').filter(Boolean);

  const scored = pool.map((t) => {
    const moods = (t.moods || '').split(',').filter(Boolean);
    const scenes = (t.scenes || '').split(',').filter(Boolean);
    let score = 0;
    if (t.genre && t.genre === base.genre) score += 3;
    score += moods.filter((m) => baseMoods.includes(m)).length * 2;
    score += scenes.filter((x) => baseScenes.includes(x)).length;
    if (base.energy && t.energy) score -= Math.abs(base.energy - t.energy);
    return { track: t, score };
  });

  scored.sort((a, b) => b.score - a.score);
  return scored[0]?.track || null;
}
