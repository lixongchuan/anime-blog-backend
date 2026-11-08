/**
 * 一次性脚本：用 AI 给歌单打结构化标签
 * 运行：docker exec magic-anime-blog npx tsx scripts/tag-tracks.ts
 */
import OpenAI from 'openai';
import prisma from '../src/utils/prisma';

const BASE_URL = process.env.AI_BASE_URL || 'https://api-inference.modelscope.cn/v1';
const API_KEY = process.env.AI_API_KEY || process.env.MODELSCOPE_API_KEY || '';
const MODEL = process.env.AI_TAGGING_MODEL || process.env.AI_MODEL || 'Qwen/Qwen3.8-Flash-Next';

if (!API_KEY) {
  console.error('缺少 AI_API_KEY / MODELSCOPE_API_KEY');
  process.exit(1);
}

const client = new OpenAI({ baseURL: BASE_URL, apiKey: API_KEY, timeout: 120_000, maxRetries: 2 });

const GENRES = [
  '华语流行', '粤语流行', '英文流行', '民谣', '摇滚', '说唱', 'R&B', '电子', '古风',
  '影视原声', '翻唱', '独立', '纯音乐', '舞曲', '爵士',
];
const MOODS = [
  '治愈', '温柔', '安静', '伤感', '思念', '失恋', '孤独', '怀旧', '轻快', '甜美',
  '热血', '松弛', '浪漫', '燃', '温暖', '释然',
];
const SCENES = [
  '深夜', '睡前', '通勤', '开车', '看书', '雨天', '工作', '运动', '旅行', '发呆',
  '咖啡厅', '分手', '约会', '清晨',
];

type TrackRow = { id: number; title: string; artist: string | null; album: string | null; duration: number };
type TagResult = {
  id: number;
  genre: string;
  moods: string[];
  scenes: string[];
  language: string;
  energy: number;
};

const SYSTEM = `你是音乐编辑，负责给歌曲打标签。只输出 JSON，不要任何解释。

字段要求：
- genre：从这组里选 1 个最贴切的：${GENRES.join('、')}
- moods：从这组里选 1-3 个：${MOODS.join('、')}
- scenes：从这组里选 1-3 个：${SCENES.join('、')}
- language：华语 / 粤语 / 英语 / 纯音乐 之一
- energy：1-5 的整数，1=极安静，5=极激烈

输出格式：{"tags":[{"id":1,"genre":"华语流行","moods":["治愈","温柔"],"scenes":["深夜","睡前"],"language":"华语","energy":2}]}
必须为输入里的每一首歌都输出一条，id 必须原样返回。`;

function extractJson(text: string): any {
  const fenced = text.match(/```(?:json)?\s*([\s\S]*?)```/);
  const raw = fenced ? fenced[1] : text;
  const start = raw.indexOf('{');
  const end = raw.lastIndexOf('}');
  if (start === -1 || end === -1) throw new Error('响应里没有 JSON');
  return JSON.parse(raw.slice(start, end + 1));
}

async function tagBatch(batch: TrackRow[]): Promise<TagResult[]> {
  const input = batch
    .map((t) => `{"id":${t.id},"title":${JSON.stringify(t.title)},"artist":${JSON.stringify(t.artist || '')},"album":${JSON.stringify(t.album || '')}}`)
    .join('\n');

  const completion = await client.chat.completions.create({
    model: MODEL,
    temperature: 0.2,
    messages: [
      { role: 'system', content: SYSTEM },
      { role: 'user', content: input },
    ],
  });

  const text = completion.choices[0]?.message?.content || '';
  const parsed = extractJson(text);
  const rows: TagResult[] = Array.isArray(parsed?.tags) ? parsed.tags : [];

  const byId = new Map(batch.map((t) => [t.id, t]));
  const valid: TagResult[] = [];
  for (const row of rows) {
    const id = Number(row?.id);
    if (!byId.has(id)) continue;
    const genre = GENRES.includes(row.genre) ? row.genre : String(row.genre || '华语流行').slice(0, 20);
    const moods = (Array.isArray(row.moods) ? row.moods : [])
      .map((m: unknown) => String(m).slice(0, 10))
      .filter((m: string) => MOODS.includes(m))
      .slice(0, 3);
    const scenes = (Array.isArray(row.scenes) ? row.scenes : [])
      .map((s: unknown) => String(s).slice(0, 10))
      .filter((s: string) => SCENES.includes(s))
      .slice(0, 3);
    const language = ['华语', '粤语', '英语', '纯音乐'].includes(row.language) ? row.language : '华语';
    const energy = Math.min(5, Math.max(1, Number(row.energy) || 3));
    valid.push({ id, genre, moods, scenes, language, energy });
  }
  return valid;
}

async function main() {
  // 默认只补打未标注的歌；加 --force 重新标注全部
  const force = process.argv.includes('--force');
  const tracks = await prisma.track.findMany({
    where: force ? {} : { genre: null },
    orderBy: { id: 'asc' },
    select: { id: true, title: true, artist: true, album: true, duration: true },
  });
  console.log(`共 ${tracks.length} 首待标注（${force ? '全量' : '仅未标注'}），模型 ${MODEL}`);
  if (tracks.length === 0) {
    console.log('没有需要标注的歌曲。要重新标注全部请加 --force');
    return;
  }

  const BATCH = 12;
  let done = 0;
  for (let i = 0; i < tracks.length; i += BATCH) {
    const batch = tracks.slice(i, i + BATCH);
    let tagged: TagResult[] = [];
    for (let attempt = 1; attempt <= 3; attempt++) {
      try {
        tagged = await tagBatch(batch);
        if (tagged.length > 0) break;
      } catch (error) {
        console.warn(`  批次 ${i / BATCH + 1} 第 ${attempt} 次失败:`, error instanceof Error ? error.message : error);
        await new Promise((r) => setTimeout(r, 1500 * attempt));
      }
    }
    for (const tag of tagged) {
      await prisma.track.update({
        where: { id: tag.id },
        data: {
          genre: tag.genre,
          moods: tag.moods.join(','),
          scenes: tag.scenes.join(','),
          language: tag.language,
          energy: tag.energy,
        },
      });
      done++;
    }
    console.log(`  批次 ${Math.floor(i / BATCH) + 1}：标注 ${tagged.length}/${batch.length}`);
  }

  const missing = await prisma.track.count({ where: { genre: null } });
  console.log(`完成：已标注 ${done} 首，仍缺失 ${missing} 首`);
}

main()
  .catch((e) => {
    console.error(e);
    process.exit(1);
  })
  .finally(() => prisma.$disconnect());
