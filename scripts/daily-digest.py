#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""每日自动简报：抓取科技媒体、Hacker News、热榜和 Wallhaven 图集，AI 两段式报社文风改写后发布到博客。

用法：
  python3 scripts/daily-digest.py --dry-run --edition all       # 生成三版预览，不发布
  python3 scripts/daily-digest.py --edition morning            # 发布早报
  python3 scripts/daily-digest.py --edition all                # 依次发布三版（人工）
  python3 scripts/daily-digest.py --test-publish --edition morning
"""

from __future__ import annotations

import argparse
import concurrent.futures
import fcntl
import html
import io
import json
import logging
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import requests
from PIL import Image

try:
    from zoneinfo import ZoneInfo

    CST = ZoneInfo("Asia/Shanghai")
except Exception:  # pragma: no cover - 极少见缺少 tzdata
    CST = timezone(timedelta(hours=8))

SCRIPT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = SCRIPT_DIR.parent

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36 AnimeBlogDigest/1.0"
)
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

EDITIONS = ("morning", "noon", "evening", "tips")
EDITION_LABELS = {"morning": "早报", "noon": "午报", "evening": "晚报", "tips": "工具小技巧"}
EDITION_SUBTITLES = {
    "morning": "科技与 Hacker News",
    "noon": "热点榜单观察",
    "evening": "图集资源与今日观察",
    "tips": "每天 2–3 个实用工具技巧",
}
EDITION_TAGS = {
    "morning": ["日报", "科技", "Hacker News", "晚点"],
    "noon": ["日报", "热点"],
    "evening": ["日报", "图集", "观察"],
    "tips": ["工具", "技巧", "效率"],
}
EDITION_PROMPT_KEYS = {
    "morning": "EDITION_MORNING",
    "noon": "EDITION_NOON",
    "evening": "EDITION_EVENING",
    "tips": "EDITION_TIPS",
}
TIP_BANNED_EXTRA = [
    r"YYDS", r"绝绝子", r"保姆级", r"手把手", r"闭眼入", r"黑科技",
    r"神器", r"炸裂", r"必看", r"全网最", r"爽翻", r"震惊",
]

BANNED_PATTERNS = [
    r"值得注意的是",
    r"总而言之",
    r"综上所述",
    r"不难发现",
    r"让我们一起",
    r"在这个[^。\n]{0,16}时代",
    r"赋能",
    r"生态闭环",
    r"王炸",
    r"杀疯了",
    r"彻底改变格局",
    r"重塑格局",
    r"重磅",
    r"炸裂",
    r"作为一个AI",
    r"作为AI",
    r"不得不说",
    r"毫无疑问",
    r"众所周知",
    r"首先，",
    r"其次，",
    r"最后，",
    r"事实\s*JSON",
    r"事实数据",
    r"提示词",
    r"核心挑战在于",
    r"这一案例提醒",
    r"折射出",
    r"印证了",
    r"引发广泛关注",
    r"具有重要意义",
    r"值得持续关注",
    r"具有较高关注度",
    r"后续需观察",
    r"后续仍需观察",
    r"后续应关注",
    r"值得评估",
    r"推测为",
    r"提供新的.{0,8}参考",
    r"引发.{0,4}共鸣",
]

LENGTH_RANGES = {
    "morning": (800, 2600),
    "noon": (700, 2800),
    "evening": (600, 2200),
    "tips": (450, 2800),
}


class DigestError(RuntimeError):
    pass


@dataclass
class Draft:
    edition: str
    date_str: str
    date_cn: str
    title: str
    content: str
    tokens: list[str]
    tags: list[str]
    cover_url: str | None
    source_note: str
    created_at: str
    summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "edition": self.edition,
            "date": self.date_str,
            "date_cn": self.date_cn,
            "title": self.title,
            "content": self.content,
            "tokens": self.tokens,
            "tags": self.tags,
            "coverUrl": self.cover_url,
            "summary": self.summary,
            "source_note": self.source_note,
            "created_at": self.created_at,
        }


def load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


load_env_file(BACKEND_DIR / ".env")

BLOG_BASE_URL = os.getenv("BLOG_BASE_URL", "http://127.0.0.1:3000").rstrip("/")
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "https://sak.bupang.site").rstrip("/")
ADMIN_TOKEN = (os.getenv("ADMIN_TOKEN") or "").strip()
DIGEST_CATEGORY = os.getenv("DIGEST_CATEGORY", "每日简报").strip() or "每日简报"
DIGEST_TIPS_CATEGORY = os.getenv("DIGEST_TIPS_CATEGORY", "工具技巧").strip() or "工具技巧"
TIP_REPEAT_DAYS = int(os.getenv("DIGEST_TIP_REPEAT_DAYS", "9") or 9)
DIGEST_STATUS = os.getenv("DIGEST_STATUS", "PUBLISHED").strip().upper() or "PUBLISHED"
AI_BASE_URL = os.getenv("AI_BASE_URL", "https://api-inference.modelscope.cn/v1").rstrip("/")
AI_API_KEY = (os.getenv("AI_API_KEY") or os.getenv("MODELSCOPE_API_KEY") or "").strip()
AI_MODEL = (os.getenv("DIGEST_MODEL") or os.getenv("AI_MODEL") or "").strip()
AI_TEMPERATURE = float(os.getenv("DIGEST_TEMPERATURE", "0.35") or 0.35)
AI_MAX_TOKENS = int(os.getenv("DIGEST_MAX_TOKENS", "5200") or 5200)
AI_TIMEOUT = int(os.getenv("DIGEST_AI_TIMEOUT", "180") or 180)

DATA_DIR = BACKEND_DIR / "blog-data" / "daily-digest"
DRAFT_DIR = DATA_DIR / "drafts"
STATE_PATH = DATA_DIR / "state.json"
LOG_PATH = DATA_DIR / "run.log"
UPLOAD_DIR = BACKEND_DIR / "blog-data" / "uploads"
DAILY_IMAGE_DIR = UPLOAD_DIR / "daily"
PREVIEW_DIR = UPLOAD_DIR / "daily-preview"
PROMPT_PATH = SCRIPT_DIR / "daily-digest-prompt.md"
TIPS_LIBRARY_PATH = SCRIPT_DIR / "tool-tips-library.json"

if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from tip_card import generate_tip_cards  # noqa: E402

logger = logging.getLogger("daily-digest")


def ensure_dirs() -> None:
    for d in (DATA_DIR, DRAFT_DIR, DAILY_IMAGE_DIR, PREVIEW_DIR):
        d.mkdir(parents=True, exist_ok=True)


def setup_logging() -> None:
    logger.setLevel(logging.INFO)
    logger.propagate = False
    if logger.handlers:
        return
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    file_handler = logging.FileHandler(LOG_PATH, encoding="utf-8")
    file_handler.setFormatter(fmt)
    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(fmt)
    logger.addHandler(file_handler)
    logger.addHandler(stream_handler)


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------

def now_cst() -> datetime:
    return datetime.now(CST)


def parse_date(date_arg: str | None) -> tuple[str, str, str]:
    """返回 (YYYY-MM-DD, YYYY年MM月DD日, YYYYMMDD)"""
    if date_arg:
        dt = datetime.strptime(date_arg, "%Y-%m-%d")
    else:
        dt = now_cst()
    return (
        dt.strftime("%Y-%m-%d"),
        f"{dt.year}年{dt.month:02d}月{dt.day:02d}日",
        dt.strftime("%Y%m%d"),
    )


def content_date_cn(date_str: str) -> str:
    dt = datetime.strptime(date_str, "%Y-%m-%d")
    return f"{dt.year}年{dt.month:02d}月{dt.day:02d}日"


def strip_html(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r"<script\b.*?</script>|<style\b.*?</style>", " ", text, flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"[\u200b-\u200f\ufeff]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def truncate(text: str, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def normalize_title(text: str) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", (text or "").lower())


def normalize_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        return ""
    try:
        p = urlparse(url)
        query = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not k.lower().startswith("utm_")]
        return urlunparse((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), "", urlencode(query), ""))
    except Exception:
        return url


def item_tokens(item: dict[str, Any]) -> list[str]:
    tokens: list[str] = []
    title = item.get("title") or ""
    url = item.get("url") or ""
    if title:
        tokens.append("t:" + normalize_title(title))
    if url:
        tokens.append("u:" + normalize_url(url))
    return [t for t in tokens if len(t) > 3]


def is_used(item: dict[str, Any], used: set[str]) -> bool:
    return any(tok in used for tok in item_tokens(item))


def mark_used(item: dict[str, Any], used: set[str]) -> None:
    for tok in item_tokens(item):
        used.add(tok)


def http_request(method: str, url: str, *, retries: int = 2, timeout: int = 20, headers: dict[str, str] | None = None, **kwargs: Any) -> requests.Response:
    h = {"User-Agent": USER_AGENT}
    if headers:
        h.update(headers)
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        try:
            resp = requests.request(method, url, headers=h, timeout=timeout, **kwargs)
            if resp.status_code >= 400:
                raise requests.HTTPError(f"HTTP {resp.status_code}: {url}")
            return resp
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            if attempt < retries:
                time.sleep(1.2 * (attempt + 1))
    raise DigestError(f"请求失败 {url}: {last_error}")


def http_get_json(url: str, **kwargs: Any) -> Any:
    return http_request("GET", url, **kwargs).json()


def log_info(message: str) -> None:
    logger.info(message)


# ---------------------------------------------------------------------------
# 数据抓取
# ---------------------------------------------------------------------------

def fetch_rss(url: str, source: str, limit: int = 15) -> list[dict[str, Any]]:
    resp = http_request("GET", url, timeout=20, headers={"Accept": "application/rss+xml, application/xml, text/xml, */*"})
    root = ET.fromstring(resp.content)
    items: list[dict[str, Any]] = []
    for node in root.findall(".//item")[:limit]:
        title = strip_html(node.findtext("title") or "")
        link = (node.findtext("link") or "").strip()
        summary = strip_html(node.findtext("description") or "")
        if not title or not link:
            continue
        items.append(
            {
                "source": source,
                "title": title,
                "url": link,
                "summary": truncate(summary, 700),
            }
        )
    return items


def fetch_ithome() -> list[dict[str, Any]]:
    return fetch_rss("https://www.ithome.com/rss/", "IT之家", limit=20)


def fetch_sspai() -> list[dict[str, Any]]:
    return fetch_rss("https://sspai.com/feed", "少数派", limit=15)


def fetch_latepost(limit: int = 3) -> list[dict[str, Any]]:
    """晚点 LatePost：首页获取最新文章 id，文章页提取标题与正文前几段做事实摘要。"""
    resp = http_request(
        "GET",
        "https://www.latepost.com/",
        timeout=25,
        headers={"User-Agent": BROWSER_UA, "Accept-Language": "zh-CN,zh;q=0.9"},
    )
    ids: list[str] = []
    for match in re.finditer(r"/news/dj_detail\?id=(\d+)", resp.text):
        article_id = match.group(1)
        if article_id not in ids:
            ids.append(article_id)
        if len(ids) >= limit:
            break

    results: list[dict[str, Any]] = []
    for article_id in ids:
        url = f"https://www.latepost.com/news/dj_detail?id={article_id}"
        try:
            page = http_request(
                "GET",
                url,
                timeout=20,
                headers={"User-Agent": BROWSER_UA, "Accept-Language": "zh-CN,zh;q=0.9"},
            )
            title_match = re.search(r"<title>(.*?)</title>", page.text, re.S | re.I)
            title = strip_html(title_match.group(1)) if title_match else ""
            title = re.sub(r"\s*[-_]\s*晚点.*$", "", title).strip()
            if not title:
                continue
            paragraphs = [
                strip_html(p)
                for p in re.findall(r"<p[^>]*>(.*?)</p>", page.text, re.S | re.I)
            ]
            paragraphs = [p for p in paragraphs if len(p) >= 28 and "晚一点，好一点" not in p]
            summary = truncate(" ".join(paragraphs[:4]), 800)
            results.append(
                {
                    "source": "晚点LatePost",
                    "title": title,
                    "url": url,
                    "summary": summary,
                }
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("晚点 LatePost 文章抓取失败 id=%s: %s", article_id, exc)
    return results


def fetch_hn_items(limit: int = 2, used: set[str] | None = None) -> list[dict[str, Any]]:
    used = used or set()
    top_ids = http_get_json("https://hacker-news.firebaseio.com/v0/topstories.json", timeout=20)[:20]
    candidate_ids = [int(i) for i in top_ids[:12]]

    def fetch_item(story_id: int) -> dict[str, Any] | None:
        try:
            data = http_get_json(
                f"https://hacker-news.firebaseio.com/v0/item/{story_id}.json",
                timeout=15,
                retries=1,
            )
            if not data or data.get("type") != "story" or data.get("dead") or data.get("deleted"):
                return None
            return data
        except Exception as exc:  # noqa: BLE001
            logger.warning("HN item 抓取失败 %s: %s", story_id, exc)
            return None

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        details = list(pool.map(fetch_item, candidate_ids))

    selected: list[dict[str, Any]] = []
    for data in details:
        if not data:
            continue
        title = (data.get("title") or "").strip()
        story_url = (data.get("url") or f"https://news.ycombinator.com/item?id={data['id']}").strip()
        hn_url = f"https://news.ycombinator.com/item?id={data['id']}"
        hn_text = truncate(strip_html(data.get("text") or ""), 700)
        item = {
            "title": title,
            "url": story_url,
            "hn_url": hn_url,
            "score": data.get("score") or 0,
            "comments": data.get("descendants") or 0,
            "by": data.get("by") or "",
            "summary": hn_text,
        }
        if is_used({"title": title, "url": story_url}, used):
            continue
        selected.append(item)
        mark_used({"title": title, "url": story_url}, used)
        if len(selected) >= limit:
            break

    # best-effort 提取原文 meta 摘要（失败不影响）
    def page_summary(item: dict[str, Any]) -> str:
        try:
            if "news.ycombinator.com" in item["url"]:
                return ""
            page = http_request(
                "GET",
                item["url"],
                timeout=8,
                retries=0,
                headers={"User-Agent": BROWSER_UA, "Accept": "text/html,application/xhtml+xml"},
            )
            if "html" not in (page.headers.get("content-type") or "").lower():
                return ""
            text = page.text[:120000]
            desc = ""
            for pat in (
                r'<meta[^>]+property=["\']og:description["\'][^>]+content=["\']([^"\']+)',
                r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']+)',
                r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']description["\']',
            ):
                m = re.search(pat, text, re.I | re.S)
                if m:
                    desc = strip_html(m.group(1))
                    break
            return truncate(desc, 500)
        except Exception:  # noqa: BLE001
            return ""

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        summaries = list(pool.map(page_summary, selected))
    for item, summary in zip(selected, summaries):
        if summary:
            item["summary"] = summary
    return selected


def fetch_baidu_hot(limit: int = 12) -> list[dict[str, Any]]:
    data = http_get_json(
        "https://top.baidu.com/api/board?platform=wise&tab=realtime",
        timeout=20,
        headers={"User-Agent": BROWSER_UA, "Referer": "https://top.baidu.com/board?tab=realtime"},
    )
    items_raw = (((data.get("data") or {}).get("cards") or [{}])[0].get("content") or [])
    if items_raw and isinstance(items_raw[0], dict) and isinstance(items_raw[0].get("content"), list):
        items_raw = items_raw[0]["content"]
    out: list[dict[str, Any]] = []
    for raw in items_raw:
        if not isinstance(raw, dict):
            continue
        title = (raw.get("word") or raw.get("query") or "").strip()
        url = (raw.get("url") or raw.get("rawUrl") or "").strip()
        if not title or not url:
            continue
        try:
            pu = urlparse(url)
            if "baidu.com" in pu.netloc:
                q = dict(parse_qsl(pu.query, keep_blank_values=True))
                word = q.get("word") or title
                url = "https://m.baidu.com/s?" + urlencode({"word": word})
        except Exception:
            pass
        hot = raw.get("hotScore") or raw.get("hotValue") or raw.get("heat") or ""
        out.append(
            {
                "platform": "百度热搜",
                "title": title,
                "url": url,
                "hot": str(hot) if hot else "",
            }
        )
        if len(out) >= limit:
            break
    return out


def fetch_toutiao_hot(limit: int = 12) -> list[dict[str, Any]]:
    data = http_get_json(
        "https://www.toutiao.com/hot-event/hot-board/?origin=toutiao_pc",
        timeout=20,
        headers={"User-Agent": BROWSER_UA, "Referer": "https://www.toutiao.com/"},
    )
    out: list[dict[str, Any]] = []
    for raw in (data.get("data") or []):
        if not isinstance(raw, dict):
            continue
        title = (raw.get("Title") or "").strip()
        url = (raw.get("Url") or "").strip()
        if not title or not url:
            continue
        try:
            pu = urlparse(url)
            if "toutiao.com" in pu.netloc:
                url = urlunparse((pu.scheme or "https", pu.netloc, pu.path, "", "", ""))
        except Exception:
            pass
        hot = raw.get("HotValue") or raw.get("HotValue") or ""
        out.append(
            {
                "platform": "今日头条热榜",
                "title": title,
                "url": url,
                "hot": str(hot) if hot else "",
                "label": raw.get("Label") or "",
            }
        )
        if len(out) >= limit:
            break
    return out


def fetch_bing_snippets(query: str, limit: int = 3) -> list[dict[str, str]]:
    try:
        resp = http_request(
            "GET",
            "https://www.bing.com/search",
            timeout=15,
            retries=1,
            headers={"User-Agent": BROWSER_UA, "Accept-Language": "zh-CN,zh;q=0.9"},
            params={"q": query, "format": "rss", "setlang": "zh-Hans", "cc": "cn"},
        )
        root = ET.fromstring(resp.content)
        out: list[dict[str, str]] = []
        for node in root.findall(".//item")[:limit]:
            title = strip_html(node.findtext("title") or "")
            desc = strip_html(node.findtext("description") or "")
            link = (node.findtext("link") or "").strip()
            if not desc:
                continue
            out.append({"title": title, "snippet": truncate(desc, 220), "url": link})
        return out
    except Exception as exc:  # noqa: BLE001
        logger.warning("Bing 搜索摘要抓取失败 %s: %s", query, exc)
        return []


def fetch_wallhaven_images(count: int, date_compact: str, used: set[str], base_headers: dict[str, str] | None = None) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for sorting, pages in (("toplist", (1, 2, 3)), ("date_added", (1,))):
        for page in pages:
            try:
                resp = http_request(
                    "GET",
                    "https://wallhaven.cc/api/v1/search",
                    timeout=20,
                    retries=1,
                    headers={"User-Agent": BROWSER_UA},
                    params={
                        "categories": "010",
                        "purity": "100",
                        "sorting": sorting,
                        "atleast": "1920x1080",
                        "ratios": "16x9",
                        "page": page,
                    },
                )
                data = resp.json()
            except Exception as exc:  # noqa: BLE001
                logger.warning("Wallhaven 列表抓取失败 sorting=%s page=%s: %s", sorting, page, exc)
                continue
            for item in data.get("data") or []:
                wid = str(item.get("id") or "")
                if not wid or wid in seen_ids:
                    continue
                seen_ids.add(wid)
                token = "img:" + wid
                if token in used:
                    continue
                candidates.append(item)
            if len(candidates) >= count * 2:
                break
        if len(candidates) >= count * 2:
            break

    saved: list[dict[str, Any]] = []
    for item in candidates:
        if len(saved) >= count:
            break
        wid = str(item["id"])
        token = "img:" + wid
        if token in used:
            continue
        path = item.get("path") or ""
        if not path:
            continue
        try:
            img_resp = http_request(
                "GET",
                path,
                timeout=45,
                retries=1,
                headers={"User-Agent": BROWSER_UA, "Referer": "https://wallhaven.cc/"},
            )
            img = Image.open(io.BytesIO(img_resp.content)).convert("RGB")
            img.thumbnail((1920, 1920), Image.LANCZOS)
            filename = f"{date_compact}-evening-{len(saved) + 1}.webp"
            out_path = DAILY_IMAGE_DIR / filename
            img.save(out_path, "WEBP", quality=82, method=6)
            size_kb = out_path.stat().st_size / 1024
            if size_kb > 1800:
                img.save(out_path, "WEBP", quality=74, method=6)
            saved.append(
                {
                    "id": wid,
                    "title": f"动漫壁纸精选 #{wid}",
                    "wallhaven_url": item.get("url") or f"https://wallhaven.cc/w/{wid}",
                    "source": item.get("source") or "Wallhaven",
                    "resolution": item.get("resolution") or "",
                    "favorites": item.get("favorites") or 0,
                    "local_url": f"/uploads/daily/{filename}",
                    "local_path": str(out_path),
                    "tags": [t.get("name", "") for t in (item.get("tags") or []) if isinstance(t, dict)][:4],
                }
            )
            used.add(token)
            logger.info("图集已保存 %s (%s)", filename, item.get("resolution"))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Wallhaven 图片下载失败 %s: %s", wid, exc)
    return saved


# ---------------------------------------------------------------------------
# 各版面事实构建
# ---------------------------------------------------------------------------

def pick_unique(source_items: list[dict[str, Any]], used: set[str], max_n: int, source: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in source_items:
        if len(out) >= max_n:
            break
        if is_used(item, used):
            continue
        norm = {
            "source": item.get("source") or source,
            "title": item.get("title") or "",
            "url": item.get("url") or "",
            "summary": item.get("summary") or "",
        }
        mark_used(norm, used)
        out.append(norm)
    return out


def build_morning_facts(date_str: str, used: set[str]) -> tuple[dict[str, Any], list[str], str]:
    tokens_before = set(used)
    sources: dict[str, list[dict[str, Any]]] = {"IT之家": [], "少数派": [], "晚点LatePost": []}
    errors: list[str] = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = {
            "IT之家": pool.submit(fetch_ithome),
            "少数派": pool.submit(fetch_sspai),
            "晚点LatePost": pool.submit(fetch_latepost, 3),
        }
        for name, fut in futures.items():
            try:
                sources[name] = fut.result()
                logger.info("早报源 %s 获取 %d 条", name, len(sources[name]))
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{name}: {exc}")
                logger.warning("早报源 %s 抓取失败: %s", name, exc)

    # 少数派 RSS 常常只有“查看全文”这类极短摘要，摘要过短时不选它，避免写出空洞解读
    sources["少数派"] = [x for x in sources.get("少数派", []) if len(x.get("summary") or "") >= 60]

    tech: list[dict[str, Any]] = []
    # 固定优先：晚点 LatePost + IT之家；少数派仅作备用（RSS 摘要往往过短）
    primary = ["晚点LatePost", "IT之家"]
    for name in primary:
        picked = pick_unique(sources.get(name, []), used, 1, name)
        tech.extend(picked)
        if len(tech) >= 2:
            break
    # 如果优先源不足 2 条，再从其余源补齐
    if len(tech) < 2:
        for name in ("IT之家", "晚点LatePost", "少数派"):
            picked = pick_unique(sources.get(name, []), used, 1, name)
            if picked:
                tech.extend(picked)
            if len(tech) >= 2:
                break
    if len(tech) < 1:
        raise DigestError("早报科技源全部失败或没有新内容")

    hn = fetch_hn_items(limit=2, used=used)
    if len(hn) < 1:
        raise DigestError("早报 Hacker News 没有可用新内容")

    facts = {
        "date": content_date_cn(date_str),
        "tech": [
            {"source": t["source"], "title": t["title"], "url": t["url"], "summary": t["summary"]}
            for t in tech
        ],
        "hackernews": [
            {
                "title": h["title"],
                "url": h["url"],
                "hn_url": h["hn_url"],
                "score": h["score"],
                "comments": h["comments"],
                "summary": h["summary"],
                "summary_note": "" if h["summary"] else "未抓取到正文摘要：不得推测帖子具体内容、作者动机或评论区观点，只能依据标题字面、分数和评论数写公开信息有限。",
            }
            for h in hn
        ],
    }
    tokens = sorted(t for t in used if t not in tokens_before)
    note = f"科技 {len(tech)} 条（" + "、".join(t["source"] for t in tech) + f"），Hacker News {len(hn)} 条"
    return facts, tokens, note


def build_noon_facts(date_str: str, used: set[str]) -> tuple[dict[str, Any], list[str], str]:
    tokens_before = set(used)
    baidu: list[dict[str, Any]] = []
    toutiao: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        f_baidu = pool.submit(fetch_baidu_hot, 12)
        f_toutiao = pool.submit(fetch_toutiao_hot, 12)
        try:
            baidu = f_baidu.result()
        except Exception as exc:  # noqa: BLE001
            logger.warning("百度热搜抓取失败: %s", exc)
        try:
            toutiao = f_toutiao.result()
        except Exception as exc:  # noqa: BLE001
            logger.warning("今日头条热榜抓取失败: %s", exc)

    def filter_and_pick(items: list[dict[str, Any]], platform: str, limit: int) -> list[dict[str, Any]]:
        out = []
        for raw in items:
            item = {
                "platform": platform,
                "title": raw.get("title") or "",
                "url": raw.get("url") or "",
                "hot": raw.get("hot") or "",
            }
            if not item["title"] or not item["url"]:
                continue
            if is_used(item, used):
                continue
            out.append(item)
            if len(out) >= limit:
                break
        return out

    baidu_pick = filter_and_pick(baidu, "百度热搜", 5)
    toutiao_pick = filter_and_pick(toutiao, "今日头条热榜", 5)
    if len(baidu_pick) < 3 or len(toutiao_pick) < 3:
        raise DigestError(f"热榜数据不足：百度 {len(baidu_pick)} 条，头条 {len(toutiao_pick)} 条")

    platforms = []
    for name, items in (("百度热搜", baidu_pick), ("今日头条热榜", toutiao_pick)):
        parsed_items = []
        for idx, item in enumerate(items, start=1):
            mark_used(item, used)
            parsed_items.append(
                {
                    "rank": idx,
                    "title": item["title"],
                    "url": item["url"],
                    "hot": item.get("hot") or "",
                }
            )
        platforms.append({"name": name, "items": parsed_items})

    focus: list[dict[str, Any]] = []
    for items, platform in ((baidu_pick, "百度热搜"), (toutiao_pick, "今日头条热榜")):
        for item in items[:2]:
            snippets = fetch_bing_snippets(item["title"], limit=2)
            focus.append(
                {
                    "platform": platform,
                    "title": item["title"],
                    "url": item["url"],
                    "snippets": [{"title": s["title"], "snippet": s["snippet"], "url": s["url"]} for s in snippets],
                }
            )

    facts = {"date": content_date_cn(date_str), "platforms": platforms, "focus": focus}
    tokens = sorted(t for t in used if t not in tokens_before)
    note = f"百度热搜 {len(baidu_pick)} 条，今日头条热榜 {len(toutiao_pick)} 条；事件解读 {len(focus)} 条"
    return facts, tokens, note


def build_evening_facts(date_str: str, date_compact: str, used: set[str]) -> tuple[dict[str, Any], list[str], str]:
    tokens_before = set(used)
    images = fetch_wallhaven_images(3, date_compact, used)
    if not images:
        raise DigestError("图集资源抓取失败：Wallhaven 没有可用图片")

    # 从当天未使用的来源中选 1–2 条“今日观察”
    observations: list[dict[str, Any]] = []
    pool_sources = [
        ("IT之家", fetch_ithome),
        ("少数派", fetch_sspai),
        ("百度热搜", lambda: fetch_baidu_hot(15)),
        ("今日头条热榜", lambda: fetch_toutiao_hot(15)),
    ]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = {name: pool.submit(fn) for name, fn in pool_sources}
        for name, fut in futures.items():
            if len(observations) >= 2:
                break
            try:
                items = fut.result()
            except Exception as exc:  # noqa: BLE001
                logger.warning("晚报观察源 %s 失败: %s", name, exc)
                continue
            for raw in items:
                if len(observations) >= 2:
                    break
                item = {
                    "source": name,
                    "title": raw.get("title") or "",
                    "url": raw.get("url") or "",
                    "summary": raw.get("summary") or "",
                    "snippets": [],
                }
                if not item["title"] or not item["url"]:
                    continue
                if is_used(item, used):
                    continue
                snippets = fetch_bing_snippets(item["title"], limit=2) if not item["summary"] else []
                item["snippets"] = [{"title": s["title"], "snippet": s["snippet"], "url": s["url"]} for s in snippets]
                mark_used(item, used)
                observations.append(item)
    if not observations:
        logger.warning("晚报没有找到未使用的观察条目，仅发布图集资源部分")
        observations.append(
            {
                "source": "晚点LatePost",
                "title": "今日观察信息不足",
                "url": "",
                "summary": "",
                "snippets": [],
                "placeholder": True,
            }
        )

    facts = {
        "date": content_date_cn(date_str),
        "images": [
            {
                "title": img["title"],
                "wallhaven_url": img["wallhaven_url"],
                "source": img["source"],
                "resolution": img["resolution"],
                "local_url": img["local_url"],
                "tags": img.get("tags") or [],
            }
            for img in images
        ],
        "observations": [
            {
                "source": o["source"],
                "title": o["title"],
                "url": o["url"],
                "summary": o["summary"],
                "snippets": o.get("snippets") or [],
            }
            for o in observations
            if not o.get("placeholder")
        ],
    }
    if not facts["observations"]:
        facts["observations"] = [
            {"source": "备注", "title": "今日观察信息不足", "url": "", "summary": "公开信息有限，今日暂无足够可确认的观察事件。", "snippets": []}
        ]
    tokens = sorted(t for t in used if t not in tokens_before)
    note = f"图集 {len(images)} 张，今日观察 {len(observations)} 条"
    return facts, tokens, note


# ---------------------------------------------------------------------------
# AI 生成与校验
# ---------------------------------------------------------------------------

def load_prompt_sections(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    matches = list(re.finditer(r"^## SECTION:\s*([A-Z_]+)\s*$", text, re.M))
    sections: dict[str, str] = {}
    for idx, match in enumerate(matches):
        name = match.group(1)
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        sections[name] = text[start:end].strip()
    return sections


def call_ai(messages: list[dict[str, str]], *, max_tokens: int | None = None) -> str:
    if not AI_API_KEY:
        raise DigestError("AI 未配置：缺少 AI_API_KEY / MODELSCOPE_API_KEY")
    if not AI_MODEL:
        raise DigestError("AI 未配置：缺少 AI_MODEL")
    url = f"{AI_BASE_URL}/chat/completions"
    payload = {
        "model": AI_MODEL,
        "messages": messages,
        "temperature": AI_TEMPERATURE,
        "max_tokens": max_tokens or AI_MAX_TOKENS,
        "stream": False,
        "enable_thinking": os.getenv("DIGEST_ENABLE_THINKING", "0").lower() in ("1", "true", "yes"),
    }
    headers = {
        "Authorization": f"Bearer {AI_API_KEY}",
        "Content-Type": "application/json",
    }
    last_error: Exception | None = None
    for attempt in range(2):
        try:
            started = time.time()
            resp = requests.post(url, headers=headers, json=payload, timeout=AI_TIMEOUT)
            if resp.status_code >= 400:
                raise requests.HTTPError(f"AI HTTP {resp.status_code}: {resp.text[:300]}")
            data = resp.json()
            choice = (data.get("choices") or [{}])[0]
            content = ((choice.get("message") or {}).get("content") or "").strip()
            if not content:
                raise DigestError("AI 返回为空")
            usage = data.get("usage") or {}
            logger.info(
                "AI 调用完成 model=%s elapsed=%.1fs tokens=%s",
                AI_MODEL,
                time.time() - started,
                usage.get("total_tokens", "?"),
            )
            return content
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            logger.warning("AI 调用失败（第 %d 次）: %s", attempt + 1, exc)
            if attempt == 0:
                time.sleep(2)
    raise DigestError(f"AI 调用失败: {last_error}")


def sanitize_meta_phrases(text: str) -> str:
    text = re.sub(r"事实\s*JSON\s*中?未提供[^。；\n]*", "公开信息有限", text)
    text = re.sub(r"(?:根据|从|据)?事实\s*JSON(?:中|显示|显示)?", "公开资料", text)
    text = text.replace("事实数据", "公开资料").replace("提示词", "")
    return text


def clean_model_output(text: str) -> str:
    text = (text or "").strip()
    # 清除推理模型可能附带的 think 区块（用字符拼接避免源码里出现标签文本）
    lt, gt = chr(60), chr(62)
    think_open = lt + "think" + gt
    think_close = lt + "/think" + gt
    while think_open in text and think_close in text:
        m = re.search(re.escape(think_open) + r".*?" + re.escape(think_close), text, flags=re.S | re.I)
        if not m:
            break
        text = (text[: m.start()] + text[m.end() :]).strip()
    text = re.sub(r"^```(?:markdown|md)?\s*\n", "", text, flags=re.I)
    text = re.sub(r"\n```\s*$", "", text)
    # 去掉模型可能输出的任何一级标题（系统统一用文章标题）
    lines = text.splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    if lines and re.match(r"^#\s+", lines[0]):
        lines.pop(0)
        while lines and not lines[0].strip():
            lines.pop(0)
    return sanitize_meta_phrases("\n".join(lines).strip())


def validate_article(edition: str, content: str, facts: dict[str, Any]) -> list[str]:
    if edition == "tips":
        return validate_tips(content, facts)
    violations: list[str] = []
    required_headings = {
        "morning": ["科技要闻", "Hacker News 精选", "参考来源"],
        "noon": ["每日热点榜单", "事件解读", "参考来源"],
        "evening": ["图集资源", "今日观察", "参考来源"],
    }[edition]
    for heading in required_headings:
        if not re.search(r"(?m)^#{2,3}\s*" + re.escape(heading), content):
            violations.append(f"缺少必需二级标题：## {heading}")

    if edition == "noon":
        for word in ("百度", "今日头条"):
            if word not in content:
                violations.append(f"午报缺少平台：{word}")

    if edition == "morning":
        for tech in facts.get("tech") or []:
            source = re.sub(r"\s+", "", tech.get("source") or "")
            if source and source not in re.sub(r"\s+", "", content):
                violations.append(f"科技要闻未标注来源：{tech.get('source')}")

    if edition == "evening":
        for image in facts.get("images") or []:
            url = image.get("local_url") or ""
            if url and url not in content:
                violations.append(f"缺少本地图片引用：{url}")
        for item in facts.get("observations") or []:
            if item.get("title") == "今日观察信息不足":
                continue
            url = item.get("url") or ""
            if url and url not in content:
                violations.append(f"今日观察缺少来源链接：{url}")

    # URL 数量
    urls = set(re.findall(r"https?://[^\s)>\]]+", content))
    min_urls = {"morning": 3, "noon": 4, "evening": 1}[edition]
    if len(urls) < min_urls:
        violations.append(f"来源链接过少（{len(urls)} < {min_urls}）")

    # 关键来源 URL 必须出现
    key_urls: list[str] = []
    if edition == "morning":
        tech = facts.get("tech") or []
        hn = facts.get("hackernews") or []
        if tech:
            key_urls.append(tech[0].get("url") or "")
        if hn:
            key_urls.append(hn[0].get("url") or "")
    elif edition == "noon":
        focus = facts.get("focus") or []
        if focus:
            key_urls.append(focus[0].get("url") or "")
            if len(focus) > 1:
                key_urls.append(focus[1].get("url") or "")
    elif edition == "evening":
        obs = facts.get("observations") or []
        if obs:
            key_urls.append(obs[0].get("url") or "")
        images = facts.get("images") or []
        if images:
            key_urls.append(images[0].get("wallhaven_url") or "")
    for url in key_urls:
        if url and url not in content:
            violations.append(f"正文缺少关键来源链接：{url}")

    # 禁用词
    for pattern in BANNED_PATTERNS:
        m = re.search(pattern, content, re.I)
        if m:
            violations.append(f"出现禁用/模板化表达：{m.group(0)}")

    # 标点
    if content.count("！") + len(re.findall(r"!(?!\[)", content)) > 1:
        violations.append("感叹号超过 1 个")

    # 字数
    zh_len = len(re.findall(r"[\u4e00-\u9fff]", content))
    lo, hi = LENGTH_RANGES[edition]
    if zh_len < lo or zh_len > hi:
        violations.append(f"中文字数 {zh_len} 不在建议范围 {lo}–{hi}")

    _ = "## 参考来源"
    if "## 参考来源" in content:
        tail = content.split("## 参考来源", 1)[1]
        if len(re.findall(r"https?://", tail)) < 1:
            violations.append("“参考来源”部分没有任何链接")
    return violations


def validate_tips(content: str, facts: dict[str, Any]) -> list[str]:
    violations: list[str] = []
    tips = facts.get("tips") or []
    if len(tips) not in (2, 3):
        violations.append(f"工具技巧数量 {len(tips)} 不在 2–3 条范围")

    if not re.search(r"(?m)^##\s*参考来源", content):
        violations.append("缺少 ## 参考来源")

    headings = list(re.finditer(r"(?m)^##\s*技巧\s*0*(\d+)\s*[｜|]\s*(.+)$", content))
    if len(headings) != len(tips):
        violations.append(f"技巧标题数量 {len(headings)} 与事实 {len(tips)} 不一致")

    for idx, tip in enumerate(tips, start=1):
        image_url = tip.get("image_url") or ""
        if image_url and image_url not in content:
            violations.append(f"技巧 {idx} 缺少配图：{image_url}")

        block = ""
        if idx - 1 < len(headings):
            start = headings[idx - 1].end()
            end = headings[idx].start() if idx < len(headings) else len(content)
            block = content[start:end]
            if "## 参考来源" in block:
                block = block.split("## 参考来源", 1)[0]

        if not block:
            violations.append(f"技巧 {idx} 缺少正文段落")
            continue
        if image_url and image_url not in block:
            violations.append(f"技巧 {idx} 配图不在对应技巧段落内")
        for label in ("适合场景", "怎么做", "小提示", "适用平台"):
            if label not in block:
                violations.append(f"技巧 {idx} 缺少「{label}」")
        steps = len(re.findall(r"(?m)^\s*\d+[.、)]\s+\S", block))
        if steps < 2:
            violations.append(f"技巧 {idx} 操作步骤少于 2 步")
        source_url = tip.get("source_url") or ""
        if source_url and source_url not in block:
            violations.append(f"技巧 {idx} 缺少来源链接：{source_url}")

    # 全局禁止词（含工具技巧夸张营销词）
    hit_words: set[str] = set()
    for pattern in list(BANNED_PATTERNS) + TIP_BANNED_EXTRA:
        m = re.search(pattern, content, re.I)
        if m and m.group(0) not in hit_words:
            hit_words.add(m.group(0))
            violations.append(f"出现禁用/夸张表达：{m.group(0)}")

    if re.search(r"(?m)^\s*(?:\*\*)?解读[：:]", content):
        violations.append("工具技巧版面不需要“解读：”段落，每条写到延伸阅读链接即可")

    if content.count("！") + len(re.findall(r"!(?!\[)", content)) > 1:
        violations.append("感叹号超过 1 个")

    zh_len = len(re.findall(r"[\u4e00-\u9fff]", content))
    lo, hi = LENGTH_RANGES["tips"]
    if zh_len < lo or zh_len > hi:
        violations.append(f"中文字数 {zh_len} 不在建议范围 {lo}–{hi}")

    if "## 参考来源" in content:
        tail = content.split("## 参考来源", 1)[1]
        if len(re.findall(r"https?://", tail)) < max(1, len(tips)):
            violations.append("参考来源链接数量不足，需列出每条技巧的来源")
    return violations


def load_tips_library() -> list[dict[str, Any]]:
    try:
        data = json.loads(TIPS_LIBRARY_PATH.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise DigestError(f"技巧库读取失败: {exc}") from exc
    if not isinstance(data, list) or not data:
        raise DigestError("技巧库为空或格式错误")
    required = ("id", "title", "tool", "platforms", "category", "scene", "steps", "tip", "source_url")
    tips: list[dict[str, Any]] = []
    for row in data:
        if not isinstance(row, dict):
            continue
        if not all(row.get(k) for k in required):
            continue
        steps = row.get("steps")
        if not isinstance(steps, list) or len(steps) < 2:
            continue
        row["source_label"] = row.get("source_label") or "官方文档"
        row["visual"] = row.get("visual") if isinstance(row.get("visual"), dict) else {"type": "window"}
        tips.append(row)
    if len(tips) < 2:
        raise DigestError("技巧库可用条目不足 2 条")
    return tips


def recent_tip_tokens(date_str: str, days: int) -> set[str]:
    state = load_state()
    cutoff = (datetime.strptime(date_str, "%Y-%m-%d") - timedelta(days=max(1, days) - 1)).strftime("%Y-%m-%d")
    tokens: set[str] = set()
    for token, day in (state.get("seen") or {}).items():
        if token.startswith("tip:") and isinstance(day, str) and day >= cutoff:
            tokens.add(token)
    return tokens


def extract_readme_command(readme: str) -> str:
    """只从 Quick Start / Usage / 安装等章节里提取可执行的快速开始命令。"""
    heading_re = re.compile(r"(?m)^(#{1,4})\s*(.+?)\s*$")
    matches = list(heading_re.finditer(readme))
    allowed_heading = re.compile(
        r"quick\s*start|getting\s*started|usage|install|安装|快速开始|快速上手|使用方法|运行|how\s*to\s*use",
        re.I,
    )
    command_re = re.compile(
        r"(npx |npm (?:install|i|create) |pnpm |yarn |bun |pip install |pipx |uv (?:tool|run|x)|"
        r"cargo install |go install |brew install |docker run |curl -fsSL |wget .*install|deno run |uvx )"
    )
    for idx, match in enumerate(matches):
        title = match.group(2).strip()
        if not allowed_heading.search(title):
            continue
        body_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(readme)
        body = readme[match.end():body_end]
        for block in re.findall(r"```[^\n]*\n(.*?)```", body, flags=re.S):
            for raw_line in block.splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or line.startswith("//"):
                    continue
                if command_re.search(line) and len(line) > 6:
                    return truncate(re.sub(r"\s+", " ", line), 96)
    return ""

def fetch_topical_tip(blocked: set[str]) -> dict[str, Any] | None:
    """GitHub Trending 当日工具：仅当能拿到可执行命令/说明时才作为技巧候选。"""
    try:
        resp = http_request(
            "GET",
            "https://github.com/trending?since=daily",
            timeout=20,
            retries=1,
            headers={"User-Agent": BROWSER_UA, "Accept": "text/html,application/xhtml+xml"},
        )
        articles = re.findall(r'<article[^>]*class="[^"]*Box-row[^"]*"[^>]*>(.*?)</article>', resp.text, flags=re.S)
        for art in articles[:6]:
            repo_match = re.search(r'<h2[^>]*>.*?<a[^>]+href="/([^"/]+)/([^"/]+)"', art, flags=re.S)
            if not repo_match:
                continue
            owner, name = repo_match.group(1).strip(), repo_match.group(2).strip()
            repo = f"{owner}/{name}"
            token = f"tip:trending:{repo.lower()}"
            if token in blocked:
                continue
            desc_match = re.search(r'<p[^>]*>(.*?)</p>', art, flags=re.S)
            desc = strip_html(desc_match.group(1)) if desc_match else ""
            if len(desc) < 20:
                continue
            try:
                readme_resp = http_request(
                    "GET",
                    f"https://raw.githubusercontent.com/{repo}/HEAD/README.md",
                    timeout=15,
                    retries=0,
                    headers={"User-Agent": USER_AGENT},
                )
                readme = readme_resp.text or ""
            except Exception:
                continue
            command = extract_readme_command(readme)
            if not command:
                continue
            repo_url = f"https://github.com/{repo}"
            return {
                "id": f"trending-{owner}-{name}".lower().replace("_", "-"),
                "title": f"今日新工具：{repo} 的快速上手命令",
                "tool": repo,
                "platforms": "开发工具 / 开源项目",
                "category": "开发",
                "scene": f"GitHub Trending 当日上榜项目：{truncate(desc, 80)}",
                "steps": [
                    f"在终端按 README 的快速开始命令执行：{command}",
                    "按项目 README 补充环境变量、配置或依赖后运行",
                    "试用前先查看 README 的 Requirements 与 License，确认符合自己的环境",
                ],
                "tip": f"这是 {truncate(desc, 60)}；项目来自 GitHub Trending，命令来自 README，实际以仓库文档为准。",
                "source_label": "GitHub Trending",
                "source_url": repo_url,
                "visual": {"type": "terminal", "lines": [command, "查看 README 快速开始"]},
                "topical": True,
                "token": token,
            }
    except Exception as exc:  # noqa: BLE001
        logger.warning("今日热点工具抓取失败: %s", exc)
    return None


def build_tips_facts(date_str: str, date_compact: str) -> tuple[dict[str, Any], list[str], str]:
    library = load_tips_library()
    blocked = recent_tip_tokens(date_str, TIP_REPEAT_DAYS) | tokens_from_drafts(date_str)
    tokens: list[str] = []
    selected: list[dict[str, Any]] = []

    topical = fetch_topical_tip(blocked)
    if topical:
        selected.append(topical)
        tokens.append(topical["token"])
        blocked.add(topical["token"])
        logger.info("今日热点工具入选：%s", topical["tool"])

    day_ordinal = datetime.strptime(date_str, "%Y-%m-%d").toordinal()
    picked_ids: set[str] = set()
    picked_cats: set[str] = set()

    def add_pick(item: dict[str, Any]) -> None:
        if item["id"] in picked_ids:
            return
        picked_ids.add(item["id"])
        picked_cats.add(item.get("category") or "")
        selected.append(item)
        tokens.append(f"tip:{item['id']}")
        blocked.add(f"tip:{item['id']}")

    def pick_tips(pool: list[dict[str, Any]], count: int, seed: int, diverse: bool = True) -> int:
        available = [
            dict(t)
            for t in pool
            if t["id"] not in picked_ids and f"tip:{t['id']}" not in blocked
        ]
        added = 0
        if available:
            rotate = (day_ordinal + seed) % len(available)
            ordered = available[rotate:] + available[:rotate]
            if diverse:
                for item in ordered:
                    if added >= count:
                        break
                    if (item.get("category") or "") in picked_cats:
                        continue
                    add_pick(item)
                    added += 1
            for item in ordered:
                if added >= count:
                    break
                if item["id"] in picked_ids:
                    continue
                add_pick(item)
                added += 1
        # 最近去重窗口把条目都用完时，从剩余未选条目里兜底，保证版面有 2–3 条
        if added < count:
            rotate = (day_ordinal + seed + 1) % max(1, len(pool))
            fallback = pool[rotate:] + pool[:rotate]
            for item in fallback:
                if added >= count:
                    break
                if item["id"] in picked_ids:
                    continue
                add_pick(dict(item))
                added += 1
        return added

    # 每条 tips 文章：1 条 GitHub/当日新工具（可选）+ 2 条生活实用技巧；
    # 若没有当日新工具，则再补 1 条通用技巧，保证总共 3 条（至少 2 条）。
    life_pool = [t for t in library if t.get("life")]
    general_pool = [t for t in library if not t.get("life")]
    available_life = [t for t in life_pool if f"tip:{t['id']}" not in blocked]
    if len(available_life) < 4:
        logger.warning("生活技巧库可用条目仅剩 %d 条，建议向 tool-tips-library.json 补充新技巧", len(available_life))

    pick_tips(life_pool, 2, seed=0, diverse=True)
    if len(selected) < 3:
        pick_tips(general_pool, 3 - len(selected), seed=1, diverse=True)
    if len(selected) < 2:
        pick_tips(life_pool, 2 - len(selected), seed=2, diverse=False)

    if len(selected) < 2:
        raise DigestError("工具技巧数量不足 2 条")
    selected = selected[:3]

    card_payload = [
        {
            "id": t.get("id") or "",
            "title": t["title"],
            "tool": t["tool"],
            "platforms": t["platforms"],
            "category": t["category"],
            "scene": t["scene"],
            "tip": t["tip"],
            "visual": t.get("visual") or {},
        }
        for t in selected
    ]
    image_urls = generate_tip_cards(date_compact, card_payload, DAILY_IMAGE_DIR)

    facts_tips = []
    for idx, (tip, image_url) in enumerate(zip(selected, image_urls), start=1):
        facts_tips.append(
            {
                "index": idx,
                "title": tip["title"],
                "tool": tip["tool"],
                "platforms": tip["platforms"],
                "category": tip["category"],
                "scene": tip["scene"],
                "steps": tip["steps"][:4],
                "tip": tip["tip"],
                "source_label": tip.get("source_label") or "官方文档",
                "source_url": tip["source_url"],
                "image_url": image_url,
            }
        )
    facts = {"date": content_date_cn(date_str), "tips": facts_tips}
    note = f"工具技巧 {len(facts_tips)} 条（" + "、".join(t["tool"] for t in selected) + "）"
    return facts, tokens, note


def facts_summary_for_log(edition: str, facts: dict[str, Any]) -> str:
    if edition == "morning":
        return f"tech={len(facts.get('tech') or [])}, hn={len(facts.get('hackernews') or [])}"
    if edition == "noon":
        return f"platforms={[(p['name'], len(p.get('items') or [])) for p in facts.get('platforms') or []]}, focus={len(facts.get('focus') or [])}"
    if edition == "tips":
        return f"tips={len(facts.get('tips') or [])}"
    return f"images={len(facts.get('images') or [])}, observations={len(facts.get('observations') or [])}"


def generate_article(edition: str, facts: dict[str, Any], prompts: dict[str, str]) -> str:
    common = prompts.get("COMMON_STYLE", "")
    edition_task = prompts.get(EDITION_PROMPT_KEYS[edition], "")
    writer_task = prompts.get("WRITER_TASK", "")
    editor_task = prompts.get("EDITOR_TASK", "")

    facts_json = json.dumps(facts, ensure_ascii=False, indent=2)
    writer_messages = [
        {"role": "system", "content": f"{common}\n\n{writer_task}\n\n{edition_task}"},
        {
            "role": "user",
            "content": (
                "以下是今天抓取到的事实 JSON。只能使用其中信息，不得编造。请按版面要求写出记者初稿：\n\n"
                f"```json\n{facts_json}\n```"
            ),
        },
    ]
    draft = clean_model_output(call_ai(writer_messages))
    logger.info("版面 %s 初稿字数=%d", edition, len(re.findall(r"[\u4e00-\u9fff]", draft)))

    violations = validate_article(edition, draft, facts)
    editor_messages = [
        {"role": "system", "content": f"{common}\n\n{editor_task}\n\n{edition_task}"},
        {
            "role": "user",
            "content": (
                "以下是记者初稿。请在不新增事实的前提下做编辑精修，严格遵守版面结构、来源链接与文风要求：\n\n"
                f"{draft}"
                + (
                    "\n\n初稿自动检查发现以下问题，请全部修正：\n- " + "\n- ".join(violations)
                    if violations
                    else ""
                )
            ),
        },
    ]
    final = clean_model_output(call_ai(editor_messages))
    violations = validate_article(edition, final, facts)
    for retry_no in range(2):
        if not violations:
            break
        logger.warning("版面 %s 编辑稿未通过校验（第 %d 次修正）：%s", edition, retry_no + 1, "; ".join(violations))
        retry_messages = [
            {"role": "system", "content": f"{common}\n\n{editor_task}\n\n{edition_task}"},
            {
                "role": "user",
                "content": (
                    "请修正以下最终稿中的问题，重新输出完整 Markdown 正文（不要解释）：\n"
                    + "; ".join(violations)
                    + "\n\n"
                    + final
                ),
            },
        ]
        final = clean_model_output(call_ai(retry_messages))
        violations = validate_article(edition, final, facts)
    if violations:
        try:
            fail_dir = DATA_DIR / "failed"
            fail_dir.mkdir(parents=True, exist_ok=True)
            (fail_dir / f"{edition}-{int(time.time())}.md").write_text(final, encoding="utf-8")
        except Exception:
            pass
        raise DigestError("文章校验失败：" + "；".join(violations))
    logger.info("版面 %s 文风/结构校验通过，中文字数=%d", edition, len(re.findall(r"[\u4e00-\u9fff]", final)))
    return final


# ---------------------------------------------------------------------------
# 状态、草稿与发布
# ---------------------------------------------------------------------------

def load_state() -> dict[str, Any]:
    if not STATE_PATH.exists():
        return {"seen": {}, "days": {}}
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("bad state")
        data.setdefault("seen", {})
        data.setdefault("days", {})
        return data
    except Exception as exc:  # noqa: BLE001
        logger.warning("状态文件损坏，重建: %s", exc)
        return {"seen": {}, "days": {}}


def save_state(state: dict[str, Any], today_str: str) -> None:
    cutoff = (datetime.strptime(today_str, "%Y-%m-%d") - timedelta(days=14)).strftime("%Y-%m-%d")
    state["seen"] = {
        key: day for key, day in (state.get("seen") or {}).items() if isinstance(day, str) and day >= cutoff
    }
    state["days"] = {
        day: val for day, val in (state.get("days") or {}).items()
        if isinstance(day, str) and day >= (datetime.strptime(today_str, "%Y-%m-%d") - timedelta(days=30)).strftime("%Y-%m-%d")
    }
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, STATE_PATH)


def load_seen_tokens() -> set[str]:
    state = load_state()
    return set((state.get("seen") or {}).keys())


def draft_path(date_str: str, edition: str) -> Path:
    return DRAFT_DIR / f"{date_str}-{edition}.json"


def load_draft(date_str: str, edition: str) -> Draft | None:
    p = draft_path(date_str, edition)
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return Draft(
            edition=data["edition"],
            date_str=data["date"],
            date_cn=data["date_cn"],
            title=data["title"],
            content=data["content"],
            tokens=data.get("tokens") or [],
            tags=data.get("tags") or [],
            cover_url=data.get("coverUrl"),
            source_note=data.get("source_note") or "",
            created_at=data.get("created_at") or "",
            summary=data.get("summary") or "",
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("草稿读取失败 %s: %s", p, exc)
        return None


def save_draft(draft: Draft) -> None:
    p = draft_path(draft.date_str, draft.edition)
    DRAFT_DIR.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(draft.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)


def tokens_from_drafts(date_str: str, exclude_edition: str | None = None) -> set[str]:
    tokens: set[str] = set()
    for edition in EDITIONS:
        if edition == exclude_edition:
            continue
        draft = load_draft(date_str, edition)
        if draft:
            tokens.update(draft.tokens)
    return tokens


def title_for(edition: str, date_cn: str, tip_count: int | None = None) -> str:
    if edition == "tips":
        n = tip_count or 3
        return f"工具小技巧 · {date_cn} 晚间版｜{n} 个让日常更顺手的实用方法"
    return f"每日简报 · {date_cn} {EDITION_LABELS[edition]}｜{EDITION_SUBTITLES[edition]}"


def make_plain_summary(edition: str, facts: dict[str, Any]) -> str:
    if edition == "tips":
        titles = [t.get("title", "") for t in (facts.get("tips") or []) if t.get("title")]
        return truncate("今日工具小技巧：" + "；".join(titles) + "。", 140)
    if edition == "morning":
        tech_titles = [t.get("title", "") for t in (facts.get("tech") or []) if t.get("title")]
        hn = facts.get("hackernews") or []
        hn_note = f"；Hacker News 关注 {hn[0]['title']}" if hn and hn[0].get("title") else ""
        return truncate("今日早报：" + "；".join(tech_titles) + hn_note + "。", 140)
    if edition == "noon":
        focus_titles = [f.get("title", "") for f in (facts.get("focus") or [])[:3] if f.get("title")]
        return truncate("今日热点榜单：" + "、".join(f"“{t}”" for t in focus_titles) + "等话题及事件解读。", 140)
    images = facts.get("images") or []
    obs = facts.get("observations") or []
    obs_note = f"；今日观察关注{obs[0]['title']}" if obs and obs[0].get("url") and obs[0].get("title") else ""
    return truncate(f"今日晚报：{len(images)} 张动漫壁纸精选资源{obs_note}。", 140)


def draft_assets_exist(draft: Draft) -> bool:
    """检查 tips 草稿正文引用的本地 /uploads 资源是否仍然存在。"""
    if draft.edition != "tips":
        return True
    for match in re.finditer(r"/uploads/(daily/[^\s)\]\"']+\.(?:svg|webp|png|jpg|jpeg))", draft.content, re.I):
        rel = match.group(1)
        if not (UPLOAD_DIR / rel).exists():
            logger.warning("草稿引用的本地资源不存在：/uploads/%s", rel)
            return False
    return True


def prepare_draft(edition: str, date_str: str, date_cn: str, date_compact: str, prompts: dict[str, str], *, force: bool = False) -> Draft:
    if not force:
        existing = load_draft(date_str, edition)
        if existing:
            if existing.content and existing.title and existing.tokens and draft_assets_exist(existing):
                logger.info("复用 %s %s 已有草稿", date_str, edition)
                return existing
            logger.warning("草稿 %s %s 缺少本地图片资源或内容不完整，将重新生成", date_str, edition)

    used = load_seen_tokens() | tokens_from_drafts(date_str, exclude_edition=edition)
    used_before = set(used)

    if edition == "tips":
        facts, tokens, note = build_tips_facts(date_str, date_compact)
        cover_url = facts["tips"][0]["image_url"] if facts.get("tips") else None
        draft_tokens = tokens
    elif edition == "morning":
        facts, tokens, note = build_morning_facts(date_str, used)
        cover_url = None
        draft_tokens = sorted(t for t in used if t not in used_before or t in tokens)
    elif edition == "noon":
        facts, tokens, note = build_noon_facts(date_str, used)
        cover_url = None
        draft_tokens = sorted(t for t in used if t not in used_before or t in tokens)
    else:
        facts, tokens, note = build_evening_facts(date_str, date_compact, used)
        images = facts.get("images") or []
        cover_url = images[0]["local_url"] if images else None
        draft_tokens = sorted(t for t in used if t not in used_before or t in tokens)

    logger.info("版面 %s 事实：%s | %s", edition, facts_summary_for_log(edition, facts), note)
    content = generate_article(edition, facts, prompts)
    title = title_for(edition, date_cn, len(facts.get("tips") or []) if edition == "tips" else None)
    draft = Draft(
        edition=edition,
        date_str=date_str,
        date_cn=date_cn,
        title=title,
        content=content,
        tokens=draft_tokens,
        tags=EDITION_TAGS[edition],
        cover_url=cover_url,
        source_note=note,
        created_at=now_cst().isoformat(timespec="seconds"),
        summary=make_plain_summary(edition, facts),
    )
    save_draft(draft)
    return draft


def write_preview(draft: Draft, date_compact: str) -> Path:
    PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
    path = PREVIEW_DIR / f"{date_compact}-{draft.edition}.md"
    path.write_text(f"# {draft.title}\n\n{draft.content}\n", encoding="utf-8")
    return path


def admin_headers() -> dict[str, str]:
    if not ADMIN_TOKEN:
        raise DigestError("缺少 ADMIN_TOKEN，无法调用管理接口")
    return {"X-Admin-Token": ADMIN_TOKEN}


def api_request(method: str, path: str, *, use_admin: bool = False, **kwargs: Any) -> Any:
    url = f"{BLOG_BASE_URL}{path}"
    headers = {"Content-Type": "application/json"}
    if use_admin:
        headers.update(admin_headers())
    headers.update(kwargs.pop("headers", {}) or {})
    resp = http_request(method, url, timeout=90, retries=1, headers=headers, **kwargs)
    data = resp.json()
    if not data.get("success"):
        raise DigestError(f"API {method} {path} 失败: {data.get('message')}")
    return data


def ensure_category(name: str, desc: str = "", sort: int = 99) -> int:
    data = api_request("GET", "/api/categories")
    for cat in data.get("data") or []:
        if cat.get("name") == name:
            return int(cat["id"])
    created = api_request(
        "POST",
        "/api/categories",
        use_admin=True,
        json={
            "name": name,
            "desc": desc or "每日科技、热点榜单、Hacker News 与图集资源简报",
            "sort": sort,
        },
    )
    category = created.get("data") or {}
    if not category.get("id"):
        raise DigestError("创建分类失败")
    logger.info("已创建分类 %s (id=%s)", name, category["id"])
    return int(category["id"])


def list_published_titles() -> list[str]:
    data = api_request("GET", "/api/articles?pageSize=50", use_admin=True)
    return [a.get("title") or "" for a in ((data.get("data") or {}).get("list") or [])]


def already_published(draft: Draft, state: dict[str, Any]) -> bool:
    day = (state.get("days") or {}).get(draft.date_str) or {}
    record = day.get(draft.edition) or {}
    if record.get("published") and record.get("title") == draft.title:
        return True
    try:
        return draft.title in list_published_titles()
    except Exception as exc:  # noqa: BLE001
        logger.warning("查询已发布文章失败，仅依赖本地状态: %s", exc)
        return False


def update_state_after_publish(state: dict[str, Any], draft: Draft, article_id: int) -> None:
    day = state.setdefault("days", {}).setdefault(draft.date_str, {})
    day[draft.edition] = {
        "published": True,
        "article_id": article_id,
        "title": draft.title,
        "published_at": now_cst().isoformat(timespec="seconds"),
    }
    seen = state.setdefault("seen", {})
    for token in draft.tokens:
        if token:
            seen[token] = draft.date_str
    save_state(state, draft.date_str)


def publish_draft(draft: Draft, state: dict[str, Any]) -> int:
    if already_published(draft, state):
        logger.info("版面 %s 今天已发布，跳过：%s", draft.edition, draft.title)
        return -1
    if draft.edition == "tips":
        category_id = ensure_category(
            DIGEST_TIPS_CATEGORY,
            "每天 2–3 个好玩、实用、贴合当下的工具使用小技巧",
            98,
        )
    else:
        category_id = ensure_category(
            DIGEST_CATEGORY,
            "每日科技、热点榜单、Hacker News 与图集资源简报",
            99,
        )
    payload = {
        "title": draft.title,
        "content": draft.content,
        "categoryId": category_id,
        "tags": draft.tags,
        "status": DIGEST_STATUS if DIGEST_STATUS in ("PUBLISHED", "DRAFT") else "PUBLISHED",
    }
    if draft.summary:
        payload["summary"] = draft.summary
    if draft.cover_url:
        payload["coverUrl"] = draft.cover_url
    data = api_request("POST", "/api/articles", use_admin=True, json=payload)
    article = data.get("data") or {}
    article_id = int(article.get("id") or 0)
    if not article_id:
        raise DigestError("发布接口未返回文章 id")
    logger.info("已发布版面 %s：article_id=%s status=%s title=%s", draft.edition, article_id, payload["status"], draft.title)
    update_state_after_publish(state, draft, article_id)
    return article_id


def test_publish(draft: Draft) -> None:
    before = api_request("GET", "/api/articles?pageSize=1", use_admin=True)
    total_before = (before.get("data") or {}).get("total", 0)
    if draft.edition == "tips":
        category_id = ensure_category(
            DIGEST_TIPS_CATEGORY,
            "每天 2–3 个好玩、实用、贴合当下的工具使用小技巧",
            98,
        )
    else:
        category_id = ensure_category(
            DIGEST_CATEGORY,
            "每日科技、热点榜单、Hacker News 与图集资源简报",
            99,
        )
    payload = {
        "title": f"[测试] {draft.title}",
        "content": draft.content,
        "categoryId": category_id,
        "tags": draft.tags,
        "status": "DRAFT",
    }
    if draft.summary:
        payload["summary"] = draft.summary
    if draft.cover_url:
        payload["coverUrl"] = draft.cover_url
    created = api_request("POST", "/api/articles", use_admin=True, json=payload)
    article_id = int((created.get("data") or {}).get("id") or 0)
    if not article_id:
        raise DigestError("测试草稿创建失败：无 id")
    try:
        api_request("DELETE", f"/api/articles/{article_id}", use_admin=True)
    finally:
        after = api_request("GET", "/api/articles?pageSize=1", use_admin=True)
        total_after = (after.get("data") or {}).get("total", 0)
        if total_after != total_before:
            raise DigestError(f"测试草稿删除后文章总数异常：before={total_before} after={total_after}")
    logger.info("发布链路测试通过（临时草稿 id=%s 已删除，文章总数保持 %s）", article_id, total_after)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="每日自动简报发布")
    parser.add_argument("--edition", choices=("morning", "noon", "evening", "tips", "all"), default="all", help="版面")
    parser.add_argument("--dry-run", action="store_true", help="只生成预览与草稿缓存，不发布")
    parser.add_argument("--publish-now", action="store_true", help="立即正式发布（同默认正式运行）")
    parser.add_argument("--test-publish", action="store_true", help="创建临时草稿并删除，验证发布链路")
    parser.add_argument("--force", action="store_true", help="忽略当天草稿缓存与幂等，重新生成")
    parser.add_argument("--date", default=None, help="指定日期 YYYY-MM-DD（默认北京时间今天）")
    return parser.parse_args()


def main() -> int:
    ensure_dirs()
    setup_logging()
    args = parse_args()
    date_str, date_cn, date_compact = parse_date(args.date)
    prompts = load_prompt_sections(PROMPT_PATH)
    editions = list(EDITIONS) if args.edition == "all" else [args.edition]

    lock_path = Path("/tmp/anime-blog-daily-script.lock")
    lock_file = open(lock_path, "w", encoding="utf-8")
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log_info("另一个每日简报任务正在运行，退出")
        return 0

    failures = 0
    state = load_state()
    try:
        for edition in editions:
            try:
                draft = prepare_draft(
                    edition,
                    date_str,
                    date_cn,
                    date_compact,
                    prompts,
                    force=args.force,
                )
                if args.test_publish:
                    test_publish(draft)
                    continue
                if args.dry_run:
                    preview_path = write_preview(draft, date_compact)
                    preview_url = f"{PUBLIC_BASE_URL}/uploads/daily-preview/{preview_path.name}"
                    logger.info("预览已生成 %s -> %s", edition, preview_url)
                    print(f"PREVIEW {edition}: {preview_url}")
                    continue
                if args.publish_now or True:
                    article_id = publish_draft(draft, state)
                    if article_id > 0:
                        print(f"PUBLISHED {edition}: https://sak.bupang.site/article/{article_id}")
                    else:
                        print(f"SKIPPED {edition}: already published today")
            except Exception as exc:  # noqa: BLE001
                failures += 1
                logger.exception("版面 %s 处理失败: %s", edition, exc)
    finally:
        fcntl.flock(lock_file, fcntl.LOCK_UN)
        lock_file.close()
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
