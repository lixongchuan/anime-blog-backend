/**
 * 轻量的会话记忆：按 IP 记住最近播放/推荐过的歌曲
 * 用途：用户说“换一首”时排除刚听过的，避免反复推荐同一首
 */
type Entry = { ids: number[]; updatedAt: number };

const store = new Map<string, Entry>();
const TTL_MS = 30 * 60 * 1000; // 30 分钟
const MAX_KEEP = 10;

function key(ip: string): string {
  return ip;
}

function sweep(now: number) {
  if (store.size < 500) return;
  for (const [k, v] of store) {
    if (now - v.updatedAt > TTL_MS) store.delete(k);
  }
}

export function getRecentTrackIds(ip: string): number[] {
  const now = Date.now();
  sweep(now);
  const entry = store.get(key(ip));
  if (!entry || now - entry.updatedAt > TTL_MS) return [];
  return entry.ids;
}

export function rememberTrack(ip: string, trackId: number) {
  const now = Date.now();
  const k = key(ip);
  const entry = store.get(k) || { ids: [], updatedAt: now };
  entry.ids = [trackId, ...entry.ids.filter((id) => id !== trackId)].slice(0, MAX_KEEP);
  entry.updatedAt = now;
  store.set(k, entry);
}

export function clearMemory(ip: string) {
  store.delete(key(ip));
}
