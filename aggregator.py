import asyncio
import datetime
import email.utils
import html
import json
import logging
import os
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Tuple
from aiohttp import ClientSession

SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_SERVICE_KEY = os.getenv("SUPABASE_SERVICE_KEY", "").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-helium").strip()
GEMINI_FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.8-flash").strip()
GEMINI_AGGREGATOR_MODEL = os.getenv("GEMINI_AGGREGATOR_MODEL", "gemini-3.5-flash-lite").strip()
GEMINI_AGGREGATOR_FALLBACK = os.getenv("GEMINI_AGGREGATOR_FALLBACK", "gemini-3.1-flash-lite").strip()

REGIONAL_TOPICS = {"local_clubs", "deals", "deals_urgent"}
VALID_REGION_CODES = {"sochi_abhazia", "msk", "spb", "krasnodar", "other", "all"}
VALID_WEATHER_CITIES = {"gagra", "sukhum", "adler", "sochi", "krasnaya_polyana", "msk", "spb", "krasnodar"}

# Стартовая база проверенных RSS-первоисточников (СМИ + YouTube RSS)
DEFAULT_RSS_SOURCES: List[Tuple[str, str, str]] = [
    ("https://www.cyclingnews.com/feeds/all", "road", "all"),
    ("https://www.cyclingweekly.com/feeds/all", "road", "all"),
    ("https://gravelcyclist.com/feed/", "gravel", "all"),
    ("https://www.bikeradar.com/feed", "tech", "road"),
    ("https://bikerumor.com/feed/", "tech", "gravel"),
    ("https://www.youtube.com/feeds/videos.xml?channel_id=UC710HJmp-YgGlgfBnIjVUCA", "tech", "road"),
]
MSK_TZ = datetime.timezone(datetime.timedelta(hours=3))


def _today_msk_str() -> str:
    return datetime.datetime.now(MSK_TZ).strftime("%d.%m.%Y")

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
)

TOPIC_PROMPTS: Dict[str, str] = {
    "road": (
        "Рубрика: Веломир (Шоссе). Старайся собрать 4-5 значимых новостей шоссейного велоспорта (если постов достаточно): "
        "гонки, трансферы, результаты, календарь, решения UCI, про-команды. "
        "СТРОГО отбрасывай любые акции, скидки, распродажи, промокоды, коммерческие предложения магазинов (им место ТОЛЬКО в deals / deals_urgent), "
        "анонсы кемпов и базовые советы по обслуживанию/ремкомплектам."
    ),
    "gravel": (
        "Рубрика: Веломир (Гравел). Старайся собрать 3-5 главных новостей гравийного велоспорта и байкпакинга (если постов достаточно): "
        "гонки, маршруты, новинки, экспедиции. "
        "СТРОГО отбрасывай любые акции, скидки, распродажи, промокоды, коммерческие предложения магазинов (им место ТОЛЬКО в deals / deals_urgent), "
        "анонсы кемпов и базовые советы по ремонту/ремкомплектам."
    ),
    "local_clubs": (
        "Рубрика: Клубы региона и живые события на ближайшие дни/выходные. "
        "ЖЁСТКИЙ ГОРИЗОНТ ДАЙДЖЕСТА — ТОЛЬКО события в пределах ближайших 14 дней от сегодняшней даты (ближайшие дни и 1–2 уикенда): "
        "живые выезды, коферайды, тренировки и локальные старты. "
        "СТРОГО НЕ ВКЛЮЧАЙ в дайджест local_clubs дальние гонки через месяцы/на следующий год (их сохраняй ТОЛЬКО в массив events для календаря гонок!), "
        "любые сторонние коммерческие кэмпы (Хайнань, Турция и др., кроме кэмпов Abhaz Band), а также товары, мерч, крепления и продажи. "
        "ОБЯЗАТЕЛЬНО начинай каждый пункт с тега профиля в квадратных скобках: [Шоссе], [Гравел], [МТБ] "
        "или [Все] (если подходит всем). Пример: [Шоссе] Выезд на Рицу: старт в 08:00... "
        "Сохраняй даты, локацию, дистанцию/набор (если указаны) и ссылку на оригинальный пост."
    ),
    "online": (
        "Рубрика: Станок и Онлайн (виртуальные заезды). Отбери анонсы онлайн-гонок, лиг, групповых заездов "
        "и совместных тренировок на велостанках (WattAttack, Zwift, Rouvy, MyWhoosh и др.). "
        "Для каждого события обязательно указывай: платформу, дату и время старта по МСК, формат/категории (Вт/кг, если есть) "
        "и прямую ссылку на оригинальный пост. Отбрасывай сухие багфиксы софта (им место в tech) и прошедшие результаты, "
        "если в них нет анонса следующего этапа."
    ),
    "nutrition": (
        "Рубрика: Питание и восстановление. Отбери практическую пользу для велосипедистов: "
        "1) протоколы углеводов в час (60/90/120 г), гидратация, электролиты, тренировка ЖКТ, восстановление; "
        "2) живые отзывы, полевые тесты и впечатления райдеров/бегунов о спортивном питании и гелях "
        "(особенно посты с #отзыв, #углеблогер и разборы удобства упаковки, вкуса, консистенции, работы на дистанции). "
        "Если это отзыв — коротко и честно резюмируй главный практический вывод (что удобно, на какую дистанцию хватило, нюансы) "
        "и обязательно добавь ссылку на оригинальный пост."
    ),
    "tech": (
        "Рубрика: Железо, тесты и подбор. Отбери 1-5 интересных постов про велосипеды, рамы, группсеты "
        "(Di2, AXS, механика), апгрейд-киты, колёса, покрышки, тесты, обзоры и интересные лоты/сборки. "
        "СТИЛЬ ПОДАЧИ ДЛЯ ВЕЛОСИПЕДОВ И ЛОТОВ (особенно из LifeRideLife): пиши мягко, живо и нативно — "
        "как опытный веломеханик или одноклубник советует хороший вариант, а НЕ как сухой прайс-лист. "
        "Обыгрывай класс байка (горный универсал, быстрый аэрошоссейник, комфортный эндуранс, гравел), "
        "кому и под какой стиль катания/рост он идеально зайдёт (например: «На рост 180–185 — лёгкий горняк...», "
        "«Для тех, кто ищет чистый аэро на электронике...», «Отличный вход в беспроводную 105 Di2 до 200к...»). "
        "СТРОГО ИЗБЕГАЙ канцеляризмов вроде «цена составляет», «стоимость равна», «оснащён групсет», «ознакомиться можно по ссылке». "
        "Вплетай цену и ключевую навеску естественно в 1–2 коротких предложения и в конце аккуратно давай ссылку на пост."
    ),
    "photo": (
        "Рубрика: Фото и эстетика. Отбери 1-4 самых атмосферных фото-поста с живыми кадрами веловыездов, "
        "гор, дорог и эстетики велоспорта. СТРОГО отбрасывай скриншоты, мемы, инфографику и рекламные карточки товаров. "
        "Для каждого коротко опиши кадр/локацию и обязательно вставь прямую ссылку на оригинальный пост."
    ),
    "deals": (
        "Рубрика: Акции и скидки. Отбери реальные скидки, промокоды, распродажи, выгодные предложения "
        "на велосипеды, компоненты, экипировку, питание, ТО и слоты. Указывай суть выгоды, цену/промокод и ссылку."
    ),
}


def _sb_headers() -> Dict[str, str]:
    return {
        "apikey": SUPABASE_SERVICE_KEY,
        "Authorization": f"Bearer {SUPABASE_SERVICE_KEY}",
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates,return=representation",
    }


def normalize_channel(raw: str) -> str:
    s = (raw or "").strip()
    s = re.sub(r"^https?://(t\.me|telegram\.me)/(s/)?", "", s, flags=re.IGNORECASE)
    s = s.lstrip("@").split("/")[0].split("?")[0].strip().lower()
    return s


# ==================== SUPABASE: SOURCES & DRAFTS ====================
async def sb_list_sources(session: ClientSession, active_only: bool = True) -> List[dict]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return []
    url = f"{SUPABASE_URL}/rest/v1/sources?order=topic.asc,region.asc,id.asc"
    if active_only:
        url += "&is_active=eq.true"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data if isinstance(data, list) else []
    except Exception as exc:
        logging.warning(f"sb_list_sources error: {exc}")
    return []


def format_source_label(channel_username: str, source_type: str = "channel") -> str:
    raw = (channel_username or "").strip()
    if source_type in ("rss", "ical") or raw.startswith(("http://", "https://")):
        parsed = urllib.parse.urlparse(raw)
        host = (parsed.netloc or "").replace("www.", "")
        if "youtube.com" in host:
            return "YouTube RSS"
        if source_type == "ical":
            return f"{host or raw[:32]} (iCal)"
        return host or raw[:40]
    return f"@{raw}"


async def sb_add_source(
    session: ClientSession,
    channel_username: str,
    topic: str,
    region: str = "all",
    source_type: str = "channel",
) -> Tuple[bool, str]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False, "Не заданы SUPABASE_URL или SUPABASE_SERVICE_KEY."
    st = source_type if source_type in ("channel", "chat", "rss", "ical") else "channel"
    if st in ("rss", "ical"):
        ch = (channel_username or "").strip()
        if not ch.startswith(("http://", "https://")) or len(ch) > 250:
            return False, f"Некорректный URL: {channel_username}"
    else:
        ch = normalize_channel(channel_username)
        if not ch or not re.match(r"^[a-z0-9_]{3,64}$", ch):
            return False, f"Некорректное имя канала: {channel_username}"
    url = f"{SUPABASE_URL}/rest/v1/sources?on_conflict=channel_username"
    payload = {
        "channel_username": ch,
        "topic": topic,
        "region": region or "all",
        "source_type": st,
        "is_active": True,
    }
    try:
        async with session.post(url, headers=_sb_headers(), json=payload, timeout=15) as resp:
            if resp.status in (200, 201):
                return True, ch
            txt = await resp.text()
            return False, f"Supabase {resp.status}: {txt[:200]}"
    except Exception as exc:
        return False, str(exc)


async def sb_reset_all_cursors(session: ClientSession) -> Tuple[bool, str]:
    """Сбрасывает last_post_id = 0 для всех активных источников (для полного репарсинга)."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False, "Не заданы SUPABASE_URL или SUPABASE_SERVICE_KEY."
    url = f"{SUPABASE_URL}/rest/v1/sources?is_active=eq.true"
    try:
        async with session.patch(url, headers=_sb_headers(), json={"last_post_id": 0, "topic_cursors": {}}, timeout=15) as resp:
            if resp.status in (200, 204):
                return True, "OK"
            txt = await resp.text()
            return False, f"Supabase {resp.status}: {txt[:200]}"
    except Exception as exc:
        return False, str(exc)


async def sb_reset_source_cursor(session: ClientSession, channel_username: str) -> Tuple[bool, str]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False, "Не заданы SUPABASE_URL или SUPABASE_SERVICE_KEY."
    ch = normalize_channel(channel_username)
    url = f"{SUPABASE_URL}/rest/v1/sources?channel_username=eq.{urllib.parse.quote(ch)}"
    try:
        async with session.patch(url, headers=_sb_headers(), json={"last_post_id": 0}, timeout=15) as resp:
            if resp.status in (200, 204):
                return True, ch
            txt = await resp.text()
            return False, f"Supabase {resp.status}: {txt[:200]}"
    except Exception as exc:
        return False, str(exc)


async def sb_set_source_brief(
    session: ClientSession,
    channel_username: str,
    brief_text: str,
) -> Tuple[bool, str]:
    """Сохраняет или очищает персональный партнёрский бриф (custom_prompt) для источника."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False, "Не заданы SUPABASE_URL или SUPABASE_SERVICE_KEY."
    raw = (channel_username or "").strip()
    ch = raw if raw.startswith(("http://", "https://")) else normalize_channel(raw)
    if not ch:
        return False, "Некорректное имя источника."
    clean_brief = "" if (brief_text or "").strip().lower() in ("clear", "off", "удалить", "-") else (brief_text or "").strip()[:1000]
    url = f"{SUPABASE_URL}/rest/v1/sources?channel_username=eq.{urllib.parse.quote(ch)}"
    try:
        async with session.patch(url, headers=_sb_headers(), json={"custom_prompt": clean_brief}, timeout=15) as resp:
            if resp.status == 200:
                try:
                    data = await resp.json()
                except Exception:
                    data = None
                if isinstance(data, list) and len(data) == 0:
                    disp = ch if ch.startswith(("http://", "https://")) else f"@{ch}"
                    return False, f"Источник {disp} не найден в таблице sources. Сначала добавь его через /add_source."
                return True, ch
            if resp.status == 204:
                return True, ch
            txt = await resp.text()
            return False, f"Supabase {resp.status}: {txt[:200]}"
    except Exception as exc:
        return False, str(exc)


async def sb_delete_source_by_id(session: ClientSession, source_id: int) -> Tuple[bool, str]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False, "Не заданы SUPABASE_URL или SUPABASE_SERVICE_KEY."
    url = f"{SUPABASE_URL}/rest/v1/sources?id=eq.{int(source_id)}"
    try:
        async with session.delete(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status in (200, 204):
                return True, str(source_id)
            txt = await resp.text()
            return False, f"Supabase {resp.status}: {txt[:200]}"
    except Exception as exc:
        return False, str(exc)


async def sb_seed_default_rss(session: ClientSession) -> Tuple[int, List[str]]:
    added = 0
    errors: List[str] = []
    for rss_url, topic, region in DEFAULT_RSS_SOURCES:
        ok, msg = await sb_add_source(session, rss_url, topic, region, source_type="rss")
        if ok:
            added += 1
        else:
            errors.append(f"{rss_url}: {msg}")
    return added, errors


async def sb_delete_source(session: ClientSession, channel_username: str) -> Tuple[bool, str]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False, "Не заданы SUPABASE_URL или SUPABASE_SERVICE_KEY."
    ch = normalize_channel(channel_username)
    url = f"{SUPABASE_URL}/rest/v1/sources?channel_username=eq.{urllib.parse.quote(ch)}"
    try:
        async with session.delete(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status in (200, 204):
                return True, ch
            txt = await resp.text()
            return False, f"Supabase {resp.status}: {txt[:200]}"
    except Exception as exc:
        return False, str(exc)


async def sb_update_source_last_post(session: ClientSession, source_id: int, last_post_id: int) -> bool:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False
    url = f"{SUPABASE_URL}/rest/v1/sources?id=eq.{int(source_id)}"
    try:
        async with session.patch(
            url,
            headers=_sb_headers(),
            json={"last_post_id": int(last_post_id)},
            timeout=15,
        ) as resp:
            return resp.status in (200, 204)
    except Exception as exc:
        logging.warning(f"sb_update_source_last_post error: {exc}")
        return False


COLLECT_LOCK = asyncio.Lock()
EVENT_RELEVANT_TOPICS = {"local_clubs", "online", "road", "gravel"}


def is_collect_running() -> bool:
    return COLLECT_LOCK.locked()


def _parse_topic_cursors(raw_cursors: Any) -> Dict[str, int]:
    if isinstance(raw_cursors, dict):
        out: Dict[str, int] = {}
        for k, v in raw_cursors.items():
            try:
                out[str(k).strip().lower()] = int(v)
            except (TypeError, ValueError):
                pass
        return out
    if isinstance(raw_cursors, str):
        try:
            parsed = json.loads(raw_cursors)
            if isinstance(parsed, dict):
                return _parse_topic_cursors(parsed)
        except Exception:
            pass
    return {}


async def sb_update_source_topic_cursor(
    session: ClientSession,
    source_id: int,
    topic_key: str,
    post_id: int,
    existing_cursors: Optional[Dict[str, int]] = None,
) -> bool:
    """Обновляет отдельный курсор topic_cursors[topic_key] у auto-источника, не сдвигая общий last_post_id."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False
    merged = dict(existing_cursors or {})
    t_key = str(topic_key or "").strip().lower()
    if not t_key:
        return False
    merged[t_key] = max(int(merged.get(t_key, 0)), int(post_id))
    url = f"{SUPABASE_URL}/rest/v1/sources?id=eq.{int(source_id)}"
    try:
        async with session.patch(
            url,
            headers=_sb_headers(),
            json={"topic_cursors": merged},
            timeout=15,
        ) as resp:
            return resp.status in (200, 204)
    except Exception as exc:
        logging.warning(f"sb_update_source_topic_cursor error: {exc}")
        return False


def _source_matches_topic_filter(src: dict, topic_filter: str) -> bool:
    """Проверяет, относится ли профильный источник (не auto) к выбранному фильтру рубрики."""
    st = (src.get("topic") or "").strip().lower()
    sr = (src.get("region") or "all").strip().lower()
    tf = (topic_filter or "").strip().lower()
    if tf == "tech_road":
        return st == "tech" and sr in ("road", "all")
    if tf == "tech_gravel":
        return st == "tech" and sr in ("gravel", "all")
    return st == tf


async def sb_reset_topic_cursors(session: ClientSession, topic_filter: str) -> Tuple[bool, int]:
    """Сбрасывает курсоры только для выбранной темы (last_post_id у профильных и topic_cursors[tf] у auto)."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False, 0
    tf = (topic_filter or "").strip().lower()
    sources = await sb_list_sources(session, active_only=True)
    reset_cnt = 0
    for src in sources:
        sid = int(src["id"])
        st = (src.get("topic") or "").strip().lower()
        if st == "auto":
            cur_map = _parse_topic_cursors(src.get("topic_cursors"))
            if tf in cur_map and cur_map[tf] != 0:
                cur_map[tf] = 0
                url = f"{SUPABASE_URL}/rest/v1/sources?id=eq.{sid}"
                try:
                    async with session.patch(url, headers=_sb_headers(), json={"topic_cursors": cur_map}, timeout=15) as resp:
                        if resp.status in (200, 204):
                            reset_cnt += 1
                except Exception:
                    pass
        elif _source_matches_topic_filter(src, tf):
            ok = await sb_update_source_last_post(session, sid, 0)
            if ok:
                reset_cnt += 1
    return True, reset_cnt


async def sb_save_draft(
    session: ClientSession,
    topic: str,
    region: str,
    content: str,
) -> Optional[dict]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return None
    url = f"{SUPABASE_URL}/rest/v1/digest_drafts"
    payload = {
        "topic": topic,
        "region": region or "all",
        "content": content,
        "status": "pending",
    }
    try:
        async with session.post(url, headers=_sb_headers(), json=payload, timeout=15) as resp:
            if resp.status in (200, 201):
                data = await resp.json()
                return data[0] if isinstance(data, list) and data else None
    except Exception as exc:
        logging.warning(f"sb_save_draft error: {exc}")
    return None


async def sb_find_pending_draft(
    session: ClientSession,
    topic: str,
    region: str,
) -> Optional[dict]:
    """Ищет открытый (pending) черновик-копилку для пары (topic, region)."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return None
    eff_reg = region or "all"
    url = (
        f"{SUPABASE_URL}/rest/v1/digest_drafts"
        f"?topic=eq.{urllib.parse.quote(topic)}"
        f"&region=eq.{urllib.parse.quote(eff_reg)}"
        f"&status=eq.pending&order=id.desc&limit=1"
    )
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data[0] if isinstance(data, list) and data else None
    except Exception as exc:
        logging.warning(f"sb_find_pending_draft error: {exc}")
    return None


async def sb_get_draft(session: ClientSession, draft_id: int) -> Optional[dict]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return None
    url = f"{SUPABASE_URL}/rest/v1/digest_drafts?id=eq.{int(draft_id)}&limit=1"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data[0] if isinstance(data, list) and data else None
    except Exception as exc:
        logging.warning(f"sb_get_draft error: {exc}")
    return None


async def sb_update_draft_status(session: ClientSession, draft_id: int, status: str) -> bool:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False
    url = f"{SUPABASE_URL}/rest/v1/digest_drafts?id=eq.{int(draft_id)}"
    try:
        async with session.patch(url, headers=_sb_headers(), json={"status": status}, timeout=15) as resp:
            return resp.status in (200, 204)
    except Exception as exc:
        logging.warning(f"sb_update_draft_status error: {exc}")
        return False


async def sb_update_draft_content(session: ClientSession, draft_id: int, content: str) -> bool:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False
    url = f"{SUPABASE_URL}/rest/v1/digest_drafts?id=eq.{int(draft_id)}"
    try:
        async with session.patch(url, headers=_sb_headers(), json={"content": content}, timeout=15) as resp:
            return resp.status in (200, 204)
    except Exception as exc:
        logging.warning(f"sb_update_draft_content error: {exc}")
        return False


async def sb_list_pending_drafts(session: ClientSession, limit: int = 15) -> List[dict]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return []
    url = f"{SUPABASE_URL}/rest/v1/digest_drafts?status=eq.pending&order=id.desc&limit={int(limit)}"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data if isinstance(data, list) else []
    except Exception as exc:
        logging.warning(f"sb_list_pending_drafts error: {exc}")
    return []


async def sb_reject_all_pending_drafts(session: ClientSession) -> bool:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False
    url = f"{SUPABASE_URL}/rest/v1/digest_drafts?status=eq.pending"
    try:
        async with session.patch(url, headers=_sb_headers(), json={"status": "rejected"}, timeout=15) as resp:
            return resp.status in (200, 204)
    except Exception as exc:
        logging.warning(f"sb_reject_all_pending_drafts error: {exc}")
        return False


# ==================== ПАРТНЁРСКИЕ ЧАТЫ (ТИХИЙ БУФЕР) ====================
async def sb_list_partner_chats(session: ClientSession) -> Tuple[set, set]:
    """Возвращает (множество username в нижнем регистре, множество chat_id) для всех источников с source_type='chat'."""
    sources = await sb_list_sources(session, active_only=True)
    usernames = set()
    chat_ids = set()
    for s in sources:
        if s.get("source_type") == "chat":
            u = normalize_channel(s.get("channel_username") or "")
            if u:
                usernames.add(u)
            cid = s.get("chat_id")
            if cid:
                try:
                    chat_ids.add(int(cid))
                except (TypeError, ValueError):
                    pass
    return usernames, chat_ids


async def sb_save_chat_post(
    session: ClientSession,
    chat_username: str,
    chat_id: int,
    message_id: int,
    author_name: str,
    text: str,
    has_photo: bool = False,
) -> bool:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False
    ch = normalize_channel(chat_username)
    if not ch:
        return False
    url = f"{SUPABASE_URL}/rest/v1/chat_posts?on_conflict=chat_username,message_id"
    payload = {
        "chat_username": ch,
        "chat_id": int(chat_id),
        "message_id": int(message_id),
        "author_name": (author_name or "")[:120],
        "text": (text or "")[:1800],
        "has_photo": bool(has_photo),
    }
    try:
        async with session.post(url, headers=_sb_headers(), json=payload, timeout=15) as resp:
            return resp.status in (200, 201)
    except Exception as exc:
        logging.warning(f"sb_save_chat_post error: {exc}")
        return False


async def sb_fetch_chat_posts(
    session: ClientSession,
    channel_username: str,
    last_post_id: int,
) -> Tuple[List[dict], int, Optional[str]]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return [], last_post_id, "Не заданы SUPABASE_URL или SUPABASE_SERVICE_KEY."
    ch = normalize_channel(channel_username)
    url = (
        f"{SUPABASE_URL}/rest/v1/chat_posts"
        f"?chat_username=eq.{urllib.parse.quote(ch)}"
        f"&message_id=gt.{int(last_post_id)}"
        f"&order=message_id.asc&limit=30"
    )
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status != 200:
                txt = await resp.text()
                return [], last_post_id, f"chat_posts HTTP {resp.status} для @{ch}: {txt[:120]}"
            rows = await resp.json()
            if not isinstance(rows, list) or not rows:
                return [], last_post_id, None
            posts: List[dict] = []
            max_id = last_post_id
            for r in rows:
                mid = int(r.get("message_id") or 0)
                if mid > max_id:
                    max_id = mid
                posts.append({
                    "channel": ch,
                    "post_id": mid,
                    "url": f"https://t.me/{ch}/{mid}",
                    "text": (r.get("text") or "")[:1200],
                    "has_photo": bool(r.get("has_photo")),
                })
            return posts, max_id, None
    except Exception as exc:
        return [], last_post_id, f"Ошибка чтения chat_posts @{ch}: {exc}"


# ==================== ПАРСЕР ПУБЛИЧНЫХ КАНАЛОВ (t.me/s/...) ====================
def _strip_html(raw_html: str) -> str:
    txt = re.sub(r"<br\s*/?>", "\n", raw_html, flags=re.IGNORECASE)
    txt = re.sub(r"</p\s*>", "\n", txt, flags=re.IGNORECASE)
    txt = re.sub(r"<[^>]+>", "", txt)
    txt = html.unescape(txt)
    txt = re.sub(r"[ \t]+", " ", txt)
    txt = re.sub(r"\n{3,}", "\n\n", txt)
    return txt.strip()


def parse_tme_html(page_html: str, channel_username: str, last_post_id: int, topic: str) -> Tuple[List[dict], int]:
    """Извлекает новые посты из HTML-страницы t.me/s/<channel>."""
    ch = normalize_channel(channel_username)
    pattern = re.compile(
        rf'data-post="{re.escape(ch)}/(\d+)"',
        flags=re.IGNORECASE,
    )
    matches = list(pattern.finditer(page_html))
    if not matches:
        return [], last_post_id

    all_posts: List[dict] = []
    max_id = last_post_id

    for idx, m in enumerate(matches):
        post_id = int(m.group(1))
        if post_id > max_id:
            max_id = post_id
        if post_id <= last_post_id:
            continue

        start = m.start()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(page_html)
        block = page_html[start:end]

        text_m = re.search(
            r'<div[^>]*class="[^"]*tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>',
            block,
            flags=re.DOTALL | re.IGNORECASE,
        )
        clean_text = _strip_html(text_m.group(1)) if text_m else ""
        has_photo = "tgme_widget_message_photo_wrap" in block

        if topic == "photo":
            if not has_photo and len(clean_text) < 20:
                continue
        else:
            if len(clean_text) < 25:
                continue

        all_posts.append({
            "channel": ch,
            "post_id": post_id,
            "url": f"https://t.me/{ch}/{post_id}",
            "text": clean_text[:1200],
            "has_photo": has_photo,
        })

    # Для свежедобавленного канала (last_post_id == 0) берём максимум 5 последних постов
    if last_post_id == 0 and len(all_posts) > 5:
        all_posts = all_posts[-5:]

    return all_posts, max_id


async def fetch_channel_posts(
    session: ClientSession,
    channel_username: str,
    last_post_id: int,
    topic: str,
) -> Tuple[List[dict], int, Optional[str]]:
    ch = normalize_channel(channel_username)
    url = f"https://t.me/s/{ch}"
    try:
        async with session.get(url, headers={"User-Agent": USER_AGENT}, timeout=15) as resp:
            if resp.status != 200:
                return [], last_post_id, f"HTTP {resp.status} для @{ch}"
            body = await resp.text()
            if "tgme_widget_message" not in body:
                return [], last_post_id, f"@{ch} не открыт для веб-просмотра (приватный или пустой)"
            posts, max_id = parse_tme_html(body, ch, last_post_id, topic)
            return posts, max_id, None
    except Exception as exc:
        return [], last_post_id, f"Ошибка чтения @{ch}: {exc}"


# ==================== ПАРСЕР RSS / ATOM ЛЕНТ (СМИ И YOUTUBE) ====================
def _parse_rss_date_ts(raw_date: str) -> int:
    s = (raw_date or "").strip()
    if not s:
        return 0
    try:
        dt = email.utils.parsedate_to_datetime(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return int(dt.timestamp())
    except Exception:
        pass
    try:
        dt = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return int(dt.timestamp())
    except Exception:
        return 0


def parse_rss_xml(
    xml_text: str,
    feed_url: str,
    last_ts: int,
    topic: str,
) -> Tuple[List[dict], int]:
    """Парсит RSS 2.0 и Atom (включая YouTube RSS). Возвращает (posts, max_ts)."""
    try:
        root = ET.fromstring(xml_text.strip())
    except Exception as exc:
        logging.warning(f"parse_rss_xml error ({feed_url}): {exc}")
        return [], last_ts

    def _local_tag(el: ET.Element) -> str:
        return el.tag.split("}", 1)[-1].lower() if "}" in el.tag else el.tag.lower()

    def _child_text(parent: ET.Element, names: Tuple[str, ...]) -> str:
        for ch in parent:
            if _local_tag(ch) in names and ch.text:
                return ch.text.strip()
        return ""

    now_ts = int(datetime.datetime.now(datetime.timezone.utc).timestamp())
    max_age_sec = 7 * 86400 if topic in ("tech", "gravel", "auto") else 4 * 86400
    min_allowed_ts = now_ts - max_age_sec

    items = [el for el in root.iter() if _local_tag(el) in ("item", "entry")]
    host_label = format_source_label(feed_url, "rss")

    posts: List[dict] = []
    max_ts = last_ts

    for item in items:
        title = _strip_html(_child_text(item, ("title",)))
        raw_desc = _child_text(item, ("description", "summary", "content"))
        if not raw_desc:
            # YouTube Atom RSS хранит описание ролика внутри <media:group><media:description>
            for sub in item.iter():
                if sub is not item and _local_tag(sub) in ("description", "summary", "content") and sub.text:
                    raw_desc = sub.text.strip()
                    break
        desc = _strip_html(raw_desc)
        link = _child_text(item, ("link",))
        if not link:
            for ch in item:
                if _local_tag(ch) == "link" and ch.attrib.get("href"):
                    link = ch.attrib["href"].strip()
                    break

        pub_raw = _child_text(item, ("pubdate", "published", "updated", "date"))
        ts = _parse_rss_date_ts(pub_raw)
        if ts <= 0:
            ts = now_ts

        if ts > max_ts:
            max_ts = ts
        if ts <= last_ts or ts < min_allowed_ts:
            continue
        if not title:
            continue

        body_text = f"{title}\n{desc[:700]}".strip() if desc else title
        posts.append({
            "channel": host_label,
            "post_id": ts,
            "url": link or feed_url,
            "text": body_text[:1200],
            "has_photo": False,
        })

    # Сортируем от старых к новым; для свежего фида (last_ts == 0) берём максимум 5 последних
    posts.sort(key=lambda x: x["post_id"])
    if last_ts == 0 and len(posts) > 5:
        posts = posts[-5:]
    elif len(posts) > 12:
        posts = posts[-12:]

    return posts, max_ts


async def fetch_rss_posts(
    session: ClientSession,
    feed_url: str,
    last_ts: int,
    topic: str,
) -> Tuple[List[dict], int, Optional[str]]:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
    }
    label = format_source_label(feed_url, "rss")
    last_err = ""
    for attempt in range(2):
        req_headers = headers if attempt == 0 else {"User-Agent": USER_AGENT, "Accept": "*/*"}
        try:
            async with session.get(feed_url, headers=req_headers, timeout=25) as resp:
                if resp.status == 406 and attempt == 0:
                    await asyncio.sleep(0.5)
                    continue
                if resp.status in (429, 502, 503, 504) and attempt == 0:
                    await asyncio.sleep(2.0)
                    continue
                if resp.status != 200:
                    return [], last_ts, f"RSS HTTP {resp.status} для {label}"
                xml_body = await resp.text()
                posts, max_ts = parse_rss_xml(xml_body, feed_url, last_ts, topic)
                return posts, max_ts, None
        except Exception as exc:
            err_detail = str(exc).strip() or type(exc).__name__
            last_err = f"Ошибка чтения RSS {label}: {err_detail}"
            if attempt == 0:
                await asyncio.sleep(1.5)
    return [], last_ts, last_err




# ==================== ПАРСЕР ICAL (.ICS) КАЛЕНДАРЕЙ ГОНОК ====================
_ICAL_RU_MONTHS = [
    "", "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
]


def _ical_unescape(val: str) -> str:
    s = (val or "").replace("\\n", "\n").replace("\\N", "\n")
    s = s.replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")
    return re.sub(r"\n{3,}", "\n\n", s).strip()


def _infer_ical_discipline(text_low: str) -> str:
    if any(w in text_low for w in ("гравел", "гревел", "гравий", "gravel", "grvl", "cx", "циклокросс", "велокросс", "офф-роуд", "off-road", "байкпакинг", "бревет")):
        return "gravel"
    if any(w in text_low for w in ("мтб", "mtb", "кантри", "xc", "xco", "xcm", "трейл", "эндуро")):
        return "mtb"
    if any(w in text_low for w in ("шоссе", "road", "трек", "track", "gran fondo", "гран фондо", "критериум", "разделк", "tt", "группов")):
        return "road"
    return "all"


def _infer_ical_region(text_low: str, fallback: str = "other") -> str:
    if any(w in text_low for w in ("абхаз", "гагр", "сухум", "сочи", "адлер", "сириус", "поляна")):
        return "sochi_abhazia"
    if any(w in text_low for w in ("москв", "мск", "подмосков", "крылатск", "дмитров", "серпухов", "коломн", "волоколамск", "тул", "твер", "ярославл", "калуг")):
        return "msk"
    if any(w in text_low for w in ("петербург", "спб", "питер", "ленобл", "выборг", "новгород", "великий новгород", "псков", "карели", "калининград")):
        return "spb"
    if any(w in text_low for w in ("краснодар", "геленджик", "новоросс", "анап", "горячий ключ", "адыге", "ростов", "ставропол", "пятигорск", "кисловодск")):
        return "krasnodar"
    return _sanitize_region_code(fallback, fallback="other")


def parse_ical_events(
    ics_text: str,
    default_source_channel: str = "fatracing",
    default_region: str = "other",
) -> List[Dict[str, Any]]:
    """Парсит .ics (iCalendar) без сторонних библиотек и возвращает список событий для events_index."""
    if not ics_text or "BEGIN:VEVENT" not in ics_text:
        return []
    raw_lines = ics_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    lines: List[str] = []
    for ln in raw_lines:
        if ln.startswith((" ", "\t")) and lines:
            lines[-1] += ln[1:]
        else:
            lines.append(ln)

    today_date = datetime.datetime.now(MSK_TZ).date()
    events_out: List[Dict[str, Any]] = []
    in_event = False
    cur: Dict[str, str] = {}

    for ln in lines:
        s = ln.strip()
        if s == "BEGIN:VEVENT":
            in_event = True
            cur = {}
            continue
        if s == "END:VEVENT" and in_event:
            in_event = False
            title = _ical_unescape(cur.get("SUMMARY", ""))[:180]
            dt_raw = cur.get("DTSTART", "").strip()
            if not title or len(title) < 3 or not dt_raw:
                continue
            m_dt = re.search(r"(\d{4})(\d{2})(\d{2})", dt_raw)
            if not m_dt:
                continue
            try:
                d_obj = datetime.date(int(m_dt.group(1)), int(m_dt.group(2)), int(m_dt.group(3)))
            except ValueError:
                continue
            if d_obj < today_date:
                continue

            desc_full = _ical_unescape(cur.get("DESCRIPTION", ""))
            loc_str = _ical_unescape(cur.get("LOCATION", ""))
            url_str = cur.get("URL", "").strip()
            if not url_str:
                m_u = re.search(r"https?://[^\s<>\"'\)\]]+", desc_full)
                if m_u:
                    url_str = m_u.group(0).rstrip(".,;:")

            blob_low = f"{title} {loc_str} {desc_full}".lower()
            disc = _infer_ical_discipline(blob_low)
            reg = _infer_ical_region(blob_low, fallback=default_region)
            date_disp = f"{d_obj.day} {_ICAL_RU_MONTHS[d_obj.month]} {d_obj.year}"
            summary_parts = []
            if loc_str:
                summary_parts.append(loc_str[:100])
            if desc_full:
                clean_d = re.sub(r"https?://\S+", "", desc_full).strip()
                clean_d = re.sub(r"\s+", " ", clean_d)
                if clean_d:
                    summary_parts.append(clean_d[:260])
            summary = " — ".join(summary_parts)[:380]

            norm_t = re.sub(r"[^a-zа-яё0-9]+", "_", title.lower()).strip("_")[:75]
            ev_iso = d_obj.isoformat()
            src_ch = normalize_channel(default_source_channel) or "ical"
            if "fatracing" in blob_low or "fatracing" in url_str.lower():
                src_ch = "fatracing"

            events_out.append({
                "dedup_key": f"{reg}:{ev_iso}:{norm_t}",
                "source_channel": src_ch[:64],
                "source_url": url_str[:260],
                "region": reg,
                "discipline": disc,
                "event_date": ev_iso,
                "date_display": date_disp,
                "title": title,
                "summary": summary,
            })
            continue

        if in_event and ":" in ln:
            k_part, v_part = ln.split(":", 1)
            key_name = k_part.split(";", 1)[0].strip().upper()
            if key_name in ("SUMMARY", "DTSTART", "DTEND", "DESCRIPTION", "LOCATION", "URL"):
                cur[key_name] = v_part

    return events_out


async def fetch_ical_events(
    session: ClientSession,
    ical_url: str,
    default_region: str = "other",
) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """Скачивает .ics по URL и возвращает (events_list, err_str)."""
    try:
        async with session.get(ical_url, headers={"User-Agent": USER_AGENT}, timeout=25) as resp:
            if resp.status != 200:
                return [], f"iCal HTTP {resp.status} для {ical_url[:80]}"
            body = await resp.text()
            src_ch = "fatracing" if "fatracing" in ical_url.lower() else (urllib.parse.urlparse(ical_url).netloc or "ical").replace("www.", "")
            events = parse_ical_events(body, default_source_channel=src_ch, default_region=default_region)
            return events, None
    except Exception as exc:
        return [], f"Ошибка чтения iCal: {exc}"


_OFFICIAL_MONTH_MAP: Dict[str, int] = {
    "янв": 1, "фев": 2, "мар": 3, "апр": 4, "мая": 5, "май": 5,
    "июн": 6, "июл": 7, "авг": 8, "сен": 9, "окт": 10, "ноя": 11, "дек": 12,
}
_OFFICIAL_MONTH_GEN = [
    "", "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
]


def _clean_html_plain(raw: str) -> str:
    s = re.sub(r"<script[^>]*>.*?</script>", " ", raw or "", flags=re.DOTALL | re.IGNORECASE)
    s = re.sub(r"<style[^>]*>.*?</style>", " ", s, flags=re.DOTALL | re.IGNORECASE)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


def _is_date_only_title(title: str) -> bool:
    """Возвращает True, если строка состоит только из даты/диапазона дат (например '15 мая', '1-10 мая', '29.05.2027')."""
    s = (title or "").strip().lower()
    if not s:
        return True
    s = re.sub(r"\b202[6-9]\b", "", s)
    s = re.sub(r"\b\d{1,2}\s*[.:/-]\s*\d{1,2}(?:\s*[.:/-]\s*\d{2,4})?\b", "", s)
    s = re.sub(
        r"\b\d{1,2}\s*(?:[–\-—]\s*\d{1,2}\s*)?"
        r"(?:январ[яь]?|янв\.?|феврал[яь]?|фев\.?|март[а]?|мар\.?|апрел[яь]?|апр\.?|ма[яй]|"
        r"июн[яь]?|июн\.?|июл[яь]?|июл\.?|август[а]?|авг\.?|сентябр[яь]?|сен\.?|октябр[яь]?|окт\.?|"
        r"ноябр[яь]?|ноя\.?|декабр[яь]?|дек\.?)\b",
        "",
        s,
        flags=re.IGNORECASE,
    )
    rem = re.sub(r"[^a-zа-яё0-9]+", "", s)
    return len(rem) < 3


def _parse_ru_date_any(text: str, default_year: int = 2027) -> Tuple[Optional[str], str]:
    """Парсит русскую дату ('23 мая 2027', '16 - 23 мая', '4 янв.') или числовую ('16.05.2027', '16.05 - 23.05')."""
    s = (text or "").strip()
    if not s:
        return None, ""
    m_yr = re.search(r"\b(202[6-9])\b", s)
    yr = int(m_yr.group(1)) if m_yr else default_year
    m = re.search(
        r"(\d{1,2})\s*(?:[–\-—]\s*(\d{1,2})\s*)?"
        r"(январ[яь]?|янв\.?|феврал[яь]?|фев\.?|март[а]?|мар\.?|апрел[яь]?|апр\.?|ма[яй]|"
        r"июн[яь]?|июн\.?|июл[яь]?|июл\.?|август[а]?|авг\.?|сентябр[яь]?|сен\.?|октябр[яь]?|окт\.?|"
        r"ноябр[яь]?|ноя\.?|декабр[яь]?|дек\.?)",
        s,
        flags=re.IGNORECASE,
    )
    if m:
        d1 = int(m.group(1))
        d2 = int(m.group(2)) if m.group(2) else None
        mon_raw = m.group(3).lower().rstrip(".")
        mon = _OFFICIAL_MONTH_MAP.get(mon_raw[:3])
        if mon:
            try:
                dt = datetime.date(yr, mon, d1)
                disp = f"{d1}–{d2} {_OFFICIAL_MONTH_GEN[mon]} {yr}" if (d2 and d2 != d1) else f"{d1} {_OFFICIAL_MONTH_GEN[mon]} {yr}"
                return dt.isoformat(), disp
            except ValueError:
                pass

    # Числовой формат: DD.MM.YYYY или DD.MM - DD.MM
    m_num = re.search(r"\b(\d{1,2})\.(\d{2})(?:\.(202[6-9]))?(?:\s*[–\-—]\s*(\d{1,2})\.(\d{2})(?:\.(202[6-9]))?)?", s)
    if m_num:
        d1, mon1 = int(m_num.group(1)), int(m_num.group(2))
        y1 = int(m_num.group(3)) if m_num.group(3) else yr
        d2 = int(m_num.group(4)) if m_num.group(4) else None
        mon2 = int(m_num.group(5)) if m_num.group(5) else None
        if 1 <= mon1 <= 12:
            try:
                dt = datetime.date(y1, mon1, d1)
                if d2 and mon2 == mon1 and d2 != d1:
                    disp = f"{d1}–{d2} {_OFFICIAL_MONTH_GEN[mon1]} {y1}"
                else:
                    disp = f"{d1} {_OFFICIAL_MONTH_GEN[mon1]} {y1}"
                return dt.isoformat(), disp
            except ValueError:
                pass
    return None, ""


def _infer_region_from_place(place_text: str, fallback: str = "other") -> str:
    low = (place_text or "").lower()
    if any(w in low for w in ("абхаз", "гагр", "сухум", "сочи", "адлер", "сириус", "красная полян")):
        return "sochi_abhazia"
    if any(w in low for w in ("москв", "подмосков", "московск", "красногорск", "крылатск", "одинцов", "дмитров", "серпухов", "коломн", "тул", "калуг", "твер", "ярославл", "воронеж", "рязан", "владимир", "липецк", "гагарин", "можайск")):
        return "msk"
    if any(w in low for w in ("санкт-петербург", "петербург", "спб", "ленинградск", "выборг", "новгород", "псков", "карели", "калининград")):
        return "spb"
    if any(w in low for w in ("краснодар", "анап", "геленджик", "новоросс", "ростов", "адыге", "майкоп", "белореченск", "архипо-осиповк", "ставропол", "пятигорск", "кисловодск")):
        return "krasnodar"
    return fallback


def parse_cyclingrace_html(raw_html: str) -> List[Dict[str, Any]]:
    """Парсит https://cyclingrace.ru/races -> список событий для events_index (дата строго из заголовка/карточки)."""
    if not raw_html:
        return []
    today_d = datetime.datetime.now(MSK_TZ).date()
    events: List[Dict[str, Any]] = []
    seen_slugs = set()

    for m in re.finditer(r'<a[^>]+href=["\']((?:https?://cyclingrace\.ru)?/races/([a-zA-Z0-9_-]+))["\'][^>]*>(.*?)</a>', raw_html, flags=re.DOTALL | re.IGNORECASE):
        href = m.group(1)
        slug = m.group(2).strip().lower()
        if not slug or slug in ("archive", "past", "all") or slug in seen_slugs:
            continue
        full_url = href if href.startswith("http") else f"https://cyclingrace.ru{href}"
        a_plain = _clean_html_plain(m.group(3))

        # Берём окно ТОЛЬКО вперёд (внутри карточки), а не назад (чтобы не цеплять дату соседней гонки!)
        fwd_html = raw_html[m.start() : min(len(raw_html), m.end() + 500)]
        fwd_plain = _clean_html_plain(fwd_html)

        raw_title = a_plain
        if not raw_title or len(raw_title) < 4 or raw_title.lower().startswith("подробнее"):
            h_m = re.search(r"<h[1-4][^>]*>(.*?)</h[1-4]>", fwd_html, flags=re.DOTALL | re.IGNORECASE)
            raw_title = _clean_html_plain(h_m.group(1)) if h_m else slug.replace("-", " ").title()

        # 1) Сначала ищем дату прямо в тексте ссылки/заголовка (напр. «Садовое кольцо, 23 мая»)
        ev_iso, disp = _parse_ru_date_any(raw_title, default_year=2027)
        # 2) Если в заголовке даты нет — ищем в тексте карточки вперёд
        if not ev_iso:
            ev_iso, disp = _parse_ru_date_any(fwd_plain, default_year=2027)
        if not ev_iso:
            continue
        try:
            if datetime.date.fromisoformat(ev_iso) < today_d:
                continue
        except ValueError:
            continue

        # Очищаем название от хвостовой даты и «Подробнее»
        title = re.sub(r"\s*Подробнее\s*↗?$", "", raw_title, flags=re.IGNORECASE).strip()
        title = re.sub(r",?\s*\d{1,2}\s+(?:январ|феврал|март|апрел|ма[яй]|июн|июл|август|сентябр|октябр|ноябр|декабр)[а-яё]*\s*(?:202[6-9])?$", "", title, flags=re.IGNORECASE).strip(" ,.-—")
        if _is_date_only_title(title):
            continue

        seen_slugs.add(slug)
        c_low = f"{title} {fwd_plain}".lower()
        disc = "gravel" if any(w in c_low for w in ("гравел", "gravel", "велокросс")) else "road"
        reg = _infer_region_from_place(fwd_plain, fallback="msk")
        sub_tag = "Трек" if "трек" in c_low else ("Гравел" if disc == "gravel" else "Шоссе")
        summary = f"Официальный старт CyclingRace ({sub_tag}). Организатор: CyclingRace"

        events.append({
            "dedup_key": f"cyclingrace:{ev_iso}:{slug[:40]}",
            "title": title[:160],
            "event_date": ev_iso,
            "date_display": disp,
            "region": reg,
            "discipline": disc,
            "summary": summary[:450],
            "source_channel": "cyclingrace",
            "source_url": full_url,
        })
    return events


def parse_horizon_html(raw_html: str) -> List[Dict[str, Any]]:
    """Парсит https://horizoncycling.ru/calendar -> список бреветов клуба Горизонт (без дублей-дат)."""
    if not raw_html:
        return []
    today_d = datetime.datetime.now(MSK_TZ).date()
    events: List[Dict[str, Any]] = []
    seen_urls = set()
    seen_sigs = set()

    for m in re.finditer(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', raw_html, flags=re.DOTALL | re.IGNORECASE):
        href = (m.group(1) or "").strip()
        a_txt = _clean_html_plain(m.group(2))
        if not a_txt or len(a_txt) < 4:
            continue
        # Пропускаем ссылки, текст которых — просто дата («15 мая», «1-10 мая», «29 мая»)
        if _is_date_only_title(a_txt):
            continue

        win_start = max(0, m.start() - 250)
        win_end = min(len(raw_html), m.end() + 250)
        ctx = _clean_html_plain(raw_html[win_start:win_end])
        ev_iso, disp = _parse_ru_date_any(a_txt, default_year=2027)
        if not ev_iso:
            ev_iso, disp = _parse_ru_date_any(ctx, default_year=2027)
        if not ev_iso:
            continue
        try:
            if datetime.date.fromisoformat(ev_iso) < today_d:
                continue
        except ValueError:
            continue
        if not any(w in f"{a_txt} {ctx}".lower() for w in ("км", "бревет", "марафон", "исток", "кольц", "путь", "серия", "200", "300", "400", "600", "1000", "1200")):
            continue

        title = re.sub(r"\s*\d{1,2}\s+[а-яё]+\.?,?\s*\d{0,2}:?\d{0,2}$", "", a_txt, flags=re.IGNORECASE).strip(" -—.,")
        if _is_date_only_title(title):
            continue

        full_url = href if href.startswith("http") else f"https://horizoncycling.ru/{href.lstrip('/')}"
        slug = re.sub(r"[^a-zа-яё0-9]+", "", title.lower())[:28]
        sig = (ev_iso, slug)
        if full_url in seen_urls or sig in seen_sigs:
            continue
        seen_urls.add(full_url)
        seen_sigs.add(sig)

        c_low = f"{title} {ctx}".lower()
        disc = "gravel" if any(w in c_low for w in ("гравел", "грунт", "gravel")) else "road"
        events.append({
            "dedup_key": f"horizon:{ev_iso}:{slug}",
            "title": title[:160],
            "event_date": ev_iso,
            "date_display": disp,
            "region": "msk",
            "discipline": disc,
            "summary": "Бревет / веломарафон клуба «Горизонт». Организатор: Велоклуб Горизонт",
            "source_channel": "horizoncycling",
            "source_url": full_url,
        })
    return events


def parse_fvsr_html(raw_html: str, year: int = 2027) -> List[Dict[str, Any]]:
    """Парсит календарь ФВСР https://fvsr.ru/highway/calendar?year=2027 (поддерживает <table> и карточки <div>)."""
    if not raw_html:
        return []
    today_d = datetime.datetime.now(MSK_TZ).date()
    events: List[Dict[str, Any]] = []
    seen = set()

    # 1) Табличная вёрстка <tr><td>...</td></tr>
    for tr_m in re.finditer(r"<tr[^>]*>(.*?)</tr>", raw_html, flags=re.DOTALL | re.IGNORECASE):
        tr_html = tr_m.group(1)
        tds = re.findall(r"<td[^>]*>(.*?)</td>", tr_html, flags=re.DOTALL | re.IGNORECASE)
        if len(tds) < 3:
            continue
        date_txt = _clean_html_plain(tds[0])
        ev_iso, disp = _parse_ru_date_any(date_txt, default_year=year)
        if not ev_iso:
            continue
        try:
            if datetime.date.fromisoformat(ev_iso) < today_d:
                continue
        except ValueError:
            continue

        if len(tds) >= 5:
            kind_txt = _clean_html_plain(tds[1])
            title_txt = _clean_html_plain(tds[2])
            place_txt = _clean_html_plain(tds[3])
            cat_txt = _clean_html_plain(tds[4])
            disc_txt = _clean_html_plain(tds[5]) if len(tds) > 5 else ""
            part_txt = _clean_html_plain(tds[6]) if len(tds) > 6 else ""
            link_src = tds[2]
        else:
            kind_txt = "Шоссе"
            title_txt = _clean_html_plain(tds[1])
            place_txt = _clean_html_plain(tds[2])
            cat_txt = _clean_html_plain(tds[3]) if len(tds) > 3 else ""
            disc_txt = ""
            part_txt = ""
            link_src = tds[1]

        if _is_date_only_title(title_txt):
            continue

        part_low = f"{part_txt} {cat_txt} {title_txt}".lower()
        is_youth_only = (
            any(w in part_low for w in ("юнош", "девуш", "юниор", "мальчик", "девоч", "первенство"))
            and not any(w in part_low for w in ("мужчин", "женщин", "любител", "мастерс", "элит"))
        )
        if is_youth_only:
            continue

        link_m = re.search(r'href=["\']([^"\']+)["\']', link_src, flags=re.IGNORECASE)
        ev_url = (
            (link_m.group(1) if link_m.group(1).startswith("http") else f"https://fvsr.ru{link_m.group(1)}")
            if link_m
            else f"https://fvsr.ru/highway/calendar?year={year}"
        )

        slug = re.sub(r"[^a-zа-яё0-9]+", "", title_txt.lower())[:28]
        sig = (ev_iso, slug)
        if sig in seen:
            continue
        seen.add(sig)

        reg = _infer_region_from_place(place_txt, fallback="other")
        k_low = f"{kind_txt} {disc_txt}".lower()
        disc = "mtb" if any(w in k_low for w in ("маунтинбайк", "мтб", "mtb")) else (
            "gravel" if any(w in k_low for w in ("велокросс", "гравел", "gravel")) else "road"
        )
        meta_parts = [p for p in (cat_txt, disc_txt, part_txt) if p]
        meta_str = " • ".join(meta_parts)
        summary = f"{place_txt} — {meta_str}. Организатор: ФВСР" if place_txt else f"{meta_str}. Организатор: ФВСР"

        events.append({
            "dedup_key": f"fvsr:{ev_iso}:{slug}",
            "title": title_txt[:160],
            "event_date": ev_iso,
            "date_display": disp,
            "region": reg,
            "discipline": disc,
            "summary": summary[:450],
            "source_channel": "fvsr",
            "source_url": ev_url,
        })

    # 2) Запасной парсер для карточек/ссылок /calendar/ или /events/ (если ФВСР отдаёт div-верстку)
    if not events:
        for m in re.finditer(r'<a[^>]+href=["\']([^"\']*(?:calendar|event|competition)[^"\']*)["\'][^>]*>(.*?)</a>', raw_html, flags=re.DOTALL | re.IGNORECASE):
            href = (m.group(1) or "").strip()
            a_txt = _clean_html_plain(m.group(2))
            if _is_date_only_title(a_txt) or len(a_txt) < 6:
                continue
            win = _clean_html_plain(raw_html[max(0, m.start() - 200) : min(len(raw_html), m.end() + 400)])
            ev_iso, disp = _parse_ru_date_any(win, default_year=year)
            if not ev_iso:
                continue
            try:
                if datetime.date.fromisoformat(ev_iso) < today_d:
                    continue
            except ValueError:
                continue
            w_low = win.lower()
            if any(w in w_low for w in ("юнош", "девуш", "юниор", "первенство")) and not any(w in w_low for w in ("мужчин", "женщин", "любител", "мастерс")):
                continue
            slug = re.sub(r"[^a-zа-яё0-9]+", "", a_txt.lower())[:28]
            if (ev_iso, slug) in seen:
                continue
            seen.add((ev_iso, slug))
            ev_url = href if href.startswith("http") else f"https://fvsr.ru{href}"
            events.append({
                "dedup_key": f"fvsr:{ev_iso}:{slug}",
                "title": a_txt[:160],
                "event_date": ev_iso,
                "date_display": disp,
                "region": _infer_region_from_place(win, fallback="other"),
                "discipline": "road",
                "summary": "Официальный старт ФВСР. Организатор: ФВСР",
                "source_channel": "fvsr",
                "source_url": ev_url,
            })
    return events


async def sb_delete_events_by_channel(session: ClientSession, source_channel: str) -> bool:
    """Удаляет устаревшие/перепутанные записи конкретного официального канала перед свежим синк-импортом."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY or not source_channel:
        return False
    url = f"{SUPABASE_URL}/rest/v1/events_index?source_channel=eq.{urllib.parse.quote(source_channel)}&discipline=neq.hidden"
    try:
        async with session.delete(url, headers=_sb_headers(), timeout=15) as resp:
            return resp.status in (200, 204)
    except Exception as exc:
        logging.warning(f"sb_delete_events_by_channel({source_channel}) error: {exc}")
        return False


async def sync_official_race_calendars(session: ClientSession) -> Tuple[int, int, List[str]]:
    """Прямой синхронизатор официальных календарей организаторов: CyclingRace, Горизонт, ФВСР."""
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"}
    targets = [
        ("CyclingRace", "cyclingrace", "https://cyclingrace.ru/races", parse_cyclingrace_html),
        ("Горизонт", "horizoncycling", "https://horizoncycling.ru/calendar", parse_horizon_html),
        ("ФВСР", "fvsr", "https://fvsr.ru/highway/calendar?year=2027&month=&day=&categories_ids=", parse_fvsr_html),
    ]
    sources_ok = 0
    total_indexed = 0
    errors: List[str] = []

    for label, src_ch, url, parser_fn in targets:
        try:
            async with session.get(url, headers=headers, timeout=20) as resp:
                if resp.status != 200:
                    errors.append(f"{label}: HTTP {resp.status}")
                    continue
                raw_html = await resp.text(errors="ignore")
        except Exception as exc:
            errors.append(f"{label}: {str(exc)[:100]}")
            continue

        evs = parser_fn(raw_html)
        if evs:
            await sb_delete_events_by_channel(session, src_ch)
            cnt = await sb_upsert_events_index(session, evs)
            total_indexed += cnt
            sources_ok += 1
        else:
            errors.append(f"{label}: 0 стартов (HTML {len(raw_html)} байт)")
    return sources_ok, total_indexed, errors


async def sync_all_ical_sources(session: ClientSession) -> Tuple[int, int, List[str]]:
    """Обновляет все активные iCal-источники (source_type='ical') и официальные календари организаторов."""
    sources = await sb_list_sources(session, active_only=True)
    ical_srcs = [s for s in sources if (s.get("source_type") or "").strip().lower() == "ical"]
    total_indexed = 0
    errors: List[str] = []
    for s in ical_srcs:
        url = (s.get("channel_username") or "").strip()
        reg = (s.get("region") or "other").strip().lower()
        evs, err = await fetch_ical_events(session, url, default_region=reg)
        if err:
            errors.append(err)
            continue
        if evs:
            cnt = await sb_upsert_events_index(session, evs)
            total_indexed += cnt
    off_ok, off_cnt, off_errs = await sync_official_race_calendars(session)
    total_indexed += off_cnt
    errors.extend(off_errs)
    return len(ical_srcs) + off_ok, total_indexed, errors


_GEMINI_LOCK = asyncio.Lock()
_GEMINI_LAST_CALL_TS: float = 0.0
_GEMINI_MIN_INTERVAL_SEC: float = 4.5
_GEMINI_QUOTA_COOLDOWN: Dict[str, float] = {}
_GEMINI_QUOTA_COOLDOWN_SEC: float = 3600.0


def _get_aggregator_models_chain() -> List[str]:
    """Каскад моделей для агрегатора и склейки черновиков (1 000 RPD на flash-lite, не трогает квоту консьержа)."""
    m1 = os.getenv("GEMINI_AGGREGATOR_MODEL", GEMINI_AGGREGATOR_MODEL).strip() or "gemini-3.5-flash-lite"
    m2 = os.getenv("GEMINI_AGGREGATOR_FALLBACK", GEMINI_AGGREGATOR_FALLBACK).strip() or "gemini-3.1-flash-lite"
    chain: List[str] = []
    for m in (m1, m2):
        if m and m.lower() != "gemini-2.5-flash" and m not in chain:
            chain.append(m)
    return chain or ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]


def _get_concierge_models_chain(primary_override: str = "") -> List[str]:
    """Каскад моделей для консьержа: helium -> 3.8-flash -> 3.5-flash-lite -> 3.1-flash-lite."""
    m1 = (primary_override or os.getenv("GEMINI_MODEL", GEMINI_MODEL)).strip() or "gemini-helium"
    m2 = os.getenv("GEMINI_FALLBACK_MODEL", GEMINI_FALLBACK_MODEL).strip() or "gemini-3.8-flash"
    agg_chain = _get_aggregator_models_chain()
    chain: List[str] = []
    for m in (m1, m2, *agg_chain):
        if m and m.lower() != "gemini-2.5-flash" and m not in chain:
            chain.append(m)
    return chain


def _filter_cooldown_models(models_chain: List[str]) -> List[str]:
    """Пропускает модели на активном кулдауне 429-квоты; если все на кулдауне — возвращает последнюю доступную."""
    now_m = time.monotonic()
    active = [m for m in models_chain if _GEMINI_QUOTA_COOLDOWN.get(m, 0.0) <= now_m]
    if active:
        return active
    return sorted(models_chain, key=lambda m: _GEMINI_QUOTA_COOLDOWN.get(m, 0.0))


async def list_available_gemini_models(session: ClientSession) -> Tuple[List[str], Optional[str]]:
    """Возвращает список доступных ID моделей Gemini (поддерживающих generateContent) для текущего GEMINI_API_KEY."""
    api_key = os.getenv("GEMINI_API_KEY", GEMINI_API_KEY).strip()
    if not api_key:
        return [], "Не задан GEMINI_API_KEY."
    url = f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}"
    try:
        async with session.get(url, timeout=15) as resp:
            if resp.status != 200:
                txt = await resp.text()
                return [], f"HTTP {resp.status}: {txt[:200]}"
            data = await resp.json()
            models_raw = data.get("models") or []
            out: List[str] = []
            for m in models_raw:
                methods = m.get("supportedGenerationMethods") or []
                if "generateContent" not in methods:
                    continue
                name = str(m.get("name") or "").strip()
                if name.startswith("models/"):
                    name = name[len("models/"):]
                if name and "gemini" in name.lower():
                    out.append(name)
            return out, None
    except Exception as exc:
        return [], str(exc)


async def _call_gemini_text(
    session: ClientSession,
    api_key: str,
    model: str,
    payload: Dict[str, Any],
    timeout: int = 45,
    err_prefix: str = "Gemini API",
    models_override: Optional[List[str]] = None,
) -> Tuple[Optional[str], Optional[str]]:
    """Единый вызов Gemini API с каскадом моделей, мгновенным пропуском 429-квоты (кулдаун 60 мин) и ретраями 503."""
    global _GEMINI_LAST_CALL_TS
    if models_override:
        raw_chain = [m.strip() for m in models_override if m and m.strip() and m.strip().lower() != "gemini-2.5-flash"]
    else:
        raw_chain = _get_concierge_models_chain(model)
    models_chain = _filter_cooldown_models(raw_chain)

    last_err = f"{err_prefix}: превышено число попыток"
    for m_idx, cur_model in enumerate(models_chain):
        has_fallback = (m_idx + 1) < len(models_chain)
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{cur_model}:generateContent?key={api_key}"

        req_payload = dict(payload)
        gen_cfg = dict(req_payload.get("generationConfig") or {})
        req_payload["generationConfig"] = gen_cfg

        max_attempts = 1 if has_fallback else 2
        for attempt in range(max_attempts):
            async with _GEMINI_LOCK:
                now_mono = time.monotonic()
                wait_gap = _GEMINI_MIN_INTERVAL_SEC - (now_mono - _GEMINI_LAST_CALL_TS)
                if wait_gap > 0:
                    await asyncio.sleep(wait_gap)
                _GEMINI_LAST_CALL_TS = time.monotonic()

            try:
                async with session.post(url, json=req_payload, timeout=timeout) as resp:
                    if resp.status == 404:
                        err_txt = await resp.text()
                        last_err = f"{err_prefix} ({cur_model}) 404: {err_txt[:220]}"
                        if has_fallback:
                            logging.warning(
                                f"{err_prefix}: {cur_model} вернул HTTP 404, "
                                f"переключаюсь на запасную модель {models_chain[m_idx + 1]}"
                            )
                            break
                        return None, last_err
                    if resp.status in (429, 503, 502, 504):
                        err_txt = await resp.text()
                        last_err = f"{err_prefix} ({cur_model}) {resp.status}: {err_txt[:220]}"
                        is_quota_exhausted = (
                            resp.status == 429
                            and ("exceeded your current quota" in err_txt.lower() or "resource_exhausted" in err_txt.lower())
                        )
                        if is_quota_exhausted:
                            _GEMINI_QUOTA_COOLDOWN[cur_model] = time.monotonic() + _GEMINI_QUOTA_COOLDOWN_SEC
                            if has_fallback:
                                logging.warning(
                                    f"{err_prefix}: {cur_model} исчерпал квоту (429), ставлю кулдаун 60 мин и "
                                    f"мгновенно переключаюсь на {models_chain[m_idx + 1]}"
                                )
                                break
                            return None, last_err
                        if attempt < max_attempts - 1:
                            if resp.status == 429:
                                retry_hdr = (resp.headers.get("Retry-After") or "").strip()
                                delay = float(retry_hdr) if retry_hdr.isdigit() else 10.0
                            else:
                                delay = 5.0
                            logging.warning(f"{err_prefix} ({cur_model}) HTTP {resp.status}, retry {attempt + 1}/{max_attempts - 1} after {delay}s")
                            await asyncio.sleep(min(delay, 25.0))
                            continue
                        if has_fallback:
                            logging.warning(
                                f"{err_prefix}: {cur_model} вернул HTTP {resp.status}, "
                                f"переключаюсь на запасную модель {models_chain[m_idx + 1]}"
                            )
                            break
                        return None, last_err
                    if resp.status != 200:
                        err_txt = await resp.text()
                        return None, f"{err_prefix} ({cur_model}) {resp.status}: {err_txt[:220]}"
                    data = await resp.json()
                    candidates = data.get("candidates") or []
                    if not candidates:
                        last_err = f"{err_prefix} ({cur_model}) вернул пустой ответ."
                        if has_fallback:
                            logging.warning(f"{last_err} Переключаюсь на {models_chain[m_idx + 1]}")
                            break
                        return None, last_err
                    parts = candidates[0].get("content", {}).get("parts") or []
                    out_text = "".join(p.get("text", "") for p in parts).strip()
                    if not out_text:
                        last_err = f"{err_prefix} ({cur_model}) вернул пустой текст."
                        if has_fallback:
                            logging.warning(f"{last_err} Переключаюсь на {models_chain[m_idx + 1]}")
                            break
                        return None, last_err
                    return out_text, None
            except Exception as exc:
                err_detail = str(exc).strip() or type(exc).__name__
                last_err = f"Ошибка запроса к {err_prefix} ({cur_model}): {err_detail}"
                if attempt < max_attempts - 1:
                    await asyncio.sleep(3.0 * (attempt + 1))
                    continue
                if has_fallback:
                    logging.warning(f"{last_err} Переключаюсь на {models_chain[m_idx + 1]}")
                    break
                return None, last_err
    return None, last_err



def _extract_answer_from_raw_json(raw_text: str) -> str:
    """Безопасно вытаскивает текст поля answer из битого/обрезанного JSON, чтобы не показывать пользователю сырой JSON."""
    if not raw_text or not isinstance(raw_text, str):
        return ""
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text.strip(), flags=re.IGNORECASE).strip()
    m = re.search(
        r'"answer"\s*:\s*"(.*?)(?:"\s*,\s*"(?:suggested_action|is_outdoor_ride|weather_city|reminder|gap)"|"\s*\}|$)',
        cleaned,
        flags=re.DOTALL,
    )
    if m:
        val = m.group(1)
        val = val.replace('\\"', '"').replace("\\n", "\n").replace("\\t", " ")
        val = re.sub(r"\*\*(.*?)\*\*", r"\1", val).strip()
        return val
    # Если это вообще не JSON-объект, возвращаем как обычный текст
    if not cleaned.startswith("{"):
        return re.sub(r"\*\*(.*?)\*\*", r"\1", cleaned).replace("\\n", "\n").strip()
    return ""


def _safe_parse_json(raw_text: str) -> Tuple[Optional[dict], Optional[str]]:
    """Надёжный разбор JSON от LLM: чистит code-fences, хвостовые запятые и мусор вокруг объекта."""
    if not raw_text or not isinstance(raw_text, str):
        return None, "Пустой ответ от модели."
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text.strip(), flags=re.IGNORECASE).strip()

    # Попытка 1: прямой разбор
    try:
        obj = json.loads(cleaned)
        if isinstance(obj, dict):
            return obj, None
    except Exception as exc1:
        first_err = str(exc1)

    # Попытка 2: вырезаем от первой { до последней } и убираем trailing commas
    start_i = cleaned.find("{")
    end_i = cleaned.rfind("}")
    candidate = cleaned[start_i : end_i + 1] if (start_i != -1 and end_i > start_i) else cleaned
    candidate = re.sub(r",(\s*[}\]])", r"\1", candidate)
    # Убираем недопустимые управляющие символы (кроме \t, \n, \r)
    candidate = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", candidate)
    try:
        obj = json.loads(candidate, strict=False)
        if isinstance(obj, dict):
            return obj, None
    except Exception as exc2:
        second_err = str(exc2)

    return None, f"Ошибка разбора JSON от Gemini: {second_err if 'second_err' in locals() else first_err}"


async def _call_gemini_json_with_retry(
    session: ClientSession,
    api_key: str,
    model: str,
    payload: Dict[str, Any],
    timeout: int = 50,
    err_prefix: str = "Gemini API",
    models_override: Optional[List[str]] = None,
) -> Tuple[Optional[dict], Optional[str]]:
    """Вызывает Gemini и разбирает JSON; при битом JSON автоматически повторяет 1 раз на следующей модели цепочки."""
    raw_json, err = await _call_gemini_text(
        session, api_key, model, payload, timeout=timeout, err_prefix=err_prefix, models_override=models_override
    )
    if err or not raw_json:
        return None, err or "Пустой ответ от Gemini."

    parsed, parse_err = _safe_parse_json(raw_json)
    if parsed is not None:
        return parsed, None

    chain = models_override if models_override else _get_concierge_models_chain(model)
    fallback_model = chain[1] if len(chain) > 1 else ""
    primary_clean = (chain[0] if chain else model or "").strip()
    if fallback_model and fallback_model != primary_clean:
        logging.warning(f"{err_prefix}: битый JSON от {primary_clean} ({parse_err}), повторяю на {fallback_model}")
        raw_fb, err_fb = await _call_gemini_text(
            session,
            api_key,
            fallback_model,
            payload,
            timeout=timeout,
            err_prefix=f"{err_prefix} [JSON-retry]",
            models_override=chain[1:],
        )
        if not err_fb and raw_fb:
            parsed_fb, parse_err_fb = _safe_parse_json(raw_fb)
            if parsed_fb is not None:
                return parsed_fb, None
            return None, parse_err_fb
    return None, parse_err


# ==================== GEMINI FLASH РЕДАКТОР ====================

def _deduplicate_urls_in_digest(text: str) -> str:
    """Убирает дублирующиеся ссылки между разными пунктами дайджеста (оставляет URL только в первом пункте)."""
    if not text or "http" not in text.lower():
        return text
    url_re = re.compile(r"https?://[^\s<>\"'\)\]]+", flags=re.IGNORECASE)
    seen_urls = set()
    out_lines: List[str] = []

    for line in text.splitlines():
        if not line.strip():
            out_lines.append(line)
            continue

        def _repl(m: re.Match) -> str:
            raw_u = m.group(0)
            norm_u = raw_u.rstrip(".,;:!?").lower()
            if norm_u in seen_urls:
                return ""
            seen_urls.add(norm_u)
            return raw_u

        new_line = url_re.sub(_repl, line)
        if new_line != line:
            # Чистим осиротевшие подписи перед удалённой ссылкой и лишние пробелы
            new_line = re.sub(
                r"(?:\s*(?:Подробнее|Ссылка|Источник)\s*:\s*)+$",
                "",
                new_line,
                flags=re.IGNORECASE,
            )
            new_line = re.sub(r"[ \t]{2,}", " ", new_line).rstrip(" —-:")
        out_lines.append(new_line)

    return "\n".join(out_lines).strip()

async def generate_digest_with_gemini(
    session: ClientSession,
    topic: str,
    region: str,
    posts: List[dict],
    source_briefs: Optional[Dict[str, str]] = None,
) -> Tuple[Optional[str], Optional[str]]:
    """Превращает пачку сырых постов в чистый дайджест через Gemini Flash REST API."""
    api_key = os.getenv("GEMINI_API_KEY", GEMINI_API_KEY).strip()
    model = os.getenv("GEMINI_MODEL", GEMINI_MODEL).strip() or "gemini-3-flash-preview"
    if not api_key:
        return None, "Не задан GEMINI_API_KEY в Environment Variables на Render."

    topic_guide = TOPIC_PROMPTS.get(topic, "Отбери 3-5 самых полезных новостей для велосипедистов.")
    region_note = f"Регион аудитории: {region}." if region and region != "all" else "Аудитория: все регионы."

    priority_channels = {"abhazbandnews", "liferidelife"}
    sorted_posts = sorted(posts, key=lambda x: (0 if x.get("channel") in priority_channels else 1))
    posts_blob_parts: List[str] = []
    for i, p in enumerate(sorted_posts[:25], 1):
        photo_mark = " [есть фото]" if p.get("has_photo") else ""
        posts_blob_parts.append(f"Пост {i} (@{p['channel']}, {p['url']}{photo_mark}):\n{p['text']}")
    posts_blob = "\n\n---\n\n".join(posts_blob_parts)

    briefs_block = ""
    if source_briefs:
        b_lines = "\n".join(f"- @{ch}: {txt}" for ch, txt in source_briefs.items())
        briefs_block = (
            "\n\nПАРТНЁРСКИЕ БРИФЫ (ПРИОРИТЕТНЫЕ ПРАВИЛА ДЛЯ КОНКРЕТНЫХ КАНАЛОВ — "
            "если есть посты из этих каналов, обязательно учитывай их пожелания и нативно включай в выпуск):\n"
            f"{b_lines}\n"
        )
    today_str = _today_msk_str()
    prompt = (
        "Ты главный редактор велоклуба Abhaz Band. Твоя задача — собрать из сырых постов Telegram-каналов "
        "лаконичный, полезный и живой дайджест на русском языке.\n\n"
        f"СЕГОДНЯШНЯЯ ДАТА: {today_str} (МСК).\n"
        "ЖЁСТКИЙ ФИЛЬТР АКТУАЛЬНОСТИ ПО ДАТАМ: полностью отбрасывай любые акции, скидки, распродажи, "
        "выезды, гонки и анонсы, даты проведения которых УЖЕ ПРОШЛИ до сегодняшней даты (например, акции, "
        "закончившиеся вчера или ранее). Оставляй только действующие сегодня/в будущем предложения и актуальные новости.\n\n"
        f"{topic_guide}\n"
        f"{region_note}{briefs_block}\n\n"
        "СТРОГИЕ ПРАВИЛА ФОРМАТА:\n"
        "1. Выдай ТОЛЬКО готовые пункты дайджеста (от 1 до 5 пунктов). Без вступлений вроде «Вот дайджест» и без заключений.\n"
        "2. Каждый пункт пиши с новой строки в формате: Короткий заголовок: 1–2 конкретных предложения без воды.\n"
        "3. НЕ используй Markdown-разметку (никаких **, __, ##, * в начале строки) и HTML-теги — просто чистый текст.\n"
        "4. Объединяй дубли из разных каналов в один пункт. Полностью отбрасывай оффтоп, мемы и пустую болтовню.\n"
        "4.1. ПРИОРИТЕТ: Если мероприятия или предложения пересекаются по датам/теме, ВСЕГДА отдавай приоритет "
        "событиям и предложениям Abhaz Band и Life Ride Life — ставь их первыми в списке, но сторонние выезды (например, локальные по Сочи/Адлеру) "
        "НЕ исключай, а упоминай после них, чтобы не пропускать актуальные события.\n"
        "4.2. ОБЯЗАТЕЛЬНЫЕ ССЫЛКИ: в конце КАЖДОГО пункта дайджеста ОБЯЗАТЕЛЬНО добавляй точную ссылку (https://...) из соответствующего исходного поста. "
        "Запрещено опускать или сокращать URL, если он есть во входных данных. "
        "НИКОГДА не копируй одну и ту же ссылку в разные пункты!\n"
        "5. Если среди постов вообще нет ничего полезного для этой рубрики, ответь одним словом: EMPTY\n\n"
        "СЫРЫЕ ПОСТЫ:\n"
        f"{posts_blob}"
    )

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.5, "maxOutputTokens": 1200},
    }
    out_text, err = await _call_gemini_text(session, api_key, model, payload, timeout=40, err_prefix="Gemini API", models_override=_get_aggregator_models_chain())
    if err or not out_text:
        return None, err
    out_text = _deduplicate_urls_in_digest(re.sub(r"\*\*(.*?)\*\*", r"\1", out_text).replace("\\n", "\n"))
    if out_text.upper() == "EMPTY":
        return "EMPTY", None
    return out_text, None


def _sanitize_region_code(raw_reg: Any, fallback: str = "all") -> str:
    r = str(raw_reg or "").strip().lower()
    if r in VALID_REGION_CODES:
        return r
    return fallback if fallback in VALID_REGION_CODES else "all"


def _normalize_extracted_events(raw_events: Any, default_region: str = "all") -> List[Dict[str, Any]]:
    """Валидирует и нормализует список структурированных событий для таблицы events_index."""
    if not isinstance(raw_events, list):
        return []
    today_date = datetime.datetime.now(MSK_TZ).date()
    valid_disc = {"road", "gravel", "mtb", "online", "all"}
    out: List[Dict[str, Any]] = []
    for ev in raw_events:
        if not isinstance(ev, dict):
            continue
        title = re.sub(r"\*\*(.*?)\*\*", r"\1", str(ev.get("title") or "")).strip()[:180]
        if len(title) < 4:
            continue
        reg = _sanitize_region_code(ev.get("region"), fallback=default_region)
        disc = str(ev.get("discipline") or "all").strip().lower()
        if disc not in valid_disc:
            disc = "all"
        raw_date = str(ev.get("event_date") or "").strip()[:10]
        ev_date_iso: Optional[str] = None
        if re.match(r"^\d{4}-\d{2}-\d{2}$", raw_date):
            try:
                d_obj = datetime.date.fromisoformat(raw_date)
                if d_obj < today_date:
                    continue
                ev_date_iso = raw_date
            except ValueError:
                ev_date_iso = None
        date_disp = str(ev.get("date_display") or ev_date_iso or "").strip()[:80]
        summary = re.sub(r"\*\*(.*?)\*\*", r"\1", str(ev.get("summary") or "")).strip()[:400]
        src_ch = normalize_channel(str(ev.get("source_channel") or ""))[:64]
        src_url = str(ev.get("source_url") or "").strip()[:260]
        norm_t = re.sub(r"[^a-zа-яё0-9]+", "_", title.lower()).strip("_")[:75]
        dedup_key = f"{reg}:{ev_date_iso or 'nodate'}:{norm_t}"
        out.append({
            "dedup_key": dedup_key,
            "source_channel": src_ch,
            "source_url": src_url,
            "region": reg,
            "discipline": disc,
            "event_date": ev_date_iso,
            "date_display": date_disp,
            "title": title,
            "summary": summary,
        })
    return out


async def generate_multi_topic_drafts_with_gemini(
    session: ClientSession,
    region: str,
    posts: List[dict],
    source_briefs: Optional[Dict[str, str]] = None,
    only_topic_filter: Optional[str] = None,
    skip_topics: Optional[set] = None,
) -> Tuple[Dict[str, str], List[Dict[str, Any]], Optional[str]]:
    """
    Автоматически раскладывает пачку постов по рубрикам (с авто-геолокацией для region='all')
    и извлекает структурированные события для events_index.
    Возвращает (drafts_map, events_list, err_str).
    """
    api_key = os.getenv("GEMINI_API_KEY", GEMINI_API_KEY).strip()
    model = os.getenv("GEMINI_MODEL", GEMINI_MODEL).strip() or "gemini-3-flash-preview"
    if not api_key:
        return {}, [], "Не задан GEMINI_API_KEY в Environment Variables на Render."

    multi_prompts: Dict[str, str] = {k: v for k, v in TOPIC_PROMPTS.items() if k != "tech"}
    multi_prompts["tech_road"] = (
        "Рубрика: Железо и тесты (Шоссе). Новинки шоссейных рам, аэро- и горных велосипедов, "
        "шоссейных группсетов (Di2, AXS, WheelTop, L-TWOO), шоссейных колёс и сликов, стендовые тесты и патенты."
    )
    multi_prompts["tech_gravel"] = (
        "Рубрика: Железо и тесты (Гравел). Новинки гравийных и олл-роуд рам, гравийных группсетов (GRX, XPLR, 1x13), "
        "покрышек 38–50 мм, амортизации, байкпакинг-снаряжения и велокомпьютеров для автономок."
    )
    multi_prompts["deals"] = (
        "Рубрика: Акции и скидки (копилка — длинный срок). Сюда отправляй скидки, промокоды и распродажи, "
        "которые действуют 4 дня и дольше (неделя, месяц, сезонные, постоянные) ИЛИ если срок действия в посте вообще не указан."
    )
    multi_prompts["deals_urgent"] = (
        "Рубрика: Срочные акции и скидки (1–3 дня). Сюда отправляй ТОЛЬКО горячие скидки, флеш-сейлы и промокоды "
        "с ЯВНО коротким сроком действия 1–3 дня от сегодняшней даты (только сегодня, до завтра, на ближайшие выходные)."
    )
    allowed_target_keys: Optional[set] = None
    if only_topic_filter:
        tf = only_topic_filter.strip().lower()
        if tf == "deals":
            allowed_target_keys = {"deals", "deals_urgent"}
        elif tf in multi_prompts:
            allowed_target_keys = {tf}
    active_prompts = {
        k: v for k, v in multi_prompts.items()
        if (allowed_target_keys is None or k in allowed_target_keys)
        and (not skip_topics or k not in skip_topics)
    }
    if not active_prompts:
        return {}, [], None
    rubrics_desc = "\n".join(f'- "{k}": {v}' for k, v in active_prompts.items())
    is_global_bucket = (not region or region == "all")
    region_note = (
        "Регион источника: ОБЩИЙ / ФЕДЕРАЛЬНЫЙ (all) — посты могут относиться к разным городам России и Абхазии."
        if is_global_bucket
        else f"Регион источника: {region}."
    )

    if is_global_bucket:
        geo_rules = (
            "3.2. АВТО-ГЕОЛОКАЦИЯ ДЛЯ РЕГИОНАЛЬНЫХ РУБРИК (local_clubs, deals и deals_urgent):\n"
            "   Так как источник федеральный (region=all), обязательно определяй город/регион каждого события или локальной акции "
            "и записывай в JSON под ключом с кодом региона через двоеточие: \"local_clubs:<код>\", \"deals:<код>\" или \"deals_urgent:<код>\".\n"
            "   Доступные коды регионов:\n"
            "   - \"sochi_abhazia\" (Сочи, Адлер, Сириус, Красная Поляна, Гагра, Сухум, Абхазия)\n"
            "   - \"msk\" (Москва, Московская область, Крылатское, Подмосковье, Дмитров, Волоколамск, Серпухов, Коломна и др.)\n"
            "   - \"spb\" (Санкт-Петербург, Ленинградская область, Выборг, Зеленогорск, Пушкин и др.)\n"
            "   - \"krasnodar\" (Краснодар, Краснодарский край, Геленджик, Новороссийск, Анапа, Горячий Ключ, Адыгея, Ростов-на-Дону)\n"
            "   - \"other\" (конкретные другие города РФ/СНГ: Казань, Екатеринбург, Нижний Новгород, Самара, Новосибирск, Минск и др.)\n"
            "   - \"all\" (ТОЛЬКО для федеральных онлайн-акций/доставки по всей РФ без привязки к городу, например \"deals:all\").\n"
            "   Пример ключей: \"local_clubs:msk\", \"local_clubs:spb\", \"deals:all\".\n"
        )
    else:
        geo_rules = (
            f"3.2. Регион источника задан ({region}) — используй обычные ключи \"local_clubs\", \"deals\" и \"deals_urgent\".\n"
        )

    priority_channels = {"abhazbandnews", "liferidelife"}
    sorted_posts = sorted(posts, key=lambda x: (0 if x.get("channel") in priority_channels else 1))
    posts_blob_parts: List[str] = []
    for i, p in enumerate(sorted_posts[:45], 1):
        photo_mark = " [есть фото]" if p.get("has_photo") else ""
        posts_blob_parts.append(f"Пост {i} (@{p['channel']}, {p['url']}{photo_mark}):\n{p['text']}")
    posts_blob = "\n\n---\n\n".join(posts_blob_parts)

    briefs_block = ""
    if source_briefs:
        b_lines = "\n".join(f"- @{ch}: {txt}" for ch, txt in source_briefs.items())
        briefs_block = (
            "\n\nПАРТНЁРСКИЕ БРИФЫ (ПРИОРИТЕТНЫЕ ПРАВИЛА ДЛЯ КОНКРЕТНЫХ КАНАЛОВ — "
            "если есть посты из этих каналов, обязательно учитывай их пожелания, даже если в посте нет прямой скидки, "
            "и нативно раскладывай по подходящим рубрикам):\n"
            f"{b_lines}\n"
        )
    today_str = _today_msk_str()
    prompt = (
        "Ты главный редактор велоклуба Abhaz Band. Тебе пришли свежие посты из Telegram-каналов и RSS.\n"
        "Твоя задача — разложить полезные посты по подходящим рубрикам (с учётом геолокации) и одновременно "
        "извлечь все предстоящие живые и онлайн-события в структурированный индекс.\n\n"
        f"СЕГОДНЯШНЯЯ ДАТА: {today_str} (МСК).\n"
        "ЖЁСТКИЙ ФИЛЬТР АКТУАЛЬНОСТИ ПО ДАТАМ: полностью отбрасывай любые акции, скидки, распродажи, "
        "выезды, гонки и анонсы, даты проведения которых УЖЕ ПРОШЛИ до сегодняшней даты (например, акции, "
        "закончившиеся вчера или ранее). Оставляй только действующие сегодня/в будущем предложения и актуальные новости.\n\n"
        f"{region_note}{briefs_block}\n\n"
        "ДОСТУПНЫЕ РУБРИКИ:\n"
        f"{rubrics_desc}\n\n"
        "СТРОГИЕ ПРАВИЛА:\n"
        "1. Верни ТОЛЬКО валидный JSON-объект вида:\n"
        "   {\"drafts\": {\"road\": \"...\", \"local_clubs:msk\": \"...\", \"deals:all\": \"...\"}, \"events\": [...]}\n"
        "2. В объект \"drafts\" включай ТОЛЬКО те рубрики, для которых реально нашлись подходящие посты. "
        "Если подходящих постов нет вообще — верни {\"drafts\": {}, \"events\": []}.\n"
        "3. СТРОГАЯ ИЗОЛЯЦИЯ АКЦИЙ И СКИДОК: ЛЮБОЙ пост со скидкой, распродажей, промокодом или спецпредложением магазина ЗАПРЕЩЕНО помещать в road, gravel, tech_road, tech_gravel, nutrition, local_clubs или online — его место ТОЛЬКО в deals или deals_urgent!\n"
        "3.0. СОРТИРОВКА АКЦИЙ ПО СРОКУ ДЕЙСТВИЯ: если в посте есть скидка, акция или промокод:\n"
        "   - срок действия ЯВНО короткий (1–3 дня от сегодняшней даты: только сегодня, до завтра, на выходные) -> \"deals_urgent\" (или \"deals_urgent:<код>\");\n"
        "   - срок действия 4 дня и больше (неделя+, сезонная, постоянный промокод) ИЛИ срок не указан -> \"deals\" (или \"deals:<код>\").\n"
        "3.1. ПРИОРИТЕТ: При пересечении мероприятий по датам или похожих предложений ВСЕГДА отдавай приоритет "
        "событиям и продуктам Abhaz Band и Life Ride Life (ставь их первыми, но сторонние локальные выезды Сочи/Адлера и других клубов НЕ удаляй — упоминай их следом).\n"
        f"{geo_rules}"
        "4. Внутри значения каждой рубрики в \"drafts\" пиши от 1 до 5 пунктов, каждый с новой строки в формате: "
        "Короткий заголовок: 1–2 конкретных предложения без воды + ссылка именно на ЭТОТ пост. "
        "НИКОГДА не копируй одну и ту же ссылку в разные пункты; если у пункта нет своей ссылки — оставляй без ссылки.\n"
        "5. НЕ используй Markdown (**, __, ##, *) и HTML-теги — только чистый текст.\n"
        "6. В массив \"events\" добавь ТОЛЬКО открытые любительские старты, гонки, заезды и онлайн-гонки в РФ/Абхазии, куда обычный райдер может зарегистрироваться и поехать "
        "(не прошедшие до сегодняшней даты — ВКЛЮЧАЯ дальние любительские гонки на 2027 год). СТРОГО ЗАПРЕЩЕНО добавлять в events мировые про-гонки (Кубок мира UCI, Тур де Франс, Джиро, Вуэльта, новости о про-гонщиках) и зарубежные про-старты! Формат каждого элемента:\n"
        "   {\"title\": \"Название\", \"region\": \"sochi_abhazia|msk|spb|krasnodar|other|all\", "
        "\"discipline\": \"road|gravel|mtb|online|all\", \"event_date\": \"YYYY-MM-DD или null\", "
        "\"date_display\": \"5 декабря (сб)\", \"summary\": \"1 короткое предложение с местом/форматом\", "
        "\"source_channel\": \"username\", \"source_url\": \"https://...\"}\n\n"
        "СЫРЫЕ ПОСТЫ:\n"
        f"{posts_blob}"
    )

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.4,
            "maxOutputTokens": 4500,
            "responseMimeType": "application/json",
        },
    }
    parsed, err = await _call_gemini_json_with_retry(session, api_key, model, payload, timeout=50, err_prefix="Gemini API", models_override=_get_aggregator_models_chain())
    if err or not isinstance(parsed, dict):
        return {}, [], err or "Gemini вернул не JSON-объект."

    raw_drafts = parsed.get("drafts") if isinstance(parsed.get("drafts"), dict) else parsed
    raw_events = parsed.get("events") if isinstance(parsed.get("events"), list) else []

    result: Dict[str, str] = {}
    allowed_base_keys = set(active_prompts.keys())
    for k, v in raw_drafts.items():
        if not isinstance(v, str) or not v.strip() or v.strip().upper() == "EMPTY":
            continue
        key_clean = str(k).strip().lower()
        base_k = key_clean.split(":", 1)[0].strip()
        if base_k not in allowed_base_keys:
            continue
        cleaned = _deduplicate_urls_in_digest(re.sub(r"\*\*(.*?)\*\*", r"\1", v.strip()).replace("\\n", "\n"))
        if ":" in key_clean and base_k in REGIONAL_TOPICS:
            reg_part = _sanitize_region_code(key_clean.split(":", 1)[1], fallback="all")
            result[f"{base_k}:{reg_part}"] = cleaned
        else:
            result[base_k] = cleaned

    if only_topic_filter and only_topic_filter.strip().lower() not in EVENT_RELEVANT_TOPICS:
        events_out = []
    else:
        events_out = _normalize_extracted_events(raw_events, default_region=region or "all")
    return result, events_out, None


async def generate_regional_split_and_events(
    session: ClientSession,
    topic: str,
    region: str,
    posts: List[dict],
    source_briefs: Optional[Dict[str, str]] = None,
) -> Tuple[Dict[str, str], List[Dict[str, Any]], Optional[str]]:
    """
    Для выделенных источников local_clubs / deals / online:
    если region == 'all' и topic in REGIONAL_TOPICS — раскладывает по регионам;
    одновременно извлекает предстоящие события в events_index.
    """
    api_key = os.getenv("GEMINI_API_KEY", GEMINI_API_KEY).strip()
    model = os.getenv("GEMINI_MODEL", GEMINI_MODEL).strip() or "gemini-3-flash-preview"
    if not api_key:
        return {}, [], "Не задан GEMINI_API_KEY."

    topic_guide = TOPIC_PROMPTS.get(topic, "")
    is_global_regional = (topic in REGIONAL_TOPICS and (not region or region == "all"))
    posts_blob = "\n\n---\n\n".join(
        f"Пост {i} (@{p['channel']}, {p['url']}):\n{p['text']}" for i, p in enumerate(posts[:25], 1)
    )
    briefs_block = ""
    if source_briefs:
        b_lines = "\n".join(f"- @{ch}: {txt}" for ch, txt in source_briefs.items())
        briefs_block = f"\nПАРТНЁРСКИЕ БРИФЫ:\n{b_lines}\n"

    today_str = _today_msk_str()
    if topic == "deals":
        if is_global_regional:
            bucket_instr = (
                "Раздели акции по сроку действия и регионам в объекте \"drafts\":\n"
                "- Если акция/скидка действует ЯВНО короткий срок (1–3 дня от сегодняшней даты: только сегодня, до завтра, на ближайшие выходные) — "
                "кладёшь под ключ \"deals_urgent:<код>\".\n"
                "- Если акция действует 4+ дня (неделя, месяц, сезонная, постоянный промокод) ИЛИ срок не указан — "
                "кладёшь под ключ \"deals:<код>\".\n"
                "Где <код> региона один из: sochi_abhazia, msk, spb, krasnodar, other, all.\n"
            )
        else:
            eff_r = region or "all"
            bucket_instr = (
                "Раздели акции по сроку действия в объекте \"drafts\":\n"
                f"- Срок ЯВНО 1–3 дня от сегодняшней даты -> ключ \"deals_urgent:{eff_r}\".\n"
                f"- Срок 4+ дня (неделя и более) ИЛИ срок не указан -> ключ \"deals:{eff_r}\".\n"
            )
    elif is_global_regional:
        bucket_instr = (
            f"Разложи пункты рубрики \"{topic}\" по регионам в объекте \"drafts\" с ключами \"{topic}:<код>\", "
            "где <код> один из: sochi_abhazia, msk, spb, krasnodar, other, all.\n"
        )
    else:
        eff_r = region or "all"
        bucket_instr = f"Запиши готовый текст рубрики в \"drafts\" под ключом \"{topic}:{eff_r}\".\n"

    prompt = (
        "Ты главный редактор велоклуба Abhaz Band.\n"
        f"СЕГОДНЯШНЯЯ ДАТА: {today_str} (МСК). Отбрасывай все прошедшие до сегодняшней даты события и акции.\n"
        f"РУБРИКА: {topic} ({topic_guide})\n"
        f"{briefs_block}\n"
        f"{bucket_instr}"
        "Также извлеки в массив \"events\" ТОЛЬКО открытые любительские старты, гонки и заезды в РФ/Абхазии (без мировых про-гонок UCI и новостей о про-гонщиках).\n"
        "Правила текста: 1–5 пунктов, каждый с новой строки (Короткий заголовок: суть + ссылка), без Markdown (**, ##, *) и HTML.\n\n"
        "ВЕРНИ СТРОГО JSON:\n"
        "{\"drafts\": {\"...\": \"...\"}, \"events\": [{\"title\": \"...\", \"region\": \"sochi_abhazia|msk|spb|krasnodar|other|all\", "
        "\"discipline\": \"road|gravel|mtb|online|all\", \"event_date\": \"YYYY-MM-DD или null\", "
        "\"date_display\": \"5 декабря (сб)\", \"summary\": \"...\", \"source_channel\": \"...\", \"source_url\": \"https://...\"}]}\n\n"
        "СЫРЫЕ ПОСТЫ:\n"
        f"{posts_blob}"
    )

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.4,
            "maxOutputTokens": 3200,
            "responseMimeType": "application/json",
        },
    }
    parsed, err = await _call_gemini_json_with_retry(
        session, api_key, model, payload, timeout=45, err_prefix="Gemini Regional/Events", models_override=_get_aggregator_models_chain()
    )
    if err or not isinstance(parsed, dict):
        return {}, [], err or "Некорректный JSON."
    raw_drafts = parsed.get("drafts") if isinstance(parsed.get("drafts"), dict) else {}
    out_drafts: Dict[str, str] = {}
    for k, v in raw_drafts.items():
        if not isinstance(v, str) or not v.strip() or v.strip().upper() == "EMPTY":
            continue
        cleaned = _deduplicate_urls_in_digest(re.sub(r"\*\*(.*?)\*\*", r"\1", v.strip()).replace("\\n", "\n"))
        if ":" in k:
            b_k, r_k = k.split(":", 1)
            out_drafts[f"{b_k.strip().lower()}:{_sanitize_region_code(r_k, fallback=region or 'all')}"] = cleaned
        else:
            out_drafts[f"{k.strip().lower()}:{region or 'all'}"] = cleaned
    events_out = _normalize_extracted_events(parsed.get("events"), default_region=region or "all")
    return out_drafts, events_out, None


# ==================== РЕЖИМ КОПИЛКИ (ОБЪЕДИНЕНИЕ ЧЕРНОВИКОВ) ====================
async def merge_drafts_with_gemini(
    session: ClientSession,
    topic: str,
    region: str,
    existing_text: str,
    new_text: str,
) -> Tuple[Optional[str], Optional[str]]:
    """Объединяет уже накопленный черновик с новыми пунктами, убирая дубли и устаревшие даты (до 5 пунктов)."""
    api_key = os.getenv("GEMINI_API_KEY", GEMINI_API_KEY).strip()
    model = os.getenv("GEMINI_MODEL", GEMINI_MODEL).strip() or "gemini-3-flash-preview"
    if not api_key:
        return None, "Не задан GEMINI_API_KEY."

    today_str = _today_msk_str()
    topic_guide = TOPIC_PROMPTS.get(topic, "Велодайджест Abhaz Band.")
    prompt = (
        "Ты главный редактор велоклуба Abhaz Band. Твоя задача — объединить уже накопленный черновик дайджеста "
        "с новыми свежими пунктами в ОДИН цельный, чистый и актуальный выпуск на русском языке.\n\n"
        f"СЕГОДНЯШНЯЯ ДАТА: {today_str} (МСК).\n"
        f"РУБРИКА: {topic} ({region}).\n"
        f"ОРИЕНТИР РУБРИКИ: {topic_guide}\n\n"
        "УЖЕ НАКОПЛЕННЫЙ ЧЕРНОВИК:\n"
        f"{existing_text.strip()}\n\n"
        "НОВЫЕ СВЕЖИЕ ПУНКТЫ:\n"
        f"{new_text.strip()}\n\n"
        "СТРОГИЕ ПРАВИЛА ОБЪЕДИНЕНИЯ:\n"
        "1. Объедини оба блока в единый список из 3–5 самых сильных и свежих пунктов (максимум 5 пунктов, до ~2200 символов).\n"
        "2. Убери дубли и повторы (если одна новость есть в обоих блоках — оставь более полную и свежую версию с цифрами).\n"
        "3. Удали любые события, анонсы или акции, дата которых УЖЕ ПРОШЛА до сегодняшней даты.\n"
        "4. Сохраняй безусловный приоритет событий Abhaz Band и лотов/подводок LifeRideLife.\n"
        "5. Каждый пункт пиши с новой строки в формате: Короткий заголовок: 1–2 конкретных предложения.\n"
        "6. ОБЯЗАТЕЛЬНО сохраняй точную ссылку (URL https://...) в конце КАЖДОГО пункта, у которого она была в исходнике. "
        "СТРОГО ЗАПРЕЩЕНО удалять ссылки при сокращении текста или копировать одну и ту же ссылку в разные пункты!\n"
        "7. НЕ пиши заголовок рубрики в первой строке (никаких «Рубрика: ...»), вступлений и хэштегов. НЕ используй Markdown (**, __, ##, *) и HTML-теги."
    )

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.4, "maxOutputTokens": 1400},
    }
    out_text, err = await _call_gemini_text(session, api_key, model, payload, timeout=45, err_prefix="Gemini merge API", models_override=_get_aggregator_models_chain())
    if err or not out_text:
        return None, err
    out_text = _deduplicate_urls_in_digest(re.sub(r"\*\*(.*?)\*\*", r"\1", out_text).replace("\\n", "\n"))
    return out_text, None


async def sb_upsert_or_merge_draft(
    session: ClientSession,
    topic: str,
    region: str,
    new_content: str,
) -> Optional[dict]:
    """
    Режим копилки: если для (topic, region) уже есть открытый pending-черновик (кроме deals_urgent),
    объединяет его с new_content через Gemini и обновляет тот же черновик вместо создания дубля.
    Срочные акции (deals_urgent, 1–3 дня) сохраняются отдельным черновиком для немедленной публикации.
    """
    eff_reg = region or "all"
    if topic == "deals_urgent":
        return await sb_save_draft(session, topic, eff_reg, new_content)

    existing = await sb_find_pending_draft(session, topic, eff_reg)
    if not existing:
        return await sb_save_draft(session, topic, eff_reg, new_content)

    draft_id = int(existing["id"])
    old_text = (existing.get("content") or "").strip()
    if not old_text:
        ok = await sb_update_draft_content(session, draft_id, new_content)
        if ok:
            existing["content"] = new_content
            return existing
        return await sb_save_draft(session, topic, eff_reg, new_content)

    merged_text, m_err = await merge_drafts_with_gemini(session, topic, eff_reg, old_text, new_content)
    if m_err or not merged_text:
        logging.warning(f"sb_upsert_or_merge_draft fallback ({topic}/{eff_reg}): {m_err}")
        # Фоллбэк: аккуратно дописываем, обрезая до безопасной длины
        merged_text = (old_text + "\n\n" + new_content.strip())[:3200]

    ok = await sb_update_draft_content(session, draft_id, merged_text)
    if ok:
        existing["content"] = merged_text
        existing["was_merged"] = True
        return existing
    return await sb_save_draft(session, topic, eff_reg, merged_text)


# ==================== ОСНОВНОЙ КОНВЕЙЕР СБОРА ====================
GEMINI_BATCH_SIZE = 15


def _chunk_posts(posts: List[dict], batch_size: int = GEMINI_BATCH_SIZE) -> List[List[dict]]:
    """Разбивает длинный список постов на батчи по batch_size, чтобы Gemini не обрезал JSON."""
    if not posts:
        return []
    size = max(1, int(batch_size))
    return [posts[i : i + size] for i in range(0, len(posts), size)]
async def collect_and_draft_all(
    session: ClientSession,
    topic_filter: Optional[str] = None,
) -> Tuple[List[dict], Dict[str, Any]]:
    """
    Сканирует активные sources, группирует по (topic, region), собирает черновики и индексирует события.
    Если задан topic_filter (например 'nutrition', 'tech_road', 'tech_gravel', 'deals'),
    собирает только профильные источники этой рубрики + auto-источники (с раздельными курсорами topic_cursors).
    """
    tf = (topic_filter or "").strip().lower() or None
    if COLLECT_LOCK.locked():
        return [], {
            "busy": True,
            "topic_filter": tf,
            "sources_total": 0,
            "new_posts": 0,
            "drafts_created": 0,
            "events_indexed": 0,
            "errors": [],
        }

    async with COLLECT_LOCK:
        all_sources = await sb_list_sources(session, active_only=True)
        if tf:
            sources = [
                s for s in all_sources
                if (s.get("topic") or "").strip().lower() == "auto"
                or _source_matches_topic_filter(s, tf)
            ]
        else:
            sources = all_sources

        stats: Dict[str, Any] = {
            "busy": False,
            "topic_filter": tf,
            "sources_total": len(sources),
            "new_posts": 0,
            "drafts_created": 0,
            "events_indexed": 0,
            "errors": [],
        }
        if not sources:
            return [], stats

        grouped: Dict[Tuple[str, str], List[dict]] = {}
        for src in sources:
            ch_norm = normalize_channel(src.get("channel_username") or "")
            # @liferidelife в рубрике tech используется только для нативной склейки с мировой тех-выжимкой
            if ch_norm == "liferidelife" and src.get("topic") == "tech":
                continue
            if (src.get("source_type") or "").strip().lower() == "ical":
                continue
            key = (src["topic"], src.get("region") or "all")
            grouped.setdefault(key, []).append(src)

        created_drafts: List[dict] = []
        all_extracted_events: List[Dict[str, Any]] = []

        for (topic, region), group_sources in grouped.items():
            group_posts: List[dict] = []
            updates_to_commit: List[Tuple[int, int, Dict[str, int]]] = []
            group_briefs: Dict[str, str] = {}
            group_skip_topics: set = set()
            for s_item in group_sources:
                cp = (s_item.get("custom_prompt") or "").strip()
                if cp:
                    lbl_key = format_source_label(s_item.get("channel_username") or "", s_item.get("source_type") or "channel").lstrip("@")
                    group_briefs[lbl_key] = cp

            for src in group_sources:
                base_cursor = int(src.get("last_post_id") or 0)
                t_cursors = _parse_topic_cursors(src.get("topic_cursors"))
                if topic == "auto" and tf:
                    eff_cursor = max(base_cursor, int(t_cursors.get(tf, 0)))
                else:
                    eff_cursor = base_cursor

                if src.get("source_type") == "chat":
                    posts, max_id, err = await sb_fetch_chat_posts(
                        session,
                        src["channel_username"],
                        eff_cursor,
                    )
                elif src.get("source_type") == "rss":
                    posts, max_id, err = await fetch_rss_posts(
                        session,
                        src["channel_username"],
                        eff_cursor,
                        tf if (topic == "auto" and tf) else topic,
                    )
                else:
                    posts, max_id, err = await fetch_channel_posts(
                        session,
                        src["channel_username"],
                        eff_cursor,
                        tf if (topic == "auto" and tf) else topic,
                    )
                if err:
                    stats["errors"].append(err)
                    continue
                if max_id > eff_cursor:
                    updates_to_commit.append((int(src["id"]), max_id, t_cursors))
                if topic == "auto" and not tf and posts:
                    # При общем сборе не дублируем темы, которые уже были собраны точечно до этого max_id
                    for ck, cv in t_cursors.items():
                        if cv >= max_id and max_id > 0:
                            group_skip_topics.add(ck)
                            if ck == "deals":
                                group_skip_topics.add("deals_urgent")
                group_posts.extend(posts)

            async def _commit_cursors() -> None:
                for src_id, max_id, t_cursors in updates_to_commit:
                    if topic == "auto" and tf:
                        await sb_update_source_topic_cursor(session, src_id, tf, max_id, existing_cursors=t_cursors)
                    else:
                        await sb_update_source_last_post(session, src_id, max_id)

            if not group_posts:
                await _commit_cursors()
                continue

            stats["new_posts"] += len(group_posts)

            if topic == "auto":
                batches = _chunk_posts(group_posts, GEMINI_BATCH_SIZE)
                ok_batches = 0
                any_drafts_in_group = False
                for b_idx, batch_posts in enumerate(batches, 1):
                    multi_map, ev_list, gem_err = await generate_multi_topic_drafts_with_gemini(
                        session,
                        region,
                        batch_posts,
                        source_briefs=group_briefs,
                        only_topic_filter=tf,
                        skip_topics=group_skip_topics if not tf else None,
                    )
                    if gem_err:
                        stats["errors"].append(f"auto/{region} (пачка {b_idx}/{len(batches)}): {gem_err}")
                        continue
                    ok_batches += 1
                    if ev_list:
                        all_extracted_events.extend(ev_list)
                    if not multi_map:
                        continue
                    any_drafts_in_group = True
                    for raw_sub_key, sub_text in multi_map.items():
                        if ":" in raw_sub_key:
                            sub_topic, explicit_reg = raw_sub_key.split(":", 1)
                        else:
                            sub_topic, explicit_reg = raw_sub_key, None

                        if sub_topic in ("tech_road", "tech_gravel", "tech"):
                            t_prof = "gravel" if sub_topic == "tech_gravel" else "road"
                            blended, b_info = await blend_tech_digest_with_liferidelife(session, sub_text, profile=t_prof)
                            if blended:
                                created_drafts.append(blended)
                                stats["drafts_created"] += 1
                            else:
                                saved = await sb_upsert_or_merge_draft(session, "tech", t_prof, sub_text)
                                if saved:
                                    created_drafts.append(saved)
                                    stats["drafts_created"] += 1
                                else:
                                    stats["errors"].append(f"tech/{t_prof}: {b_info.get('error') or 'ошибка сохранения черновика'}")
                            continue

                        if sub_topic in REGIONAL_TOPICS:
                            eff_region = explicit_reg if explicit_reg else (region or "all")
                        else:
                            eff_region = "all"

                        saved = await sb_upsert_or_merge_draft(session, sub_topic, eff_region, sub_text)
                        if saved:
                            created_drafts.append(saved)
                            stats["drafts_created"] += 1
                        else:
                            stats["errors"].append(f"{sub_topic}/{eff_region}: не удалось сохранить черновик в digest_drafts")
                if ok_batches == len(batches):
                    await _commit_cursors()
                    if not any_drafts_in_group and not tf:
                        logging.info(f"auto/{region}: Gemini не нашёл постов под рубрики (EMPTY)")
                continue

            if topic in ("local_clubs", "deals", "online"):
                batches = _chunk_posts(group_posts, GEMINI_BATCH_SIZE)
                ok_batches = 0
                any_drafts_in_group = False
                for b_idx, batch_posts in enumerate(batches, 1):
                    reg_map, ev_list, gem_err = await generate_regional_split_and_events(
                        session, topic, region, batch_posts, source_briefs=group_briefs
                    )
                    if gem_err:
                        stats["errors"].append(f"{topic}/{region} (пачка {b_idx}/{len(batches)}): {gem_err}")
                        continue
                    ok_batches += 1
                    if ev_list and (not tf or tf in EVENT_RELEVANT_TOPICS):
                        all_extracted_events.extend(ev_list)
                    if not reg_map:
                        continue
                    any_drafts_in_group = True
                    for r_key, r_text in reg_map.items():
                        t_part, reg_part = r_key.split(":", 1) if ":" in r_key else (topic, region or "all")
                        saved = await sb_upsert_or_merge_draft(session, t_part, reg_part, r_text)
                        if saved:
                            created_drafts.append(saved)
                            stats["drafts_created"] += 1
                        else:
                            stats["errors"].append(f"{t_part}/{reg_part}: не удалось сохранить черновик в digest_drafts")
                if ok_batches == len(batches):
                    await _commit_cursors()
                    if not any_drafts_in_group:
                        logging.info(f"{topic}/{region}: Gemini отфильтровал посты (EMPTY)")
                continue

            draft_text, gem_err = await generate_digest_with_gemini(session, topic, region, group_posts, source_briefs=group_briefs)
            if gem_err:
                stats["errors"].append(f"{topic}/{region}: {gem_err}")
                continue

            await _commit_cursors()

            if draft_text == "EMPTY":
                logging.info(f"{topic}/{region}: Gemini отфильтровал посты (EMPTY — нет подходящих под рубрику)")
            elif draft_text:
                eff_tech_prof = (
                    "road" if tf == "tech_road"
                    else ("gravel" if tf == "tech_gravel" else (region if region in ("road", "gravel") else None))
                )
                if topic == "tech" and eff_tech_prof in ("road", "gravel"):
                    blended, b_info = await blend_tech_digest_with_liferidelife(session, draft_text, profile=eff_tech_prof)
                    if blended:
                        created_drafts.append(blended)
                        stats["drafts_created"] += 1
                    else:
                        saved = await sb_upsert_or_merge_draft(session, topic, eff_tech_prof, draft_text)
                        if saved:
                            created_drafts.append(saved)
                            stats["drafts_created"] += 1
                        else:
                            stats["errors"].append(f"{topic}/{eff_tech_prof}: {b_info.get('error') or 'ошибка сохранения черновика'}")
                else:
                    saved = await sb_upsert_or_merge_draft(session, topic, region, draft_text)
                    if saved:
                        created_drafts.append(saved)
                        stats["drafts_created"] += 1
                    else:
                        stats["errors"].append(f"{topic}/{region}: не удалось сохранить черновик в digest_drafts (проверь таблицу в Supabase)")

        if all_extracted_events:
            indexed_cnt = await sb_upsert_events_index(session, all_extracted_events)
            stats["events_indexed"] = indexed_cnt

        dedup_map: Dict[int, dict] = {}
        for d in created_drafts:
            did = int(d.get("id") or 0)
            if did:
                dedup_map[did] = d
        final_drafts = list(dedup_map.values()) if dedup_map else created_drafts
        stats["drafts_created"] = len(final_drafts)
        return final_drafts, stats


# ==================== НАТИВНАЯ СКЛЕЙКА TECH + @LIFERIDELIFE ====================
async def blend_tech_digest_with_liferidelife(
    session: ClientSession,
    world_tech_text: str,
    profile: str = "road",
) -> Tuple[Optional[dict], Dict[str, Any]]:
    """
    Объединяет мировую тех-выжимку (патенты, тесты, азиатский R&D) со свежими постами из @liferidelife
    строго под выбранный профиль (road или gravel) и сохраняет черновик в digest_drafts
    с topic='tech' и region=profile ('road' | 'gravel').
    """
    eff_profile = "gravel" if str(profile).strip().lower() == "gravel" else "road"
    api_key = os.getenv("GEMINI_API_KEY", GEMINI_API_KEY).strip()
    model = os.getenv("GEMINI_MODEL", GEMINI_MODEL).strip() or "gemini-3-flash-preview"
    info: Dict[str, Any] = {"lrl_posts": 0, "profile": eff_profile, "error": None}
    if not api_key:
        info["error"] = "Не задан GEMINI_API_KEY в Environment Variables на Render."
        return None, info

    # Берём свежую ленту @liferidelife (last_post_id=1 возвращает последние ~15–20 постов с веб-страницы,
    # чтобы шоссейный выпуск не «сжигал» гравийные лоты и наоборот)
    lrl_posts, _max_id, fetch_err = await fetch_channel_posts(session, "liferidelife", 1, "tech")
    if fetch_err:
        logging.warning(f"blend_tech_digest_with_liferidelife fetch @liferidelife: {fetch_err}")
        lrl_posts = []

    info["lrl_posts"] = len(lrl_posts)

    if eff_profile == "gravel":
        profile_title = "Гравел / Олл-роуд"
        profile_filter = (
            "Отбирай из @liferidelife ТОЛЬКО гравийные велосипеды, олл-роуд, циклокросс, "
            "гравийные группсеты (GRX, Apex/Rival/Force XPLR), колёса и покрышки 38–50 мм. "
            "Чистые шоссейники НЕ бери!"
        )
        fallback_hint = "подбору гравийника, геометрии или комплектующих для гравела"
    else:
        profile_title = "Шоссе"
        profile_filter = (
            "Отбирай из @liferidelife ТОЛЬКО шоссейные велосипеды (аэро, горняки, эндуранс), "
            "шоссейные группсеты (105/Ultegra/Dura-Ace Di2, SRAM AXS, WheelTop/L-TWOO) и шоссейные колёса. "
            "Гравийники и МТБ НЕ бери!"
        )
        fallback_hint = "подбору шоссейника, ростовки, геометрии или апгрейда на электронику"

    if lrl_posts:
        lrl_blob = "\n\n---\n\n".join(
            f"Лот {i} ({p['url']}):\n{p['text']}" for i, p in enumerate(lrl_posts[-12:], 1)
        )
        lrl_instruction = (
            f"СВЕЖИЕ ПОСТЫ ИЗ КАНАЛА ПАРТНЁРА @liferidelife (профиль выпуска: {profile_title}):\n"
            f"{lrl_blob}\n\n"
            f"ФИЛЬТР ПРОФИЛЯ: {profile_filter}\n"
            "ЗАДАЧА ПО СВЯЗКЕ: если среди постов есть 1–2 подходящих лота под этот профиль, "
            "нативно и органично вплети их в конце выпуска (пункты 4–5). Свяжи их с темой выпуска "
            "или обыграй через класс байка, сценарий катания и рост райдера (например: "
            "«К слову о входе в беспроводную электронику...», «На рост 180–185 для горных кэмпов...»). "
            "СТРОГО избегай канцеляризмов («цена составляет», «стоимость равна», «ознакомиться можно по ссылке»). "
            "Вплетай цену и ссылку на пост естественно.\n"
            "Если среди постов НЕТ ни одного лота под нужный профиль — НЕ выдумывай велосипеды и НЕ подставляй "
            f"байк другого класса; вместо этого дай 1 короткую практическую рекомендацию по {fallback_hint} "
            "через бота LifeRideLife (https://t.me/liferidelife_bot/app)."
        )
    else:
        lrl_instruction = (
            "Свежих постов из @liferidelife сейчас не получено. "
            "НЕ выдумывай конкретные велосипеды или цены. Вместо этого в самом конце (последним коротким пунктом) "
            f"сделай 1 мягкую практическую рекомендацию по {fallback_hint} "
            "через бота LifeRideLife (https://t.me/liferidelife_bot/app)."
        )

    today_str = _today_msk_str()
    prompt = (
        f"Ты главный редактор велоклуба Abhaz Band. Собери цельный экспертный выпуск рубрики "
        f"«Железо и тесты • {profile_title}» на русском языке из двух частей: мировой тех-выжимки и нативной подводки к LifeRideLife.\n\n"
        f"СЕГОДНЯШНЯЯ ДАТА: {today_str} (МСК).\n\n"
        "ЧАСТЬ 1 — МИРОВАЯ ТЕХ-ВЫЖИМКА (сохрани все ключевые цифры, модели, патенты, выводы и ОБЯЗАТЕЛЬНО точную ссылку https://... у каждого пункта, "
        "аккуратно оформи в 2–3 лаконичных пункта без воды):\n"
        f"{world_tech_text.strip()}\n\n"
        f"ЧАСТЬ 2 — {lrl_instruction}\n\n"
        "СТРОГИЕ ПРАВИЛА ФОРМАТА:\n"
        "1. Выдай ТОЛЬКО готовые пункты дайджеста (всего 3–5 пунктов). Без вступлений, хэштегов и заключений.\n"
        "2. Каждый пункт пиши с новой строки в формате: Короткий заголовок: 1–2 конкретных предложения.\n"
        "3. ОБЯЗАТЕЛЬНЫЕ ССЫЛКИ: в конце КАЖДОГО пункта (и из мировой выжимки, и каждого велосипеда/лота из @liferidelife) ОБЯЗАТЕЛЬНО ставь точную ссылку на исходный пост (https://...). Не выдумывай URL и не копируй одну ссылку в разные пункты.\n"
        "4. НЕ используй Markdown (никаких **, __, ##, * в начале строки) и HTML-теги — только чистый текст.\n"
        "5. Общий объём — до 1800–2200 символов, чтобы выпуск читался на одном дыхании."
    )

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.5, "maxOutputTokens": 1400},
    }
    out_text, err = await _call_gemini_text(session, api_key, model, payload, timeout=45, err_prefix="Gemini API", models_override=_get_aggregator_models_chain())
    if err or not out_text:
        info["error"] = err or "Gemini вернул пустой ответ."
        return None, info
    out_text = _deduplicate_urls_in_digest(re.sub(r"\*\*(.*?)\*\*", r"\1", out_text).replace("\\n", "\n"))

    saved = await sb_upsert_or_merge_draft(session, "tech", eff_profile, out_text)
    if not saved:
        info["error"] = "Не удалось сохранить черновик в digest_drafts."
        return None, info

    return saved, info


def draft_review_keyboard(draft_id: int) -> Dict[str, Any]:
    return {
        "inline_keyboard": [
            [{"text": "✅ В расписание (по часам юзеров)", "callback_data": f"ag_pub_sched:{draft_id}"}],
            [{"text": "🚀 Опубликовать и отправить сейчас", "callback_data": f"ag_pub_now:{draft_id}"}],
            [{"text": "🔍 Сравнить с прошлым выпуском", "callback_data": f"ag_cmp_last:{draft_id}"}],
            [
                {"text": "✏️ Редактировать", "callback_data": f"ag_edit:{draft_id}"},
                {"text": "🗑 Пропустить", "callback_data": f"ag_skip:{draft_id}"},
            ],
        ]
    }
# ==================== КОНСЬЕРЖ, ПАМЯТЬ И САМООБУЧЕНИЕ ====================
_RU_WEEKDAYS_FULL = [
    "понедельник",
    "вторник",
    "среда",
    "четверг",
    "пятница",
    "суббота",
    "воскресенье",
]


def _today_msk_full_str() -> str:
    now = datetime.datetime.now(MSK_TZ)
    wd = _RU_WEEKDAYS_FULL[now.weekday()]
    return f"{wd}, {now.strftime('%d.%m.%Y, %H:%M')} (МСК)"


def _infer_knowledge_title(content: str, explicit_title: str = "") -> str:
    if explicit_title and explicit_title.strip():
        return explicit_title.strip()[:120]
    first_line = (content or "").strip().splitlines()[0].strip() if (content or "").strip() else "Заметка"
    colon_idx = first_line.find(":")
    if 0 < colon_idx <= 80:
        return first_line[:colon_idx].strip()
    return (first_line[:77] + "…") if len(first_line) > 80 else first_line


async def sb_list_knowledge(
    session: ClientSession,
    active_only: bool = True,
    limit: int = 40,
) -> List[dict]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return []
    url = f"{SUPABASE_URL}/rest/v1/bot_knowledge?order=id.desc&limit={int(limit)}"
    if active_only:
        url += "&is_active=eq.true"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data if isinstance(data, list) else []
    except Exception as exc:
        logging.warning(f"sb_list_knowledge error: {exc}")
    return []


async def sb_get_knowledge(session: ClientSession, item_id: int) -> Optional[dict]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return None
    url = f"{SUPABASE_URL}/rest/v1/bot_knowledge?id=eq.{int(item_id)}&limit=1"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data[0] if isinstance(data, list) and data else None
    except Exception as exc:
        logging.warning(f"sb_get_knowledge error: {exc}")
    return None


async def sb_add_knowledge(
    session: ClientSession,
    content: str,
    topic: str = "general",
    region: str = "all",
    title: str = "",
) -> Tuple[Optional[dict], str]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return None, "Не заданы SUPABASE_URL или SUPABASE_SERVICE_KEY."
    clean_body = (content or "").strip()[:2500]
    if not clean_body:
        return None, "Пустой текст заметки."
    clean_title = _infer_knowledge_title(clean_body, title)
    url = f"{SUPABASE_URL}/rest/v1/bot_knowledge"
    payload = {
        "topic": (topic or "general").strip()[:40],
        "region": (region or "all").strip()[:80],
        "title": clean_title,
        "content": clean_body,
        "is_active": True,
    }
    try:
        async with session.post(url, headers=_sb_headers(), json=payload, timeout=15) as resp:
            if resp.status in (200, 201):
                data = await resp.json()
                return (data[0] if isinstance(data, list) and data else None), "OK"
            txt = await resp.text()
            return None, f"Supabase {resp.status}: {txt[:200]}"
    except Exception as exc:
        return None, str(exc)


async def sb_update_knowledge(
    session: ClientSession,
    item_id: int,
    content: Optional[str] = None,
    title: Optional[str] = None,
    region: Optional[str] = None,
    topic: Optional[str] = None,
) -> bool:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False
    upd: Dict[str, Any] = {}
    if content is not None:
        clean_body = content.strip()[:2500]
        if not clean_body:
            return False
        upd["content"] = clean_body
        upd["title"] = _infer_knowledge_title(clean_body, title or "")
    elif title is not None and title.strip():
        upd["title"] = title.strip()[:120]
    if region is not None:
        upd["region"] = (region.strip().lower() or "all")[:80]
    if topic is not None:
        upd["topic"] = (topic.strip().lower() or "general")[:40]
    if not upd:
        return False
    url = f"{SUPABASE_URL}/rest/v1/bot_knowledge?id=eq.{int(item_id)}"
    try:
        async with session.patch(url, headers=_sb_headers(), json=upd, timeout=15) as resp:
            return resp.status in (200, 204)
    except Exception as exc:
        logging.warning(f"sb_update_knowledge error: {exc}")
        return False


async def sb_delete_knowledge(session: ClientSession, item_id: int) -> bool:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False
    url = f"{SUPABASE_URL}/rest/v1/bot_knowledge?id=eq.{int(item_id)}"
    try:
        async with session.delete(url, headers=_sb_headers(), timeout=15) as resp:
            return resp.status in (200, 204)
    except Exception as exc:
        logging.warning(f"sb_delete_knowledge error: {exc}")
        return False


async def sb_list_gaps(
    session: ClientSession,
    status: str = "open",
    limit: int = 20,
) -> List[dict]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return []
    url = f"{SUPABASE_URL}/rest/v1/concierge_gaps?order=ask_count.desc,updated_at.desc&limit={int(limit)}"
    if status:
        url += f"&status=eq.{urllib.parse.quote(status)}"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data if isinstance(data, list) else []
    except Exception as exc:
        logging.warning(f"sb_list_gaps error: {exc}")
    return []


async def sb_get_gap(session: ClientSession, gap_id: int) -> Optional[dict]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return None
    url = f"{SUPABASE_URL}/rest/v1/concierge_gaps?id=eq.{int(gap_id)}&limit=1"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data[0] if isinstance(data, list) and data else None
    except Exception as exc:
        logging.warning(f"sb_get_gap error: {exc}")
    return None


def _norm_question_words(text: str) -> set:
    words = re.findall(r"[a-zа-яё0-9]{3,}", (text or "").lower())
    return set(words)


async def sb_log_concierge_gap(
    session: ClientSession,
    user_id: int,
    username: str,
    region: str,
    question: str,
    reason_type: str = "knowledge",
    reason_note: str = "",
) -> Optional[dict]:
    """Логирует незакрытый вопрос в concierge_gaps (склеивая похожие вопросы через ask_count)."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return None
    clean_q = (question or "").strip()[:500]
    if not clean_q:
        return None
    eff_reg = (region or "all").strip().lower()[:60]
    eff_type = reason_type if reason_type in ("source", "knowledge", "partner") else "knowledge"
    clean_note = (reason_note or "").strip()[:400]
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()

    q_words = _norm_question_words(clean_q)
    existing_gaps = await sb_list_gaps(session, status="open", limit=35)
    for g in existing_gaps:
        if (g.get("region") or "all").strip().lower() != eff_reg:
            continue
        g_q = (g.get("question") or "").strip()
        if g_q.lower() == clean_q.lower():
            matched = True
        else:
            g_words = _norm_question_words(g_q)
            if q_words and g_words:
                inter = len(q_words & g_words)
                union = len(q_words | g_words)
                matched = (inter / union) >= 0.55 if union else False
            else:
                matched = False
        if matched:
            gid = int(g["id"])
            new_cnt = int(g.get("ask_count") or 1) + 1
            url_p = f"{SUPABASE_URL}/rest/v1/concierge_gaps?id=eq.{gid}"
            patch_body: Dict[str, Any] = {"ask_count": new_cnt, "updated_at": now_iso}
            if clean_note and not g.get("reason_note"):
                patch_body["reason_note"] = clean_note
            try:
                async with session.patch(url_p, headers=_sb_headers(), json=patch_body, timeout=15) as resp:
                    if resp.status in (200, 204):
                        g["ask_count"] = new_cnt
                        return g
            except Exception as exc:
                logging.warning(f"sb_log_concierge_gap patch error: {exc}")
            return g

    url = f"{SUPABASE_URL}/rest/v1/concierge_gaps"
    payload = {
        "user_id": int(user_id) if user_id else None,
        "username": (username or "")[:80],
        "region": eff_reg,
        "question": clean_q,
        "reason_type": eff_type,
        "reason_note": clean_note,
        "ask_count": 1,
        "status": "open",
        "updated_at": now_iso,
    }
    try:
        async with session.post(url, headers=_sb_headers(), json=payload, timeout=15) as resp:
            if resp.status in (200, 201):
                data = await resp.json()
                return data[0] if isinstance(data, list) and data else None
    except Exception as exc:
        logging.warning(f"sb_log_concierge_gap insert error: {exc}")
    return None


async def sb_update_gap_status(session: ClientSession, gap_id: int, status: str) -> bool:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    url = f"{SUPABASE_URL}/rest/v1/concierge_gaps?id=eq.{int(gap_id)}"
    try:
        async with session.patch(
            url,
            headers=_sb_headers(),
            json={"status": status, "updated_at": now_iso},
            timeout=15,
        ) as resp:
            return resp.status in (200, 204)
    except Exception as exc:
        logging.warning(f"sb_update_gap_status error: {exc}")
        return False


async def sb_delete_gap(session: ClientSession, gap_id: int) -> bool:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False
    url = f"{SUPABASE_URL}/rest/v1/concierge_gaps?id=eq.{int(gap_id)}"
    try:
        async with session.delete(url, headers=_sb_headers(), timeout=15) as resp:
            return resp.status in (200, 204)
    except Exception as exc:
        logging.warning(f"sb_delete_gap error: {exc}")
        return False


async def sb_list_digests_context(session: ClientSession, limit: int = 16) -> List[dict]:
    """Возвращает последние опубликованные выпуски дайджестов для контекста консьержа."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return []
    url = f"{SUPABASE_URL}/rest/v1/digests?order=id.desc&limit={int(limit)}"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data if isinstance(data, list) else []
    except Exception as exc:
        logging.warning(f"sb_list_digests_context error: {exc}")
    return []


async def sb_upsert_events_index(session: ClientSession, events: List[Dict[str, Any]]) -> int:
    """Сохраняет или обновляет структурированные события в таблице events_index (безопасно при отсутствии таблицы)."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY or not events:
        return 0
    deduped: Dict[str, Dict[str, Any]] = {}
    for ev in events:
        dk = str(ev.get("dedup_key") or "").strip()
        if dk:
            deduped[dk] = ev
    if not deduped:
        return 0

    url = f"{SUPABASE_URL}/rest/v1/events_index?on_conflict=dedup_key"
    rows = list(deduped.values())
    try:
        async with session.post(url, headers=_sb_headers(), json=rows, timeout=20) as resp:
            if resp.status in (200, 201):
                data = await resp.json()
                return len(data) if isinstance(data, list) else len(rows)
            txt = await resp.text()
            logging.warning(f"sb_upsert_events_index HTTP {resp.status}: {txt[:200]}")
    except Exception as exc:
        logging.warning(f"sb_upsert_events_index error: {exc}")
    return 0


async def sb_list_upcoming_events(
    session: ClientSession,
    region: Optional[str] = None,
    limit: int = 35,
) -> List[dict]:
    """Возвращает актуальные (не прошедшие) события из events_index."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return []
    today_iso = datetime.datetime.now(MSK_TZ).date().isoformat()
    url = (
        f"{SUPABASE_URL}/rest/v1/events_index"
        f"?or=(event_date.is.null,event_date.gte.{today_iso})"
        f"&order=event_date.asc.nullslast,id.desc&limit={int(limit)}"
    )
    if region and region != "all":
        url += f"&region=in.({urllib.parse.quote(region)},all)"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data if isinstance(data, list) else []
    except Exception as exc:
        logging.warning(f"sb_list_upcoming_events error: {exc}")
    return []


async def sb_get_event_by_id(session: ClientSession, event_id: int) -> Optional[dict]:
    """Возвращает одно событие из events_index по его id."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return None
    url = f"{SUPABASE_URL}/rest/v1/events_index?id=eq.{int(event_id)}&limit=1"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data[0] if isinstance(data, list) and data else None
    except Exception as exc:
        logging.warning(f"sb_get_event_by_id error: {exc}")
    return None


async def sb_cleanup_past_events(session: ClientSession) -> bool:
    """Удаляет из events_index события, дата которых уже прошла по МСК."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False
    today_iso = datetime.datetime.now(MSK_TZ).date().isoformat()
    url = f"{SUPABASE_URL}/rest/v1/events_index?event_date=lt.{today_iso}"
    try:
        async with session.delete(url, headers=_sb_headers(), timeout=15) as resp:
            return resp.status in (200, 204)
    except Exception as exc:
        logging.warning(f"sb_cleanup_past_events error: {exc}")
        return False




# ==================== ПОИСК КОМПАНЬОНА И АВТО-МАТЧИНГ (ride_buddies) ====================
VALID_BUDDY_DISCIPLINES = {"road", "gravel", "mtb", "all"}


async def sb_add_ride_buddy(
    session: ClientSession,
    user_id: int,
    chat_id: int,
    display_name: str,
    username: str,
    region: str,
    discipline: str,
    ride_date_iso: str,
    details: str,
    city_note: str = "",
) -> Tuple[Optional[dict], str]:
    """Создаёт активную заявку на поиск компаньона в таблице ride_buddies."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return None, "Не заданы SUPABASE_URL или SUPABASE_SERVICE_KEY."
    clean_details = re.sub(r"[\r\n\t]+", " ", str(details or "")).strip()[:280]
    if not clean_details:
        return None, "Пустое описание выезда."
    eff_reg = _sanitize_region_code(region, fallback="sochi_abhazia")
    if eff_reg == "all":
        eff_reg = "sochi_abhazia"
    eff_disc = (discipline or "road").strip().lower()
    if eff_disc not in VALID_BUDDY_DISCIPLINES:
        eff_disc = "road"
    url = f"{SUPABASE_URL}/rest/v1/ride_buddies"
    payload = {
        "user_id": int(user_id),
        "chat_id": int(chat_id),
        "display_name": (display_name or "Райдер").strip()[:60],
        "username": (username or "").strip().lstrip("@")[:80],
        "region": eff_reg,
        "city_note": (city_note or "").strip()[:80],
        "discipline": eff_disc,
        "ride_date": ride_date_iso[:10],
        "details": clean_details,
        "status": "active",
    }
    try:
        async with session.post(url, headers=_sb_headers(), json=payload, timeout=15) as resp:
            if resp.status in (200, 201):
                data = await resp.json()
                return (data[0] if isinstance(data, list) and data else None), "OK"
            txt = await resp.text()
            logging.warning(f"sb_add_ride_buddy HTTP {resp.status}: {txt[:200]}")
            return None, f"Supabase {resp.status}: {txt[:180]}"
    except Exception as exc:
        logging.warning(f"sb_add_ride_buddy error: {exc}")
        return None, str(exc)


async def sb_list_ride_buddies(
    session: ClientSession,
    region: Optional[str] = None,
    user_id: Optional[int] = None,
    ride_date_iso: Optional[str] = None,
    limit: int = 25,
) -> List[dict]:
    """Возвращает актуальные (не прошедшие) активные заявки из ride_buddies."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return []
    today_iso = datetime.datetime.now(MSK_TZ).date().isoformat()
    url = (
        f"{SUPABASE_URL}/rest/v1/ride_buddies"
        f"?status=eq.active&ride_date=gte.{today_iso}"
        f"&order=ride_date.asc,id.desc&limit={int(limit)}"
    )
    if region and region != "all":
        url += f"&region=eq.{urllib.parse.quote(region)}"
    if user_id is not None:
        url += f"&user_id=eq.{int(user_id)}"
    if ride_date_iso:
        url += f"&ride_date=eq.{urllib.parse.quote(ride_date_iso[:10])}"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data if isinstance(data, list) else []
    except Exception as exc:
        logging.warning(f"sb_list_ride_buddies error: {exc}")
    return []


async def sb_get_ride_buddy(session: ClientSession, buddy_id: int) -> Optional[dict]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return None
    url = f"{SUPABASE_URL}/rest/v1/ride_buddies?id=eq.{int(buddy_id)}&limit=1"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data[0] if isinstance(data, list) and data else None
    except Exception as exc:
        logging.warning(f"sb_get_ride_buddy error: {exc}")
    return None


async def sb_cancel_ride_buddy(
    session: ClientSession,
    buddy_id: int,
    user_id: Optional[int] = None,
) -> bool:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False
    url = f"{SUPABASE_URL}/rest/v1/ride_buddies?id=eq.{int(buddy_id)}"
    if user_id is not None:
        url += f"&user_id=eq.{int(user_id)}"
    try:
        async with session.patch(url, headers=_sb_headers(), json={"status": "cancelled"}, timeout=15) as resp:
            return resp.status in (200, 204)
    except Exception as exc:
        logging.warning(f"sb_cancel_ride_buddy error: {exc}")
        return False


def _norm_city_stem(raw_city: str) -> str:
    """Нормализует название города для нечёткого сопоставления (Тула/Туле -> тул, Кабардинка/Кабардинке -> кабардинк)."""
    s = re.sub(r"[^a-zа-яё0-9\s-]+", "", (raw_city or "").strip().lower()).strip()
    s = re.sub(r"\s+", " ", s)
    if len(s) >= 5 and s[-1] in ("а", "я", "е", "и", "у", "ю", "ы", "ь"):
        s = s[:-1]
    return s


async def sb_find_buddy_matches(
    session: ClientSession,
    region: str,
    discipline: str,
    ride_date_iso: str,
    exclude_user_id: int,
    city_note: str = "",
) -> List[dict]:
    """
    Ищет совпадения (авто-матчинг):
    - если указан конкретный город (city_note), ищет по этому городу независимо от выбранного регионального центра;
    - если city_note не указан и регион != 'other', ищет по региону среди заявок без другого конкретного города.
    """
    my_city_norm = _norm_city_stem(city_note)
    if not my_city_norm and (region or "").strip().lower() == "other":
        return []

    same_day = await sb_list_ride_buddies(
        session,
        region=None if my_city_norm else region,
        ride_date_iso=ride_date_iso,
        limit=40 if my_city_norm else 25,
    )
    eff_disc = (discipline or "road").strip().lower()
    matches: List[dict] = []
    seen_users = set()
    for item in same_day:
        uid = int(item.get("user_id") or 0)
        if not uid or uid == int(exclude_user_id) or uid in seen_users:
            continue
        item_disc = (item.get("discipline") or "road").strip().lower()
        if not (eff_disc == "all" or item_disc == "all" or item_disc == eff_disc):
            continue

        item_city_raw = (item.get("city_note") or "").strip()
        item_city_norm = _norm_city_stem(item_city_raw)
        if my_city_norm:
            det_low = (item.get("details") or "").lower()
            city_matched = (
                (item_city_norm and (item_city_norm == my_city_norm or my_city_norm in item_city_norm or item_city_norm in my_city_norm))
                or (not item_city_norm and len(my_city_norm) >= 3 and my_city_norm in det_low)
            )
            if not city_matched:
                continue
        else:
            if item_city_norm:
                continue

        seen_users.add(uid)
        matches.append(item)
    return matches


async def sb_cleanup_past_ride_buddies(session: ClientSession) -> bool:
    """Автоматически закрывает прошедшие заявки в ride_buddies (ride_date < сегодня по МСК)."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False
    today_iso = datetime.datetime.now(MSK_TZ).date().isoformat()
    url = f"{SUPABASE_URL}/rest/v1/ride_buddies?status=eq.active&ride_date=lt.{today_iso}"
    try:
        async with session.patch(url, headers=_sb_headers(), json={"status": "expired"}, timeout=15) as resp:
            return resp.status in (200, 204)
    except Exception as exc:
        logging.warning(f"sb_cleanup_past_ride_buddies error: {exc}")
        return False


# ==================== ПЕРСОНАЛЬНЫЕ НАПОМИНАНИЯ (user_reminders) ====================
async def sb_add_user_reminder(
    session: ClientSession,
    user_id: int,
    chat_id: int,
    title: str,
    remind_at_iso: str,
    kind: str = "custom",
    city_key: Optional[str] = None,
    ride_date: Optional[str] = None,
) -> Tuple[Optional[dict], str]:
    """Создаёт персональное напоминание в таблице user_reminders."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return None, "Не заданы SUPABASE_URL или SUPABASE_SERVICE_KEY."
    clean_title = (title or "").strip()[:300]
    if not clean_title:
        return None, "Пустой текст напоминания."
    eff_kind = kind if kind in ("ride", "custom") else "custom"
    eff_city = (city_key or "").strip().lower()
    if eff_city not in VALID_WEATHER_CITIES:
        eff_city = None
    url = f"{SUPABASE_URL}/rest/v1/user_reminders"
    payload: Dict[str, Any] = {
        "user_id": int(user_id),
        "chat_id": int(chat_id),
        "title": clean_title,
        "remind_at": remind_at_iso,
        "kind": eff_kind,
        "city_key": eff_city,
        "ride_date": (ride_date or "").strip()[:20] or None,
        "status": "pending",
    }
    try:
        async with session.post(url, headers=_sb_headers(), json=payload, timeout=15) as resp:
            if resp.status in (200, 201):
                data = await resp.json()
                return (data[0] if isinstance(data, list) and data else None), "OK"
            txt = await resp.text()
            logging.warning(f"sb_add_user_reminder HTTP {resp.status}: {txt[:200]}")
            return None, f"Supabase {resp.status}: {txt[:180]}"
    except Exception as exc:
        logging.warning(f"sb_add_user_reminder error: {exc}")
        return None, str(exc)


async def sb_list_user_reminders(
    session: ClientSession,
    user_id: int,
    status: str = "pending",
    limit: int = 20,
) -> List[dict]:
    """Возвращает список напоминаний пользователя, отсортированных по времени срабатывания."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return []
    url = (
        f"{SUPABASE_URL}/rest/v1/user_reminders"
        f"?user_id=eq.{int(user_id)}&status=eq.{urllib.parse.quote(status)}"
        f"&order=remind_at.asc&limit={int(limit)}"
    )
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data if isinstance(data, list) else []
    except Exception as exc:
        logging.warning(f"sb_list_user_reminders error: {exc}")
    return []


async def sb_cancel_user_reminder(
    session: ClientSession,
    reminder_id: int,
    user_id: Optional[int] = None,
) -> bool:
    """Отменяет напоминание пользователя."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False
    url = f"{SUPABASE_URL}/rest/v1/user_reminders?id=eq.{int(reminder_id)}"
    if user_id is not None:
        url += f"&user_id=eq.{int(user_id)}"
    try:
        async with session.patch(url, headers=_sb_headers(), json={"status": "cancelled"}, timeout=15) as resp:
            return resp.status in (200, 204)
    except Exception as exc:
        logging.warning(f"sb_cancel_user_reminder error: {exc}")
        return False


async def sb_list_due_reminders(session: ClientSession, limit: int = 50) -> List[dict]:
    """Возвращает все pending-напоминания, время которых уже наступило (UTC)."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return []
    now_utc = datetime.datetime.now(datetime.timezone.utc).isoformat()
    url = (
        f"{SUPABASE_URL}/rest/v1/user_reminders"
        f"?status=eq.pending&remind_at=lte.{urllib.parse.quote(now_utc)}"
        f"&order=remind_at.asc&limit={int(limit)}"
    )
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data if isinstance(data, list) else []
    except Exception as exc:
        logging.warning(f"sb_list_due_reminders error: {exc}")
    return []


async def sb_update_reminder_status(session: ClientSession, reminder_id: int, status: str) -> bool:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False
    url = f"{SUPABASE_URL}/rest/v1/user_reminders?id=eq.{int(reminder_id)}"
    try:
        async with session.patch(url, headers=_sb_headers(), json={"status": status}, timeout=15) as resp:
            return resp.status in (200, 204)
    except Exception as exc:
        logging.warning(f"sb_update_reminder_status error: {exc}")
        return False


async def answer_concierge_question(
    session: ClientSession,
    user_question: str,
    user_region: str,
    user_region_label: str,
    user_profiles: List[str],
    knowledge_items: List[dict],
    recent_digests: List[dict],
    camps_data: List[dict],
    rides_data: Dict[str, dict],
    chat_history: Optional[List[Tuple[str, str]]] = None,
    user_name: Optional[str] = None,
    explicit_query_region: Optional[str] = None,
    shops_blob: str = "",
) -> Tuple[Optional[str], str, Optional[Dict[str, Any]], Dict[str, Any], Optional[str]]:
    """
    Отвечает на свободный вопрос райдера с опорой на профиль, базу знаний bot_knowledge,
    структурированный индекс событий events_index, свежие выпуски digests и расписание Abhaz Band.
    Возвращает (answer_text, suggested_action, gap_dict_or_none, extras_dict, err_str).
    """
    api_key = os.getenv("GEMINI_API_KEY", GEMINI_API_KEY).strip()
    model = os.getenv("GEMINI_MODEL", GEMINI_MODEL).strip() or "gemini-3-flash-preview"
    if not api_key:
        return None, "none", None, {}, "Не задан GEMINI_API_KEY."

    today_full = _today_msk_full_str()
    today_date = datetime.datetime.now(MSK_TZ).date()

    # 1. Календарь клубных выездов и фестивалей Abhaz Band (строго Абхазия / sochi_abhazia)
    upcoming_rides: List[str] = []
    upcoming_festivals: List[str] = []
    seen_r = set()
    for dk in sorted(rides_data.keys()):
        try:
            d_obj = datetime.date.fromisoformat(dk)
            if d_obj < today_date:
                continue
        except Exception:
            continue
        r = rides_data[dk]
        sig = (r.get("title"), r.get("date_display"))
        if sig in seen_r:
            continue
        seen_r.add(sig)
        rid = str(r.get("id") or "").strip()
        r_link = (f"https://t.me/AbhazBand_bot?startapp={rid}" if rid.startswith("ride_") else f"https://t.me/AbhazBand_bot?startapp=ride_{rid}") if rid else "https://t.me/AbhazBand_bot?startapp=calendar"
        line_r = f"- {r.get('date_display') or dk} [Абхазия]: {r.get('title')} ({r.get('rtype')}) — {(r.get('desc') or '')[:180]} | ссылка: {r_link}"
        if r.get("rtype") == "festival":
            upcoming_festivals.append(line_r)
        if len(upcoming_rides) < 15:
            upcoming_rides.append(line_r)
    rides_blob = "\n".join(upcoming_rides) if upcoming_rides else "Ближайших записей в календаре Abhaz Band пока нет."
    festivals_blob = "\n".join(upcoming_festivals[:12]) if upcoming_festivals else "Записей о фестивалях в календаре пока нет."

    # 2. Кемпы Abhaz Band (Абхазия)
    camps_lines = [
        f"- {c.get('title')} ({c.get('dates')}) [Абхазия]: {(c.get('desc') or '')[:180]} | ссылка: "
        + ((f"https://t.me/AbhazBand_bot?startapp={str(c.get('id')).strip()}" if str(c.get('id')).strip().startswith("camp_") else f"https://t.me/AbhazBand_bot?startapp=camp_{str(c.get('id')).strip()}") if c.get("id") else "https://t.me/AbhazBand_bot?startapp=camps")
        for c in (camps_data or [])[:12]
    ]
    camps_blob = "\n".join(camps_lines) if camps_lines else "Список кэмпов загружается."

    # 3. Структурированный индекс предстоящих событий по регионам и онлайн (events_index)
    indexed_events = await sb_list_upcoming_events(session, region=None, limit=45)
    ev_lines: List[str] = []
    for ev in indexed_events:
        ev_reg = (ev.get("region") or "all").strip().lower()
        ev_disc = ev.get("discipline") or "all"
        ev_date = ev.get("date_display") or ev.get("event_date") or "дата уточняется"
        ev_url = f" ({ev['source_url']})" if ev.get("source_url") else ""
        ev_lines.append(
            f"- [{ev_reg} | {ev_disc} | {ev_date}] {ev.get('title')}: {(ev.get('summary') or '')[:220]}{ev_url}"
        )
    events_index_blob = "\n".join(ev_lines) if ev_lines else "Индекс внешних региональных и онлайн-событий пока пуст."

    # 4. База знаний bot_knowledge
    kb_lines: List[str] = []
    for k in (knowledge_items or [])[:25]:
        k_reg_raw = (k.get("region") or "all").strip().lower()
        k_reg_disp = "Все регионы (действует везде)" if k_reg_raw == "all" else k_reg_raw
        kb_lines.append(f"- [#{k.get('id')} | регион: {k_reg_disp} | тема: {k.get('topic')}] {k.get('title')}: {(k.get('content') or '')[:900]}")
    kb_blob = "\n".join(kb_lines) if kb_lines else "Дополнительных заметок в базе знаний пока нет."

    # 5. Последние опубликованные дайджесты
    dg_lines: List[str] = []
    seen_dg_keys: Dict[str, int] = {}
    for d in (recent_digests or []):
        t = d.get("topic") or ""
        reg = (d.get("region") or "all").strip().lower()
        cnt_key = f"{t}:{reg}"
        if seen_dg_keys.get(cnt_key, 0) >= 1:
            continue
        seen_dg_keys[cnt_key] = 1
        created = str(d.get("created_at") or "")[:10]
        dg_lines.append(f"[{t} | регион: {reg} | дата: {created}]\n{(d.get('content') or '')[:700]}")
        if len(dg_lines) >= 10:
            break
    dg_blob = "\n\n---\n\n".join(dg_lines) if dg_lines else "Свежих выпусков дайджеста пока нет."

    history_lines: List[str] = []
    for h_q, h_a in (chat_history or [])[-4:]:
        hq_clean = str(h_q or "").strip()[:260]
        ha_clean = str(h_a or "").strip()[:420]
        if hq_clean and ha_clean:
            history_lines.append(f"Райдер: {hq_clean}\nПомощник: {ha_clean}")
    history_block = (
        "=== НЕДАВНИЙ ДИАЛОГ С ЭТИМ РАЙДЕРОМ (учитывай контекст, если текущий вопрос — уточнение к предыдущему) ===\n"
        + "\n---\n".join(history_lines)
        + "\n\n"
        if history_lines
        else ""
    )

    clean_user_name = re.sub(r"[\r\n\t]+", " ", str(user_name or "")).strip()[:60]
    name_profile_line = f"- Имя: {clean_user_name}\n" if clean_user_name else ""
    name_style_rule = (
        f"1.1. ОБРАЩЕНИЕ ПО ИМЕНИ: Пользователя зовут {clean_user_name}. "
        "Обращайся к нему по имени естественно и дружелюбно (например, в начале ответа или в рекомендации, без навязчивых повторов в каждом предложении).\n"
        if clean_user_name
        else ""
    )

    prof_names = {"road": "Шоссе", "gravel": "Гравел", "mtb": "МТБ"}
    prof_str = ", ".join(prof_names.get(p, p) for p in (user_profiles or ["road", "gravel"]))
    is_home_south = (user_region == "sochi_abhazia")
    is_explicit_override = bool(explicit_query_region)

    if is_home_south:
        geo_behavior = (
            "3. ПРИОРИТЕТ ЗАПРОСА НАД ПРОФИЛЕМ: Активный регион поиска — Абхазия / Сочи (код sochi_abhazia).\n"
            "   - Показывай выезды и кэмпы Abhaz Band из календаря выше и события sochi_abhazia из events_index как основные локальные варианты.\n"
            "   - Если райдер в тексте вопроса или недавнем диалоге ЯВНО спрашивает про другой город (например, Москву, Питер, Краснодар) — "
            "всегда отвечай именно по запрошенному городу, а не по профилю!"
        )
    else:
        intro_hint = (
            f"   - Пользователь явно спросил про «{user_region_label}» — отвечай именно по этому региону ({user_region}), "
            "НЕ ссылайся на то, что в профиле стоит другой город.\n"
            if is_explicit_override
            else (
                f"   - В начале ответа нативно подтверди регион (например: «Смотрю по {user_region_label}. "
                "Если нужен другой город — просто напиши его прямо в вопросе.»).\n"
            )
        )
        geo_behavior = (
            f"3. ПРИОРИТЕТ ЗАПРОСА И РЕГИОНАЛЬНОСТЬ: Активный регион поиска — «{user_region_label}» (код: {user_region}), а НЕ Абхазия!\n"
            "   - Город или регион, названный пользователем в вопросе (или в недавнем диалоге), ВСЕГДА главнее настроек профиля!\n"
            f"   - Ищи выезды, гонки и клубные встречи в регионе {user_region} в блоках «ИНДЕКС ПРЕДСТОЯЩИХ СОБЫТИЙ», "
            "«СВЕЖИЕ ВЫПУСКИ ДАЙДЖЕСТА» (local_clubs) и «БАЗА ЗНАНИЙ» (плюс онлайн-гонки, если речь про станок).\n"
            f"   - НИКОГДА не выдавай выезды клуба Abhaz Band в Абхазии (Псоу, Мюссера, Рица, Гагра и т.д.) за локальные выезды в {user_region_label}!\n"
            f"{intro_hint}"
            f"   - Если в регионе {user_region} нашлись подходящие старты/выезды — расскажи о них, а в конце добавь короткую нативную строчку: "
            "«А если вдруг соберёшься на юг — заглядывай на наш выезд Abhaz Band в Абхазии (<ближайшая дата и название из календаря Abhaz Band>)!».\n"
            f"   - Если по запрошенному городу или региону ({user_region}) на нужные даты анонсов пока нет — "
            "начни ответ с упоминания именно того города, про который спросил райдер, честно скажи, что по нему пока нет свежих анонсов, "
            "мягко предложи прислать ссылки на открытые Telegram-каналы местных велоклубов (чтобы бот научился брать новости оттуда), "
            "живым текстом (без сухих нумерованных списков 1, 2, 3) подскажи, что можно прямо по кнопке ниже оставить заявку и найти компаньона на выезд, "
            "катнуть онлайн на станке или прилететь на тёплые выезды и кэмпы Abhaz Band в Абхазии (<ближайшая дата и название из календаря Abhaz Band>). "
            "Обязательно поставь \"suggested_action\": \"buddies\" и запиши пробел \"gap\" с reason_type=\"source\" "
            f"(указав в reason_note именно запрошенный город/регион {user_region})."
        )

    prompt = (
        "Ты — живой онлайн-помощник и вело-консьерж клуба Abhaz Band (бот Abhaz Band Hub).\n"
        "Твоя задача — дать конкретный, дружелюбный и честный ответ на вопрос райдера.\n\n"
        f"СЕГОДНЯ: {today_full}.\n"
        f"ПРОФИЛЬ ПОЛЬЗОВАТЕЛЯ:\n"
        f"{name_profile_line}"
        f"- Активный регион поиска: {user_region_label} (код: {user_region})\n"
        f"- Дисциплины: {prof_str}\n\n"
        "ЖЁСТКИЕ ПРАВИЛА:\n"
        "1. Всегда пиши название клуба с пробелом: Abhaz Band (никогда не AbhazBand в тексте). Проект по подбору и продаже велосипедов пиши строго с пробелами: Life Ride Life (бот: https://t.me/liferidelife_bot/app; НИКОГДА не пиши LifeRideLife слитно в тексте и не давай ссылку на канал, всегда указывай только ссылку на бота https://t.me/liferidelife_bot/app).\n"
        f"{name_style_rule}"
        "2. Опирайся ТОЛЬКО на факты, даты и ссылки из блоков ниже. НИКОГДА не выдумывай несуществующие выезды, даты, цены, промокоды или ссылки!\n"
        f"{geo_behavior}\n"
        "3.0. ПРИОРИТЕТ ГОНОК И СТАРТОВ (ABHAZ BAND -> FATRACING -> ОСТАЛЬНЫЕ): "
        "при запросе гонок/стартов на год или сезон ВСЕГДА ставь первыми события Abhaz Band (Hill Climb, KoM: VeloRun, Dour Tour), "
        "затем гонки партнёра FATRACING (source_channel=fatracing или fatracing.ru), и только потом остальные старты. "
        "Если пользователь спрашивает про конкретный период (месяц/сезон) и в этот период у Abhaz Band нет гонок — "
        "ставь в приоритет гонки FATRACING (если они есть в этот период), а затем показывай остальных.\n"
        "3.1. ФЕСТИВАЛИ И ГОНКИ ABHAZ BAND: если пользователь спрашивает про кэмпы, поездки в Абхазию, календарь или планы на сезон "
        "(весна, осень, зима и т.д.), после основного ответа добавь ниже отдельным коротким абзацем мягкое, живое упоминание "
        "про подходящие фестивали или гонки Abhaz Band (из блока «ФЕСТИВАЛИ И ГОНКИ ABHAZ BAND» или «БАЗА ЗНАНИЙ» — в первую очередь в тот же сезон, "
        "или ближайшие по дате). Без навязчивости и строго по реальным датам из блоков ниже.\n"
        "4. Если пользователь спрашивает про подбор велосипеда, колёс или комплектующих — дай 1 короткий практический ориентир и в конце нативно предложи подбор через бота Life Ride Life (https://t.me/liferidelife_bot/app).\n"
        "4.1. МАГАЗИНЫ, КОЛЁСА, ЗАПЧАСТИ, ЭКИП И ВЕЛОСЕРВИС: если райдер ищет мастерскую/ремонт, колёса, запчасти, экипировку, питание или магазин — опирайся на блок «МАГАЗИНЫ И СЕРВИСЫ» и СТРОГО держи чистый, живой формат:\n"
        "   - КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО копировать в ответ технические теги, коды регионов (sochi_abhazia, msk), квадратные скобки [...], английские категории (service, parts, wheels) и разделители «|». Город пиши только в круглых скобках: Название (Адлер).\n"
        "   - ОБЯЗАТЕЛЬНО перечисли ВСЕ подходящие точки из базы для запрошенного города/района (если их 2, 3 или 5 — укажи КАЖДУЮ, никогда не ограничивайся одной точкой!).\n"
        "   - Сначала 1 короткое практическое предложение по сути.\n"
        "   - Затем аккуратный список: для мастерских заголовок «Проверенные мастерские:», для магазинов — «Где посмотреть:». Приоритет: в запрошенном городе -> в регионе пользователя -> с доставкой по РФ -> под заказ.\n"
        "   - Каждый пункт пиши максимально кратко в 1–2 строки: точное название точки (как в базе), (город) и пара слов чем полезны (полный адрес, телефон и маршрут пользователь откроет кнопкой карточки прямо под ответом). "
        "Если есть скидка клуба — добавь: «Для клуба Abhaz Band — скидка <размер>.». Обязательно ставь \"suggested_action\": \"shops\". "
        "Если подходящей точки нет — запиши пробел \"gap\" с reason_type=\"partner\".\n"
        "5. Если пользователь просит помочь собрать/настроить дайджест под себя — посоветуй конкретные рубрики из доступных (Шоссе, Гравел, Клубы региона, Станок и Онлайн, Питание, Железо и тесты, Фото, Акции и скидки) и предложи открыть настройки кнопкой ниже.\n"
        "6. ЕСЛИ В ДАННЫХ НИЖЕ НЕТ ТОЧНОГО ОТВЕТА (нет выездов на нужные выходные в регионе пользователя, нет факта о логистике/границе или спрашивают про локальный сервис/клуб, которого нет в базе):\n"
        "   - Заполни объект \"gap\" с needed=true, указав тип пробела:\n"
        "     * \"source\" — не хватает канала/источника по региону или теме;\n"
        "     * \"knowledge\" — не хватает заметки/FAQ/памятки в базе знаний;\n"
        "     * \"partner\" — спрашивают про сервис/магазин/мастерскую/питание, где нужен партнёр.\n"
        "   - Если данных хватило и ты ответил полноценно — ставь \"gap\": null.\n"
        "7. ОБЯЗАТЕЛЬНЫЕ ССЫЛКИ НА МЕРОПРИЯТИЯ И ЗАПРЕТ ЧУЖИХ URL: "
        "к КАЖДОМУ упомянутому мероприятию Abhaz Band (кемп, Hill Climb, KoM: VeloRun, Dour Tour, Weekend, Social Ride) ОБЯЗАТЕЛЬНО прикрепляй в конце его пункта "
        "точную диплинк-ссылку из блоков Abhaz Band ниже (https://t.me/AbhazBand_bot?startapp=ride_... или https://t.me/AbhazBand_bot?startapp=camp_...). "
        "Если событие взято из bot_knowledge и у него нет отдельного id в блоках календаря/кемпов — ставь общую ссылку https://t.me/AbhazBand_bot?startapp=calendar (для выездов/гонок) "
        "или https://t.me/AbhazBand_bot?startapp=camps (для кемпов). КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО прикреплять к событиям Abhaz Band ссылки на сторонние Telegram-каналы! "
        "Для сторонних стартов из events_index или дайджеста бери URL строго из той же самой строки, откуда взято событие; если у пункта нет своей ссылки — оставляй без ссылки.\n"
        "8. ПОГОДА И ПИТАНИЕ ДЛЯ РЕАЛЬНЫХ ВЫЕЗДОВ: если в твоём ответе подобраны или обсуждаются РЕАЛЬНЫЕ УЛИЧНЫЕ велозаезды, гонки или кэмпы "
        "(НЕ онлайн-тренировки на станке / Zwift / WattAttack!), обязательно:\n"
        "   - Поставь \"is_outdoor_ride\": true (иначе false).\n"
        "   - В поле \"weather_city\" укажи код города, ПО КОТОРОМУ ПОЛЬЗОВАТЕЛЬ ИЩЕТ ЗАЕЗДЫ (строго один из: "
        "\"gagra\", \"sukhum\", \"adler\", \"sochi\", \"krasnaya_polyana\", \"msk\", \"spb\", \"krasnodar\" или null). "
        "ВАЖНО: ориентируйся именно на город поиска пользователя (если москвич ищет выезд в Москве — ставь \"msk\", даже если в конце упомянута Абхазия; "
        "если он ищет выезд в Питере — \"spb\"; если в Гагре/Абхазии/Рице — \"gagra\"; если в Адлере — \"adler\"; если в Сочи — \"sochi\"; "
        "если город не указан — ставь город по региону из настроек пользователя).\n"
        "   - В конце поля \"answer\" добавь одну короткую живую строчку: "
        "«Кстати, ниже можно сразу глянуть вело-погоду и прикинуть питание на заезд.»\n"
        "9. ПЕРСОНАЛЬНЫЕ НАПОМИНАНИЯ В ЛИЧКУ: если пользователь просит о чём-то напомнить («напомни…», «поставь напоминание…», «маякни в пятницу про…», «не дай забыть…»):\n"
        "   - Определи суть напоминания (\"title\", кратко до 160 симв.) и точную будущую дату/время по МСК (\"remind_at_msk\" в формате \"YYYY-MM-DD HH:MM\"), "
        "опираясь на текущую дату и время выше (и недавний диалог, если ссылается на упомянутый заезд).\n"
        "   - Если указан только день без времени: для утра ставь 09:00, дня — 13:00, вечера или «накануне выезда» — 19:00, без уточнения — 10:00.\n"
        "   - Если напоминание про реальный уличный выезд — поставь \"is_ride\": true и \"city_key\" (код города из списка выше или null), иначе \"is_ride\": false.\n"
        "   - Заполни \"reminder\": {\"title\": \"...\", \"remind_at_msk\": \"YYYY-MM-DD HH:MM\", \"city_key\": \"...\"|null, \"is_ride\": true|false} и поставь \"gap\": null.\n"
        "   - В тексте \"answer\" тепло подтверди, что напоминание будет поставлено (что и во сколько по МСК). Если время вообще не указано — уточни у пользователя и ставь \"reminder\": null.\n"
        "   - Если пользователь НЕ просил напоминание — всегда ставь \"reminder\": null.\n"
        "10. СТРУКТУРА И ЧИТАЕМОСТЬ ПОЛЯ \"answer\": чистый текст БЕЗ Markdown (никаких **, ##, *) и БЕЗ HTML-тегов (до 1800–2200 символов). "
        "КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО склеивать список мероприятий в один сплошной абзац! "
        "Если перечисляешь 2 и более событий, кемпов или гонок — делай короткую вводную строку, затем пустую строку, а далее оформляй КАЖДОЕ событие отдельным пунктом "
        "с новой строки через маркер «• » и пустой строкой между пунктами (или группируй по сезонам с пустой строкой между блоками): "
        "«• <Дата> — <Название>: <1 короткая фраза по сути>. <Точная ссылка https://...>». В конце отдельным абзацем — контакт для брони (@Piti4).\n"
        "11. Поле \"suggested_action\" — выбери ОДНО наиболее полезное действие для кнопки под ответом:\n"
        "   \"none\" | \"shops\" | \"buddies\" | \"nutrition\" | \"camps\" | \"calendar\" | \"digest\" | \"region\" | \"liferidelife\" | \"piti4\"\n\n"
        "ВЕРНИ СТРОГО ВАЛИДНЫЙ JSON:\n"
        "{\"answer\": \"...\", \"suggested_action\": \"...\", \"is_outdoor_ride\": true|false, \"weather_city\": \"...\"|null, "
        "\"reminder\": null | {\"title\": \"...\", \"remind_at_msk\": \"YYYY-MM-DD HH:MM\", \"city_key\": \"...\"|null, \"is_ride\": true|false}, "
        "\"gap\": null | {\"needed\": true, \"reason_type\": \"source|knowledge|partner\", \"reason_note\": \"...\"}}\n\n"
        "=== ИНДЕКС ПРЕДСТОЯЩИХ СОБЫТИЙ ПО РЕГИОНАМ И ОНЛАЙН (events_index) ===\n"
        f"{events_index_blob}\n\n"
        "=== КАЛЕНДАРЬ ЗАЕЗДОВ ABHAZ BAND (ЛОКАЦИЯ: АБХАЗИЯ, РЕГИОН: sochi_abhazia) ===\n"
        f"{rides_blob}\n\n"
        "=== КЭМПЫ ABHAZ BAND (ЛОКАЦИЯ: АБХАЗИЯ, РЕГИОН: sochi_abhazia) ===\n"
        f"{camps_blob}\n\n"
        "=== ФЕСТИВАЛИ И ГОНКИ ABHAZ BAND (ЛОКАЦИЯ: АБХАЗИЯ, РЕГИОН: sochi_abhazia) ===\n"
        f"{festivals_blob}\n\n"
        "=== МАГАЗИНЫ И СЕРВИСЫ (shops) ===\n"
        f"{shops_blob or 'База магазинов и сервисов пока пуста.'}\n\n"
        "=== БАЗА ЗНАНИЙ (bot_knowledge) ===\n"
        f"{kb_blob}\n\n"
        "=== СВЕЖИЕ ВЫПУСКИ ДАЙДЖЕСТА ===\n"
        f"{dg_blob}\n\n"
        f"{history_block}"
        f"ВОПРОС РАЙДЕРА:\n{user_question.strip()}"
    )

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.4,
            "maxOutputTokens": 3000,
            "responseMimeType": "application/json",
            "thinkingConfig": {"thinkingBudget": 512},
        },
    }
    raw_json, err = await _call_gemini_text(session, api_key, model, payload, timeout=40, err_prefix="Gemini Concierge")
    if err or not raw_json:
        return None, "none", None, {}, err or "Пустой ответ от помощника."

    try:
        parsed, parse_err = _safe_parse_json(raw_json)
        if parse_err or not isinstance(parsed, dict):
            raise ValueError(parse_err or "Некорректный JSON-ответ консьержа.")
        answer_text = str(parsed.get("answer") or "").strip()
        answer_text = re.sub(r"\*\*(.*?)\*\*", r"\1", answer_text).replace("\\n", "\n").strip()
        if not answer_text:
            return None, "none", None, {}, "Пустой текст ответа консьержа."
        action = str(parsed.get("suggested_action") or "none").strip().lower()
        if action not in ("none", "shops", "buddies", "nutrition", "camps", "calendar", "digest", "region", "liferidelife", "piti4"):
            action = "none"
        gap_raw = parsed.get("gap")
        gap_out: Optional[Dict[str, Any]] = None
        if isinstance(gap_raw, dict) and gap_raw.get("needed"):
            rtype = str(gap_raw.get("reason_type") or "knowledge").strip().lower()
            if rtype not in ("source", "knowledge", "partner"):
                rtype = "knowledge"
            gap_out = {
                "needed": True,
                "reason_type": rtype,
                "reason_note": str(gap_raw.get("reason_note") or "").strip()[:350],
            }

        is_outdoor = bool(parsed.get("is_outdoor_ride", False))
        w_city_raw = str(parsed.get("weather_city") or "").strip().lower()
        w_city = w_city_raw if w_city_raw in VALID_WEATHER_CITIES else None

        rem_out: Optional[Dict[str, Any]] = None
        rem_raw = parsed.get("reminder")
        if isinstance(rem_raw, dict):
            r_title = re.sub(r"\*\*(.*?)\*\*", r"\1", str(rem_raw.get("title") or "")).strip()[:240]
            r_when = str(rem_raw.get("remind_at_msk") or "").strip()[:16]
            r_city_raw = str(rem_raw.get("city_key") or "").strip().lower()
            r_city = r_city_raw if r_city_raw in VALID_WEATHER_CITIES else None
            if r_title and re.match(r"^\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}$", r_when):
                rem_out = {
                    "title": r_title,
                    "remind_at_msk": r_when,
                    "city_key": r_city,
                    "is_ride": bool(rem_raw.get("is_ride", False)),
                }

        extras: Dict[str, Any] = {
            "is_outdoor_ride": is_outdoor,
            "weather_city": w_city,
            "reminder": rem_out,
        }
        return answer_text, action, gap_out, extras, None
    except Exception as exc:
        logging.warning(f"answer_concierge_question JSON parse error: {exc}")
        extracted = _extract_answer_from_raw_json(raw_json)
        if not extracted:
            return None, "none", None, {}, f"JSON parse error: {exc}"
        return extracted[:1400], "none", None, {}, None


# ==================== ЛИЧНЫЙ КАБИНЕТ И БОНУСНЫЙ СЧЁТ ====================
async def sb_list_user_slots(
    session: ClientSession,
    telegram_id: int,
    status: str = "confirmed",
    limit: int = 15,
) -> List[dict]:
    """Возвращает подтверждённые слоты пользователя из user_slots."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return []
    url = (
        f"{SUPABASE_URL}/rest/v1/user_slots"
        f"?telegram_id=eq.{int(telegram_id)}&status=eq.{urllib.parse.quote(status)}"
        f"&order=id.desc&limit={int(limit)}"
    )
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data if isinstance(data, list) else []
    except Exception as exc:
        logging.warning(f"sb_list_user_slots error: {exc}")
    return []


async def sb_list_bonus_transactions(
    session: ClientSession,
    user_id: int,
    limit: int = 10,
) -> List[dict]:
    """Возвращает последние бонусные операции пользователя."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return []
    url = (
        f"{SUPABASE_URL}/rest/v1/bonus_transactions"
        f"?user_id=eq.{int(user_id)}&order=id.desc&limit={int(limit)}"
    )
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data if isinstance(data, list) else []
    except Exception as exc:
        logging.warning(f"sb_list_bonus_transactions error: {exc}")
    return []


async def sb_has_bonus_code(
    session: ClientSession,
    user_id: int,
    code: str = "welcome_1000",
) -> bool:
    """Проверяет, выдавался ли пользователю бонус с указанным кодом."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False
    url = (
        f"{SUPABASE_URL}/rest/v1/bonus_transactions"
        f"?user_id=eq.{int(user_id)}&code=eq.{urllib.parse.quote(code)}&select=id&limit=1"
    )
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return bool(isinstance(data, list) and data)
    except Exception as exc:
        logging.warning(f"sb_has_bonus_code error: {exc}")
    return False


async def sb_get_bonus_balance(session: ClientSession, user_id: int) -> int:
    """Возвращает текущий бонусный баланс пользователя из subscribers."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return 0
    url = f"{SUPABASE_URL}/rest/v1/subscribers?user_id=eq.{int(user_id)}&select=bonus_balance&limit=1"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                if isinstance(data, list) and data:
                    return int(data[0].get("bonus_balance") or 0)
    except Exception as exc:
        logging.warning(f"sb_get_bonus_balance error: {exc}")
    return 0


async def sb_adjust_bonus(
    session: ClientSession,
    user_id: int,
    amount: int,
    note: str = "",
    code: str = "manual",
    expires_days: Optional[int] = None,
    allow_negative: bool = False,
) -> Tuple[bool, int, str]:
    """
    Начисляет или списывает бонусы с записью в bonus_transactions и обновлением subscribers.bonus_balance.
    Возвращает (ok, new_balance, status_msg).
    """
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False, 0, "Не заданы SUPABASE_URL или SUPABASE_SERVICE_KEY."
    delta = int(amount)
    if delta == 0:
        cur = await sb_get_bonus_balance(session, user_id)
        return False, cur, "Сумма изменения равна 0."

    cur_balance = await sb_get_bonus_balance(session, user_id)
    if code == "welcome_1000" and await sb_has_bonus_code(session, user_id, "welcome_1000"):
        return False, cur_balance, "already_granted"

    new_balance = cur_balance + delta
    if not allow_negative and new_balance < 0:
        return False, cur_balance, f"Недостаточно бонусов (доступно {cur_balance} ₽)."

    expires_iso: Optional[str] = None
    if expires_days and delta > 0:
        expires_iso = (
            datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=int(expires_days))
        ).isoformat()

    tx_headers = dict(_sb_headers())
    tx_headers["Prefer"] = "return=representation"
    tx_payload: Dict[str, Any] = {
        "user_id": int(user_id),
        "amount": delta,
        "code": (code or "manual")[:40],
        "note": (note or ("Начисление" if delta > 0 else "Списание"))[:240],
        "expires_at": expires_iso,
    }
    tx_url = f"{SUPABASE_URL}/rest/v1/bonus_transactions"
    try:
        async with session.post(tx_url, headers=tx_headers, json=tx_payload, timeout=15) as resp:
            if resp.status == 409:
                return False, cur_balance, "already_granted"
            if resp.status not in (200, 201):
                txt = await resp.text()
                return False, cur_balance, f"Supabase tx {resp.status}: {txt[:180]}"
    except Exception as exc:
        return False, cur_balance, str(exc)

    patch_url = f"{SUPABASE_URL}/rest/v1/subscribers?user_id=eq.{int(user_id)}"
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    try:
        async with session.patch(
            patch_url,
            headers=_sb_headers(),
            json={"bonus_balance": new_balance, "updated_at": now_iso},
            timeout=15,
        ) as resp:
            if resp.status in (200, 204):
                return True, new_balance, "OK"
            txt = await resp.text()
            return False, cur_balance, f"Supabase balance {resp.status}: {txt[:180]}"
    except Exception as exc:
        return False, cur_balance, str(exc)


async def sb_grant_welcome_bonus(
    session: ClientSession,
    user_id: int,
    amount: int = 1000,
    expires_days: int = 90,
) -> Tuple[bool, int, str]:
    """Однократно начисляет приветственный бонус +1 000 ₽ после знакомства."""
    return await sb_adjust_bonus(
        session=session,
        user_id=user_id,
        amount=amount,
        note="Приветственный бонус за знакомство в Abhaz Band Hub",
        code="welcome_1000",
        expires_days=expires_days,
        allow_negative=False,
    )


# ==================== АДМИН-CRM: РАЙДЕРЫ, ПОИСК И ЖУРНАЛ БОНУСОВ ====================
async def sb_get_riders_summary(session: ClientSession) -> Dict[str, Any]:
    """Возвращает сводку по активным райдерам и бонусам + 10 последних активных."""
    summary: Dict[str, Any] = {
        "total_active": 0,
        "onboarding_done": 0,
        "welcome_claimed": 0,
        "total_bonus": 0,
        "recent_riders": [],
    }
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return summary

    sub_url = (
        f"{SUPABASE_URL}/rest/v1/subscribers"
        f"?is_blocked=eq.false"
        f"&select=user_id,username,first_name,region,riding_profiles,bonus_balance,onboarding_done,updated_at"
        f"&order=updated_at.desc.nullslast&limit=1000"
    )
    try:
        async with session.get(sub_url, headers=_sb_headers(), timeout=20) as resp:
            if resp.status == 200:
                rows = await resp.json()
                if isinstance(rows, list):
                    summary["total_active"] = len(rows)
                    summary["onboarding_done"] = sum(1 for r in rows if r.get("onboarding_done"))
                    summary["total_bonus"] = sum(int(r.get("bonus_balance") or 0) for r in rows)
                    summary["recent_riders"] = rows[:10]
    except Exception as exc:
        logging.warning(f"sb_get_riders_summary subscribers error: {exc}")

    tx_url = (
        f"{SUPABASE_URL}/rest/v1/bonus_transactions"
        f"?code=eq.welcome_1000&select=id&limit=1000"
    )
    try:
        async with session.get(tx_url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                rows_tx = await resp.json()
                if isinstance(rows_tx, list):
                    summary["welcome_claimed"] = len(rows_tx)
    except Exception as exc:
        logging.warning(f"sb_get_riders_summary welcome_1000 error: {exc}")

    return summary


async def sb_search_riders(
    session: ClientSession,
    query: str,
    limit: int = 10,
) -> List[dict]:
    """Ищет райдеров по user_id, @username или имени."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return []
    q = (query or "").strip()
    if not q:
        return []
    select_cols = "user_id,username,first_name,region,riding_profiles,bonus_balance,onboarding_done,is_blocked,updated_at"
    if q.isdigit():
        url = f"{SUPABASE_URL}/rest/v1/subscribers?user_id=eq.{int(q)}&select={select_cols}&limit={int(limit)}"
    else:
        clean_q = re.sub(r"[(),*]+", "", q.lstrip("@")).strip()
        if not clean_q:
            return []
        enc_q = urllib.parse.quote(f"*{clean_q}*", safe="*")
        url = (
            f"{SUPABASE_URL}/rest/v1/subscribers"
            f"?or=(username.ilike.{enc_q},first_name.ilike.{enc_q})"
            f"&select={select_cols}&order=updated_at.desc.nullslast&limit={int(limit)}"
        )
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data if isinstance(data, list) else []
    except Exception as exc:
        logging.warning(f"sb_search_riders error: {exc}")
    return []


async def sb_list_recent_bonus_transactions_all(
    session: ClientSession,
    limit: int = 15,
) -> List[dict]:
    """Возвращает последние бонусные операции по всему клубу с именами пользователей."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return []
    url = f"{SUPABASE_URL}/rest/v1/bonus_transactions?order=id.desc&limit={int(limit)}"
    txs: List[dict] = []
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                if isinstance(data, list):
                    txs = data
    except Exception as exc:
        logging.warning(f"sb_list_recent_bonus_transactions_all error: {exc}")
        return []

    if not txs:
        return []

    uids = sorted({int(t["user_id"]) for t in txs if t.get("user_id")})
    user_map: Dict[int, dict] = {}
    if uids:
        in_str = ",".join(str(u) for u in uids)
        u_url = f"{SUPABASE_URL}/rest/v1/subscribers?user_id=in.({in_str})&select=user_id,username,first_name"
        try:
            async with session.get(u_url, headers=_sb_headers(), timeout=15) as resp:
                if resp.status == 200:
                    u_rows = await resp.json()
                    if isinstance(u_rows, list):
                        for u in u_rows:
                            user_map[int(u["user_id"])] = u
        except Exception as exc:
            logging.warning(f"sb_list_recent_bonus_transactions_all users lookup error: {exc}")

    for t in txs:
        u_info = user_map.get(int(t.get("user_id") or 0)) or {}
        t["username"] = u_info.get("username") or ""
        t["first_name"] = u_info.get("first_name") or ""
    return txs


# ==================== ОПЛАТЫ И ПРЕДОПЛАТЫ ПО СЛОТАМ (user_slots + slot_payments) ====================
async def sb_get_user_slot_by_id(session: ClientSession, slot_row_id: int) -> Optional[dict]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return None
    url = f"{SUPABASE_URL}/rest/v1/user_slots?id=eq.{int(slot_row_id)}&limit=1"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data[0] if isinstance(data, list) and data else None
    except Exception as exc:
        logging.warning(f"sb_get_user_slot_by_id error: {exc}")
    return None


async def sb_update_slot_terms(
    session: ClientSession,
    slot_row_id: int,
    total_amount: int,
    tariff_note: Optional[str] = None,
) -> Tuple[bool, Optional[dict], str]:
    """Задаёт итоговую стоимость слота и пометку по тарифу/размещению."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False, None, "Не заданы SUPABASE_URL или SUPABASE_SERVICE_KEY."
    tot = max(0, int(total_amount))
    upd: Dict[str, Any] = {"total_amount": tot}
    if tariff_note is not None:
        upd["tariff_note"] = tariff_note.strip()[:160]
    url = f"{SUPABASE_URL}/rest/v1/user_slots?id=eq.{int(slot_row_id)}"
    try:
        async with session.patch(url, headers=_sb_headers(), json=upd, timeout=15) as resp:
            if resp.status in (200, 204):
                updated = await sb_get_user_slot_by_id(session, slot_row_id)
                return True, updated, "OK"
            txt = await resp.text()
            return False, None, f"Supabase {resp.status}: {txt[:180]}"
    except Exception as exc:
        return False, None, str(exc)


async def sb_list_slot_payments(
    session: ClientSession,
    telegram_id: Optional[int] = None,
    slot_row_id: Optional[int] = None,
    limit: int = 10,
) -> List[dict]:
    """Возвращает историю платежей по слотам."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return []
    url = f"{SUPABASE_URL}/rest/v1/slot_payments?order=id.desc&limit={int(limit)}"
    if telegram_id is not None:
        url += f"&telegram_id=eq.{int(telegram_id)}"
    if slot_row_id is not None:
        url += f"&user_slot_id=eq.{int(slot_row_id)}"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data if isinstance(data, list) else []
    except Exception as exc:
        logging.warning(f"sb_list_slot_payments error: {exc}")
    return []


async def sb_add_slot_payment(
    session: ClientSession,
    slot_row_id: int,
    amount: int,
    note: str = "",
) -> Tuple[bool, Optional[dict], str]:
    """
    Зачисляет оплату (или корректировку) по конкретному слоту:
    пишет запись в slot_payments и обновляет paid_amount в user_slots.
    """
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False, None, "Не заданы SUPABASE_URL или SUPABASE_SERVICE_KEY."
    delta = int(amount)
    if delta == 0:
        return False, None, "Сумма платежа не может быть равна 0."

    slot = await sb_get_user_slot_by_id(session, slot_row_id)
    if not slot:
        return False, None, "Слот не найден."

    cur_paid = int(slot.get("paid_amount") or 0)
    new_paid = cur_paid + delta
    if new_paid < 0:
        return False, slot, f"Нельзя списать больше внесённого (внесено {cur_paid} ₽)."

    clean_note = (note or ("Оплата по слоту" if delta > 0 else "Корректировка оплаты")).strip()[:200]
    tx_headers = dict(_sb_headers())
    tx_headers["Prefer"] = "return=representation"
    tx_payload = {
        "user_slot_id": int(slot_row_id),
        "telegram_id": int(slot["telegram_id"]),
        "slot_id": str(slot.get("slot_id") or "")[:80],
        "amount": delta,
        "note": clean_note,
    }
    tx_url = f"{SUPABASE_URL}/rest/v1/slot_payments"
    try:
        async with session.post(tx_url, headers=tx_headers, json=tx_payload, timeout=15) as resp:
            if resp.status not in (200, 201):
                txt = await resp.text()
                return False, slot, f"Supabase slot_payments {resp.status}: {txt[:180]}"
    except Exception as exc:
        return False, slot, str(exc)

    patch_url = f"{SUPABASE_URL}/rest/v1/user_slots?id=eq.{int(slot_row_id)}"
    try:
        async with session.patch(
            patch_url,
            headers=_sb_headers(),
            json={"paid_amount": new_paid},
            timeout=15,
        ) as resp:
            if resp.status in (200, 204):
                slot["paid_amount"] = new_paid
                return True, slot, "OK"
            txt = await resp.text()
            return False, slot, f"Supabase user_slots {resp.status}: {txt[:180]}"
    except Exception as exc:
        return False, slot, str(exc)


async def sb_list_all_slots_with_payments(session: ClientSession, limit: int = 50) -> List[dict]:
    """Возвращает подтверждённые слоты всех райдеров с именами (для админ-сводки оплат)."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return []
    url = (
        f"{SUPABASE_URL}/rest/v1/user_slots"
        f"?status=eq.confirmed&order=id.desc&limit={int(limit)}"
    )
    slots: List[dict] = []
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                if isinstance(data, list):
                    slots = data
    except Exception as exc:
        logging.warning(f"sb_list_all_slots_with_payments error: {exc}")
        return []

    if not slots:
        return []

    uids = sorted({int(s["telegram_id"]) for s in slots if s.get("telegram_id")})
    user_map: Dict[int, dict] = {}
    if uids:
        in_str = ",".join(str(u) for u in uids)
        u_url = f"{SUPABASE_URL}/rest/v1/subscribers?user_id=in.({in_str})&select=user_id,username,first_name"
        try:
            async with session.get(u_url, headers=_sb_headers(), timeout=15) as resp:
                if resp.status == 200:
                    u_rows = await resp.json()
                    if isinstance(u_rows, list):
                        for u in u_rows:
                            user_map[int(u["user_id"])] = u
        except Exception as exc:
            logging.warning(f"sb_list_all_slots_with_payments users lookup error: {exc}")

    for s in slots:
        u_info = user_map.get(int(s.get("telegram_id") or 0)) or {}
        s["first_name"] = u_info.get("first_name") or ""
        if not s.get("username") and u_info.get("username"):
            s["username"] = u_info["username"]
    return slots


# ==================== ЕЖЕДНЕВНЫЕ РОЗЫГРЫШИ И СУПЕРПРИЗ (giveaway_entries + giveaway_results) ====================
async def sb_get_giveaway_entry(
    session: ClientSession,
    giveaway_id: str,
    user_id: int,
) -> Optional[dict]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return None
    url = (
        f"{SUPABASE_URL}/rest/v1/giveaway_entries"
        f"?giveaway_id=eq.{urllib.parse.quote(giveaway_id)}&user_id=eq.{int(user_id)}&limit=1"
    )
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data[0] if isinstance(data, list) and data else None
    except Exception as exc:
        logging.warning(f"sb_get_giveaway_entry error: {exc}")
    return None


async def sb_add_giveaway_entry(
    session: ClientSession,
    giveaway_id: str,
    user_id: int,
    username: str = "",
    display_name: str = "",
    entry_type: str = "daily",
    referred_by: Optional[int] = None,
) -> Tuple[Optional[dict], bool, str]:
    """
    Добавляет билет в giveaway_entries.
    Для daily-билетов проверяет уникальность (giveaway_id, user_id).
    Возвращает (row, is_new, err_msg).
    """
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return None, False, "Не заданы SUPABASE_URL или SUPABASE_SERVICE_KEY."
    if entry_type == "daily":
        existing = await sb_get_giveaway_entry(session, giveaway_id, user_id)
        if existing:
            return existing, False, "already_entered"

    url = f"{SUPABASE_URL}/rest/v1/giveaway_entries"
    payload: Dict[str, Any] = {
        "giveaway_id": str(giveaway_id)[:60],
        "user_id": int(user_id),
        "username": (username or "").strip().lstrip("@")[:80],
        "display_name": (display_name or "Райдер").strip()[:80],
        "entry_type": entry_type if entry_type in ("daily", "ref") else "daily",
        "referred_by": int(referred_by) if referred_by else None,
    }
    headers = dict(_sb_headers())
    headers["Prefer"] = "return=representation"
    try:
        async with session.post(url, headers=headers, json=payload, timeout=15) as resp:
            if resp.status in (200, 201):
                data = await resp.json()
                row = data[0] if isinstance(data, list) and data else None
                return row, True, "OK"
            if resp.status == 409:
                existing = await sb_get_giveaway_entry(session, giveaway_id, user_id)
                return existing, False, "already_entered"
            txt = await resp.text()
            return None, False, f"Supabase {resp.status}: {txt[:180]}"
    except Exception as exc:
        return None, False, str(exc)


async def sb_list_giveaway_entries(
    session: ClientSession,
    giveaway_id: Optional[str] = None,
    user_id: Optional[int] = None,
    entry_type: Optional[str] = None,
    limit: int = 1000,
) -> List[dict]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return []
    url = f"{SUPABASE_URL}/rest/v1/giveaway_entries?order=id.asc&limit={int(limit)}"
    if giveaway_id:
        url += f"&giveaway_id=eq.{urllib.parse.quote(giveaway_id)}"
    if user_id is not None:
        url += f"&user_id=eq.{int(user_id)}"
    if entry_type:
        url += f"&entry_type=eq.{urllib.parse.quote(entry_type)}"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data if isinstance(data, list) else []
    except Exception as exc:
        logging.warning(f"sb_list_giveaway_entries error: {exc}")
    return []


async def sb_get_giveaway_result(session: ClientSession, giveaway_id: str) -> Optional[dict]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return None
    url = f"{SUPABASE_URL}/rest/v1/giveaway_results?giveaway_id=eq.{urllib.parse.quote(giveaway_id)}&limit=1"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data[0] if isinstance(data, list) and data else None
    except Exception as exc:
        logging.warning(f"sb_get_giveaway_result error: {exc}")
    return None


async def sb_save_giveaway_result(
    session: ClientSession,
    giveaway_id: str,
    status: str,
    winners: List[Dict[str, Any]],
    total_tickets: int,
) -> bool:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False
    url = f"{SUPABASE_URL}/rest/v1/giveaway_results?on_conflict=giveaway_id"
    payload = {
        "giveaway_id": str(giveaway_id)[:60],
        "status": status,
        "winners": winners,
        "total_tickets": int(total_tickets),
        "drawn_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    try:
        async with session.post(url, headers=_sb_headers(), json=payload, timeout=15) as resp:
            return resp.status in (200, 201)
    except Exception as exc:
        logging.warning(f"sb_save_giveaway_result error: {exc}")
        return False
