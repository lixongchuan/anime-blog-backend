#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自动扩充「工具小技巧」生活技巧库。

从 scripts/tool-tips-seeds.json 中未使用的官方帮助页种子出发：
抓取官方页面文本 → AI 提取（只允许依据页面）→ AI 事实复核 → 结构与去重校验 →
试渲染 SVG 卡片校验 → 备份后原子追加到 scripts/tool-tips-library.json。

用法：
  python3 scripts/expand-tip-library.py --stats
  python3 scripts/expand-tip-library.py --dry-run --target-life 28 --max-add 3
  python3 scripts/expand-tip-library.py --target-life 28 --max-add 8
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

SCRIPT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = SCRIPT_DIR.parent
LIBRARY_PATH = SCRIPT_DIR / "tool-tips-library.json"
SEEDS_PATH = SCRIPT_DIR / "tool-tips-seeds.json"
PROMPT_PATH = SCRIPT_DIR / "expand-tip-prompt.md"

sys.path.insert(0, str(SCRIPT_DIR))

# 载入每日脚本的通用工具（环境变量、HTTP、AI、禁用词等）
_spec = importlib.util.spec_from_file_location("daily_digest_lib", SCRIPT_DIR / "daily-digest.py")
dd = importlib.util.module_from_spec(_spec)
assert _spec and _spec.loader
sys.modules["daily_digest_lib"] = dd
_spec.loader.exec_module(dd)

from tip_card import render_tip_card  # noqa: E402

DATA_DIR = BACKEND_DIR / "blog-data" / "daily-digest"
CANDIDATE_DIR = DATA_DIR / "tip-candidates"
LOG_PATH = DATA_DIR / "expand.log"
BACKUP_DIR = Path("/root/backups")

ALLOWED_CATEGORIES = {"生活", "安全", "出行", "健康", "隐私", "电脑", "手机"}
ALLOWED_VISUAL_TYPES = {"flow", "phone", "keycaps", "window", "grid"}

logger = logging.getLogger("tips-expand")


def setup_logging() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    if logger.handlers:
        return
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    fh = logging.FileHandler(LOG_PATH, encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    logger.addHandler(fh)
    logger.addHandler(sh)


class _PageTextParser(HTMLParser):
    SKIP_TAGS = {"script", "style", "noscript", "svg", "canvas", "iframe", "template"}
    CHROME_TAGS = {"nav", "header", "footer", "aside"}
    MAIN_TAGS = {"main", "article"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.chrome_depth = 0
        self.main_depth = 0
        self.title_chunks: list[str] = []
        self.all_chunks: list[str] = []
        self.main_chunks: list[str] = []
        self.in_title = False

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        tag = tag.lower()
        if tag in self.SKIP_TAGS:
            self.skip_depth += 1
        if tag in self.CHROME_TAGS:
            self.chrome_depth += 1
        if tag in self.MAIN_TAGS:
            self.main_depth += 1
        if tag == "title":
            self.in_title = True

    def handle_startendtag(self, tag: str, attrs: Any) -> None:
        return

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in self.SKIP_TAGS and self.skip_depth > 0:
            self.skip_depth -= 1
        if tag in self.CHROME_TAGS and self.chrome_depth > 0:
            self.chrome_depth -= 1
        if tag in self.MAIN_TAGS and self.main_depth > 0:
            self.main_depth -= 1
        if tag == "title":
            self.in_title = False

    def handle_data(self, data: str) -> None:
        text = (data or "").strip()
        if not text or self.skip_depth > 0:
            return
        if self.in_title:
            self.title_chunks.append(text)
        if self.chrome_depth > 0:
            return
        self.all_chunks.append(text)
        if self.main_depth > 0:
            self.main_chunks.append(text)


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def extract_page_text(html_text: str) -> tuple[str, str]:
    parser = _PageTextParser()
    try:
        parser.feed(html_text)
    except Exception:
        pass
    title = normalize_ws(" ".join(parser.title_chunks))
    main_text = normalize_ws(" ".join(parser.main_chunks))
    all_text = normalize_ws(" ".join(parser.all_chunks))
    text = main_text if len(main_text) >= 240 else all_text
    # 压缩导航/重复空白
    text = re.sub(r"(登录|注册|搜索|菜单|跳转至主要内容)\s*", " ", text)
    text = normalize_ws(text)
    return title[:160], text[:5200]


def decode_html(resp: Any) -> str:
    content = resp.content or b""
    for enc in ("utf-8", "gb18030"):
        try:
            decoded = content.decode(enc)
            low = decoded[:2000].lower()
            if "<html" in low or "<!doctype" in low or len(decoded) > 200:
                return decoded
        except Exception:
            continue
    return resp.text or ""


def domain_allowed(url: str, allowed_domains: list[str]) -> bool:
    try:
        host = (urlparse(url).hostname or "").lower()
    except Exception:
        return False
    for domain in allowed_domains:
        d = domain.lower().lstrip(".")
        if host == d or host.endswith("." + d):
            return True
    return False


def fetch_source(url: str, allowed_domains: list[str]) -> tuple[str, str, str]:
    resp = dd.http_request(
        "GET",
        url,
        timeout=30,
        retries=1,
        headers={
            "User-Agent": dd.BROWSER_UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        },
    )
    ctype = (resp.headers.get("content-type") or "").lower()
    if "html" not in ctype:
        raise ValueError(f"非 HTML 内容: {ctype}")
    final_url = resp.url or url
    if not domain_allowed(final_url, allowed_domains):
        raise ValueError(f"重定向域名不在白名单: {final_url}")
    html_text = decode_html(resp)
    title, text = extract_page_text(html_text)
    if len(text) < 120:
        raise ValueError(f"页面有效文本过短 ({len(text)} 字符)")
    return final_url, title, text


def load_json_file(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def load_prompt_sections(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    matches = list(re.finditer(r"^## SECTION:\s*([A-Z_]+)\s*$", text, re.M))
    sections: dict[str, str] = {}
    for idx, match in enumerate(matches):
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        sections[match.group(1)] = text[start:end].strip()
    return sections


def parse_json_object(text: str) -> dict[str, Any]:
    cleaned = dd.clean_model_output(text)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("AI 未返回 JSON 对象")
    obj = json.loads(cleaned[start : end + 1])
    if not isinstance(obj, dict):
        raise ValueError("AI 返回不是 JSON 对象")
    return obj


def call_ai_json(system: str, user: str, max_tokens: int = 2600) -> dict[str, Any]:
    started = time.time()
    raw = dd.call_ai(
        [{"role": "system", "content": system}, {"role": "user", "content": user}],
        max_tokens=max_tokens,
    )
    obj = parse_json_object(raw)
    logger.info("AI JSON 完成，耗时 %.1fs", time.time() - started)
    return obj


def validate_candidate(
    cand: dict[str, Any],
    seed: dict[str, Any],
    final_url: str,
    existing_ids: set[str],
    existing_titles: set[str],
    existing_urls: set[str],
) -> list[str]:
    errors: list[str] = []

    def need_str(key: str, min_len: int, max_len: int) -> str:
        value = cand.get(key)
        if not isinstance(value, str):
            errors.append(f"{key} 不是字符串")
            return ""
        value = normalize_ws(value)
        if not (min_len <= len(value) <= max_len):
            errors.append(f"{key} 长度 {len(value)} 不在 {min_len}-{max_len}")
        return value

    cid = need_str("id", 4, 48)
    if cid and not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", cid):
        errors.append("id 必须是小写字母/数字/短横线")
    if cid in existing_ids:
        errors.append(f"id 已存在：{cid}")

    title = need_str("title", 8, 40)
    if title and dd.normalize_title(title) in existing_titles:
        errors.append(f"标题重复：{title}")
    need_str("tool", 1, 40)
    need_str("platforms", 1, 50)
    category = need_str("category", 1, 10)
    if category and category not in ALLOWED_CATEGORIES:
        errors.append(f"category 不在允许值：{category}")
    need_str("scene", 8, 80)
    need_str("tip", 6, 100)
    need_str("source_label", 1, 40)

    source_url = cand.get("source_url")
    if not isinstance(source_url, str) or dd.normalize_url(source_url) != dd.normalize_url(final_url):
        errors.append("source_url 必须是实际抓取的官方 URL")
    if dd.normalize_url(final_url) in existing_urls:
        errors.append(f"来源 URL 已被使用：{final_url}")

    steps = cand.get("steps")
    if not isinstance(steps, list) or not (2 <= len(steps) <= 4):
        errors.append("steps 必须是 2–4 条列表")
    else:
        for i, step in enumerate(steps):
            if not isinstance(step, str) or not (6 <= len(normalize_ws(step)) <= 130):
                errors.append(f"steps[{i}] 长度不合规")

    if cand.get("life") is not True:
        errors.append("life 必须为 true")

    visual = cand.get("visual")
    if not isinstance(visual, dict) or visual.get("type") not in ALLOWED_VISUAL_TYPES:
        errors.append("visual.type 不在允许值")
    else:
        labels = visual.get("labels")
        if not isinstance(labels, list) or not (2 <= len(labels) <= 3):
            errors.append("visual.labels 必须是 2–3 条")
        else:
            for i, label in enumerate(labels):
                if not isinstance(label, str) or not (2 <= len(normalize_ws(label)) <= 18):
                    errors.append(f"visual.labels[{i}] 长度不合规")

    if seed.get("id") and not isinstance(cand.get("seed_id"), str):
        cand["seed_id"] = seed["id"]
    else:
        cand["seed_id"] = cand.get("seed_id") or seed.get("id") or ""

    # 禁用词与营销词
    full_text = json.dumps(cand, ensure_ascii=False)
    for pattern in list(dd.BANNED_PATTERNS) + list(dd.TIP_BANNED_EXTRA):
        m = re.search(pattern, full_text, re.I)
        if m:
            errors.append(f"出现禁用/夸张表达：{m.group(0)}")
            break
    if re.search(r"解读[：:]", full_text):
        errors.append("包含“解读：”段落字眼")

    # 试渲染 SVG 卡片并校验 XML
    if not errors:
        try:
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp) / "candidate.svg"
                render_tip_card(cand, 1, 1, tmp_path)
                ET.parse(tmp_path)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"SVG 卡片试渲染失败：{exc}")
    return errors


def normalize_candidate(cand: dict[str, Any], final_url: str, seed: dict[str, Any]) -> dict[str, Any]:
    out = dict(cand)
    out["id"] = normalize_ws(str(out.get("id") or "")).lower()
    out["title"] = normalize_ws(str(out.get("title") or ""))
    out["tool"] = normalize_ws(str(out.get("tool") or ""))
    out["platforms"] = normalize_ws(str(out.get("platforms") or ""))
    out["category"] = normalize_ws(str(out.get("category") or ""))
    out["scene"] = normalize_ws(str(out.get("scene") or ""))
    out["tip"] = normalize_ws(str(out.get("tip") or ""))
    out["source_label"] = normalize_ws(str(out.get("source_label") or ""))
    out["source_url"] = final_url
    out["steps"] = [normalize_ws(str(s)) for s in (out.get("steps") or []) if str(s).strip()]
    out["life"] = True
    out["seed_id"] = seed.get("id") or ""
    visual = out.get("visual") if isinstance(out.get("visual"), dict) else {}
    out["visual"] = {
        "type": visual.get("type") if visual.get("type") in ALLOWED_VISUAL_TYPES else "flow",
        "labels": [normalize_ws(str(x)) for x in (visual.get("labels") or []) if str(x).strip()][:3],
    }
    return out


def stats(library: list[dict[str, Any]], seeds: list[dict[str, Any]]) -> dict[str, Any]:
    life = [t for t in library if t.get("life")]
    general = [t for t in library if not t.get("life")]
    used_seeds = {t.get("seed_id") for t in library if t.get("seed_id")}
    return {
        "total": len(library),
        "life": len(life),
        "general": len(general),
        "seeds_total": len(seeds),
        "seeds_used": len(used_seeds),
        "seeds_remaining": len([s for s in seeds if s.get("id") not in used_seeds]),
        "repeat_days": dd.TIP_REPEAT_DAYS,
        "repeat_window_life_need": dd.TIP_REPEAT_DAYS * 2,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="自动扩充工具小技巧库")
    parser.add_argument("--target-life", type=int, default=28, help="目标生活技巧总数")
    parser.add_argument("--max-add", type=int, default=8, help="本次最多新增条数")
    parser.add_argument("--max-attempts", type=int, default=18, help="本次最多尝试候选数")
    parser.add_argument("--dry-run", action="store_true", help="只生成候选文件，不写库")
    parser.add_argument("--seed-id", default="", help="只尝试指定种子 id")
    parser.add_argument("--stats", action="store_true", help="只打印库存统计")
    args = parser.parse_args()

    setup_logging()
    try:
        library = load_json_file(LIBRARY_PATH)
        seeds = load_json_file(SEEDS_PATH)
        prompts = load_prompt_sections(PROMPT_PATH)
    except Exception as exc:  # noqa: BLE001
        logger.error("读取库/种子/提示词失败：%s", exc)
        return 1
    if not isinstance(library, list) or not isinstance(seeds, list):
        logger.error("库或种子文件格式错误（应为 JSON 数组）")
        return 1

    info = stats(library, seeds)
    if args.stats:
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0

    life_count = info["life"]
    need = max(0, args.target_life - life_count)
    logger.info("当前生活技巧 %d / 目标 %d，需要补充 %d 条", life_count, args.target_life, need)
    if need == 0:
        logger.info("生活技巧库存已达标，无需扩充")
        return 0

    existing_ids = {str(t.get("id") or "") for t in library}
    existing_titles = {dd.normalize_title(str(t.get("title") or "")) for t in library}
    existing_urls = {dd.normalize_url(str(t.get("source_url") or "")) for t in library if t.get("source_url")}
    used_seed_ids = {str(t.get("seed_id")) for t in library if t.get("seed_id")}

    extract_system = prompts.get("EXTRACT_SYSTEM", "")
    fact_system = prompts.get("FACT_CHECK_SYSTEM", "")
    if not extract_system or not fact_system:
        logger.error("expand-tip-prompt.md 缺少 EXTRACT_SYSTEM 或 FACT_CHECK_SYSTEM")
        return 1

    max_add = max(0, min(args.max_add, need))
    accepted: list[dict[str, Any]] = []
    attempts: list[dict[str, Any]] = []
    attempt_count = 0

    for seed in seeds:
        if len(accepted) >= max_add or attempt_count >= args.max_attempts:
            break
        seed_id = str(seed.get("id") or "")
        if args.seed_id and seed_id != args.seed_id:
            continue
        if seed_id in used_seed_ids:
            continue
        topic = seed.get("topic") or seed_id
        allowed_domains = seed.get("allowed_domains") or []
        source_urls = seed.get("source_urls") or []
        if not allowed_domains or not source_urls:
            logger.warning("种子 %s 缺少 allowed_domains/source_urls，跳过", seed_id)
            continue

        for source_url in source_urls:
            if len(accepted) >= max_add or attempt_count >= args.max_attempts:
                break
            attempt_count += 1
            record: dict[str, Any] = {"seed_id": seed_id, "url": source_url}
            try:
                final_url, page_title, source_text = fetch_source(source_url, allowed_domains)
                logger.info("种子 %s 抓取成功：%s（正文 %d 字符）", seed_id, final_url, len(source_text))
                user_extract = (
                    f"种子主题：{topic}\n"
                    f"参考类别：{seed.get('category')}；参考工具：{seed.get('tool')}；参考平台：{seed.get('platforms')}\n"
                    f"来源标题：{page_title}\n"
                    f"来源 URL：{final_url}\n"
                    "来源正文（只能使用以下信息，不得引入外部记忆）：\n"
                    f"{source_text}"
                )
                raw_cand = call_ai_json(extract_system, user_extract, max_tokens=2400)
                if raw_cand.get("reject"):
                    record["reason"] = f"AI 提取拒绝：{raw_cand.get('reason', '来源不可操作')}"
                    attempts.append(record)
                    logger.warning("种子 %s 跳过：%s", seed_id, record["reason"])
                    continue

                cand = normalize_candidate(raw_cand, final_url, seed)
                pre_errors = validate_candidate(
                    cand, seed, final_url, existing_ids, existing_titles, existing_urls
                )
                if pre_errors:
                    record["reason"] = "结构校验失败：" + "；".join(pre_errors)
                    attempts.append(record)
                    logger.warning("种子 %s 候选未通过结构校验：%s", seed_id, record["reason"])
                    continue

                user_fact = (
                    "来源正文：\n"
                    f"{source_text}\n\n"
                    "候选 JSON：\n"
                    f"{json.dumps(cand, ensure_ascii=False, indent=2)}"
                )
                fact = call_ai_json(fact_system, user_fact, max_tokens=1200)
                supported = fact.get("supported") is True
                if not supported:
                    issues = fact.get("issues") or []
                    record["reason"] = "事实复核未通过：" + "；".join(str(x) for x in issues[:3])
                    attempts.append(record)
                    logger.warning("种子 %s 候选未通过事实复核：%s", seed_id, record["reason"])
                    continue

                record["status"] = "accepted"
                record["id"] = cand["id"]
                record["title"] = cand["title"]
                record["source_url"] = final_url
                attempts.append(record)
                accepted.append(cand)
                existing_ids.add(cand["id"])
                existing_titles.add(dd.normalize_title(cand["title"]))
                existing_urls.add(dd.normalize_url(final_url))
                used_seed_ids.add(seed_id)
                logger.info("新增候选通过：%s｜%s｜%s", cand["id"], cand["title"], final_url)
                break
            except Exception as exc:  # noqa: BLE001
                record["reason"] = f"抓取/生成失败：{exc}"
                attempts.append(record)
                logger.warning("种子 %s 来源 %s 失败：%s", seed_id, source_url, exc)

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "target_life": args.target_life,
        "before_life": life_count,
        "accepted": accepted,
        "attempts": attempts,
    }

    if args.dry_run:
        CANDIDATE_DIR.mkdir(parents=True, exist_ok=True)
        out_path = CANDIDATE_DIR / f"expand-{stamp}-dryrun.json"
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.info("dry-run 完成：通过 %d 条，尝试 %d 次，报告 %s", len(accepted), attempt_count, out_path)
        print(json.dumps({"accepted": len(accepted), "attempted": attempt_count, "report": str(out_path)}, ensure_ascii=False))
        return 0 if accepted else 1

    if not accepted:
        CANDIDATE_DIR.mkdir(parents=True, exist_ok=True)
        out_path = CANDIDATE_DIR / f"expand-{stamp}-failed.json"
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.error("本次没有通过校验的新技巧，技巧库保持不变；尝试记录：%s", out_path)
        return 1

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    backup_path = BACKUP_DIR / f"tool-tips-library-{stamp}.json"
    shutil.copy2(LIBRARY_PATH, backup_path)

    new_library = list(library)
    for cand in accepted:
        entry = dict(cand)
        entry["added_at"] = datetime.now().strftime("%Y-%m-%d")
        new_library.append(entry)

    tmp_path = LIBRARY_PATH.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(new_library, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_path, LIBRARY_PATH)

    CANDIDATE_DIR.mkdir(parents=True, exist_ok=True)
    (CANDIDATE_DIR / f"expand-{stamp}-applied.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    after = stats(new_library, seeds)
    logger.info(
        "扩充完成：新增 %d 条，生活技巧 %d -> %d；备份 %s",
        len(accepted),
        life_count,
        after["life"],
        backup_path,
    )
    print(json.dumps({"added": len(accepted), "life": after["life"], "backup": str(backup_path)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
