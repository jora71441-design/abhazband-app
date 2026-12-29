import asyncio
import base64
import calendar
import datetime
import hashlib
import hmac
import html
import json
import logging
import os
import random
import re
import time
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple
from aiohttp import web, ClientSession
from github_uploader import process_uploaded_file, get_uploader_status
import moderation
import chat_assistant
import aggregator
import nutrition
import kit_order
import shops
import changelog

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

# ==================== КОНФИГУРАЦИЯ СЕРВЕРА ====================
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
BOT_USERNAME = os.getenv("BOT_USERNAME", "AbhazBand_bot").strip().lstrip("@")
ADMIN_ID = int(os.getenv("ADMIN_ID", "303365656"))
LEADS_TOPIC_ID: Optional[int] = int(os.getenv("LEADS_TOPIC_ID", "0")) or None
MINIAPP_URL = os.getenv("MINIAPP_URL", "https://jora71441-design.github.io/abhazband-app/").strip().rstrip("/")
DATA_JS_URL = "https://raw.githubusercontent.com/jora71441-design/abhazband-app/main/js/data.js"
PORT = int(os.getenv("PORT", "10000"))
SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_SERVICE_KEY = os.getenv("SUPABASE_SERVICE_KEY", "").strip()

GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()
GITHUB_REPO = os.getenv("GITHUB_REPO", "jora71441-design/abhazband-app").strip()
MAIN_BRANCH = os.getenv("GITHUB_MAIN_BRANCH", "main").strip()
PAGES_BASE_URL = os.getenv(
    "PAGES_BASE_URL",
    f"https://{GITHUB_REPO.split('/')[0]}.github.io/{GITHUB_REPO.split('/')[1]}"
    if "/" in GITHUB_REPO
    else MINIAPP_URL,
).rstrip("/")

API_URL = f"https://api.telegram.org/bot{BOT_TOKEN}"
FILE_URL = f"https://api.telegram.org/file/bot{BOT_TOKEN}"
GH_API = f"https://api.github.com/repos/{GITHUB_REPO}"
THUMB_ICON_URL = f"{MINIAPP_URL}/Klubnie-compressed.jpeg"

# ==================== НАСТРОЙКИ ДАЙДЖЕСТА ====================
ENABLE_CHANNEL_POST = False  # Включить публикацию дайджеста в ветку/канал при необходимости
DIGEST_HOURS = [8, 10, 12, 18, 21]
DIGEST_RETENTION_DAYS = 4
AGGREGATOR_HOURS = (7, 18)
ADMIN_REMINDER_ENABLED = True
ADMIN_REMINDER_HOUR = 8
ADMIN_REMINDER_MINUTE = 30
# Дни недели (0=Пн, 1=Вт, 2=Ср, 3=Чт, 4=Пт, 5=Сб, 6=Вс)
DIGEST_WEEKDAYS: Dict[str, set] = {
    "road": {0, 2, 4},         # Пн, Ср, Пт
    "gravel": {1, 3, 5},       # Вт, Чт, Сб
    "tech": {0, 3, 5},         # Пн (Шоссе), Чт (Шоссе), Сб (Гравел)
    "nutrition": {1, 4},       # Вт, Пт
    "online": {3, 4},          # Чт, Пт (под выходные)
    "local_clubs": {2, 3, 4},  # Ср–Пт (анонсы на выходные заранее)
    "deals": {4},              # Пт (для мгновенных — ежедневно 09:00–22:00 МСК)
    "photo": {6},              # Вс
}
TECH_PROFILE_WEEKDAYS: Dict[str, set] = {
    "road": {0, 3},            # Пн, Чт — Железо и тесты: Шоссе
    "gravel": {5},             # Сб — Железо и тесты: Гравел
}
TECH_PROFILE_LABELS: Dict[str, str] = {
    "road": "🛣️ Шоссе (Пн, Чт)",
    "gravel": "🪨 Гравел (Сб)",
}

DIGEST_TOPICS: List[Tuple[str, str, str]] = [
    ("road", "🛣️", "Веломир: Шоссе"),
    ("gravel", "🪨", "Веломир: Гравел"),
    ("local_clubs", "📍", "Клубы региона"),
    ("online", "💻", "Станок и Онлайн"),
    ("nutrition", "🥗", "Питание и восстановление"),
    ("tech", "⚙️", "Железо и тесты"),
    ("photo", "📸", "Фото и эстетика"),
    ("deals", "🏷️", "Акции и скидки"),
]
VALID_TOPIC_KEYS = {k for k, _, _ in DIGEST_TOPICS}
TOPIC_META = {k: (em, title) for k, em, title in DIGEST_TOPICS}
REGIONAL_TOPICS = {"local_clubs", "deals"}
DIGEST_COVER_VERSION = os.getenv("DIGEST_COVER_VERSION", "1").strip() or "1"
DIGEST_COVER_FILES: Dict[str, str] = {
    "road": "road.jpg",
    "gravel": "gravel.jpg",
    "local_clubs": "local_clubs.jpg",
    "online": "online.jpg",
    "nutrition": "nutrition.jpg",
    "tech": "tech.jpg",
    "photo": "photo.jpg",
    "deals": "deals.jpg",
}
ALLOWED_COVER_UPLOAD_NAMES = set(DIGEST_COVER_FILES.values()) | {
    "local_road.jpg",
    "local_gravel.jpg",
    "local_mtb.jpg",
}
COVER_RUNTIME_VERSIONS: Dict[str, str] = {}


def _canonical_digest_topic(topic: str) -> str:
    """Нормализует внутренние типы черновиков (например, deals_urgent -> deals) к рубрике публикации."""
    t = (topic or "").strip().lower()
    return "deals" if t == "deals_urgent" else t


def get_digest_cover_url(topic: str) -> Optional[str]:
    fname = DIGEST_COVER_FILES.get(_canonical_digest_topic(topic))
    if not fname:
        return None
    ver = COVER_RUNTIME_VERSIONS.get(fname, DIGEST_COVER_VERSION)
    return f"{PAGES_BASE_URL}/assets/covers/{fname}?v={urllib.parse.quote(str(ver))}"


def build_digest_cover_preview(topic: str) -> Optional[Dict[str, Any]]:
    cover_url = get_digest_cover_url(topic)
    if not cover_url:
        return None
    return {
        "is_disabled": False,
        "url": cover_url,
        "prefer_large_media": True,
        "show_above_text": True,
    }

DIGEST_REGIONS: List[Tuple[str, str]] = [
    ("sochi_abhazia", "🌴 Абхазия / Сочи"),
    ("msk", "🏙 Москва и ЦФО"),
    ("spb", "⚓ СПб и Северо-Запад"),
    ("krasnodar", "☀️ Краснодар и Юг"),
    ("other", "🌍 Другой город"),
]
REGION_LABELS = {k: label for k, label in DIGEST_REGIONS}


def format_regions_label(raw_region: Optional[str]) -> str:
    s = (raw_region or "all").strip().lower()
    if not s or s == "all":
        return "Все регионы"
    parts = [p.strip() for p in s.split(",") if p.strip()]
    if not parts or "all" in parts:
        return "Все регионы"
    return ", ".join(REGION_LABELS.get(p, p) for p in parts)


def _build_add_region_keyboard(selected_regions: List[str]) -> Dict[str, Any]:
    reg_rows: List[List[Dict[str, Any]]] = [
        [{"text": "🌍 Все регионы (сохранить сразу)", "callback_data": "ag_add_reg:all"}],
    ]
    for r_key, r_lbl in DIGEST_REGIONS:
        mark = "✅ " if r_key in selected_regions else "⬜ "
        reg_rows.append([{"text": f"{mark}{r_lbl}", "callback_data": f"ag_add_reg_tog:{r_key}"}])
    if selected_regions:
        reg_rows.append([{"text": f"💾 Сохранить выбранные ({len(selected_regions)})", "callback_data": "ag_add_reg_save"}])
    reg_rows.append([{"text": "❌ Отмена", "callback_data": "ag_add_cancel"}])
    return {"inline_keyboard": reg_rows}


def _build_add_source_topic_keyboard() -> Dict[str, Any]:
    top_rows: List[List[Dict[str, Any]]] = [
        [{"text": "🤖 Авто-распределение (ИИ сам разложит)", "callback_data": "ag_add_top:auto"}]
    ]
    buf_t: List[Dict[str, Any]] = []
    for t_key, t_em, t_title in DIGEST_TOPICS:
        short_t = t_title.replace("Веломир: ", "")
        buf_t.append({"text": f"{t_em} {short_t}", "callback_data": f"ag_add_top:{t_key}"})
        if len(buf_t) == 2:
            top_rows.append(buf_t)
            buf_t = []
    if buf_t:
        top_rows.append(buf_t)
    top_rows.append([{"text": "❌ Отмена", "callback_data": "ag_add_cancel"}])
    return {"inline_keyboard": top_rows}

RIDING_PROFILES: List[Tuple[str, str, str]] = [
    ("road", "🛣️", "Шоссе"),
    ("gravel", "🪨", "Гравел"),
    ("mtb", "🚵", "МТБ"),
]
VALID_PROFILE_KEYS = {k for k, _, _ in RIDING_PROFILES}
PROFILE_META = {k: (em, title) for k, em, title in RIDING_PROFILES}
PROFILE_TAG_MAP = {
    "шоссе": "road",
    "гравел": "gravel",
    "мтб": "mtb",
    "mtb": "mtb",
}
MSK_TZ = datetime.timezone(datetime.timedelta(hours=3))
PENDING_DIGEST: Dict[int, str] = {}
PENDING_BROADCAST: Dict[int, Dict[str, Any]] = {}

# ==================== УМНЫЙ ФОРМАТИРОВЩИК ОБЩЕЙ РАССЫЛКИ ====================
def _entities_to_html(raw_text: str, entities: Optional[List[Dict[str, Any]]]) -> str:
    """Конвертирует Telegram MessageEntity (смещения в UTF-16) в безопасный HTML."""
    if not raw_text:
        return ""
    if not entities:
        return html.escape(raw_text)

    utf16_bytes = raw_text.encode("utf-16-le")
    u16_len = len(utf16_bytes) // 2

    def u16_to_py_idx(u16_pos: int) -> int:
        clamped = max(0, min(u16_pos, u16_len))
        return len(utf16_bytes[: clamped * 2].decode("utf-16-le", errors="ignore"))

    tag_map: Dict[str, Tuple[str, str]] = {
        "bold": ("<b>", "</b>"),
        "italic": ("<i>", "</i>"),
        "underline": ("<u>", "</u>"),
        "strikethrough": ("<s>", "</s>"),
        "code": ("<code>", "</code>"),
        "pre": ("<pre>", "</pre>"),
        "blockquote": ("<blockquote>", "</blockquote>"),
        "expandable_blockquote": ("<blockquote expandable>", "</blockquote>"),
    }

    spans: List[Tuple[int, int, str, str]] = []
    for ent in entities:
        etype = ent.get("type")
        if etype in tag_map:
            o_tag, c_tag = tag_map[etype]
        elif etype == "text_link" and ent.get("url"):
            safe_url = html.escape(str(ent["url"]), quote=True)
            if safe_url.startswith(("https://", "http://", "tg://")):
                o_tag, c_tag = f'<a href="{safe_url}">', "</a>"
            else:
                continue
        else:
            continue
        py_start = u16_to_py_idx(int(ent.get("offset", 0)))
        py_end = u16_to_py_idx(int(ent.get("offset", 0)) + int(ent.get("length", 0)))
        if py_end > py_start:
            spans.append((py_start, py_end, o_tag, c_tag))

    if not spans:
        return html.escape(raw_text)

    opens: Dict[int, List[str]] = {}
    closes: Dict[int, List[str]] = {}
    for idx, (s, e, o_t, c_t) in enumerate(spans):
        opens.setdefault(s, []).append(f"{idx}:O:{o_t}")
        closes.setdefault(e, []).append(f"{idx}:C:{c_t}")

    out: List[str] = []
    for i, ch in enumerate(raw_text):
        for item in closes.get(i, []):
            out.append(item.split(":", 2)[2])
        for item in opens.get(i, []):
            out.append(item.split(":", 2)[2])
        out.append(html.escape(ch))
    for item in closes.get(len(raw_text), []):
        out.append(item.split(":", 2)[2])
    return "".join(out)


def _strip_html_tags(s: str) -> str:
    return re.sub(r"<[^>]+>", "", s or "")


def format_broadcast_html(raw_text: str, entities: Optional[List[Dict[str, Any]]] = None) -> str:
    """Форматирует текст общей рассылки: сохраняет entities, **bold**, расставляет отступы между абзацами."""
    cleaned = (raw_text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not cleaned:
        return ""

    # Если прилетели entities из Telegram — конвертируем их; иначе поддерживаем **жирный**
    if entities:
        html_body = _entities_to_html(cleaned, entities)
    else:
        # Защищаем **текст** перед экранированием
        placeholders: List[Tuple[str, str]] = []

        def _repl_bold(m: re.Match) -> str:
            token = f"@@BPLACEHOLDER{len(placeholders)}@@"
            placeholders.append((token, f"<b>{html.escape(m.group(1))}</b>"))
            return token

        protected = re.sub(r"\*\*([^\n*]+?)\*\*", _repl_bold, cleaned)
        escaped = html.escape(protected)
        for token, b_html in placeholders:
            escaped = escaped.replace(token, b_html)
        html_body = escaped

    # Расставляем воздух между абзацами, если пользователь скопировал текст со слипшимися одиночными \n
    lines = [ln.strip() for ln in html_body.split("\n")]
    is_bullet = lambda ln: bool(re.match(r"^(?:[•▪▫\-—*]\s+|👇)", ln))
    has_any_bold = "<b>" in html_body

    blocks: List[str] = []
    cur_group: List[str] = []
    cur_is_list = False

    for idx_ln, ln in enumerate(lines):
        if not ln:
            if cur_group:
                blocks.append("\n".join(cur_group))
                cur_group = []
                cur_is_list = False
            continue

        # Если текст совсем без выделений и первая строка короткая — делаем её заголовком
        if idx_ln == 0 and not has_any_bold and not is_bullet(ln) and len(_strip_html_tags(ln)) <= 115:
            blocks.append(f"<b>{ln}</b>")
            continue

        # Строку с 👇 всегда выносим отдельным финальным абзацем
        if ln.startswith("👇"):
            if cur_group:
                blocks.append("\n".join(cur_group))
                cur_group = []
                cur_is_list = False
            blocks.append(ln)
            continue

        line_is_bullet = is_bullet(ln)
        if not cur_group:
            cur_group = [ln]
            cur_is_list = line_is_bullet
        elif line_is_bullet and cur_is_list:
            cur_group.append(ln)
        else:
            blocks.append("\n".join(cur_group))
            cur_group = [ln]
            cur_is_list = line_is_bullet

    if cur_group:
        blocks.append("\n".join(cur_group))

    return "\n\n".join(blocks)


MONTH_NAMES = [
    "",
    "Январь",
    "Февраль",
    "Март",
    "Апрель",
    "Май",
    "Июнь",
    "Июль",
    "Август",
    "Сентябрь",
    "Октябрь",
    "Ноябрь",
    "Декабрь",
]

# Глобальные переменные (обновляются парсером)
RIDES_DATA = {}
CAMPS_DATA = []
PARTNER_CHAT_USERNAMES: set = {"craftgel"}
PARTNER_CHAT_IDS: set = set()

# Состояние ожидающих действий владельца и шага знакомства
PENDING_INPUT: Dict[Any, Dict[str, Any]] = {}
PENDING_ROLLBACK: Dict[int, str] = {}
PENDING_ONBOARDING_NAME: Dict[int, Dict[str, Any]] = {}
ONBOARDING_NAME_TTL_SEC = 900.0  # 15 минут
PENDING_BUDDY_INPUT: Dict[int, Dict[str, Any]] = {}
BUDDY_INPUT_TTL_SEC = 900.0  # 15 минут
RIDE_BUDDIES_MAX_ACTIVE = 3
BUDDY_JOINED_CACHE: set = set()
BUDDY_DISC_META: Dict[str, Tuple[str, str]] = {
    "road": ("🛣️", "Шоссе"),
    "gravel": ("🪨", "Гравел"),
    "mtb": ("🚵", "МТБ"),
    "all": ("🚴", "Любой формат"),
}
PENDING_PROFILE_NAME: Dict[int, Dict[str, Any]] = {}
PENDING_SHOP_SUGGEST: Dict[int, Dict[str, Any]] = {}
SHOP_SUGGEST_TTL_SEC = 900.0
SHOP_SUGGEST_BONUS_AMOUNT = 100
PROFILE_NAME_TTL_SEC = 900.0  # 15 минут
WELCOME_BONUS_AMOUNT = 1000
BDAY_BONUS_CODE = "bday_2026_1888"
BDAY_BONUS_AMOUNT = 1888
BDAY_BONUS_EXPIRES_DAYS = 365
BDAY_PROMO_END_MSK = datetime.datetime(2026, 12, 13, 23, 59, 59, tzinfo=MSK_TZ)
BDAY_CLAIMED_CACHE: set = set()


def is_bday_promo_active() -> bool:
    return datetime.datetime.now(MSK_TZ) <= BDAY_PROMO_END_MSK


async def grant_bday_bonus_if_eligible(
    session: ClientSession,
    user_id: int,
) -> Tuple[bool, int, str]:
    """Однократно начисляет праздничный подарок +1 888 ₽ сроком на 1 год (365 дней)."""
    uid = int(user_id)
    if not is_bday_promo_active():
        cur = await aggregator.sb_get_bonus_balance(session, uid)
        return False, cur, "expired"
    if uid in BDAY_CLAIMED_CACHE or await aggregator.sb_has_bonus_code(session, uid, BDAY_BONUS_CODE):
        BDAY_CLAIMED_CACHE.add(uid)
        cur = await aggregator.sb_get_bonus_balance(session, uid)
        return False, cur, "already_granted"
    BDAY_CLAIMED_CACHE.add(uid)
    ok, new_bal, msg = await aggregator.sb_adjust_bonus(
        session=session,
        user_id=uid,
        amount=BDAY_BONUS_AMOUNT,
        note="Подарок на день рождения Кирилла (Abhaz Band) — действует 1 год",
        code=BDAY_BONUS_CODE,
        expires_days=BDAY_BONUS_EXPIRES_DAYS,
        allow_negative=False,
    )
    if not ok and msg != "already_granted":
        BDAY_CLAIMED_CACHE.discard(uid)
    return ok, new_bal, msg


# ==================== РОЗЫГРЫШИ НЕДЕЛИ (3 ПОБЕДИТЕЛЯ + СУПЕРПРИЗ) ====================
GIVEAWAY_SHARE_BOT = "abhazband_ai"
GIVEAWAY_REF_LIMIT = 5
ACTIVE_DAILY_GIVEAWAY_ID = "drop_fri"
GIVEAWAY_POST_URLS: Dict[str, str] = {}

GIVEAWAYS_CONFIG: Dict[str, Dict[str, Any]] = {
    "drop_wed": {
        "post_url": "",
        "title": "Ср, 9 дек — Форматы выходного дня & Band Pass",
        "short": "Ср • Форматы & Band Pass",
        "draw_date": "10.12.2026 в 19:00 МСК",
        "prizes": [
            "🥇 1 место: 1 бесплатный Weekend в 2027 году",
            "🥈 2 место: 1 бесплатный Social Ride в 2027 году",
            "🥉 3 место: Скидка 28% на 1 Band Pass любого формата",
        ],
        "cta_text": "📅 Хочешь посмотреть календарь событий?",
        "cta_web_app": "/?tab=calendar",
        "is_super": False,
    },
    "drop_fri": {
        "post_url": "",
        "title": "Hill Climb & KoM: VeloRun 2027",
        "short": "Hill Climb & VeloRun",
        "draw_date": "13.12.2026 в 21:00 МСК",
        "prizes": [
            "🥇 1 место: Слот на KoM: VeloRun I",
            "🥈 2 место: Слот на Hill Climb",
            "🥉 3 место: Скидка 50% на любой однодневный формат гонки",
        ],
        "cta_buttons": [
            {"text": "⚡ Прикинуть питание на подъём", "callback_data": "nt_start"},
            {"text": "📅 Календарь сезона 2027", "web_app_path": "/?tab=calendar"},
        ],
        "is_super": False,
    },
    "drop_sat": {
        "post_url": "",
        "title": "Вс, 13 дек — Кемпы Abhaz Band 2027",
        "short": "Вс • Кемпы 2027",
        "draw_date": "14.12.2026 в 19:00 МСК",
        "prizes": [
            "🥇 1 место: Сертификат 10 000 ₽ на любой кемп 2027",
            "🥈 2 место: Сертификат 5 000 ₽ на любой кемп 2027",
            "🥉 3 место: Сертификат 3 000 ₽ на любой кемп 2027",
        ],
        "cta_text": "🏕 Посмотреть все кемпы 2027",
        "cta_web_app": "/?tab=camps",
        "is_super": False,
    },
    "drop_sun": {
        "post_url": "",
        "title": "Вс 13 дек – Ср 16 дек — 🏆 СУПЕРПРИЗ",
        "short": "Вс • 🏆 СУПЕРПРИЗ",
        "draw_date": "16.12.2026 в 19:00 МСК",
        "prizes": [
            "🥇 1 место: Клубная джерси Abhaz Band (по твоим меркам)",
            "🥈 2 место: Band Pass на месяц (любой формат)",
            "🥉 3 место: +3 000 ₽ на бонусный счёт в Кабинете",
        ],
        "cta_text": "🚀 Открыть Abhaz Band Hub",
        "cta_web_app": "/",
        "is_super": True,
    },
}


def get_giveaway_post_url(gid: str) -> str:
    override = (GIVEAWAY_POST_URLS.get(gid) or "").strip()
    if override:
        return override
    cfg = GIVEAWAYS_CONFIG.get(gid) or {}
    return (cfg.get("post_url") or "").strip()


def get_giveaway_ref_share_url(user_id: int) -> str:
    deep_link = f"https://t.me/{GIVEAWAY_SHARE_BOT}?start=drop_ref_{int(user_id)}"
    share_text = (
        "Залетай в экосистему Abhaz Band! Кирилл на ДР дарит 1 888 ₽ на события клуба "
        "и каждый день разыгрывает слоты на заезды, кемпы и главный Суперприз 16 декабря:"
    )
    return "https://t.me/share/url?" + urllib.parse.urlencode(
        {"url": deep_link, "text": share_text},
        quote_via=urllib.parse.quote,
    )


async def handle_giveaway_entry(
    session: ClientSession,
    chat_id: int,
    user: dict,
    giveaway_id: str,
    thread_id: Optional[int] = None,
    ref_inviter_id: Optional[int] = None,
    is_brand_new_user: bool = False,
) -> None:
    uid = int(user.get("id") or chat_id)
    gid = giveaway_id if giveaway_id in GIVEAWAYS_CONFIG else ACTIVE_DAILY_GIVEAWAY_ID
    cfg = GIVEAWAYS_CONFIG[gid]
    sub = await sb_get_subscriber(session, uid)
    display_name = _get_user_display_name(sub, user) or "Райдер"
    username = (user.get("username") or "").strip().lstrip("@")

    # Проверяем, не закрыт ли уже этот розыгрыш
    res_row = await aggregator.sb_get_giveaway_result(session, gid)
    if res_row and res_row.get("status") == "closed":
        await send_message(
            session,
            chat_id,
            f"⏰ <b>Розыгрыш «{html.escape(cfg['title'])}» уже завершён!</b>\n\n"
            "Следи за каналом <b>Abhaz Band</b> — завтра будет новый дроп и новые 3 победителя!",
            reply_markup={
                "inline_keyboard": [
                    [{"text": "🚀 Открыть Abhaz Band Hub", "web_app": {"url": f"{MINIAPP_URL}/"}}],
                    [{"text": "🏠 Главное меню", "callback_data": "nav_overview"}],
                ]
            },
            message_thread_id=thread_id,
        )
        return

    entry, is_new, err_msg = await aggregator.sb_add_giveaway_entry(
        session=session,
        giveaway_id=gid,
        user_id=uid,
        username=username,
        display_name=display_name,
        entry_type="daily",
        referred_by=ref_inviter_id if (ref_inviter_id and ref_inviter_id != uid) else None,
    )
    if not entry:
        await send_message(
            session,
            chat_id,
            f"⚠️ Не удалось зарегистрировать билет ({html.escape(err_msg[:120])}). Попробуй ещё раз через минуту.",
            message_thread_id=thread_id,
        )
        return

    # Начисляем +1 билет в воскресный суперприз пригласившему (только за новых пользователей, лимит 5)
    if is_brand_new_user and ref_inviter_id and int(ref_inviter_id) != uid:
        inv_id = int(ref_inviter_id)
        inv_refs = await aggregator.sb_list_giveaway_entries(session, user_id=inv_id, entry_type="ref", limit=20)
        if len(inv_refs) < GIVEAWAY_REF_LIMIT:
            inv_sub = await sb_get_subscriber(session, inv_id)
            inv_name = _get_user_display_name(inv_sub) or "Райдер"
            inv_un = (inv_sub.get("username") if inv_sub else "") or ""
            ref_row, ref_ok, _ = await aggregator.sb_add_giveaway_entry(
                session=session,
                giveaway_id="drop_sun",
                user_id=inv_id,
                username=inv_un,
                display_name=inv_name,
                entry_type="ref",
                referred_by=uid,
            )
            if ref_ok and ref_row:
                inv_all = await aggregator.sb_list_giveaway_entries(session, user_id=inv_id, limit=50)
                friend_disp = f"@{username}" if username else html.escape(display_name)
                try:
                    await send_message(
                        session,
                        inv_id,
                        f"🔥 <b>Твой друг {friend_disp} зашёл в Abhaz Band!</b>\n\n"
                        f"• Тебе добавлен <b>+1 билет</b> в розыгрыш Суперприза (16.12)!\n"
                        f"• 🏆 Всего твоих билетов на Суперприз: <b>{len(inv_all)}</b> "
                        f"(за друзей: {len(inv_refs) + 1}/{GIVEAWAY_REF_LIMIT})",
                    )
                except Exception:
                    pass

    # Считаем порядковый номер билета в этом дне и общее число билетов пользователя на суперприз
    day_entries = await aggregator.sb_list_giveaway_entries(session, giveaway_id=gid, limit=1000)
    ticket_num = next((i for i, r in enumerate(day_entries, 1) if int(r["user_id"]) == uid), len(day_entries))
    my_all = await aggregator.sb_list_giveaway_entries(session, user_id=uid, limit=50)
    my_refs_cnt = sum(1 for r in my_all if r.get("entry_type") == "ref")

    # Если новичок пришёл по реф-ссылке и ещё не забрал 1888 ₽ — подсказываем кнопкой
    bday_btn = None
    if is_bday_promo_active() and not (uid in BDAY_CLAIMED_CACHE or await aggregator.sb_has_bonus_code(session, uid, BDAY_BONUS_CODE)):
        bday_btn = [{"text": f"🎂 Забрать подарок +{_fmt_rub(BDAY_BONUS_AMOUNT)} ₽", "callback_data": "claim_bday_1888"}]

    prizes_block = "\n".join(cfg["prizes"])
    status_hdr = (
        f"🎟 <b>Ты в розыгрыше! Твой билет: #{ticket_num}</b>"
        if is_new
        else f"🎟 <b>Ты уже участвуешь! Твой билет: #{ticket_num}</b>"
    )
    p_url = get_giveaway_post_url(gid)
    post_url_line = f'📖 <a href="{html.escape(p_url, quote=True)}">Пост о событии и условиях</a>\n' if p_url else ""
    msg_text = (
        f"{status_hdr}\n"
        f"📌 <b>{html.escape(cfg['title'])}</b>\n"
        f"{post_url_line}\n"
        f"<b>Розыгрыш {html.escape(cfg.get('draw_date', 'в 19:00 МСК'))}:</b>\n{prizes_block}\n\n"
        f"🏆 <b>Твоих билетов на Суперприз (итоги 16.12): {len(my_all)}</b>\n"
        f"<i>Хочешь увеличить шансы? Позови друзей — за каждого нового райдера +1 билет в суперприз (засчитано: {my_refs_cnt}/{GIVEAWAY_REF_LIMIT}).</i>"
    )

    kb_rows: List[List[Dict[str, Any]]] = []
    if cfg.get("cta_buttons"):
        for btn in cfg["cta_buttons"]:
            if btn.get("web_app_path"):
                kb_rows.append([{"text": btn["text"], "web_app": {"url": f"{MINIAPP_URL}{btn['web_app_path']}"}}])
            elif btn.get("callback_data"):
                kb_rows.append([{"text": btn["text"], "callback_data": btn["callback_data"]}])
    elif cfg.get("cta_web_app"):
        kb_rows.append([{"text": cfg["cta_text"], "web_app": {"url": f"{MINIAPP_URL}{cfg['cta_web_app']}"}}])
    elif cfg.get("cta_callback"):
        kb_rows.append([{"text": cfg["cta_text"], "callback_data": cfg["cta_callback"]}])
    kb_rows.append([{"text": "📤 Позвать друга (+1 билет на суперприз)", "url": get_giveaway_ref_share_url(uid)}])
    if bday_btn:
        kb_rows.append(bday_btn)
    kb_rows.append([{"text": "🏠 Главное меню", "callback_data": "nav_overview"}])

    await send_message(session, chat_id, msg_text, reply_markup={"inline_keyboard": kb_rows}, message_thread_id=thread_id)


async def build_admin_giveaways_ui(session: ClientSession) -> Tuple[str, Dict[str, Any]]:
    all_entries = await aggregator.sb_list_giveaway_entries(session, limit=2000)
    counts: Dict[str, int] = {}
    for e in all_entries:
        g = e.get("giveaway_id") or ""
        counts[g] = counts.get(g, 0) + 1

    lines = [
        "🎲 <b>Розыгрыши Abhaz Band (9–13 декабря)</b>\n",
        f"• Всего билетов в системе (пул Суперприза): <b>{len(all_entries)}</b>\n",
        "Выбери день, чтобы получить ссылку для поста или провести розыгрыш 3 победителей:",
    ]
    kb_rows: List[List[Dict[str, Any]]] = []
    for gid, cfg in GIVEAWAYS_CONFIG.items():
        res = await aggregator.sb_get_giveaway_result(session, gid)
        is_closed = bool(res and res.get("status") == "closed")
        cnt = len(all_entries) if cfg.get("is_super") else counts.get(gid, 0)
        mark = "✅" if is_closed else "🟢"
        kb_rows.append([{"text": f"{mark} {cfg['short']} ({cnt} бил.)", "callback_data": f"gw_adm_view:{gid}"}])
    kb_rows.append([
        {"text": "🔄 Обновить", "callback_data": "gw_adm_home"},
        {"text": "⬅️ Назад в панель", "callback_data": "sys_status"},
    ])
    return "\n".join(lines), {"inline_keyboard": kb_rows}


async def build_admin_giveaway_card_ui(session: ClientSession, gid: str) -> Tuple[str, Dict[str, Any]]:
    cfg = GIVEAWAYS_CONFIG.get(gid)
    if not cfg:
        return "⚠️ Розыгрыш не найден.", {"inline_keyboard": [[{"text": "⬅️ Назад", "callback_data": "gw_adm_home"}]]}
    entries = (
        await aggregator.sb_list_giveaway_entries(session, limit=2000)
        if cfg.get("is_super")
        else await aggregator.sb_list_giveaway_entries(session, giveaway_id=gid, limit=1000)
    )
    uniq_users = len({int(e["user_id"]) for e in entries})
    res = await aggregator.sb_get_giveaway_result(session, gid)
    is_closed = bool(res and res.get("status") == "closed")
    deep_link = f"https://t.me/{GIVEAWAY_SHARE_BOT}?start={gid}"

    p_url = get_giveaway_post_url(gid)
    post_info = f'• Пост: <a href="{html.escape(p_url, quote=True)}">{html.escape(p_url)}</a>' if p_url else "• Пост: <i>не задан</i>"
    lines = [
        f"🎲 <b>{html.escape(cfg['title'])}</b>\n",
        f"• Статус: <b>{'✅ Завершён' if is_closed else '🟢 Идёт приём билетов'}</b>",
        f"• Билетов: <b>{len(entries)}</b> (уникальных райдеров: <b>{uniq_users}</b>)",
        f"• Ссылка для поста: <code>{deep_link}</code>",
        f"{post_info}\n",
        "<b>Призы:</b>",
        *cfg["prizes"],
    ]
    if is_closed and isinstance(res.get("winners"), list) and res["winners"]:
        lines.append("\n<b>Победители:</b>")
        for w in res["winners"]:
            who = f"@{w['username']}" if w.get("username") else html.escape(w.get("display_name") or f"ID {w.get('user_id')}")
            lines.append(f"• {w.get('place')} место: <b>{who}</b> (билет #{w.get('ticket_num')})")

    kb_rows: List[List[Dict[str, Any]]] = []
    if not is_closed:
        kb_rows.append([{"text": "🎲 Разыграть 3 победителей прямо сейчас", "callback_data": f"gw_adm_draw:{gid}"}])
    kb_rows.append([{"text": "🔗 Задать ссылку на пост", "callback_data": f"gw_adm_url:{gid}"}])
    kb_rows.append([
        {"text": "🔄 Обновить", "callback_data": f"gw_adm_view:{gid}"},
        {"text": "⬅️ Все розыгрыши", "callback_data": "gw_adm_home"},
    ])
    return "\n".join(lines), {"inline_keyboard": kb_rows}


async def execute_giveaway_draw(session: ClientSession, gid: str) -> Tuple[bool, str]:
    cfg = GIVEAWAYS_CONFIG.get(gid)
    if not cfg:
        return False, "Розыгрыш не найден."
    existing_res = await aggregator.sb_get_giveaway_result(session, gid)
    if existing_res and existing_res.get("status") == "closed":
        return False, "Этот розыгрыш уже проведён."

    entries = (
        await aggregator.sb_list_giveaway_entries(session, limit=2000)
        if cfg.get("is_super")
        else await aggregator.sb_list_giveaway_entries(session, giveaway_id=gid, limit=1000)
    )
    if not entries:
        return False, "Пока нет ни одного билета — разыгрывать некого."

    # Индексируем билеты с номерами 1..N и выбираем до 3 уникальных победителей
    indexed = [(i, e) for i, e in enumerate(entries, 1)]
    pool = list(indexed)
    winners: List[Dict[str, Any]] = []
    chosen_uids = set()
    prizes = cfg["prizes"]

    while len(winners) < min(3, len({int(e["user_id"]) for e in entries})) and pool:
        t_num, pick = random.choice(pool)
        uid = int(pick["user_id"])
        pool = [(n, e) for n, e in pool if int(e["user_id"]) != uid]
        if uid in chosen_uids:
            continue
        chosen_uids.add(uid)
        place = len(winners) + 1
        prize_lbl = prizes[place - 1] if place - 1 < len(prizes) else f"{place} место"
        winners.append({
            "place": place,
            "ticket_num": t_num,
            "user_id": uid,
            "username": pick.get("username") or "",
            "display_name": pick.get("display_name") or "Райдер",
            "prize": prize_lbl,
        })

    await aggregator.sb_save_giveaway_result(session, gid, "closed", winners, len(entries))

    # Поздравляем каждого победителя в личку
    for w in winners:
        try:
            await send_message(
                session,
                int(w["user_id"]),
                f"🎉 <b>Поздравляем! Ты выиграл в розыгрыше Abhaz Band!</b>\n\n"
                f"• Розыгрыш: <b>{html.escape(cfg['title'])}</b>\n"
                f"• Твой выигрышный билет: <b>#{w['ticket_num']}</b>\n"
                f"• Твой приз: <b>{html.escape(w['prize'])}</b>\n\n"
                "Напиши Кириллу (@Piti4), чтобы забрать подарок или активировать слот/бонусы! ❤️🤍💚",
                reply_markup={"inline_keyboard": [[{"text": "💬 Написать @Piti4", "url": "https://t.me/Piti4"}]]},
            )
        except Exception as exc:
            logging.warning(f"giveaway winner DM error ({w['user_id']}): {exc}")

    # Формируем готовый протокол для пересылки в канал
    proto_lines = [
        f"🎉 <b>Итоги розыгрыша — {html.escape(cfg['title'])}</b>\n",
        f"🎟 Всего участвовало билетов: <b>{len(entries)}</b>\n",
        "<b>Наши победители:</b>",
    ]
    for w in winners:
        who = f"@{w['username']}" if w.get("username") else html.escape(w.get("display_name") or "Райдер")
        proto_lines.append(f"{w['prize']}\n👉 <b>{who}</b> (билет #{w['ticket_num']})\n")
    proto_lines.append("Поздравляем! Победителям уже прилетели сообщения в личку. Завтра — новый пост и новый розыгрыш! ❤️🤍💚")
    return True, "\n".join(proto_lines)


async def build_user_giveaways_ui(session: ClientSession, user_id: int) -> Tuple[str, Dict[str, Any]]:
    """Экран «🎲 Розыгрыши и билеты» в Личном кабинете пользователя."""
    my_all = await aggregator.sb_list_giveaway_entries(session, user_id=user_id, limit=50)
    my_refs_cnt = sum(1 for r in my_all if r.get("entry_type") == "ref")
    my_daily_gids = {r.get("giveaway_id") for r in my_all if r.get("entry_type") != "ref"}

    active_gid = ACTIVE_DAILY_GIVEAWAY_ID
    cfg = GIVEAWAYS_CONFIG[active_gid]
    res_active = await aggregator.sb_get_giveaway_result(session, active_gid)
    is_active_closed = bool(res_active and res_active.get("status") == "closed")

    p_url = get_giveaway_post_url(active_gid)
    post_line = f'📖 <a href="{html.escape(p_url, quote=True)}">Пост о событии и условиях</a>\n' if p_url else ""

    lines = [
        "🎲 <b>Розыгрыши Abhaz Band</b>\n",
        f"🏆 <b>Твоих билетов на Суперприз (итоги 16.12): {len(my_all)}</b>",
        f"• За участие в днях: <b>{len(my_all) - my_refs_cnt}</b>",
        f"• За приглашённых друзей: <b>{my_refs_cnt}/{GIVEAWAY_REF_LIMIT}</b>\n",
        f"📌 <b>Текущий дроп: {html.escape(cfg['title'])}</b>",
    ]
    if post_line:
        lines.append(post_line.rstrip("\n"))

    if is_active_closed:
        lines.append("• Статус: <i>розыгрыш уже завершён, ждём следующий дроп!</i>")
    elif active_gid in my_daily_gids:
        day_entries = await aggregator.sb_list_giveaway_entries(session, giveaway_id=active_gid, limit=1000)
        t_num = next((i for i, r in enumerate(day_entries, 1) if int(r["user_id"]) == int(user_id)), len(day_entries))
        lines.append(f"• Твой билет: <b>#{t_num}</b> ✅")
        lines.append(f"• Итоги: <b>{html.escape(cfg.get('draw_date', 'в 19:00 МСК'))}</b>")
    else:
        lines.append(f"• Статус: <i>билет ещё не получен (итоги {html.escape(cfg.get('draw_date', 'в 19:00 МСК'))})</i>")

    lines.append("\n<i>💡 +1 билет начисляется автоматически, когда новый друг переходит по твоей ссылке и запускает помощника.</i>")

    kb_rows: List[List[Dict[str, Any]]] = []
    if not is_active_closed and active_gid not in my_daily_gids:
        kb_rows.append([{"text": "🎟 Забрать билет сегодняшнего розыгрыша", "callback_data": f"gw_claim:{active_gid}"}])
    elif not is_active_closed:
        if cfg.get("cta_buttons"):
            for btn in cfg["cta_buttons"]:
                if btn.get("web_app_path"):
                    kb_rows.append([{"text": btn["text"], "web_app": {"url": f"{MINIAPP_URL}{btn['web_app_path']}"}}])
                elif btn.get("callback_data"):
                    kb_rows.append([{"text": btn["text"], "callback_data": btn["callback_data"]}])
        elif cfg.get("cta_web_app"):
            kb_rows.append([{"text": cfg["cta_text"], "web_app": {"url": f"{MINIAPP_URL}{cfg['cta_web_app']}"}}])
        elif cfg.get("cta_callback"):
            kb_rows.append([{"text": cfg["cta_text"], "callback_data": cfg["cta_callback"]}])
    kb_rows.append([{"text": "📤 Позвать друга (+1 билет на суперприз)", "url": get_giveaway_ref_share_url(user_id)}])
    kb_rows.append([
        {"text": "👤 В кабинет", "callback_data": "pf_home"},
        {"text": "🏠 Меню", "callback_data": "nav_overview"},
    ])
    return "\n".join(lines), {"inline_keyboard": kb_rows}



def _parse_amount_and_note(raw_text: str, allow_signed: bool = True) -> Tuple[Optional[int], str]:
    """
    Умный парсер суммы и комментария из строки.
    Поддерживает пробелы в тысячах ('150 000 Кемп'), сокращения ('150 (тыс.) Кемп', '150 тыс', '150к', '75.5к')
    и знаки (+/-) для корректировок и бонусов.
    """
    s = (raw_text or "").strip()
    if not s:
        return None, ""
    sign_pat = r"([+-]?)" if allow_signed else r"(\+?)"
    # 1) Число с дробью или пробелами между разрядами (например: 150 000, 1 250 000, 75.5, -5 000)
    m = re.match(
        rf"^{sign_pat}\s*(\d+(?:[\s\u00a0]\d{{3}})*(?:[.,]\d+)?)\s*"
        r"(?:(\(?\s*(?:тыс\.?|т\.?\s*р\.?|к|k)\s*\)?)(?=\s|$|[,;:-]))?\s*(?:₽|руб\.?)?\s*(.*)$",
        s,
        flags=re.IGNORECASE,
    )
    if not m:
        return None, ""
    sign_s, num_s, mult_s, rest = m.group(1), m.group(2), m.group(3), (m.group(4) or "").strip()
    # Убираем пробелы внутри числа
    num_clean = re.sub(r"[\s\u00a0]+", "", num_s).replace(",", ".")
    try:
        val = float(num_clean)
    except ValueError:
        return None, ""
    if mult_s:
        val *= 1000.0
    int_val = int(round(val))
    if sign_s == "-":
        int_val = -abs(int_val)
    rest = rest.lstrip("-—:,. ").strip()
    return int_val, rest


def _fmt_rub(val: Any) -> str:
    try:
        return f"{int(val or 0):,}".replace(",", " ")
    except (TypeError, ValueError):
        return "0"


def _clean_display_name(raw_name: Optional[str]) -> str:
    """Очищает имя пользователя для безопасного показа и хранения."""
    cleaned = re.sub(r"[\r\n\t]+", " ", str(raw_name or "")).strip()
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    cleaned = cleaned.strip(" .,!?:;\"'«»()[]<>")
    return cleaned[:40]


def _is_valid_custom_name(raw_text: str) -> Tuple[bool, str]:
    """Проверяет, что введённый на шаге знакомства текст похож на имя, а не на вопрос или ссылку."""
    cleaned = _clean_display_name(raw_text)
    if not cleaned or len(cleaned) < 2:
        return False, ""
    if len(cleaned) > 35:
        return False, ""
    if "?" in raw_text or "http://" in raw_text.lower() or "https://" in raw_text.lower() or "t.me/" in raw_text.lower():
        return False, ""
    if len(cleaned.split()) > 3:
        return False, ""
    if not re.search(r"[a-zа-яё]", cleaned, flags=re.IGNORECASE):
        return False, ""
    return True, cleaned


def _get_user_display_name(sub: Optional[dict], user: Optional[dict] = None) -> str:
    """Возвращает сохранённое имя из Supabase, либо имя из Telegram-профиля."""
    if sub and _clean_display_name(sub.get("first_name")):
        return _clean_display_name(sub.get("first_name"))
    if user and _clean_display_name(user.get("first_name")):
        return _clean_display_name(user.get("first_name"))
    return ""


def _derive_topics_from_profiles(profiles: List[str]) -> List[str]:
    """Подбирает стартовый набор рубрик дайджеста на основе выбранных профилей катания."""
    p_set = set(profiles or ["road", "gravel"])
    picked: set = {"local_clubs", "online"}
    if "road" in p_set:
        picked.add("road")
        picked.add("tech")
    if "gravel" in p_set:
        picked.add("gravel")
        picked.add("tech")
    if "road" not in p_set and "gravel" not in p_set:
        # Например, выбран только МТБ
        picked.update({"nutrition", "deals"})
    return [k for k, _, _ in DIGEST_TOPICS if k in picked]
CONCIERGE_GUARD: Dict[int, Dict[str, Any]] = {}
CONCIERGE_COOLDOWN_SEC = 12.0
CONCIERGE_BURST_WINDOW_SEC = 600.0
CONCIERGE_BURST_MAX = 6
CONCIERGE_BURST_MUTE_SEC = 900.0


def _norm_spam_text(raw: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-zа-яё0-9]+", " ", (raw or "").lower())).strip()


def check_concierge_spam(user_id: int, raw_text: str) -> Tuple[bool, str, str]:
    """Умный антиспам для свободных вопросов консьержа (без дневной квоты). Для ADMIN_ID отключён."""
    if user_id == ADMIN_ID:
        return True, "ok", ""
    now = time.monotonic()
    st = CONCIERGE_GUARD.setdefault(
        user_id,
        {"last_ai_ts": 0.0, "recent_ts": [], "last_norm": "", "last_norm_ts": 0.0, "mute_until": 0.0},
    )

    if now < st["mute_until"]:
        left_min = max(1, int((st["mute_until"] - now + 59) // 60))
        return (
            False,
            "muted",
            f"⏳ <b>Слишком много запросов подряд</b> — сделаем небольшую паузу на ~{left_min} мин.\n\n"
            "Пока можно спокойно пользоваться всеми разделами через кнопки меню ниже 👇",
        )

    cleaned = (raw_text or "").strip()
    if len(cleaned) > 700:
        return (
            False,
            "too_long",
            "✂️ Сообщение слишком длинное. Сформулируй вопрос покороче (в 1–3 предложения) — так я отвечу быстрее и точнее.",
        )

    letters = re.findall(r"[a-zа-яё]", cleaned.lower())
    unique_letters = set(letters)
    if len(letters) < 3 or (len(letters) >= 6 and len(unique_letters) <= 2):
        return (
            False,
            "noise",
            "💬 Не совсем понял запрос. Напиши вопрос своими словами "
            "(например: <i>«Какие выезды по шоссе в эту субботу?»</i> или <i>«Посчитай питание на 100 км»</i>) "
            "или просто выбери нужный раздел кнопками ниже 👇",
        )

    norm = _norm_spam_text(cleaned)
    if norm and norm == st["last_norm"] and (now - st["last_norm_ts"]) < 90.0:
        return (
            False,
            "duplicate",
            "👀 Этот же вопрос ты только что задавал чуть выше. Если нужно уточнить детали — напиши подробнее или нажми кнопку ниже 👇",
        )

    gap = now - st["last_ai_ts"]
    if gap < CONCIERGE_COOLDOWN_SEC:
        left_s = max(1, int(CONCIERGE_COOLDOWN_SEC - gap + 0.99))
        return (
            False,
            "cooldown",
            f"⏳ Дай мне ещё {left_s} сек. — и можно задавать следующий вопрос!",
        )

    recent = [ts for ts in st["recent_ts"] if (now - ts) < CONCIERGE_BURST_WINDOW_SEC]
    st["recent_ts"] = recent
    if len(recent) >= CONCIERGE_BURST_MAX:
        st["mute_until"] = now + CONCIERGE_BURST_MUTE_SEC
        return (
            False,
            "burst",
            "⏳ Много вопросов за короткое время — сделаем паузу на 15 минут, чтобы не перегружать помощника.\n\n"
            "Календарь, кэмпы, калькулятор питания и настройки дайджеста работают без пауз по кнопкам ниже 👇",
        )

    return True, "ok", ""


def record_concierge_ai_call(user_id: int, raw_text: str) -> None:
    if user_id == ADMIN_ID:
        return
    now = time.monotonic()
    st = CONCIERGE_GUARD.setdefault(
        user_id,
        {"last_ai_ts": 0.0, "recent_ts": [], "last_norm": "", "last_norm_ts": 0.0, "mute_until": 0.0},
    )
    st["last_ai_ts"] = now
    st["last_norm"] = _norm_spam_text(raw_text)
    st["last_norm_ts"] = now
    st["recent_ts"] = [ts for ts in st["recent_ts"] if (now - ts) < CONCIERGE_BURST_WINDOW_SEC] + [now]


# ==================== ПАМЯТЬ ДИАЛОГА И ВЕЛО-ПОГОДА (OPEN-METEO) ====================
CONCIERGE_HISTORY: Dict[int, List[Tuple[float, str, str]]] = {}
CONCIERGE_HISTORY_TTL_SEC = 1800.0  # 30 минут
CONCIERGE_HISTORY_MAX_TURNS = 4


def get_concierge_history(user_id: int) -> List[Tuple[str, str]]:
    """Возвращает последние 4 актуальные пары (вопрос, ответ) для контекста диалога."""
    now = time.monotonic()
    items = CONCIERGE_HISTORY.get(user_id) or []
    fresh = [(ts, q, a) for ts, q, a in items if (now - ts) < CONCIERGE_HISTORY_TTL_SEC]
    if len(fresh) != len(items):
        CONCIERGE_HISTORY[user_id] = fresh
    return [(q, a) for _, q, a in fresh[-CONCIERGE_HISTORY_MAX_TURNS:]]


def append_concierge_history(user_id: int, user_q: str, bot_a: str) -> None:
    now = time.monotonic()
    items = CONCIERGE_HISTORY.get(user_id) or []
    fresh = [(ts, q, a) for ts, q, a in items if (now - ts) < CONCIERGE_HISTORY_TTL_SEC]
    fresh.append((now, (user_q or "").strip()[:300], (bot_a or "").strip()[:500]))
    CONCIERGE_HISTORY[user_id] = fresh[-CONCIERGE_HISTORY_MAX_TURNS:]


WEATHER_LOCATIONS: Dict[str, Dict[str, Any]] = {
    "gagra": {
        "title": "🌴 Гагра (Абхазия)",
        "short": "🌴 Гагра",
        "lat": 43.2786,
        "lon": 40.2654,
        "aliases": ("гагр", "пицунд", "абхаз", "риц", "мюссер", "псоу", "гудаут"),
    },
    "sukhum": {
        "title": "🌴 Сухум (Абхазия)",
        "short": "🌴 Сухум",
        "lat": 43.0015,
        "lon": 41.0234,
        "aliases": ("сухум", "очамчир", "гал", "афон"),
    },
    "adler": {
        "title": "🏔 Адлер / Сириус",
        "short": "🏔 Адлер",
        "lat": 43.4285,
        "lon": 39.9239,
        "aliases": ("адлер", "сириус", "имеретин", "олимп"),
    },
    "sochi": {
        "title": "🌊 Сочи",
        "short": "🌊 Сочи",
        "lat": 43.5855,
        "lon": 39.7231,
        "aliases": ("сочи", "хост", "мацест", "дагом", "лазарев"),
    },
    "krasnaya_polyana": {
        "title": "⛰ Красная Поляна",
        "short": "⛰ Поляна",
        "lat": 43.6819,
        "lon": 40.2054,
        "aliases": ("полян", "роза хутор", "эсто"),
    },
    "msk": {
        "title": "🏙 Москва",
        "short": "🏙 Москва",
        "lat": 55.7558,
        "lon": 37.6173,
        "aliases": ("москв", "мск", "подмосков", "крылатск", "дмитров", "серпухов"),
    },
    "spb": {
        "title": "⚓ Санкт-Петербург",
        "short": "⚓ СПб",
        "lat": 59.9343,
        "lon": 30.3351,
        "aliases": ("питер", "спб", "петербург", "ленобл", "выборг", "зеленогорск"),
    },
    "krasnodar": {
        "title": "☀️ Краснодар",
        "short": "☀️ Краснодар",
        "lat": 45.0355,
        "lon": 38.9753,
        "aliases": ("краснодар", "геленджик", "новоросс", "анап", "горячий ключ", "ростов"),
    },
}

REGION_TO_DEFAULT_WEATHER_CITY: Dict[str, str] = {
    "sochi_abhazia": "gagra",
    "msk": "msk",
    "spb": "spb",
    "krasnodar": "krasnodar",
    "other": "gagra",
}

WMO_WEATHER_MAP: Dict[int, Tuple[str, str]] = {
    0: ("☀️", "Ясно"),
    1: ("🌤", "Преимущественно ясно"),
    2: ("⛅", "Переменная облачность"),
    3: ("☁️", "Пасмурно"),
    45: ("🌫", "Туман"),
    48: ("🌫", "Изморозь / туман"),
    51: ("🌦", "Лёгкая морось"),
    53: ("🌦", "Морось"),
    55: ("🌧", "Сильная морось"),
    61: ("🌦", "Небольшой дождь"),
    63: ("🌧", "Дождь"),
    65: ("⛈", "Ливень"),
    71: ("🌨", "Небольшой снег"),
    73: ("❄️", "Снег"),
    75: ("❄️", "Сильный снег"),
    80: ("🌦", "Кратковременный дождь"),
    81: ("🌧", "Ливневый дождь"),
    82: ("⛈", "Сильный ливень"),
    95: ("⛈", "Гроза"),
    96: ("⛈", "Гроза с градом"),
    99: ("⛈", "Сильная гроза"),
}

_RU_SHORT_WD = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]


def is_weather_query(low_text: str) -> bool:
    """Определяет запрос про погоду (0 токенов Gemini)."""
    t = (low_text or "").strip().lower()
    if not t:
        return False
    # Исключаем вопросы про давление в шинах
    if "давлен" in t and any(w in t for w in ("шин", "покрыш", "колес", "бар", "psi")):
        return False
    return any(w in t for w in ("погод", "прогноз", "дожд", "ветер", "ветр", "температур", "градус", "осадк"))


def is_capabilities_query(low_text: str) -> bool:
    """Определяет прямой вопрос о возможностях бота (0 токенов Gemini — стабильный развёрнутый ответ)."""
    t = re.sub(r"[?!.,:;()\"'«»]+", " ", (low_text or "").strip().lower())
    t = re.sub(r"\s+", " ", t).strip()
    if not t or len(t) > 55:
        return False
    triggers = (
        "что ты умеешь",
        "что умеешь",
        "что умеет бот",
        "что ты можешь",
        "чем можешь помочь",
        "чем ты можешь помочь",
        "чем поможешь",
        "твои функции",
        "твои возможности",
        "какие у тебя функции",
        "расскажи о себе",
        "как тобой пользоваться",
        "как пользоваться ботом",
    )
    if any(tr in t for tr in triggers):
        return True
    return t in ("помощь", "help", "возможности", "функции", "инструкция")


def is_buddy_query(low_text: str) -> bool:
    """Определяет запрос на поиск компаньона / попутчика для выезда (0 токенов Gemini)."""
    t = (low_text or "").strip().lower()
    if not t or len(t) > 140:
        return False
    return any(
        kw in t
        for kw in (
            "компаньон",
            "попутчик",
            "напарник",
            "с кем покат",
            "с кем кат",
            "ищу компани",
            "найти компани",
            "покататься вместе",
            "покатать вместе",
            "вместе покат",
            "вместе кат",
            "компанию на выезд",
            "компанию покат",
        )
    )


_DIGEST_SCHEDULE_TOPIC_ALIASES: List[Tuple[str, Tuple[str, ...]]] = [
    ("gravel", ("гравел", "гравий", "gravel")),
    ("road", ("шоссе", "шоссейн", "road")),
    ("tech", ("желез", "тест", "tech", "компонент")),
    ("nutrition", ("питани", "гел", "nutrition")),
    ("local_clubs", ("клуб", "локальн")),
    ("online", ("онлайн", "станок", "станк", "zwift", "wattattack")),
    ("deals", ("акци", "скидк", "промокод", "deals")),
    ("photo", ("фото", "эстетик", "photo")),
]


def is_digest_schedule_query(low_text: str) -> bool:
    """Определяет вопрос про график/расписание выхода выпусков дайджеста (0 токенов Gemini)."""
    t = (low_text or "").strip().lower()
    if not t or len(t) > 160:
        return False
    has_time_ask = any(
        w in t
        for w in ("когда", "график", "расписан", "в какие дни", "по каким дням", "какие дни", "во сколько", "как часто")
    )
    if not has_time_ask:
        return False
    has_digest_word = any(w in t for w in ("дайджест", "выпуск", "рубрик"))
    has_pub_verb = any(w in t for w in ("выкладыва", "публику", "выходит", "выходят", "приходит", "приходят", "рассыл"))
    has_topic_word = any(
        any(al in t for al in aliases)
        for _, aliases in _DIGEST_SCHEDULE_TOPIC_ALIASES
    )
    return has_digest_word or (has_pub_verb and has_topic_word)


def _fmt_weekdays_set(days: set) -> str:
    return ", ".join(_RU_SHORT_WD[d] for d in sorted(days) if 0 <= d <= 6)


async def build_digest_schedule_ui(
    session: ClientSession,
    user_id: int,
    low_text: str,
) -> Tuple[str, Dict[str, Any]]:
    matched_topic: Optional[str] = None
    for t_key, aliases in _DIGEST_SCHEDULE_TOPIC_ALIASES:
        if any(al in low_text for al in aliases):
            matched_topic = t_key
            break

    lines: List[str] = ["📰 <b>График выхода велодайджеста Abhaz Band</b>\n"]
    if matched_topic:
        em, title = TOPIC_META.get(matched_topic, ("📰", matched_topic))
        if matched_topic == "tech":
            days_str = "Пн (Шоссе), Сб (Гравел)"
        elif matched_topic == "deals":
            days_str = f"{_fmt_weekdays_set(DIGEST_WEEKDAYS['deals'])} (или мгновенно днём 09:00–22:00 МСК)"
        else:
            days_str = _fmt_weekdays_set(DIGEST_WEEKDAYS.get(matched_topic, set()))
        lines.append(f"🎯 <b>{em} {html.escape(title)}:</b> <b>{days_str}</b>")

        if user_id == ADMIN_ID:
            drafts = await aggregator.sb_list_pending_drafts(session, limit=25)
            cnt_d = sum(1 for d in drafts if d.get("topic") == matched_topic)
            if cnt_d:
                lines.append(f"📝 <i>В копилке уже ждёт черновиков по этой рубрике: <b>{cnt_d}</b> (открой /drafts).</i>")
            else:
                lines.append("📥 <i>Готовых черновиков в копилке по этой рубрике сейчас нет.</i>")
        lines.append("")

    lines.append("<b>Полная сетка недели:</b>")
    for t_key, em, title in DIGEST_TOPICS:
        short_t = title.replace("Веломир: ", "")
        if t_key == "tech":
            d_str = "Пн (Шоссе), Сб (Гравел)"
        elif t_key == "deals":
            d_str = f"{_fmt_weekdays_set(DIGEST_WEEKDAYS['deals'])} (+ ⚡ мгновенно 09:00–22:00)"
        else:
            d_str = _fmt_weekdays_set(DIGEST_WEEKDAYS.get(t_key, set()))
        mark = "👉 " if t_key == matched_topic else "• "
        lines.append(f"{mark}{em} <b>{html.escape(short_t)}:</b> {d_str}")

    lines.append(
        f"\n⏰ <i>Доставка — в выбранный тобой час по МСК ({', '.join(f'{h:02d}:00' for h in DIGEST_HOURS)}).</i>"
    )
    if user_id == ADMIN_ID:
        lines.append("🤖 <i>Автосбор источников: 07:00 и 18:00 МСК • Утренняя напоминалка: 08:30 МСК.</i>")
        kb_rows = [
            [
                {"text": "📝 Черновики", "callback_data": "ag_drafts"},
                {"text": "📰 Настройки дайджеста", "callback_data": "dg_menu"},
            ],
            [{"text": "🏠 Меню", "callback_data": "nav_overview"}],
        ]
    else:
        kb_rows = [
            [{"text": "📰 Настроить велодайджест", "callback_data": "dg_menu"}],
            [{"text": "🏠 Меню", "callback_data": "nav_overview"}],
        ]
    return "\n".join(lines), {"inline_keyboard": kb_rows}


def get_capabilities_ui(user_name: Optional[str], region_label: str) -> Tuple[str, Dict[str, Any]]:
    clean_n = _clean_display_name(user_name)
    greet = f"{html.escape(clean_n)}, вот" if clean_n else "Вот"
    text = (
        f"⚡ <b>Что умеет Abhaz Band Hub</b>\n\n"
        f"{greet} всё, чем я могу быть тебе полезен прямо здесь:\n\n"
        f"• <b>🤖 ИИ-помощник (консьерж)</b> — просто пиши вопросы в чат своими словами: подберу выезды по твоему региону ({html.escape(region_label)}), онлайн-гонки, кэмпы и отвечу по базе клуба со ссылками.\n"
        "• <b>🌤 Живая вело-погода</b> — температура, ветер, риск дождя и совет по экипировке для Гагры, Адлера, Сочи, Красной Поляны, Москвы, СПб и Краснодара.\n"
        "• <b>🔔 Персональные напоминания в личку</b> — нажми «Напомнить» в календаре заездов или просто напиши: <i>«Напомни в пятницу в 18:00 про выезд»</i>.\n"
        "• <b>📰 Персональный велодайджест</b> — новости шоссе и гравела, железо, питание, клубы региона и акции в удобный тебе час по МСК.\n"
        "• <b>⚡ Калькулятор питания</b> — за 15 секунд посчитает гели и углеводы на гонку, заезд или кэмп.\n"
        "• <b>📅 Календарь, кэмпы и Abhaz Band Hub</b> — расписание выездов и сборов в Абхазии, bike-fit, давление в шинах и подбор велосипедов Life Ride Life.\n\n"
        "<i>💬 Пробуй прямо сейчас — жми любую кнопку ниже или просто напиши свой вопрос в чат!</i>"
    )
    markup = {
        "inline_keyboard": [
            [
                {"text": "🚀 Открыть мини-апп Abhaz Band Hub", "web_app": {"url": f"{MINIAPP_URL}/"}},
            ],
            [
                {"text": "⚡ Быстрые запросы", "callback_data": "ai_menu"},
                {"text": "🌤 Вело-погода", "callback_data": "ai_q:weather"},
            ],
            [
                {"text": "🔔 Мои напоминания", "callback_data": "rem_list"},
                {"text": "⚡ Питание на заезд", "callback_data": "nt_start"},
            ],
            [
                {"text": "📰 Велодайджест", "callback_data": "dg_menu"},
                {"text": "🏠 Меню", "callback_data": "nav_overview"},
            ],
        ]
    }
    return text, markup


def detect_explicit_weather_city(low_text: str) -> Optional[str]:
    """Возвращает код города ТОЛЬКО если он явно упомянут в тексте запроса, иначе None."""
    t = (low_text or "").strip().lower()
    if not t:
        return None
    for city_key, meta in WEATHER_LOCATIONS.items():
        if any(alias in t for alias in meta["aliases"]):
            return city_key
    return None


def detect_weather_city(low_text: str, user_region: str) -> str:
    """Находит город в тексте запроса или берёт дефолт по региону пользователя."""
    explicit = detect_explicit_weather_city(low_text)
    if explicit:
        return explicit
    return REGION_TO_DEFAULT_WEATHER_CITY.get(user_region or "sochi_abhazia", "gagra")


REGION_EXPLICIT_ALIASES: Dict[str, Tuple[str, ...]] = {
    "sochi_abhazia": (
        "абхаз", "гагр", "пицунд", "сухум", "риц", "мюссер", "псоу", "гудаут", "афон", "очамчир",
        "сочи", "адлер", "сириус", "имеретин", "красная полян", "красной полян", "поляне", "хост", "дагом",
    ),
    "msk": (
        "москв", "мск", "подмосков", "крылатск", "дмитров", "серпухов", "коломн", "волоколамск", "одинцов", "химк",
        "тул", "калуг", "твер", "ярославл", "воронеж", "рязан", "владимир", "обнинск", "липецк", "цфо",
    ),
    "spb": (
        "питер", "спб", "петербург", "ленобл", "выборг", "зеленогорск", "пушкин", "гатчин", "кронштадт",
        "карели", "петрозаводск", "великий новгород", "псков", "мурманск", "калининград",
    ),
    "krasnodar": (
        "краснодар", "геленджик", "кабардинк", "новоросс", "анап", "горячий ключ", "адыге", "ростов-на-дону",
        "ростове", "ставропол", "пятигорск", "кисловодск", "майкоп", "туапсе", "ейск",
    ),
}

REGION_SHORT_ACCUSATIVE: Dict[str, str] = {
    "sochi_abhazia": "Абхазию / Сочи",
    "msk": "Москву и ЦФО",
    "spb": "СПб и Северо-Запад",
    "krasnodar": "Краснодар и Юг",
}

CONCIERGE_MICRO_TIPS: Tuple[str, ...] = (
    "💡 Не нужно менять город в настройках — просто спроси «погода в Адлере» или «выезды в Москве».",
    "💡 Все заезды, календарь, кэмпы, GPX-треки и bike-fit удобно смотреть в мини-аппе 🚀 Abhaz Band Hub (кнопка «Экосистема» внизу слева).",
    "💡 Напиши «Напомни в пятницу в 19:00 про этот выезд» — и я пришлю напоминание в личку.",
    "💡 Хочешь прикинуть гели на дистанцию? Просто напиши «посчитай питание на 3 часа».",
    "💡 Полное расписание, маршруты на карте и клубный мерч всегда под рукой в быстром мини-аппе «Экосистема» (синяя кнопка внизу слева).",
    "💡 Профилем можно управлять прямо в чате: напиши «Зови меня…», «Сделай основным городом Москву» или «Присылай дайджест в 18».",
)
_CONCIERGE_TIP_COUNTER: Dict[int, int] = {}


def _next_concierge_tip(user_id: int) -> str:
    idx = _CONCIERGE_TIP_COUNTER.get(user_id, 0)
    _CONCIERGE_TIP_COUNTER[user_id] = idx + 1
    return CONCIERGE_MICRO_TIPS[idx % len(CONCIERGE_MICRO_TIPS)]


def detect_explicit_region(low_text: str) -> Optional[str]:
    """Определяет регион из текста запроса (только при явном упоминании города/региона)."""
    t = (low_text or "").strip().lower()
    if not t:
        return None
    for reg_key, aliases in REGION_EXPLICIT_ALIASES.items():
        if any(a in t for a in aliases):
            return reg_key
    return None


def parse_natural_name_change(raw_text: str) -> Optional[str]:
    """Распознаёт живую просьбу сменить имя (0 токенов Gemini)."""
    t = (raw_text or "").strip()
    if not t or len(t) > 70 or "?" in t:
        return None
    m = re.match(
        r"^(?:пожалуйста[,\s]+)?(?:зови\s+меня|называй\s+меня|обращайся\s+ко\s+мне|меня\s+зовут|смени\s+имя\s+на|поменяй\s+имя\s+на)\s+(.+)$",
        t,
        flags=re.IGNORECASE,
    )
    if not m:
        return None
    candidate = m.group(1).strip()
    ok, clean_n = _is_valid_custom_name(candidate)
    return clean_n if ok else None


def parse_natural_region_change(low_text: str) -> Optional[str]:
    """Распознаёт живую просьбу переключить основной город/регион (0 токенов Gemini)."""
    t = (low_text or "").strip().lower()
    if not t or len(t) > 100 or "?" in t:
        return None
    intent_markers = (
        "я переехал", "переехал в", "переехала в", "теперь живу", "я живу в", "мой город",
        "сделай основным", "смени город на", "поменяй город на", "переключи город на",
        "смени регион на", "поменяй регион на", "переключи регион на", "выбери регион",
        "поставь город", "поставь регион",
    )
    if not any(m in t for m in intent_markers):
        return None
    return detect_explicit_region(t)


def parse_natural_digest_hour_change(low_text: str) -> Optional[int]:
    """Распознаёт живую просьбу сменить час доставки дайджеста (0 токенов Gemini)."""
    t = (low_text or "").strip().lower()
    if not t or len(t) > 90 or "?" in t:
        return None
    if not any(w in t for w in ("дайджест", "доставк", "присылай", "рассылк")):
        return None
    if not any(w in t for w in ("в ", "на ", "утра", "вечера", "дня", ":00")):
        return None
    m = re.search(r"\b(?:в|на)\s*(\d{1,2})(?::00)?\b", t)
    if not m:
        m = re.search(r"\b(\d{1,2})(?::00)\b", t)
    if not m:
        return None
    h = int(m.group(1))
    if "вечер" in t and 1 <= h <= 11:
        h += 12
    if h < 0 or h > 23:
        return None
    # Подбираем ближайший доступный слот из DIGEST_HOURS = [8, 10, 12, 18, 21]
    return min(DIGEST_HOURS, key=lambda slot: abs(slot - h))


def _wmo_desc(code: Any) -> Tuple[str, str]:
    try:
        c = int(code)
    except (TypeError, ValueError):
        return "🌤", "Без осадков"
    return WMO_WEATHER_MAP.get(c, ("🌤", "Переменная погода"))


def _cycling_weather_tip(t_max: float, rain_prob: int, wind_ms: float) -> str:
    tips: List[str] = []
    if rain_prob >= 55:
        tips.append("высокий риск дождя — бери дождевик, крылья и сбрось 0.3–0.5 бар")
    elif rain_prob >= 30:
        tips.append("возможен дождь — кинь лёгкую ветровку/дождевик в карман")
    if wind_ms >= 9.0:
        tips.append("сильный ветер — аккуратнее с высоким профилем колёс на спусках")
    if t_max <= 6:
        tips.append("холодно — зимняя куртка, бахилы, тёплые перчатки и бафф")
    elif t_max <= 12:
        tips.append("прохладно — длинный рукав, жилетка/виндстоппер и наколенники")
    elif t_max <= 17:
        tips.append("комфортно — джерси с рукавами или короткий верх + жилетка на спуски")
    else:
        tips.append("отличная велопогода — короткий верх, очки и запас изотоника")
    return "; ".join(tips).capitalize() + "."


def build_weather_keyboard(current_city: str) -> Dict[str, Any]:
    quick_cities = ["gagra", "adler", "sochi", "krasnaya_polyana", "msk", "spb", "krasnodar", "sukhum"]
    rows: List[List[Dict[str, Any]]] = []
    buf: List[Dict[str, Any]] = []
    for ck in quick_cities:
        meta = WEATHER_LOCATIONS[ck]
        mark = "✅ " if ck == current_city else ""
        buf.append({"text": f"{mark}{meta['short']}", "callback_data": f"ai_wx:{ck}"})
        if len(buf) == 2:
            rows.append(buf)
            buf = []
    if buf:
        rows.append(buf)
    rows.append([
        {"text": "⚡ Быстрые запросы", "callback_data": "ai_menu"},
        {"text": "🏠 В меню", "callback_data": "nav_overview"},
    ])
    return {"inline_keyboard": rows}


WEATHER_CACHE: Dict[str, Tuple[float, str]] = {}
WEATHER_CACHE_TTL_SEC = 900.0  # 15 минут
WEATHER_HTTP_HEADERS = {
    "User-Agent": "AbhazBandHubBot/1.0 (https://t.me/AbhazBand_bot)",
    "Accept": "application/json",
}


def _wttr_code_emoji(code_raw: Any) -> str:
    try:
        c = int(code_raw)
    except (TypeError, ValueError):
        return "🌤"
    if c == 113:
        return "☀️"
    if c == 116:
        return "⛅"
    if c in (119, 122):
        return "☁️"
    if c in (143, 248, 260):
        return "🌫"
    if c in (200, 386, 389, 392, 395):
        return "⛈"
    if c in (179, 182, 185, 227, 230, 323, 326, 329, 332, 335, 338, 368, 371):
        return "❄️"
    if c in (176, 263, 266, 293, 296, 353):
        return "🌦"
    return "🌧"


async def _fetch_weather_open_meteo(session: ClientSession, meta: Dict[str, Any]) -> Tuple[Optional[str], Optional[str]]:
    params = {
        "latitude": meta["lat"],
        "longitude": meta["lon"],
        "timezone": "Europe/Moscow",
        "forecast_days": 7,
        "wind_speed_unit": "ms",
        "current": "temperature_2m,apparent_temperature,wind_speed_10m,precipitation,weather_code",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,wind_speed_10m_max",
    }
    url = "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(params)
    try:
        async with session.get(url, headers=WEATHER_HTTP_HEADERS, timeout=10) as resp:
            if resp.status != 200:
                return None, f"Open-Meteo HTTP {resp.status}"
            data = await resp.json()
    except Exception as exc:
        return None, f"Ошибка Open-Meteo: {exc}"

    cur = data.get("current") or {}
    daily = data.get("daily") or {}
    dates = daily.get("time") or []
    t_maxs = daily.get("temperature_2m_max") or []
    t_mins = daily.get("temperature_2m_min") or []
    p_probs = daily.get("precipitation_probability_max") or []
    w_maxs = daily.get("wind_speed_10m_max") or []
    w_codes = daily.get("weather_code") or []

    c_em, c_desc = _wmo_desc(cur.get("weather_code"))
    c_temp = cur.get("temperature_2m")
    c_app = cur.get("apparent_temperature")
    c_wind = cur.get("wind_speed_10m")

    lines = [f"🌤 <b>Вело-погода — {html.escape(meta['title'])}</b>\n"]
    if c_temp is not None:
        app_part = f" (ощущ. {round(float(c_app)):+d}°)" if c_app is not None else ""
        wind_part = f", ветер {float(c_wind):.1f} м/с" if c_wind is not None else ""
        lines.append(f"<b>Сейчас:</b> {c_em} {round(float(c_temp)):+d}°C{app_part} • {c_desc}{wind_part}\n")

    selected_indices: List[int] = []
    for idx, ds in enumerate(dates):
        try:
            d_obj = datetime.date.fromisoformat(ds)
        except Exception:
            continue
        if idx in (0, 1) or d_obj.weekday() in (5, 6):
            selected_indices.append(idx)
        if len(selected_indices) >= 4:
            break

    lines.append("<b>Ближайшие дни и выходные:</b>")
    for idx in selected_indices:
        try:
            d_obj = datetime.date.fromisoformat(dates[idx])
            day_tag = "Сегодня" if idx == 0 else ("Завтра" if idx == 1 else f"{_RU_SHORT_WD[d_obj.weekday()]}, {d_obj.strftime('%d.%m')}")
            em, _ = _wmo_desc(w_codes[idx] if idx < len(w_codes) else 0)
            tmax = round(float(t_maxs[idx])) if idx < len(t_maxs) and t_maxs[idx] is not None else 0
            tmin = round(float(t_mins[idx])) if idx < len(t_mins) and t_mins[idx] is not None else 0
            rain = int(p_probs[idx]) if idx < len(p_probs) and p_probs[idx] is not None else 0
            wind = float(w_maxs[idx]) if idx < len(w_maxs) and w_maxs[idx] is not None else 0.0
            lines.append(f"• <b>{day_tag}:</b> {em} {tmin:+d}…{tmax:+d}°C • 💧 {rain}% • 💨 {wind:.0f} м/с")
        except Exception:
            continue

    tip_idx = 1 if len(t_maxs) > 1 else 0
    if tip_idx < len(t_maxs) and t_maxs[tip_idx] is not None:
        tip_t = float(t_maxs[tip_idx])
        tip_r = int(p_probs[tip_idx]) if tip_idx < len(p_probs) and p_probs[tip_idx] is not None else 0
        tip_w = float(w_maxs[tip_idx]) if tip_idx < len(w_maxs) and w_maxs[tip_idx] is not None else 0.0
        lines.append(f"\n🚴 <b>Экипировка:</b> {html.escape(_cycling_weather_tip(tip_t, tip_r, tip_w))}")

    lines.append("\n<i>Выбери другой город кнопкой ниже или напиши вопрос помощнику:</i>")
    return "\n".join(lines), None


async def _fetch_weather_wttr(session: ClientSession, meta: Dict[str, Any]) -> Tuple[Optional[str], Optional[str]]:
    """Резервный источник вело-погоды через wttr.in (если Open-Meteo недоступен или дал 429)."""
    url = f"https://wttr.in/{meta['lat']},{meta['lon']}?format=j1&lang=ru"
    try:
        async with session.get(url, headers=WEATHER_HTTP_HEADERS, timeout=10) as resp:
            if resp.status != 200:
                return None, f"wttr.in HTTP {resp.status}"
            data = await resp.json(content_type=None)
    except Exception as exc:
        return None, f"Ошибка wttr.in: {exc}"

    cur_list = data.get("current_condition") or []
    cur = cur_list[0] if cur_list else {}
    days = data.get("weather") or []

    c_em = _wttr_code_emoji(cur.get("weatherCode"))
    ru_desc_list = cur.get("lang_ru") or cur.get("weatherDesc") or []
    c_desc = (ru_desc_list[0].get("value") if ru_desc_list and isinstance(ru_desc_list[0], dict) else "") or "Переменная погода"
    c_temp = cur.get("temp_C")
    c_app = cur.get("FeelsLikeC")
    c_wind_kmh = cur.get("windspeedKmph")

    lines = [f"🌤 <b>Вело-погода — {html.escape(meta['title'])}</b>\n"]
    if c_temp is not None:
        app_part = f" (ощущ. {round(float(c_app)):+d}°)" if c_app is not None else ""
        wind_part = f", ветер {float(c_wind_kmh) / 3.6:.1f} м/с" if c_wind_kmh is not None else ""
        lines.append(f"<b>Сейчас:</b> {c_em} {round(float(c_temp)):+d}°C{app_part} • {html.escape(c_desc)}{wind_part}\n")

    lines.append("<b>Прогноз на ближайшие дни:</b>")
    tip_t, tip_r, tip_w = 15.0, 0, 0.0
    for idx, day in enumerate(days[:3]):
        try:
            d_obj = datetime.date.fromisoformat(day.get("date") or "")
            day_tag = "Сегодня" if idx == 0 else ("Завтра" if idx == 1 else f"{_RU_SHORT_WD[d_obj.weekday()]}, {d_obj.strftime('%d.%m')}")
            tmax = round(float(day.get("maxtempC", 0)))
            tmin = round(float(day.get("mintempC", 0)))
            hourly = day.get("hourly") or []
            rain = max((int(h.get("chanceofrain", 0) or 0) for h in hourly), default=0)
            wind = max((float(h.get("windspeedKmph", 0) or 0) / 3.6 for h in hourly), default=0.0)
            mid_code = (hourly[len(hourly) // 2].get("weatherCode") if hourly else 116)
            em = _wttr_code_emoji(mid_code)
            lines.append(f"• <b>{day_tag}:</b> {em} {tmin:+d}…{tmax:+d}°C • 💧 {rain}% • 💨 {wind:.0f} м/с")
            if idx == 1 or (idx == 0 and len(days) == 1):
                tip_t, tip_r, tip_w = float(tmax), rain, wind
        except Exception:
            continue

    lines.append(f"\n🚴 <b>Экипировка:</b> {html.escape(_cycling_weather_tip(tip_t, tip_r, tip_w))}")
    lines.append("\n<i>Выбери другой город кнопкой ниже или напиши вопрос помощнику:</i>")
    return "\n".join(lines), None


async def fetch_cycling_weather(session: ClientSession, city_key: str) -> Tuple[Optional[str], Optional[str]]:
    """Получает живой вело-прогноз: кэш 15 мин -> Open-Meteo -> резерв wttr.in (0 токенов Gemini)."""
    eff_key = city_key if city_key in WEATHER_LOCATIONS else "gagra"
    now = time.monotonic()
    cached = WEATHER_CACHE.get(eff_key)
    if cached and (now - cached[0]) < WEATHER_CACHE_TTL_SEC:
        return cached[1], None

    meta = WEATHER_LOCATIONS[eff_key]
    txt, err1 = await _fetch_weather_open_meteo(session, meta)
    if txt:
        WEATHER_CACHE[eff_key] = (now, txt)
        return txt, None

    logging.warning(f"Open-Meteo fallback ({eff_key}): {err1} -> trying wttr.in")
    txt2, err2 = await _fetch_weather_wttr(session, meta)
    if txt2:
        WEATHER_CACHE[eff_key] = (now, txt2)
        return txt2, None

    logging.warning(f"Weather all providers failed ({eff_key}): {err1} | {err2}")
    return None, f"{err1}; {err2}"


# ==================== ОКНО КАЛЕНДАРЯ (4 МЕСЯЦА ВПЕРЁД) ====================
def get_allowed_months() -> List[Tuple[int, int]]:
    """Возвращает 4 ближайших месяца: текущий и 3 следующих."""
    today = datetime.date.today()
    months: List[Tuple[int, int]] = []
    y, m = today.year, today.month
    for _ in range(4):
        months.append((y, m))
        if m == 12:
            y += 1
            m = 1
        else:
            m += 1
    return months


def clamp_calendar_month(year: int, month: int) -> Tuple[int, int]:
    """Ограничивает выбор месяца окном из 4 ближайших месяцев."""
    allowed = get_allowed_months()
    if (year, month) in allowed:
        return year, month
    first_y, first_m = allowed[0]
    last_y, last_m = allowed[-1]
    if (year, month) < (first_y, first_m):
        return first_y, first_m
    return last_y, last_m


# ==================== ПАРСЕР ДАННЫХ ИЗ JS ====================
def parse_js_data(js_text: str):
    new_camps = []
    new_rides = {}

    # 1. Парсинг Кэмпов
    camps_match = re.search(r"const camps\s*=\s*\[(.*?)\];", js_text, re.DOTALL)
    if camps_match:
        blocks = re.findall(r"\{([^{}]*)\}", camps_match.group(1))
        for block in blocks:
            title = re.search(r"[\"\x27]?title[\"\x27]?\s*:\s*[\"\x27]([^\"\x27]+)[\"\x27]", block)
            dates = re.search(r"[\"\x27]?dates[\"\x27]?\s*:\s*[\"\x27]([^\"\x27]+)[\"\x27]", block)
            desc = re.search(r"[\"\x27]?description[\"\x27]?\s*:\s*[\"\x27](.*?)[\"\x27]", block, re.DOTALL)
            specs = re.search(r"[\"\x27]?specs[\"\x27]?\s*:\s*[\"\x27](.*?)[\"\x27]", block)

            cid = re.search(r'[\"\x27]?id[\"\x27]?\s*:\s*[\"\x27]([^\"\x27]+)[\"\x27]', block)
            if title and dates:
                s_str = f"{specs.group(1)} • " if specs and specs.group(1) else ""
                d_str = desc.group(1) if desc else ""
                new_camps.append({
                    "id": cid.group(1) if cid else f"camp_{len(new_camps)}",
                    "title": f"⛺ {title.group(1)}",
                    "dates": dates.group(1),
                    "desc": f"{s_str}{d_str}",
                })

    # 2. Парсинг Заездов:
    # weekend / social -> красная кнопка ("danger"), маркер 🔴
    # festival -> зелёная кнопка ("success"), маркер 🟢
    # camp -> синяя кнопка ("primary"), маркер 🔵
    rides_match = re.search(r"const rides\s*=\s*\[(.*?)\];", js_text, re.DOTALL)
    if rides_match:
        chunks = re.split(r"(?:^|\n)\s*\{", rides_match.group(1))[1:]
        for chunk in chunks:
            type_match = re.search(r"[\"\x27]?type[\"\x27]?\s*:\s*[\"\x27]([^\"\x27]+)[\"\x27]", chunk)
            title = re.search(r"[\"\x27]?title[\"\x27]?\s*:\s*[\"\x27]([^\"\x27]+)[\"\x27]", chunk)
            subtitle = re.search(r"[\"\x27]?subtitle[\"\x27]?\s*:\s*[\"\x27](.*?)[\"\x27]", chunk)
            date_disp = re.search(r"[\"\x27]?dateDisplay[\"\x27]?\s*:\s*[\"\x27]([^\"\x27]+)[\"\x27]", chunk)
            dates_match = re.search(r"[\"\x27]?dates[\"\x27]?\s*:\s*\[(.*?)\]", chunk, re.DOTALL)

            dist = re.search(r"[\"\x27]?distance[\"\x27]?\s*:\s*[\"\x27]([^\"\x27]+)[\"\x27]", chunk)
            elev = re.search(r"[\"\x27]?elevation[\"\x27]?\s*:\s*[\"\x27]([^\"\x27]+)[\"\x27]", chunk)
            pace = re.search(r"[\"\x27]?pace[\"\x27]?\s*:\s*[\"\x27]([^\"\x27]+)[\"\x27]", chunk)
            cover_match = re.search(r"[\"\x27]?coverImage[\"\x27]?\s*:\s*[\"\x27]([^\"\x27]+)[\"\x27]", chunk)
            price_match = re.search(r"[\"\x27]?price[\"\x27]?\s*:\s*[\"\x27]([^\"\x27]+)[\"\x27]", chunk)
            price_amt_match = re.search(r"[\"\x27]?priceAmount[\"\x27]?\s*:\s*(\d+)", chunk)

            if title and dates_match:
                rtype = type_match.group(1) if type_match else "social"
                if rtype == "camp":
                    marker = "🔵"
                    btn_style = "primary"
                elif rtype == "festival":
                    marker = "🟢"
                    btn_style = "success"
                else:
                    marker = "🔴"
                    btn_style = "danger"

                date_keys = re.findall(r"[\"\x27](\d{4}-\d{2}-\d{2})[\"\x27]", dates_match.group(1))
                desc_parts = []
                if dist and elev:
                    desc_parts.append(f"{dist.group(1)}, {elev.group(1)}")
                if pace:
                    desc_parts.append(f"Темп {pace.group(1)}")
                if date_disp:
                    desc_parts.append(date_disp.group(1))

                desc_header = " • ".join(desc_parts)
                sub_text = subtitle.group(1) if subtitle else ""
                desc_full = f"{desc_header}\n{sub_text}".strip()

                rid_match = re.search(r'[\"\x27]?id[\"\x27]?\s*:\s*[\"\x27]([^\"\x27]+)[\"\x27]', chunk)
                ride_id = rid_match.group(1) if rid_match else f"ride_{date_keys[0] if date_keys else 'x'}"
                priority_map = {"festival": 1, "weekend": 2, "social": 3, "camp": 4}
                new_prio = priority_map.get(rtype, 99)
                for date_key in date_keys:
                    existing_r = new_rides.get(date_key)
                    if existing_r:
                        old_prio = priority_map.get(existing_r.get("rtype", ""), 99)
                        if old_prio < new_prio:
                            continue
                    new_rides[date_key] = {
                        "id": ride_id,
                        "type": marker,
                        "style": btn_style,
                        "rtype": rtype,
                        "title": title.group(1),
                        "subtitle": sub_text,
                        "date_display": date_disp.group(1) if date_disp else date_key,
                        "dates": list(date_keys),
                        "price": price_match.group(1) if price_match else "",
                        "price_amount": int(price_amt_match.group(1)) if price_amt_match else None,
                        "cover_image": cover_match.group(1) if cover_match else "",
                        "desc": desc_full,
                    }

    return new_camps, new_rides


async def load_remote_data():
    """Фоновая загрузка и обновление RIDES и CAMPS с GitHub"""
    global RIDES_DATA, CAMPS_DATA
    try:
        async with ClientSession() as session:
            async with session.get(DATA_JS_URL, timeout=10) as resp:
                if resp.status == 200:
                    js_text = await resp.text()
                    c, r = parse_js_data(js_text)
                    if c:
                        CAMPS_DATA = c
                    if r:
                        RIDES_DATA = r
                    logging.info("✅ Синхронизация: Данные календаря обновлены из GitHub")
            await refresh_partner_chats(session)
    except Exception as e:
        logging.error(f"Ошибка загрузки data.js: {e}")


async def refresh_partner_chats(session: ClientSession):
    global PARTNER_CHAT_USERNAMES, PARTNER_CHAT_IDS
    try:
        u_set, id_set = await aggregator.sb_list_partner_chats(session)
        u_set.add("craftgel")
        PARTNER_CHAT_USERNAMES = u_set
        PARTNER_CHAT_IDS = id_set
    except Exception as exc:
        logging.warning(f"refresh_partner_chats error: {exc}")


def is_partner_chat(chat: dict) -> bool:
    if not isinstance(chat, dict):
        return False
    cid = chat.get("id")
    if cid and cid in PARTNER_CHAT_IDS:
        return True
    uname = (chat.get("username") or "").strip().lower().lstrip("@")
    return bool(uname and uname in PARTNER_CHAT_USERNAMES)


async def handle_partner_chat_message(session: ClientSession, message: dict):
    """Тихо сохраняет информативные сообщения из партнёрских чатов в буфер chat_posts (без капчи и ответов)."""
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    chat_username = (chat.get("username") or "").strip().lower().lstrip("@")
    if not chat_username:
        return
    raw_text = (message.get("text") or message.get("caption") or "").strip()
    if not raw_text or raw_text.startswith("/"):
        return
    has_photo = bool(message.get("photo"))
    is_channel_post = bool(message.get("sender_chat"))
    # Отсекаем короткую болтовню ("привет", "спасибо"), берём посты от 60+ символов или от имени канала/чата
    if len(raw_text) < 60 and not is_channel_post:
        return
    sender = message.get("from") or {}
    author = (
        f"@{sender['username']}"
        if sender.get("username")
        else (sender.get("first_name") or (message.get("sender_chat") or {}).get("title") or "admin")
    )
    await aggregator.sb_save_chat_post(
        session=session,
        chat_username=chat_username,
        chat_id=int(chat_id),
        message_id=int(message.get("message_id") or 0),
        author_name=author,
        text=raw_text,
        has_photo=has_photo,
    )


async def data_sync_loop():
    """Цикл автообновления данных каждые 5 минут"""
    await asyncio.sleep(5)
    while True:
        await load_remote_data()
        await asyncio.sleep(300)


# ==================== GITHUB PREVIEW & ROLLBACK ====================
def slugify_branch(raw: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "-", raw.strip().lower()).strip("-")
    return cleaned[:40] or "task"


def preview_url_for(branch: str) -> str:
    slug = branch[len("preview/") :] if branch.startswith("preview/") else branch
    safe_slug = re.sub(r"[^A-Za-z0-9_-]+", "-", slug).strip("-")
    return f"{PAGES_BASE_URL}/preview/{safe_slug}/"


def gh_headers() -> Dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    return headers


async def gh_request(
    session: ClientSession,
    method: str,
    path: str,
    json_body: Optional[Dict[str, Any]] = None,
) -> Tuple[int, Any]:
    url = f"{GH_API}{path}"
    async with session.request(method, url, headers=gh_headers(), json=json_body, timeout=15) as resp:
        status = resp.status
        try:
            body = await resp.json(content_type=None)
        except Exception:
            body = await resp.text()
        return status, body


async def get_branch_sha(session: ClientSession, branch: str) -> Optional[str]:
    status, data = await gh_request(session, "GET", f"/git/ref/heads/{branch}")
    if status == 200 and isinstance(data, dict):
        return data.get("object", {}).get("sha")
    return None


async def list_preview_branches(session: ClientSession) -> List[str]:
    status, data = await gh_request(session, "GET", "/git/matching-refs/heads/preview/")
    if status != 200 or not isinstance(data, list):
        return []
    branches: List[str] = []
    for item in data:
        ref = item.get("ref", "")
        if ref.startswith("refs/heads/"):
            branches.append(ref[len("refs/heads/") :])
    return branches


async def create_preview_branch(session: ClientSession, slug: str) -> Tuple[bool, str]:
    if not GITHUB_TOKEN:
        return False, "Не задан GITHUB_TOKEN на Render."
    branch = f"preview/{slugify_branch(slug)}"
    existing = await get_branch_sha(session, branch)
    if existing:
        return True, f"Ветка <code>{html.escape(branch)}</code> уже существует ({existing[:7]}).\nPreview: {html.escape(preview_url_for(branch))}"

    main_sha = await get_branch_sha(session, MAIN_BRANCH)
    if not main_sha:
        return False, f"Не удалось получить SHA ветки <code>{html.escape(MAIN_BRANCH)}</code>."

    status, data = await gh_request(
        session,
        "POST",
        "/git/refs",
        {"ref": f"refs/heads/{branch}", "sha": main_sha},
    )
    if status in (200, 201):
        return (
            True,
            f"Создана ветка <code>{html.escape(branch)}</code> от <code>{html.escape(MAIN_BRANCH)}</code> ({main_sha[:7]}).\n"
            f"Запущена сборка Preview.\n"
            f"Ссылка Preview: {html.escape(preview_url_for(branch))}",
        )
    return False, f"Ошибка создания ветки ({status}): <code>{html.escape(str(data)[:300])}</code>"


async def merge_preview_to_main(session: ClientSession, branch: str) -> Tuple[bool, str]:
    if not GITHUB_TOKEN:
        return False, "Не задан GITHUB_TOKEN на Render."
    status, data = await gh_request(
        session,
        "POST",
        "/merges",
        {
            "base": MAIN_BRANCH,
            "head": branch,
            "commit_message": f"Promote {branch} to {MAIN_BRANCH}",
        },
    )
    if status in (200, 201):
        sha = data.get("sha", "")[:7] if isinstance(data, dict) else ""
        return True, f"Ветка <code>{html.escape(branch)}</code> выложена в <code>{html.escape(MAIN_BRANCH)}</code> ({sha})."
    return False, f"Ошибка выкладки в {MAIN_BRANCH} ({status}): <code>{html.escape(str(data)[:300])}</code>"


async def close_preview_branch(session: ClientSession, branch: str) -> Tuple[bool, str]:
    if not GITHUB_TOKEN:
        return False, "Не задан GITHUB_TOKEN на Render."
    status, data = await gh_request(session, "DELETE", f"/git/refs/heads/{branch}")
    if status in (200, 204):
        return True, f"Ветка <code>{html.escape(branch)}</code> удалена. <code>{html.escape(MAIN_BRANCH)}</code> не затронут."
    return False, f"Ошибка удаления ветки ({status}): <code>{html.escape(str(data)[:300])}</code>"


async def get_previous_main_sha(session: ClientSession) -> Optional[str]:
    status, data = await gh_request(session, "GET", f"/commits?sha={MAIN_BRANCH}&per_page=2")
    if status == 200 and isinstance(data, list) and len(data) >= 2:
        return data[1].get("sha")
    return None


async def rollback_main(session: ClientSession) -> Tuple[bool, str]:
    if not GITHUB_TOKEN:
        return False, "Не задан GITHUB_TOKEN на Render."
    prev_sha = await get_previous_main_sha(session)
    if not prev_sha:
        return False, "Не найден предыдущий коммит для отката."

    status, data = await gh_request(
        session,
        "PATCH",
        f"/git/refs/heads/{MAIN_BRANCH}",
        {"sha": prev_sha, "force": True},
    )
    if status == 200:
        return True, f"Ветка <code>{html.escape(MAIN_BRANCH)}</code> откатана к коммиту <code>{prev_sha[:7]}</code>."
    return False, f"Ошибка отката ({status}): <code>{html.escape(str(data)[:300])}</code>"


async def upsert_file_in_branch(
    session: ClientSession,
    branch: str,
    file_path: str,
    raw_bytes: bytes,
    commit_message: str,
) -> Tuple[bool, str]:
    if not GITHUB_TOKEN:
        return False, "Не задан GITHUB_TOKEN на Render."
    encoded = base64.b64encode(raw_bytes).decode("ascii")
    payload: Dict[str, Any] = {
        "message": commit_message,
        "content": encoded,
        "branch": branch,
    }
    get_status, get_data = await gh_request(session, "GET", f"/contents/{file_path}?ref={branch}")
    if get_status == 200 and isinstance(get_data, dict) and get_data.get("sha"):
        payload["sha"] = get_data["sha"]

    put_status, put_data = await gh_request(session, "PUT", f"/contents/{file_path}", payload)
    if put_status in (200, 201):
        return True, f"Файл <code>{html.escape(file_path)}</code> сохранён в ветку <code>{html.escape(branch)}</code>."
    return False, f"Ошибка записи файла ({put_status}): <code>{html.escape(str(put_data)[:300])}</code>"


def preview_controls_keyboard(branch: str) -> Dict[str, Any]:
    short_slug = branch[len("preview/") :] if branch.startswith("preview/") else branch
    return {
        "inline_keyboard": [
            [{"text": "🔍 Открыть Preview", "web_app": {"url": preview_url_for(branch)}}],
            [
                {"text": "✏️ Заметка к ветке", "callback_data": f"pv_note:{short_slug}"},
                {"text": "🚀 Выкатить в main", "callback_data": f"pv_push:{short_slug}"},
            ],
            [{"text": "🗑 Закрыть ветку", "callback_data": f"pv_close:{short_slug}"}],
        ]
    }


def admin_panel_keyboard() -> Dict[str, Any]:
    return {
        "inline_keyboard": [
            [
                {"text": "📊 Статус", "callback_data": "sys_status"},
                {"text": "⏪ Откатить main", "callback_data": "sys_rb_ask"},
            ],
            [
                {"text": "🔄 Собрать черновики", "callback_data": "ag_collect"},
                {"text": "📝 Черновики", "callback_data": "ag_drafts"},
            ],
            [
                {"text": "📡 Источники", "callback_data": "ag_sources"},
                {"text": "📰 Загрузить вручную", "callback_data": "dg_adm_start"},
            ],
            [
                {"text": "📣 Общая рассылка", "callback_data": "bc_start"},
                {"text": "📢 Анонс мероприятия", "callback_data": "ev_bc_start"},
            ],
            [
                {"text": "📊 Лиды партнёров", "callback_data": "nt_admin_leads"},
                {"text": "👥 Райдеры и бонусы", "callback_data": "adm_usr_home"},
            ],
            [
                {"text": "🤝 Попутчики", "callback_data": "adm_bd_list"},
                {"text": "🧠 Память и обучение", "callback_data": "mem_home"},
            ],
            [
                {"text": "📚 Последние выпуски", "callback_data": "dg_sent_list"},
                {"text": "🎲 Розыгрыши", "callback_data": "gw_adm_home"},
            ],
            [
                {"text": "📤 Анкета формы", "url": kit_order.get_kit_share_url(BOT_USERNAME)},
                {"text": "🛒 Магазины", "callback_data": "adm_sh_list"},
            ],
            [
                {"text": "🆕 Что нового", "callback_data": "cl_home"},
                {"text": "📖 Команды админа", "callback_data": "sys_cmds"},
            ],
            [
                {"text": "⚙️ Быстрые правки", "callback_data": "qe_home"},
                {"text": "🏆 Начислить XP", "callback_data": "xp_home"},
            ],
            [
                {"text": "🏠 Виджет событий", "callback_data": "nav_overview"},
            ],
        ]
    }


async def build_status_text(session: ClientSession) -> str:
    main_sha = await get_branch_sha(session, MAIN_BRANCH) or "неизвестно"
    prev_sha = await get_previous_main_sha(session)
    previews = await list_preview_branches(session)
    uploader_info = get_uploader_status() if callable(get_uploader_status) else ""
    lines = [
        "🛠 <b>Панель управления Abhaz Band</b>",
        f"• Прод (<code>{html.escape(MAIN_BRANCH)}</code>): <code>{main_sha[:7]}</code>",
        f"• Точка отката: <code>{prev_sha[:7]}</code>" if prev_sha else "• Точка отката: нет данных",
        f"• Активных preview-веток: <b>{len(previews)}</b>",
        f"• Тема заявок: <code>{LEADS_TOPIC_ID}</code>" if LEADS_TOPIC_ID else "• Тема заявок: общий чат",
    ]
    for b in previews:
        lines.append(f"  — <code>{html.escape(b)}</code>")
    if uploader_info:
        lines.append(f"• Загрузчик: <code>{html.escape(str(uploader_info)[:120])}</code>")
    return "\n".join(lines)


def build_admin_commands_text() -> str:
    return (
        "📖 <b>Команды управления Abhaz Band</b>\n\n"
        "<b>Панель и деплой:</b>\n"
        "• <code>/panel</code> — главная панель управления\n"
        "• <code>/status</code> — статус веток и загрузчика\n"
        "• <code>/preview имя</code> — создать preview-ветку\n\n"
        "<b>Ветки и заявки:</b>\n"
        "• <code>/new_topic Название</code> — создать ветку в чате с ботом\n"
        "• <code>/set_leads</code> — назначить текущую ветку для заявок\n"
        "• <code>/test_105</code> — диагностика Bot API 10.5 и веток\n\n"
        "<b>Слоты («Мой кэмп»):</b>\n"
        "• <code>/grant ID slot_id [тип]</code> — выдать доступ к слоту\n"
        "• <code>/revoke ID slot_id</code> — отозвать доступ к слоту\n"
        "• <code>/users</code> — мини-CRM: райдеры, поиск и бонусы\n"
        "• <code>/bonus ID +500|-1000 [комментарий]</code> — начислить/списать бонусы\n"
        "• <code>/profile</code> — открыть свой Личный кабинет\n\n"
        "<b>Агрегатор и дайджест:</b>\n"
        "• <code>/add_source @канал рубрика [регион]</code> — добавить канал\n"
        "• <code>/add_chat @чат рубрика [регион]</code> — добавить партнёрский чат (тихий сбор)\n"
        "• <code>/del_source @канал</code> — удалить канал\n"
        "• <code>/sources</code> — список каналов-источников\n"
        "• <code>/collect</code> — собрать черновики через Gemini прямо сейчас\n"
        "• <code>/drafts</code> — список ожидающих черновиков (редактировать / опубликовать)\n"
        "• <code>/digest</code> — загрузить дайджест вручную\n"
        "• <code>/onboarding</code> — тест онбординга\n"
        "• <code>/group_menu</code> — отправить виджет в групповой чат\n"
        "• <code>/set_partner_tg код ID</code> — привязать TG продавца питания (0 = сброс)\n"
        "• <code>/last</code> — последние опубликованные выпуски\n"
        "• <code>/set_brief @канал текст</code> — задать партнёрский бриф\n"
        "• <code>/memory</code> — память бота, факты и пробелы спроса\n"
        "• <code>/learn текст</code> — быстро добавить факт в память бота\n"
        "• <code>/changelog</code> — пост об обновлениях («✨ Что нового»)\n"
        "• <code>/cancel</code> — сбросить активный режим ввода\n"
        "• <code>/start</code> — открыть пользовательский виджет"
    )


# ==================== SUPABASE: ПОДТВЕРЖДЁННЫЕ И ОЖИДАЮЩИЕ СЛОТЫ ====================
DEFAULT_EVENT_COVERS: Dict[str, str] = {
    "weekend": "img/weekend_cover.jpg",
    "social": "img/social_ride_cover.jpg",
}

KNOWN_RIDE_SLOTS: Dict[str, Dict[str, Any]] = {
    "weekend_ny_2027": {
        "slot_id": "weekend_ny_2027",
        "slot_type": "weekend",
        "slot_title": "Abhaz Band Weekend: New Year 2027",
        "total_amount": 8000,
        "price": "8 000 ₽ за 2 дня",
        "dates": "2–3 января 2027 (Сб–Вс)",
        "date_keys": ["2027-01-02", "2027-01-03"],
        "cover_image": "img/weekend_NY_cover.jpeg",
        "subtitle": (
            "Двухдневный мини-кемп в составе новогоднего сбора. Универсальный Weekend для шоссе и гравела "
            "с общей пачкой, но разными петлями. Пицундский расширенный маршрут и шикарная Мюссера "
            "с Этно парком и Форелевым хозяйством."
        ),
    },
}

DEFAULT_TRACKS_CATALOG: Dict[str, Dict[str, str]] = {
    "pitsunda_shosse": {
        "title": "Пицунда — Шоссе",
        "gpx_path": "Gpx/Pitsunda_shosse.gpx",
        "komoot_url": "https://www.komoot.com/tour/1321206568?ref=aso&share_token=aWG49MO64K7t5GSiGNmAO1VJh65xzwAj6ZUwJvUiWkaopf7otl&t_s=referral&t_cid=route_share",
    },
    "pitsunda_gravel": {
        "title": "Пицунда — Гравел",
        "gpx_path": "Gpx/Pitsunda_gravel.gpx",
        "komoot_url": "https://www.komoot.com/tour/2920620509?ref=aso&share_token=aTotm7kS6lV8x1pozOTdf6P2gedqgBybX6Gpf6NE1f5rRHTT59&t_s=referral&t_cid=route_share",
    },
    "mussera_shosse": {
        "title": "Мюссера — Шоссе",
        "gpx_path": "Gpx/Mussera_shosse.gpx",
        "komoot_url": "https://www.komoot.com/tour/3229725192?ref=aso&share_token=a5dp3vGaOcX5tgL0cilnYV8zEH57L34BeFNf0MOvoFGjqvRzzX&t_s=referral&t_cid=route_share",
    },
    "mussera_gravel": {
        "title": "Мюссера — Гравел",
        "gpx_path": "Gpx/Mussera_gravel.gpx",
        "komoot_url": "https://www.komoot.com/tour/2666494537?ref=aso&share_token=aVXqttvbkrJIxZkkeeT73LtG1Ly4BilW0gCo6c0BxgokxrRnlT&t_s=referral&t_cid=route_share",
    },
    "lychny_mussera_shosse": {
        "title": "Лыхны / Мюссера — Шоссе",
        "gpx_path": "Gpx/Lychny_Mussera_shosse.gpx",
        "komoot_url": "https://www.komoot.com/tour/3229725192?ref=aso&share_token=a5dp3vGaOcX5tgL0cilnYV8zEH57L34BeFNf0MOvoFGjqvRzzX&t_s=referral&t_cid=route_share",
    },
    "lychny_mussera_gravel": {
        "title": "Лыхны / Мюссера — Гравел",
        "gpx_path": "Gpx/Lychny_Mussera_gravel.gpx",
        "komoot_url": "https://www.komoot.com/tour/2666494537?ref=aso&share_token=aVXqttvbkrJIxZkkeeT73LtG1Ly4BilW0gCo6c0BxgokxrRnlT&t_s=referral&t_cid=route_share",
    },
    "khashupse_shosse": {
        "title": "Хашупсинский каньон — Шоссе",
        "gpx_path": "Gpx/khashupse_shosse.gpx",
        "komoot_url": "https://www.komoot.com/tour/2007571282?ref=aso&share_token=aj8F9wH1K5myg1aMjSzHpuKfilaUzAmfAP5Wb2H5nj0dnHYLNG&t_s=referral&t_cid=route_share",
    },
    "khashupse_gravel": {
        "title": "Хашупсинский каньон — Гравел",
        "gpx_path": "Gpx/khashupse_gravel.gpx",
        "komoot_url": "https://www.komoot.com/tour/3405384462?ref=aso&share_token=av8P6Fv1yfh4SIUnZFQCoAl2qTlpK53bRqmML6l35Mz4Q0qQq6&t_s=referral&t_cid=route_share",
    },
    "ritsa_shosse": {
        "title": "Рицинский заповедник — Шоссе",
        "gpx_path": "Gpx/ritsa_shosse.gpx",
        "komoot_url": "https://www.komoot.com/tour/2163164931?ref=aso&share_token=am16MyeqIuonAwi1Zh2WT8TyeaoCEqAbKODb5gr9ftyqcG1M5u&t_s=referral&t_cid=route_share",
    },
    "sukhum_teschin_yazyk": {
        "title": "На Сухум через Тёщин язык",
        "gpx_path": "Gpx/sukhum_teschin_yazyk.gpx",
        "komoot_url": "https://www.komoot.com/tour/1547984937?ref=aso&share_token=azdhzg0HqYqn8zn5dJE8cDYbAbq41EddkEu82Xzbp1RCHL0bje&t_s=referral&t_cid=route_share",
    },
    "sukhum_eshera": {
        "title": "На Сухум через Эшеру",
        "gpx_path": "Gpx/sukhum_eshera.gpx",
        "komoot_url": "https://www.komoot.com/tour/2937858989?ref=aso&share_token=ayAUkQ0SCYWdcB3s4g4TLrTXBTYo1v47mSENkGy1h7pQWPnr2d&t_s=referral&t_cid=route_share",
    },
    "gal_city": {
        "title": "Дорога на Гал",
        "gpx_path": "Gpx/gal_city.gpx",
        "komoot_url": "https://www.komoot.com/tour/2188906729?ref=aso&share_token=axKRfsfjKifyn6Q5M3Q6G83ptb0Fdga1qggsvNoXKpsaVxPQjC&t_s=referral&t_cid=route_share",
    },
    "gal_ingur_ges_shosse": {
        "title": "Дорога к ИнгурГЭС — Шоссе",
        "gpx_path": "Gpx/Gal_ingur_ges_shosse.gpx",
        "komoot_url": "https://www.komoot.com/tour/2212290644?ref=aso&share_token=ayB4F6gE56jhOjZ0oKxo5v4SbBecoxVl3f9q6RLZnPz5R2LGv3&t_s=referral&t_cid=route_share",
    },
    "gal_ingur_ges_gravel": {
        "title": "Дорога к ИнгурГЭС — Гравел",
        "gpx_path": "Gpx/Gal_ingur_ges_gravel.gpx",
        "komoot_url": "https://www.komoot.com/tour/3405405743?ref=aso&share_token=a9haR61gQ8Qjv6ftVyqGotZHCpXc52I88kWgMDhvUugXRLkkGJ&t_s=referral&t_cid=route_share",
    },
}

OVERRIDES_CACHE_TTL_SEC = 60.0
OVERRIDES_CACHE: Dict[str, Any] = {
    "events": {},
    "tracks": {},
    "loaded_at": 0.0,
}


def invalidate_overrides_cache(clear_values: bool = False) -> None:
    """Сбрасывает TTL кэша переопределений (и опционально очищает значения)."""
    OVERRIDES_CACHE["loaded_at"] = 0.0
    if clear_values:
        OVERRIDES_CACHE["events"] = {}
        OVERRIDES_CACHE["tracks"] = {}


def build_price_label_with_suffix(new_amount: int, current_label: str = "", default_suffix: str = "") -> str:
    """Форматирует цену в рублях с сохранением суффикса формата (например, «8 000 ₽ за 2 дня»)."""
    amt = max(0, int(new_amount))
    cur = str(current_label or "").strip()
    suffix = ""
    if cur:
        m = re.search(r"\d[\d\s\u00a0]*\s*₽(.*)$", cur)
        if m:
            suffix = m.group(1).rstrip()
    if not suffix and default_suffix:
        clean_def = str(default_suffix).strip()
        suffix = f" {clean_def}" if clean_def else ""
    return f"{_fmt_rub(amt)} ₽{suffix}".strip()


def _parse_amount_from_price_text(price_text: str) -> int:
    m = re.search(r"(\d[\d\s\u00a0]*)\s*₽", str(price_text or ""))
    if not m:
        return 0
    digits = re.sub(r"\D+", "", m.group(1))
    return int(digits) if digits else 0


async def sb_fetch_overrides_table(
    session: ClientSession,
    table_name: str,
    key_col: str,
) -> Dict[str, dict]:
    """Безопасно читает таблицу overrides из Supabase; при отсутствии таблицы возвращает {} без ошибки."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return {}
    url = f"{SUPABASE_URL}/rest/v1/{table_name}?select=*"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=10) as resp:
            if resp.status == 200:
                rows = await resp.json()
                if not isinstance(rows, list):
                    return {}
                out: Dict[str, dict] = {}
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    k = str(row.get(key_col) or "").strip()
                    if k:
                        out[k] = row
                return out
            txt = await resp.text()
            txt_low = txt.lower()
            if resp.status in (400, 404) and (
                "42p01" in txt_low
                or "pgrst205" in txt_low
                or "does not exist" in txt_low
                or "could not find the table" in txt_low
            ):
                return {}
            logging.warning(f"sb_fetch_overrides_table({table_name}) HTTP {resp.status}: {txt[:200]}")
    except Exception as exc:
        logging.warning(f"sb_fetch_overrides_table({table_name}) error: {exc}")
    return {}


async def get_overrides_cached(
    session: Optional[ClientSession] = None,
    force_refresh: bool = False,
) -> Dict[str, Dict[str, dict]]:
    """Возвращает актуальные overrides {events, tracks} из кэша или Supabase с фоллбэком на дефолты."""
    now_ts = time.monotonic()
    loaded_at = float(OVERRIDES_CACHE.get("loaded_at") or 0.0)
    if not force_refresh and loaded_at > 0.0 and (now_ts - loaded_at) < OVERRIDES_CACHE_TTL_SEC:
        return {
            "events": dict(OVERRIDES_CACHE.get("events") or {}),
            "tracks": dict(OVERRIDES_CACHE.get("tracks") or {}),
        }

    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY or session is None:
        return {
            "events": dict(OVERRIDES_CACHE.get("events") or {}),
            "tracks": dict(OVERRIDES_CACHE.get("tracks") or {}),
        }

    events_map = await sb_fetch_overrides_table(session, "events_overrides", "event_id")
    tracks_map = await sb_fetch_overrides_table(session, "tracks_overrides", "track_id")
    OVERRIDES_CACHE["events"] = events_map
    OVERRIDES_CACHE["tracks"] = tracks_map
    OVERRIDES_CACHE["loaded_at"] = time.monotonic()
    return {"events": dict(events_map), "tracks": dict(tracks_map)}


async def sb_upsert_event_override(
    session: ClientSession,
    event_id: str,
    price_amount: Optional[int] = None,
    price_label: Optional[str] = None,
    prepay_amount: Optional[int] = None,
    cover_image: Optional[str] = None,
) -> Tuple[bool, Optional[dict], str]:
    """Сохраняет переопределение события в Supabase events_overrides и мгновенно сбрасывает кэш."""
    ev_id = str(event_id or "").strip()
    if not ev_id:
        return False, None, "Не указан event_id."
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False, None, "Не заданы SUPABASE_URL или SUPABASE_SERVICE_KEY на Render."

    payload: Dict[str, Any] = {
        "event_id": ev_id,
        "updated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    if price_amount is not None:
        amt = max(0, int(price_amount))
        payload["price_amount"] = amt
        payload["prepay_amount"] = max(0, int(prepay_amount)) if prepay_amount is not None else (amt // 2)
    elif prepay_amount is not None:
        payload["prepay_amount"] = max(0, int(prepay_amount))
    if price_label is not None:
        payload["price_label"] = str(price_label).strip()[:160]
    if cover_image is not None:
        payload["cover_image"] = str(cover_image).strip()[:300]

    url = f"{SUPABASE_URL}/rest/v1/events_overrides?on_conflict=event_id"
    try:
        async with session.post(url, headers=_sb_headers(), json=payload, timeout=15) as resp:
            if resp.status in (200, 201):
                data = await resp.json()
                saved = data[0] if isinstance(data, list) and data else dict(payload)
                cur_events = dict(OVERRIDES_CACHE.get("events") or {})
                cur_events[ev_id] = saved
                OVERRIDES_CACHE["events"] = cur_events
                invalidate_overrides_cache(clear_values=False)
                return True, saved, "OK"
            txt = await resp.text()
            txt_low = txt.lower()
            if resp.status in (400, 404) and ("42p01" in txt_low or "pgrst205" in txt_low or "does not exist" in txt_low):
                return False, None, "Таблица events_overrides ещё не создана в Supabase (примени sql/overrides_migration.sql)."
            return False, None, f"Supabase {resp.status}: {txt[:200]}"
    except Exception as exc:
        logging.warning(f"sb_upsert_event_override error: {exc}")
        return False, None, str(exc)


async def sb_upsert_track_override(
    session: ClientSession,
    track_id: str,
    komoot_url: Optional[str] = None,
    gpx_path: Optional[str] = None,
    title: Optional[str] = None,
) -> Tuple[bool, Optional[dict], str]:
    """Сохраняет переопределение трека в Supabase tracks_overrides и мгновенно сбрасывает кэш."""
    tid = str(track_id or "").strip()
    if not tid:
        return False, None, "Не указан track_id."
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False, None, "Не заданы SUPABASE_URL или SUPABASE_SERVICE_KEY на Render."

    payload: Dict[str, Any] = {
        "track_id": tid,
        "updated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    if komoot_url is not None:
        payload["komoot_url"] = str(komoot_url).strip()[:500]
    if gpx_path is not None:
        payload["gpx_path"] = str(gpx_path).strip()[:200]
    if title is not None:
        payload["title"] = str(title).strip()[:160]

    url = f"{SUPABASE_URL}/rest/v1/tracks_overrides?on_conflict=track_id"
    try:
        async with session.post(url, headers=_sb_headers(), json=payload, timeout=15) as resp:
            if resp.status in (200, 201):
                data = await resp.json()
                saved = data[0] if isinstance(data, list) and data else dict(payload)
                cur_tracks = dict(OVERRIDES_CACHE.get("tracks") or {})
                cur_tracks[tid] = saved
                OVERRIDES_CACHE["tracks"] = cur_tracks
                invalidate_overrides_cache(clear_values=False)
                return True, saved, "OK"
            txt = await resp.text()
            txt_low = txt.lower()
            if resp.status in (400, 404) and ("42p01" in txt_low or "pgrst205" in txt_low or "does not exist" in txt_low):
                return False, None, "Таблица tracks_overrides ещё не создана в Supabase (примени sql/overrides_migration.sql)."
            return False, None, f"Supabase {resp.status}: {txt[:200]}"
    except Exception as exc:
        logging.warning(f"sb_upsert_track_override error: {exc}")
        return False, None, str(exc)


def get_effective_event_pricing(
    event_id: str,
    event_dict: Optional[Dict[str, Any]] = None,
    existing_slot: Optional[Dict[str, Any]] = None,
    event_overrides: Optional[Dict[str, dict]] = None,
) -> Dict[str, Any]:
    """
    Возвращает актуальные параметры цены и обложки события с учётом events_overrides:
    {price_amount, prepay_amount, price_label, cover_image, has_override}.
    """
    ev_id = str(event_id or "").strip()
    ov_map = event_overrides if event_overrides is not None else (OVERRIDES_CACHE.get("events") or {})
    ov = ov_map.get(ev_id) if isinstance(ov_map, dict) else None
    known = KNOWN_RIDE_SLOTS.get(ev_id, {})

    ride_meta: Dict[str, Any] = dict(event_dict) if isinstance(event_dict, dict) else {}
    if not ride_meta and ev_id:
        for r in (RIDES_DATA or {}).values():
            if isinstance(r, dict) and str(r.get("id") or "") == ev_id:
                ride_meta = r
                break

    base_label = str(ride_meta.get("price") or known.get("price") or "").strip()
    base_amount = int(
        ride_meta.get("price_amount")
        or known.get("total_amount")
        or _parse_amount_from_price_text(base_label)
        or (existing_slot or {}).get("total_amount")
        or 0
    )
    base_cover = str(ride_meta.get("cover_image") or known.get("cover_image") or "").strip()

    has_ov = isinstance(ov, dict) and bool(ov)
    ov_amount = None
    if has_ov and ov.get("price_amount") is not None:
        try:
            ov_amount = max(0, int(ov["price_amount"]))
        except (TypeError, ValueError):
            ov_amount = None

    price_amount = ov_amount if (ov_amount is not None and ov_amount > 0) else base_amount
    prepay_amount = price_amount // 2 if price_amount > 0 else 0
    if has_ov and ov.get("prepay_amount") is not None:
        try:
            cand_prep = int(ov["prepay_amount"])
            if cand_prep > 0:
                prepay_amount = cand_prep
        except (TypeError, ValueError):
            pass

    if has_ov and str(ov.get("price_label") or "").strip():
        price_label = str(ov["price_label"]).strip()
    elif ov_amount is not None and ov_amount > 0:
        default_suf = "за 2 дня" if len(ride_meta.get("dates") or known.get("date_keys") or []) == 2 else ""
        price_label = build_price_label_with_suffix(ov_amount, base_label, default_suffix=default_suf)
    else:
        price_label = base_label or (f"{_fmt_rub(price_amount)} ₽" if price_amount > 0 else "")

    cover_image = (
        str(ov.get("cover_image") or "").strip()
        if has_ov and str(ov.get("cover_image") or "").strip()
        else base_cover
    )

    return {
        "price_amount": price_amount,
        "prepay_amount": prepay_amount,
        "price_label": price_label,
        "cover_image": cover_image,
        "has_override": has_ov and (ov_amount is not None or bool(str((ov or {}).get("price_label") or "").strip())),
    }


def get_effective_track_info(
    track_id: str,
    track_overrides: Optional[Dict[str, dict]] = None,
) -> Dict[str, str]:
    """Возвращает актуальные параметры трека (title, gpx_path, komoot_url) с учётом tracks_overrides."""
    tid = str(track_id or "").strip()
    base = DEFAULT_TRACKS_CATALOG.get(tid, {})
    ov_map = track_overrides if track_overrides is not None else (OVERRIDES_CACHE.get("tracks") or {})
    ov = ov_map.get(tid) if isinstance(ov_map, dict) else None
    ov = ov if isinstance(ov, dict) else {}
    return {
        "track_id": tid,
        "title": str(ov.get("title") or base.get("title") or tid),
        "gpx_path": str(ov.get("gpx_path") or base.get("gpx_path") or ""),
        "komoot_url": str(ov.get("komoot_url") or base.get("komoot_url") or ""),
    }

WEEKEND_NY_2027_CHECKLIST: List[str] = [
    "Паспорт РФ (для границы Псоу)",
    "Шлем",
    "Передний фонарь и задний фонарик",
    "Запасная камера",
    "Фляги / изотоник",
    "Ветровка / сменная одежда в техничку и утепление на вечер",
    "Наличные на обед в форелевом хозяйстве",
]

CONFIRMED_SLOT_STATUSES = {"confirmed", "active"}
REPO_BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def get_event_cover_rel_path(ride_id: str = "", rtype: str = "", explicit_cover: str = "") -> str:
    """Возвращает относительный путь к обложке 16:9 события (explicit -> KNOWN_RIDE_SLOTS -> дефолт по типу)."""
    cov = (explicit_cover or "").strip().lstrip("/")
    if cov:
        return cov
    known = KNOWN_RIDE_SLOTS.get((ride_id or "").strip(), {})
    if known.get("cover_image"):
        return str(known["cover_image"]).strip().lstrip("/")
    return DEFAULT_EVENT_COVERS.get((rtype or "").strip().lower(), "")


def get_event_cover_url(ride_id: str = "", rtype: str = "", explicit_cover: str = "", require_local_file: bool = True) -> Optional[str]:
    """Возвращает публичный URL обложки 16:9 события (если файл существует при require_local_file=True)."""
    rel = get_event_cover_rel_path(ride_id=ride_id, rtype=rtype, explicit_cover=explicit_cover)
    if not rel:
        return None
    if require_local_file:
        local_path = os.path.join(REPO_BASE_DIR, rel)
        if not os.path.isfile(local_path):
            return None
    return f"{PAGES_BASE_URL}/{rel}"


def get_base_location_info() -> Dict[str, str]:
    """Возвращает точку базы в Гагре из env (отдаётся только подтверждённым участникам)."""
    text = (
        os.getenv("BASE_LOCATION_TEXT", "").strip()
        or "Клубная база Abhaz Band в Гагре (Абхазия) — точная точка заезда и контакты на месте: @Piti4."
    )
    url = (
        os.getenv("BASE_LOCATION_URL", "").strip()
        or "https://yandex.ru/maps/?text=%D0%93%D0%B0%D0%B3%D1%80%D0%B0%2C%20%D0%90%D0%B1%D1%85%D0%B0%D0%B7%D0%B8%D1%8F"
    )
    return {"text": text, "url": url}


def _normalize_ride_group(raw_group: Any) -> Optional[str]:
    val = str(raw_group or "").strip().lower()
    if val in ("shosse", "road", "шоссе"):
        return "shosse"
    if val in ("gravel", "гравел", "гревел"):
        return "gravel"
    return None


def _format_group_label(group_code: Optional[str]) -> str:
    if group_code == "shosse":
        return "Шоссе"
    if group_code == "gravel":
        return "Гравел"
    return ""


def _extract_slot_group(slot: Optional[dict]) -> str:
    if not isinstance(slot, dict):
        return ""
    direct = _normalize_ride_group(slot.get("group"))
    if direct:
        return direct
    note = str(slot.get("tariff_note") or "").lower()
    if "шоссе" in note or "shosse" in note:
        return "shosse"
    if "гравел" in note or "gravel" in note:
        return "gravel"
    return ""


def _extract_slot_payment_exempt(slot: Optional[dict]) -> bool:
    if not isinstance(slot, dict):
        return False
    if slot.get("payment_exempt") is True:
        return True
    note = str(slot.get("tariff_note") or "").lower()
    return ("без оплаты" in note) or ("payment_exempt" in note)


def build_slot_tariff_note(
    group_code: str = "",
    payment_exempt: bool = False,
    existing_note: str = "",
) -> str:
    """Формирует совместимую строку tariff_note (хранит группу и флаг «Без оплаты» без доп. колонок в Supabase)."""
    parts: List[str] = []
    grp_lbl = _format_group_label(_normalize_ride_group(group_code))
    if grp_lbl:
        parts.append(f"Группа: {grp_lbl}")
    if payment_exempt:
        parts.append("Без оплаты")

    # Сохраняем пользовательские пометки тарифа (если были), убирая старые служебные сегменты
    raw_segments = [seg.strip() for seg in re.split(r"[•|]", str(existing_note or "")) if seg.strip()]
    for seg in raw_segments:
        low = seg.lower()
        if low.startswith("группа:") or low.startswith("оплата:") or "без оплаты" in low or "payment_exempt" in low:
            continue
        if seg not in parts:
            parts.append(seg)

    return " • ".join(parts)[:160]


def _extract_fallback_payment_from_note(note: str) -> Tuple[Optional[int], Optional[int]]:
    """Резервное извлечение (paid, total) из tariff_note, если колонки paid_amount/total_amount отсутствуют."""
    m = re.search(r"оплата\s*:\s*(\d+)\s*/\s*(\d+)", str(note or "").lower())
    if m:
        return int(m.group(1)), int(m.group(2))
    return None, None


def _is_slot_confirmed(slot: Optional[dict]) -> bool:
    if not isinstance(slot, dict):
        return False
    return str(slot.get("status") or "").strip().lower() in CONFIRMED_SLOT_STATUSES


def _serialize_cabinet_slot(slot: dict, event_overrides: Optional[Dict[str, dict]] = None) -> Dict[str, Any]:
    status = str(slot.get("status") or "").strip().lower()
    slot_id = str(slot.get("slot_id") or "")
    group_code = _extract_slot_group(slot)
    payment_exempt = _extract_slot_payment_exempt(slot)
    tariff_note = str(slot.get("tariff_note") or "")
    tot = int(slot.get("total_amount") or 0)
    paid = int(slot.get("paid_amount") or 0)
    if tot == 0 and paid == 0 and not payment_exempt:
        fb_paid, fb_tot = _extract_fallback_payment_from_note(tariff_note)
        if fb_tot is not None:
            tot = fb_tot
            paid = fb_paid or 0

    if not payment_exempt and slot_id:
        ov_map = event_overrides if event_overrides is not None else (OVERRIDES_CACHE.get("events") or {})
        ov_row = ov_map.get(slot_id) if isinstance(ov_map, dict) else None
        if isinstance(ov_row, dict) and ov_row.get("price_amount"):
            try:
                ov_amt = int(ov_row["price_amount"])
                if ov_amt > 0:
                    tot = ov_amt
            except (TypeError, ValueError):
                pass
        elif tot == 0:
            pricing = get_effective_event_pricing(slot_id, existing_slot=slot, event_overrides=ov_map)
            if pricing["price_amount"] > 0:
                tot = pricing["price_amount"]

    eff_tot = 0 if payment_exempt else tot
    eff_paid = 0 if payment_exempt else paid
    item: Dict[str, Any] = {
        "id": slot.get("id"),
        "slot_id": slot_id,
        "slot_type": str(slot.get("slot_type") or "social"),
        "slot_title": str(slot.get("slot_title") or slot_id or ""),
        "status": status,
        "group": group_code,
        "group_label": _format_group_label(group_code),
        "payment_exempt": payment_exempt,
        "total_amount": eff_tot,
        "paid_amount": eff_paid,
        "remaining_amount": max(0, eff_tot - eff_paid),
        "tariff_note": tariff_note,
        "created_at": slot.get("created_at"),
    }
    if status in CONFIRMED_SLOT_STATUSES:
        item["base_location"] = get_base_location_info()
    return item


def _sb_headers() -> Dict[str, str]:
    return {
        "apikey": SUPABASE_SERVICE_KEY,
        "Authorization": f"Bearer {SUPABASE_SERVICE_KEY}",
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates,return=representation",
    }


async def supabase_upsert_slot(
    session: ClientSession,
    telegram_id: int,
    username: str,
    slot_id: str,
    slot_type: str,
    slot_title: str,
    status: str = "confirmed",
    tariff_note: Optional[str] = None,
    total_amount: Optional[int] = None,
    paid_amount: Optional[int] = None,
) -> Tuple[bool, str]:
    """
    Надёжная запись слота в Supabase user_slots с защитой от отсутствующих опциональных колонок
    и резервным PATCH/POST при отсутствии уникального индекса on_conflict.
    """
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False, "Не заданы SUPABASE_URL или SUPABASE_SERVICE_KEY на Render."
    url = f"{SUPABASE_URL}/rest/v1/user_slots?on_conflict=telegram_id,slot_id"
    payload: Dict[str, Any] = {
        "telegram_id": int(telegram_id),
        "username": username or "",
        "slot_id": slot_id,
        "slot_type": slot_type if slot_type in ("camp", "weekend", "social", "festival") else "social",
        "slot_title": slot_title,
        "status": status,
    }
    if tariff_note is not None:
        payload["tariff_note"] = str(tariff_note).strip()[:160]
    if total_amount is not None:
        payload["total_amount"] = max(0, int(total_amount))
    if paid_amount is not None:
        payload["paid_amount"] = max(0, int(paid_amount))

    optional_cols = ("paid_amount", "total_amount", "tariff_note")
    current_payload = dict(payload)

    for _attempt in range(len(optional_cols) + 2):
        try:
            async with session.post(url, headers=_sb_headers(), json=current_payload, timeout=15) as resp:
                if resp.status in (200, 201):
                    return True, "OK"
                txt = await resp.text()
                txt_low = txt.lower()
                # Если в схеме user_slots отсутствует какая-то опциональная колонка — убираем её и повторяем запись
                if resp.status == 400 and ("pgrst204" in txt_low or "column" in txt_low):
                    removed_any = False
                    for opt_col in optional_cols:
                        if opt_col in current_payload and opt_col in txt_low:
                            current_payload.pop(opt_col, None)
                            removed_any = True
                            if opt_col in ("paid_amount", "total_amount") and "tariff_note" in current_payload:
                                note_cur = str(current_payload.get("tariff_note") or "")
                                if "без оплаты" not in note_cur.lower() and "оплата:" not in note_cur.lower():
                                    fb_paid = max(0, int(paid_amount or 0))
                                    fb_tot = max(0, int(total_amount or 0))
                                    if fb_tot > 0 or fb_paid > 0:
                                        seg = f"Оплата: {fb_paid}/{fb_tot}"
                                        current_payload["tariff_note"] = (f"{note_cur} • {seg}" if note_cur else seg)[:160]
                    if removed_any:
                        logging.warning(f"supabase_upsert_slot retrying without unsupported column: {txt[:180]}")
                        continue
                # Если нет unique constraint на (telegram_id, slot_id) — обновляем через PATCH или вставляем обычным POST
                if resp.status == 400 and ("42p10" in txt_low or "on conflict" in txt_low or "unique" in txt_low):
                    logging.warning(f"supabase_upsert_slot on_conflict fallback: {txt[:180]}")
                    patch_url = (
                        f"{SUPABASE_URL}/rest/v1/user_slots"
                        f"?telegram_id=eq.{int(telegram_id)}&slot_id=eq.{urllib.parse.quote(str(slot_id))}"
                    )
                    patch_headers = dict(_sb_headers())
                    patch_headers["Prefer"] = "return=representation"
                    async with session.patch(patch_url, headers=patch_headers, json=current_payload, timeout=15) as presp:
                        if presp.status in (200, 204):
                            pdata = await presp.json() if presp.status == 200 else []
                            if isinstance(pdata, list) and len(pdata) > 0:
                                return True, "OK"
                    ins_url = f"{SUPABASE_URL}/rest/v1/user_slots"
                    ins_headers = dict(_sb_headers())
                    ins_headers["Prefer"] = "return=representation"
                    async with session.post(ins_url, headers=ins_headers, json=current_payload, timeout=15) as iresp:
                        if iresp.status in (200, 201):
                            return True, "OK"
                        itxt = await iresp.text()
                        return False, f"Supabase insert {iresp.status}: {itxt[:200]}"
                logging.warning(f"supabase_upsert_slot HTTP {resp.status}: {txt[:200]}")
                return False, f"Supabase {resp.status}: {txt[:200]}"
        except Exception as exc:
            logging.warning(f"supabase_upsert_slot exception: {exc}")
            return False, str(exc)

    return False, "Не удалось сохранить слот в Supabase после повторных попыток."


def _slot_sort_key(row: dict) -> Tuple[int, str]:
    raw_id = row.get("id")
    num_id = int(raw_id) if str(raw_id or "").isdigit() else 0
    return (num_id, str(row.get("created_at") or ""))


def _pick_preferred_slot_row(rows: List[dict]) -> Optional[dict]:
    if not rows:
        return None
    confirmed = [r for r in rows if _is_slot_confirmed(r)]
    if confirmed:
        confirmed.sort(key=_slot_sort_key, reverse=True)
        return confirmed[0]
    ordered = sorted(rows, key=_slot_sort_key, reverse=True)
    return ordered[0]


async def supabase_get_user_slot(
    session: ClientSession,
    telegram_id: int,
    slot_id: str,
) -> Optional[dict]:
    """Возвращает конкретную запись слота пользователя из user_slots (приоритет у confirmed/active)."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return None
    url = (
        f"{SUPABASE_URL}/rest/v1/user_slots"
        f"?telegram_id=eq.{int(telegram_id)}&slot_id=eq.{urllib.parse.quote(str(slot_id))}&select=*"
    )
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                if isinstance(data, list) and data:
                    return _pick_preferred_slot_row(data)
            else:
                txt = await resp.text()
                logging.warning(f"supabase_get_user_slot HTTP {resp.status}: {txt[:200]}")
    except Exception as exc:
        logging.warning(f"supabase_get_user_slot error: {exc}")
    return None


async def supabase_list_user_slots_all(
    session: ClientSession,
    telegram_id: int,
    limit: int = 20,
) -> List[dict]:
    """Возвращает активные, подтверждённые и ожидающие слоты пользователя из user_slots (без зависимости от order=id)."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return []
    url = f"{SUPABASE_URL}/rest/v1/user_slots?telegram_id=eq.{int(telegram_id)}&select=*"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                if not isinstance(data, list):
                    return []
                grouped: Dict[str, List[dict]] = {}
                for row in data:
                    if not isinstance(row, dict):
                        continue
                    st = str(row.get("status") or "").strip().lower()
                    if st not in ("confirmed", "active", "pending"):
                        continue
                    sid = str(row.get("slot_id") or "").strip()
                    if not sid:
                        continue
                    grouped.setdefault(sid, []).append(row)
                deduped = [
                    picked
                    for rows in grouped.values()
                    if (picked := _pick_preferred_slot_row(rows)) is not None
                ]
                deduped.sort(key=_slot_sort_key, reverse=True)
                return deduped[: int(limit)]
            txt = await resp.text()
            logging.warning(f"supabase_list_user_slots_all HTTP {resp.status}: {txt[:200]}")
    except Exception as exc:
        logging.warning(f"supabase_list_user_slots_all error: {exc}")
    return []


async def supabase_activate_slot(
    session: ClientSession,
    telegram_id: int,
    slot_id: str,
    fallback_meta: Optional[Dict[str, Any]] = None,
    payment_mode: str = "full",
) -> Tuple[bool, Optional[dict], str]:
    """
    Переводит слот пользователя в статус confirmed в одном из 3 режимов оплаты:
    - 'full': 100% оплачено (paid_amount = total_amount)
    - 'half': предоплата 50% (paid_amount = total_amount // 2)
    - 'free': без оплаты / свой (payment_exempt = True, total_amount = 0, paid_amount = 0)
    """
    meta = fallback_meta or {}
    existing = await supabase_get_user_slot(session, telegram_id, slot_id)
    known = KNOWN_RIDE_SLOTS.get(slot_id, {})

    full_slot_id = str((existing or {}).get("slot_id") or meta.get("slot_id") or slot_id)
    slot_type = str(
        (existing or {}).get("slot_type")
        or meta.get("slot_type")
        or known.get("slot_type")
        or ("weekend" if "weekend" in full_slot_id else "camp" if "camp" in full_slot_id else "social")
    )
    slot_title = str(
        (existing or {}).get("slot_title")
        or meta.get("slot_title")
        or known.get("slot_title")
        or full_slot_id
    )
    username = str((existing or {}).get("username") or meta.get("username") or "")
    existing_note = str((existing or {}).get("tariff_note") or meta.get("tariff_note") or "")
    group_code = _extract_slot_group(existing) or _extract_slot_group(meta)

    ov_data = await get_overrides_cached(session)
    pricing = get_effective_event_pricing(
        full_slot_id,
        existing_slot=existing or meta,
        event_overrides=ov_data.get("events"),
    )
    if pricing["has_override"] and pricing["price_amount"] > 0:
        base_total = pricing["price_amount"]
        half_amount = pricing["prepay_amount"]
    else:
        base_total = int(
            (existing or {}).get("total_amount")
            or meta.get("total_amount")
            or pricing["price_amount"]
            or known.get("total_amount")
            or 0
        )
        half_amount = base_total // 2 if base_total > 0 else 0

    mode = (payment_mode or "full").strip().lower()
    if mode == "free":
        payment_exempt = True
        final_total = 0
        final_paid = 0
    elif mode == "half":
        payment_exempt = False
        final_total = base_total
        final_paid = half_amount if half_amount > 0 else (final_total // 2)
    else:
        payment_exempt = False
        final_total = base_total
        final_paid = base_total

    tariff_note = build_slot_tariff_note(
        group_code=group_code,
        payment_exempt=payment_exempt,
        existing_note=existing_note,
    )

    ok, err = await supabase_upsert_slot(
        session=session,
        telegram_id=telegram_id,
        username=username,
        slot_id=full_slot_id,
        slot_type=slot_type,
        slot_title=slot_title,
        status="confirmed",
        tariff_note=tariff_note,
        total_amount=final_total,
        paid_amount=final_paid,
    )
    if not ok:
        return False, existing, err

    updated = await supabase_get_user_slot(session, telegram_id, full_slot_id)
    if not updated:
        updated = {
            "telegram_id": int(telegram_id),
            "username": username,
            "slot_id": full_slot_id,
            "slot_type": slot_type,
            "slot_title": slot_title,
            "status": "confirmed",
            "tariff_note": tariff_note,
            "total_amount": final_total,
            "paid_amount": final_paid,
            "payment_exempt": payment_exempt,
        }
    return True, updated, "OK"


async def supabase_mark_slot_paid_full(
    session: ClientSession,
    telegram_id: int,
    slot_id: str,
) -> Tuple[bool, Optional[dict], str]:
    """Закрывает остаток оплаты по слоту до 100% (paid_amount = total_amount)."""
    existing = await supabase_get_user_slot(session, telegram_id, slot_id)
    known = KNOWN_RIDE_SLOTS.get(slot_id, {})
    if not existing and not known:
        return False, None, "Слот не найден."

    full_slot_id = str((existing or {}).get("slot_id") or slot_id)
    slot_type = str((existing or {}).get("slot_type") or known.get("slot_type") or "weekend")
    slot_title = str((existing or {}).get("slot_title") or known.get("slot_title") or full_slot_id)
    username = str((existing or {}).get("username") or "")
    group_code = _extract_slot_group(existing)
    existing_note = str((existing or {}).get("tariff_note") or "")

    ov_data = await get_overrides_cached(session)
    pricing = get_effective_event_pricing(
        full_slot_id,
        existing_slot=existing,
        event_overrides=ov_data.get("events"),
    )
    if pricing["has_override"] and pricing["price_amount"] > 0:
        total_amount = pricing["price_amount"]
    else:
        total_amount = int((existing or {}).get("total_amount") or pricing["price_amount"] or known.get("total_amount") or 0)

    tariff_note = build_slot_tariff_note(
        group_code=group_code,
        payment_exempt=False,
        existing_note=existing_note,
    )

    ok, err = await supabase_upsert_slot(
        session=session,
        telegram_id=telegram_id,
        username=username,
        slot_id=full_slot_id,
        slot_type=slot_type,
        slot_title=slot_title,
        status="confirmed",
        tariff_note=tariff_note,
        total_amount=total_amount,
        paid_amount=total_amount,
    )
    if not ok:
        return False, existing, err

    updated = await supabase_get_user_slot(session, telegram_id, full_slot_id)
    if not updated:
        updated = {
            "telegram_id": int(telegram_id),
            "username": username,
            "slot_id": full_slot_id,
            "slot_type": slot_type,
            "slot_title": slot_title,
            "status": "confirmed",
            "tariff_note": tariff_note,
            "total_amount": total_amount,
            "paid_amount": total_amount,
        }
    return True, updated, "OK"


async def supabase_update_slot_group(
    session: ClientSession,
    telegram_id: int,
    slot_id: str,
    group_code: str,
) -> Tuple[bool, Optional[dict], str]:
    """Обновляет выбранную группу (Шоссе/Гравел) по существующему слоту, сохраняя статус и оплату."""
    norm_group = _normalize_ride_group(group_code)
    if not norm_group:
        return False, None, "Некорректная группа."

    existing = await supabase_get_user_slot(session, telegram_id, slot_id)
    if not existing:
        return False, None, "Слот не найден."

    status = str(existing.get("status") or "confirmed").strip().lower()
    if status == "rejected":
        return False, existing, "Слот отклонён."

    payment_exempt = _extract_slot_payment_exempt(existing)
    new_note = build_slot_tariff_note(
        group_code=norm_group,
        payment_exempt=payment_exempt,
        existing_note=str(existing.get("tariff_note") or ""),
    )

    ok, err = await supabase_upsert_slot(
        session=session,
        telegram_id=telegram_id,
        username=str(existing.get("username") or ""),
        slot_id=str(existing.get("slot_id") or slot_id),
        slot_type=str(existing.get("slot_type") or "weekend"),
        slot_title=str(existing.get("slot_title") or slot_id),
        status=status,
        tariff_note=new_note,
        total_amount=int(existing.get("total_amount") or 0),
        paid_amount=int(existing.get("paid_amount") or 0),
    )
    if not ok:
        return False, existing, err

    updated = await supabase_get_user_slot(session, telegram_id, str(existing.get("slot_id") or slot_id))
    if not updated:
        updated = dict(existing)
        updated["tariff_note"] = new_note
    return True, updated, "OK"


async def supabase_revoke_slot(session: ClientSession, telegram_id: int, slot_id: str) -> Tuple[bool, str]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False, "Не заданы SUPABASE_URL или SUPABASE_SERVICE_KEY на Render."
    url = f"{SUPABASE_URL}/rest/v1/user_slots?telegram_id=eq.{int(telegram_id)}&slot_id=eq.{urllib.parse.quote(slot_id)}"
    try:
        async with session.patch(url, headers=_sb_headers(), json={"status": "rejected"}, timeout=15) as resp:
            if resp.status in (200, 204):
                return True, "OK"
            txt = await resp.text()
            return False, f"Supabase {resp.status}: {txt[:200]}"
    except Exception as exc:
        return False, str(exc)


# ==================== SUPABASE: ДАЙДЖЕСТЫ И ПОДПИСЧИКИ ====================
def _parse_topics(raw_topics: Any) -> List[str]:
    if isinstance(raw_topics, list):
        return [t for t in raw_topics if t in VALID_TOPIC_KEYS]
    if isinstance(raw_topics, str):
        try:
            parsed = json.loads(raw_topics)
            if isinstance(parsed, list):
                return [t for t in parsed if t in VALID_TOPIC_KEYS]
        except Exception:
            pass
    return ["road", "gravel"]


def _parse_profiles(raw_profiles: Any) -> List[str]:
    if isinstance(raw_profiles, list):
        res = [p for p in raw_profiles if p in VALID_PROFILE_KEYS]
        return res if res else ["road", "gravel"]
    if isinstance(raw_profiles, str):
        try:
            parsed = json.loads(raw_profiles)
            if isinstance(parsed, list):
                res = [p for p in parsed if p in VALID_PROFILE_KEYS]
                return res if res else ["road", "gravel"]
        except Exception:
            pass
    return ["road", "gravel"]


def _filter_digest_by_profiles(raw_content: str, topic: str, user_profiles: Optional[List[str]]) -> str:
    """Фильтрует пункты local_clubs по выбранным профилям катания (Abhaz Band / Life Ride Life / [Все] остаются всегда)."""
    if topic != "local_clubs" or not user_profiles:
        return raw_content
    allowed = set(user_profiles)
    if allowed == VALID_PROFILE_KEYS:
        return raw_content
    lines = [ln for ln in raw_content.splitlines() if ln.strip()]
    kept: List[str] = []
    for ln in lines:
        low = ln.lower()
        if "abhaz band" in low or "life ride life" in low or "liferidelife" in low or "[все]" in low:
            kept.append(ln)
            continue
        m = re.match(r"^\s*\[([^\]]+)\]", ln)
        if not m:
            kept.append(ln)
            continue
        tag_raw = m.group(1).strip().lower()
        mapped = PROFILE_TAG_MAP.get(tag_raw)
        if not mapped or mapped in allowed:
            kept.append(ln)
    return "\n".join(kept) if kept else raw_content


def _parse_last_sent_ids(raw_ids: Any) -> Dict[str, int]:
    if isinstance(raw_ids, dict):
        return {str(k): int(v) for k, v in raw_ids.items() if str(v).isdigit()}
    if isinstance(raw_ids, str):
        try:
            parsed = json.loads(raw_ids)
            if isinstance(parsed, dict):
                return {str(k): int(v) for k, v in parsed.items() if str(v).isdigit()}
        except Exception:
            pass
    return {}


async def sb_ensure_subscriber(session: ClientSession, user: dict) -> Optional[dict]:
    """Регистрирует пользователя в subscribers (если его ещё нет), НЕ перезаписывая настройки и выбранное имя."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY or not user or not user.get("id"):
        return None
    uid = int(user["id"])
    existing = await sb_get_subscriber(session, uid)
    tg_username = user.get("username") or ""
    tg_first_name = _clean_display_name(user.get("first_name") or "")

    if existing:
        patch_fields: Dict[str, Any] = {}
        if existing.get("is_blocked"):
            patch_fields["is_blocked"] = False
        if tg_username and existing.get("username") != tg_username:
            patch_fields["username"] = tg_username
        if not _clean_display_name(existing.get("first_name")) and tg_first_name:
            patch_fields["first_name"] = tg_first_name
        if patch_fields:
            await sb_update_subscriber(session, uid, patch_fields)
            existing.update(patch_fields)
        return existing

    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    url = f"{SUPABASE_URL}/rest/v1/subscribers?on_conflict=user_id"
    payload = {
        "user_id": uid,
        "username": tg_username,
        "first_name": tg_first_name,
        "is_blocked": False,
        "updated_at": now_iso,
    }
    try:
        async with session.post(url, headers=_sb_headers(), json=payload, timeout=15) as resp:
            if resp.status in (200, 201):
                data = await resp.json()
                return data[0] if isinstance(data, list) and data else None
    except Exception as exc:
        logging.warning(f"sb_ensure_subscriber error: {exc}")
    return None


async def sb_get_subscriber(session: ClientSession, user_id: int) -> Optional[dict]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return None
    url = f"{SUPABASE_URL}/rest/v1/subscribers?user_id=eq.{int(user_id)}&select=*"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data[0] if isinstance(data, list) and data else None
    except Exception as exc:
        logging.warning(f"sb_get_subscriber error: {exc}")
    return None


async def sb_update_subscriber(session: ClientSession, user_id: int, fields: Dict[str, Any]) -> bool:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False
    fields = dict(fields)
    fields["updated_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    url = f"{SUPABASE_URL}/rest/v1/subscribers?user_id=eq.{int(user_id)}"
    try:
        async with session.patch(url, headers=_sb_headers(), json=fields, timeout=15) as resp:
            return resp.status in (200, 204)
    except Exception as exc:
        logging.warning(f"sb_update_subscriber error: {exc}")
        return False


async def sb_save_kit_order(
    session: ClientSession,
    user_id: int,
    username: str,
    items: List[str],
    measurements: Dict[str, str],
    subtotal: int,
    discount_pct: int,
    final_total: int,
    formatted_text: str,
) -> Optional[dict]:
    """Сохраняет заявку на клубную велоформу в таблицу kit_orders (для синхронизации бот <-> мини-апп)."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return None
    url = f"{SUPABASE_URL}/rest/v1/kit_orders"
    payload = {
        "user_id": int(user_id),
        "username": (username or "").strip().lstrip("@")[:80],
        "items": items,
        "measurements": measurements,
        "subtotal": int(subtotal),
        "discount_pct": int(discount_pct),
        "final_total": int(final_total),
        "formatted_text": formatted_text,
        "status": "new",
    }
    try:
        headers = dict(_sb_headers())
        headers["Prefer"] = "return=representation"
        async with session.post(url, headers=headers, json=payload, timeout=15) as resp:
            if resp.status in (200, 201):
                data = await resp.json()
                return data[0] if isinstance(data, list) and data else None
            txt = await resp.text()
            logging.warning(f"sb_save_kit_order HTTP {resp.status}: {txt[:200]}")
    except Exception as exc:
        logging.warning(f"sb_save_kit_order error: {exc}")
    return None


async def sb_save_digest(
    session: ClientSession,
    topic: str,
    content: str,
    region: str = "all",
) -> Tuple[Optional[dict], str]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return None, "Не заданы SUPABASE_URL или SUPABASE_SERVICE_KEY."
    url = f"{SUPABASE_URL}/rest/v1/digests"
    payload = {"topic": topic, "content": content, "region": region or "all"}
    try:
        async with session.post(url, headers=_sb_headers(), json=payload, timeout=15) as resp:
            if resp.status in (200, 201):
                data = await resp.json()
                row = data[0] if isinstance(data, list) and data else None
                return row, "OK"
            txt = await resp.text()
            return None, f"Supabase {resp.status}: {txt[:200]}"
    except Exception as exc:
        return None, str(exc)


async def sb_get_latest_digest(
    session: ClientSession,
    topic: str,
    region: Optional[str] = None,
) -> Optional[dict]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return None
    if region and topic in REGIONAL_TOPICS:
        url = f"{SUPABASE_URL}/rest/v1/digests?topic=eq.{topic}&order=id.desc&limit=20"
    elif topic == "tech" and region in ("road", "gravel"):
        url = f"{SUPABASE_URL}/rest/v1/digests?topic=eq.tech&region=eq.{urllib.parse.quote(region)}&order=id.desc&limit=1"
    else:
        url = f"{SUPABASE_URL}/rest/v1/digests?topic=eq.{topic}&order=id.desc&limit=1"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                if not isinstance(data, list) or not data:
                    return None
                if region and topic in REGIONAL_TOPICS:
                    for row in data:
                        r_val = (row.get("region") or "all").strip().lower()
                        if r_val == "all":
                            return row
                        r_parts = {p.strip() for p in r_val.split(",") if p.strip()}
                        if region in r_parts:
                            return row
                    return None
                return data[0]
    except Exception as exc:
        logging.warning(f"sb_get_latest_digest({topic}) error: {exc}")
    return None


async def sb_get_digest_by_id(session: ClientSession, digest_id: int) -> Optional[dict]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return None
    url = f"{SUPABASE_URL}/rest/v1/digests?id=eq.{int(digest_id)}&limit=1"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data[0] if isinstance(data, list) and data else None
    except Exception as exc:
        logging.warning(f"sb_get_digest_by_id error: {exc}")
    return None


async def sb_list_recent_digests(session: ClientSession, limit: int = 12) -> List[dict]:
    """Возвращает последние опубликованные выпуски из таблицы digests."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return []
    url = f"{SUPABASE_URL}/rest/v1/digests?order=id.desc&limit={int(limit)}"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data if isinstance(data, list) else []
    except Exception as exc:
        logging.warning(f"sb_list_recent_digests error: {exc}")
    return []


async def sb_get_today_published_keys(session: ClientSession) -> set:
    """Возвращает множество (topic, region), по которым сегодня (по МСК) уже выходил выпуск в digests."""
    recents = await sb_list_recent_digests(session, limit=30)
    today_msk = datetime.datetime.now(MSK_TZ).date()
    keys = set()
    for row in recents:
        dt = _parse_iso_dt(row.get("created_at"))
        if not dt or dt.date() != today_msk:
            continue
        t = (row.get("topic") or "").strip().lower()
        r = (row.get("region") or "all").strip().lower()
        if not t:
            continue
        keys.add((t, r))
        if t not in REGIONAL_TOPICS and t != "tech":
            keys.add((t, "all"))
    return keys


async def sb_cleanup_old_digests(session: ClientSession):
    """Удаляет дайджесты старше DIGEST_RETENTION_DAYS дней, сохраняя самый свежий по каждой теме."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return
    cutoff = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=DIGEST_RETENTION_DAYS)).isoformat()
    for topic, _, _ in DIGEST_TOPICS:
        latest = await sb_get_latest_digest(session, topic)
        if not latest:
            continue
        latest_id = int(latest["id"])
        url = (
            f"{SUPABASE_URL}/rest/v1/digests"
            f"?topic=eq.{topic}&id=neq.{latest_id}&created_at=lt.{urllib.parse.quote(cutoff)}"
        )
        try:
            async with session.delete(url, headers=_sb_headers(), timeout=15) as resp:
                if resp.status in (200, 204):
                    logging.info(f"🧹 Автоочистка дайджестов ({topic}): старые выпуски проверены/удалены")
        except Exception as exc:
            logging.warning(f"sb_cleanup_old_digests({topic}) error: {exc}")


async def sb_get_pending_subscribers(
    session: ClientSession,
    topic: str,
    digest_id: int,
    max_hour: Optional[int] = None,
    digest_region: str = "all",
    instant_only: bool = False,
) -> List[dict]:
    """Возвращает подписчиков, которым пора доставить выпуск digest_id по теме topic (с учётом региона и deals_instant)."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return []
    url = (
        f"{SUPABASE_URL}/rest/v1/subscribers"
        f"?digest_enabled=eq.true&is_blocked=eq.false"
        f"&select=user_id,digest_topics,digest_hour,region,riding_profiles,deals_instant,last_sent_road_id,last_sent_gravel_id,last_sent_ids"
    )
    if instant_only:
        url += "&deals_instant=eq.true"
    elif max_hour is not None and topic != "deals":
        url += f"&digest_hour=lte.{int(max_hour)}"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=20) as resp:
            if resp.status == 200:
                rows = await resp.json()
                if not isinstance(rows, list):
                    return []
                matched: List[dict] = []
                for r in rows:
                    if topic not in _parse_topics(r.get("digest_topics")):
                        continue
                    if topic in REGIONAL_TOPICS and digest_region and digest_region != "all":
                        allowed_regs = {p.strip() for p in str(digest_region).lower().split(",") if p.strip()}
                        if "all" not in allowed_regs and (r.get("region") or "sochi_abhazia") not in allowed_regs:
                            continue
                    if topic == "tech" and digest_region in ("road", "gravel"):
                        if digest_region not in _parse_profiles(r.get("riding_profiles")):
                            continue
                    if not instant_only and max_hour is not None and topic == "deals":
                        is_inst = bool(r.get("deals_instant", False))
                        user_h = int(r.get("digest_hour") or 10)
                        if is_inst:
                            if not (9 <= int(max_hour) < 22):
                                continue
                        elif user_h > int(max_hour):
                            continue
                    sent_map = _parse_last_sent_ids(r.get("last_sent_ids"))
                    sent_key = f"tech_{digest_region}" if (topic == "tech" and digest_region in ("road", "gravel")) else topic
                    last_id = sent_map.get(sent_key, 0)
                    if topic == "road":
                        last_id = max(last_id, int(r.get("last_sent_road_id") or 0))
                    elif topic == "gravel":
                        last_id = max(last_id, int(r.get("last_sent_gravel_id") or 0))
                    if last_id < int(digest_id):
                        matched.append(r)
                return matched
    except Exception as exc:
        logging.warning(f"sb_get_pending_subscribers error: {exc}")
    return []


async def sb_get_all_active_subscribers(session: ClientSession) -> List[dict]:
    """Возвращает всех активных (не заблокировавших бота) подписчиков из subscribers."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return []
    url = f"{SUPABASE_URL}/rest/v1/subscribers?is_blocked=eq.false&select=user_id"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=20) as resp:
            if resp.status == 200:
                rows = await resp.json()
                return rows if isinstance(rows, list) else []
    except Exception as exc:
        logging.warning(f"sb_get_all_active_subscribers error: {exc}")
    return []


# ==================== TELEGRAM API HELPERS ====================
async def tg_request(session: ClientSession, method: str, payload: dict) -> dict:
    async with session.post(f"{API_URL}/{method}", json=payload) as resp:
        return await resp.json()


async def send_message(
    session: ClientSession,
    chat_id: int,
    text: str,
    reply_markup: dict | None = None,
    message_thread_id: int | None = None,
    link_preview_options: dict | None = None,
) -> dict:
    payload: Dict[str, Any] = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "link_preview_options": link_preview_options if link_preview_options is not None else {"is_disabled": True},
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup
    if message_thread_id:
        payload["message_thread_id"] = message_thread_id
    return await tg_request(session, "sendMessage", payload)


async def send_photo(
    session: ClientSession,
    chat_id: int,
    photo_file_id: str,
    caption: str = "",
    reply_markup: dict | None = None,
    message_thread_id: int | None = None,
) -> dict:
    payload: Dict[str, Any] = {
        "chat_id": chat_id,
        "photo": photo_file_id,
        "parse_mode": "HTML",
    }
    if caption:
        payload["caption"] = caption
    if reply_markup:
        payload["reply_markup"] = reply_markup
    if message_thread_id:
        payload["message_thread_id"] = message_thread_id
    return await tg_request(session, "sendPhoto", payload)


async def edit_message(
    session: ClientSession,
    chat_id: int,
    message_id: int,
    text: str,
    reply_markup: dict | None = None,
    link_preview_options: dict | None = None,
) -> dict:
    payload: Dict[str, Any] = {
        "chat_id": chat_id,
        "message_id": message_id,
        "text": text,
        "parse_mode": "HTML",
        "link_preview_options": link_preview_options if link_preview_options is not None else {"is_disabled": True},
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup
    return await tg_request(session, "editMessageText", payload)


_USER_TOPIC_CONFIG = {
    "digest": ("digest_topic_id", "📰 Велодайджест"),
    "slots": ("slots_topic_id", "🏕 Мои слоты и кэмпы"),
}


async def create_chat_topic(session: ClientSession, chat_id: int, name: str) -> Optional[int]:
    """Создаёт форум-ветку в чате и возвращает её message_thread_id (или None)."""
    try:
        res = await tg_request(session, "createForumTopic", {"chat_id": int(chat_id), "name": name[:128]})
        if res.get("ok") and isinstance(res.get("result"), dict):
            tid = res["result"].get("message_thread_id")
            if tid:
                return int(tid)
        logging.debug(f"createForumTopic({chat_id}, {name}) -> {res}")
    except Exception as exc:
        logging.warning(f"create_chat_topic error: {exc}")
    return None


async def ensure_user_topic(
    session: ClientSession,
    user_id: int,
    kind: str,
    force_recreate: bool = False,
) -> Optional[int]:
    """Возвращает ID принудительной ветки пользователя (создаёт лениво при первом обращении)."""
    cfg = _USER_TOPIC_CONFIG.get(kind)
    if not cfg:
        return None
    col_name, topic_title = cfg

    if not force_recreate:
        sub = await sb_get_subscriber(session, user_id)
        if sub and sub.get(col_name):
            try:
                return int(sub[col_name])
            except (TypeError, ValueError):
                pass

    new_tid = await create_chat_topic(session, user_id, topic_title)
    if new_tid:
        await sb_update_subscriber(session, user_id, {col_name: new_tid})
    return new_tid


def _is_thread_missing_error(res: dict) -> bool:
    if not isinstance(res, dict) or res.get("ok"):
        return False
    desc = str(res.get("description") or "").lower()
    return (
        "thread not found" in desc
        or "topic_deleted" in desc
        or "topic_closed" in desc
        or "message_thread_id" in desc
    )


async def send_message_to_user_topic(
    session: ClientSession,
    user_id: int,
    kind: str,
    text: str,
    reply_markup: dict | None = None,
    link_preview_options: dict | None = None,
) -> dict:
    """Отправляет сообщение в принудительную ветку пользователя с автопересозданием и фоллбэком в общий чат."""
    tid = await ensure_user_topic(session, user_id, kind, force_recreate=False)
    res = await send_message(
        session,
        user_id,
        text,
        reply_markup=reply_markup,
        message_thread_id=tid,
        link_preview_options=link_preview_options,
    )
    if res.get("ok") or res.get("error_code") == 403:
        return res
    if tid and _is_thread_missing_error(res):
        new_tid = await ensure_user_topic(session, user_id, kind, force_recreate=True)
        if new_tid:
            res2 = await send_message(
                session,
                user_id,
                text,
                reply_markup=reply_markup,
                message_thread_id=new_tid,
                link_preview_options=link_preview_options,
            )
            if res2.get("ok") or res2.get("error_code") == 403:
                return res2
        return await send_message(
            session,
            user_id,
            text,
            reply_markup=reply_markup,
            message_thread_id=None,
            link_preview_options=link_preview_options,
        )
    return res


_DIGEST_EMOJI_RULES = [
    (("контракт", "продлен", "подписан", "трансфер", "переход", "ростер", "состав"), "✍️"),
    (("отмен", "перенос", "отложен", "сворачива", "приостанов", "закрыт"), "❌"),
    (("санкц", "допинг", "дисквал", "решени", "суд", "штраф", "нарушен"), "⚖️"),
    (("график", "календар", "расписан", "сезон", "старт", "даты", "маршрут"), "📅"),
    (("форм", "джерси", "экип", "дизайн", "цвет", "шлем"), "👕"),
    (("велосипед", "рам", "дебют", "новинк", "презентац", "колес", "покрыш", "трансмисс", "групсет", "компьютер", "навигац"), "🚲"),
    (("побед", "чемпион", "рекорд", "титул", "подиум", "триумф", "выиграл"), "🏆"),
    (("травм", "паден", "перелом", "болезн", "восстановлен"), "🩹"),
    (("финанс", "долг", "спонсор", "бюджет", "инвестиц", "банкрот"), "💼"),
]


def _starts_with_emoji(text: str) -> bool:
    if not text:
        return False
    ch = text[0]
    code = ord(ch)
    return (
        0x2600 <= code <= 0x27BF
        or 0x1F300 <= code <= 0x1FAFF
        or ch in ("•", "▪", "▫", "▸", "—", "-")
    )


def _pick_digest_emoji(line_text: str, topic: str) -> str:
    low = line_text.lower()
    for keywords, emoji in _DIGEST_EMOJI_RULES:
        if any(kw in low for kw in keywords):
            return emoji
    return "💻" if topic == "online" else ("🚴" if topic == "road" else "🧭")


def _clean_manual_digest_text(raw_text: str) -> str:
    """Убирает служебную шапку вроде '🚴‍♂️ ШОССЕЙНЫЙ ДАЙДЖЕСТ | ...' и строку хэштегов в конце."""
    lines = [ln.strip() for ln in (raw_text or "").splitlines()]
    while lines and not lines[0]:
        lines.pop(0)
    if lines and re.search(r"дайджест\s*[\|•\-—]", lines[0], flags=re.IGNORECASE) and len(lines[0]) <= 100:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    while lines and re.match(r"^(?:#[A-Za-zА-Яа-яЁё0-9_]+\s*)+$", lines[-1]):
        lines.pop()
        while lines and not lines[-1]:
            lines.pop()
    cleaned = "\n".join(lines).strip()
    return cleaned if cleaned else (raw_text or "").strip()


def _beautify_digest_body(raw_content: str, topic: str) -> str:
    rubric_emoji = "🏁" if topic == "road" else "⛰"
    lines = [ln.strip() for ln in raw_content.strip().splitlines() if ln.strip()]
    formatted_blocks: List[str] = []

    for ln in lines:
        # Убираем ведущие маркеры списка, чтобы не дублировать со смайлом
        clean_ln = re.sub(r"^[\-\*•▪▫]+\s+", "", ln).strip()
        if not clean_ln:
            continue

        already_has_emoji = _starts_with_emoji(clean_ln)

        # Короткая строка без двоеточия и без точки в конце — считаем заголовком рубрики
        if ":" not in clean_ln and len(clean_ln) <= 90 and not clean_ln.endswith((".", "!", "?")):
            safe_rubric = html.escape(clean_ln)
            prefix = "" if already_has_emoji else f"{rubric_emoji} "
            formatted_blocks.append(f"{prefix}<b>{safe_rubric}</b>")
            continue

        # Новость в формате «Заголовок: текст»
        colon_idx = clean_ln.find(":")
        if 0 < colon_idx <= 140:
            title_part = clean_ln[: colon_idx + 1].strip()
            body_part = clean_ln[colon_idx + 1 :].strip()
            emoji = "" if already_has_emoji else f"{_pick_digest_emoji(title_part, topic)} "
            if body_part:
                formatted_blocks.append(
                    f"{emoji}<b>{html.escape(title_part)}</b> {html.escape(body_part)}"
                )
            else:
                formatted_blocks.append(f"{emoji}<b>{html.escape(title_part)}</b>")
        else:
            emoji = "" if already_has_emoji else f"{_pick_digest_emoji(clean_ln, topic)} "
            formatted_blocks.append(f"{emoji}{html.escape(clean_ln)}")

    return "\n\n".join(formatted_blocks)


_RU_MONTHS_GEN = [
    "",
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
]


def _format_msk_date_label(dt: Optional[datetime.datetime] = None) -> str:
    now = dt.astimezone(MSK_TZ) if dt else datetime.datetime.now(MSK_TZ)
    return f"{now.day} {_RU_MONTHS_GEN[now.month]} {now.year}"


def format_digest_text(
    topic: str,
    raw_content: str,
    published_at: Optional[datetime.datetime] = None,
    tech_profile: Optional[str] = None,
) -> str:
    if topic == "deals_urgent":
        em, title = "🔥", "Срочные акции и скидки (1–3 дня)"
    else:
        em, title = TOPIC_META.get(topic, ("📰", "Велодайджест"))
    if topic == "tech" and tech_profile in ("road", "gravel"):
        prof_name = "Шоссе" if tech_profile == "road" else "Гравел"
        title = f"{title} ({prof_name})"
    header = f"{em} <b>Велодайджест Abhaz Band • {html.escape(title)}</b>"
    date_label = _format_msk_date_label(published_at)
    pretty_body = _beautify_digest_body(raw_content, topic)
    return (
        f"{header}\n"
        f"📅 <i>{html.escape(date_label)} • МСК</i>\n\n"
        f"{pretty_body}\n\n"
        "<i>⚙️ Рубрики и время — кнопкой ниже. 💬 Есть вопрос по заездам или кэмпам? Просто напиши его сюда в чат!</i>"
    )


def _build_digest_share_url(topic: str, raw_content: str, digest_id: Optional[int] = None) -> str:
    emoji, topic_label = TOPIC_META.get(topic, ("📰", "Велодайджест"))
    # Берём 1–2 первых заголовка как тизер (коротко, чтобы URL гарантированно уложился в лимит Telegram)
    lines = [ln.strip() for ln in (raw_content or "").splitlines() if ln.strip()]
    teasers: List[str] = []
    for ln in lines:
        clean = re.sub(r"^[\-\*•▪▫]+\s+", "", ln).strip()
        if not clean:
            continue
        colon_idx = clean.find(":")
        headline = clean[:colon_idx].strip() if 0 < colon_idx <= 95 else clean[:95].strip()
        if headline:
            teasers.append(headline)
        if len(teasers) >= 2:
            break
    teaser_block = ("\n• " + "\n• ".join(teasers)) if teasers else ""
    share_text = (
        f"{emoji} Свежий велодайджест Abhaz Band • {topic_label}"
        f"{teaser_block}\n\n"
        "Читать выпуск полностью и настроить доставку по своим темам:"
    )
    start_param = f"digest_id_{int(digest_id)}" if digest_id else f"digest_{topic}"
    bot_deep_link = f"https://t.me/{BOT_USERNAME}?start={start_param}"
    return "https://t.me/share/url?" + urllib.parse.urlencode(
        {"url": bot_deep_link, "text": share_text[:320]},
        quote_via=urllib.parse.quote,
    )


def digest_footer_keyboard(
    topic: str = "road",
    raw_content: str = "",
    digest_id: Optional[int] = None,
) -> Dict[str, Any]:
    share_url = _build_digest_share_url(topic, raw_content, digest_id=digest_id)
    rows: List[List[Dict[str, Any]]] = []
    if topic == "nutrition":
        rows.append([{"text": "⚡ Рассчитать питание на заезд / кэмп", "callback_data": "nt_start"}])
    rows.append([{"text": "📤 Поделиться дайджестом", "url": share_url}])
    rows.append([
        {"text": "⚙️ Настроить темы и время", "callback_data": "dg_menu"},
        {"text": "🚀 Abhaz Band Hub", "web_app": {"url": f"{MINIAPP_URL}/"}},
    ])
    return {"inline_keyboard": rows}


def _split_text_chunks(text: str, max_len: int = 3900) -> List[str]:
    if len(text) <= max_len:
        return [text]
    chunks: List[str] = []
    rest = text
    while len(rest) > max_len:
        cut = rest.rfind("\n\n", 0, max_len)
        if cut < max_len // 2:
            cut = rest.rfind("\n", 0, max_len)
        if cut < max_len // 2:
            cut = max_len
        chunks.append(rest[:cut].strip())
        rest = rest[cut:].strip()
    if rest:
        chunks.append(rest)
    return chunks


def _parse_iso_dt(raw_ts: Any) -> Optional[datetime.datetime]:
    if not raw_ts or not isinstance(raw_ts, str):
        return None
    try:
        cleaned = raw_ts.replace("Z", "+00:00")
        dt = datetime.datetime.fromisoformat(cleaned)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(MSK_TZ)
    except Exception:
        return None


async def send_digest_to_user(
    session: ClientSession,
    chat_id: int,
    topic: str,
    raw_content: str,
    published_at: Optional[datetime.datetime] = None,
    user_profiles: Optional[List[str]] = None,
    tech_profile: Optional[str] = None,
    digest_id: Optional[int] = None,
) -> Tuple[bool, bool]:
    """Отправляет дайджест в ветку «📰 Велодайджест» с разбивкой на части. Возвращает (ok, is_blocked)."""
    filtered_content = _filter_digest_by_profiles(raw_content, topic, user_profiles)
    full_text = format_digest_text(topic, filtered_content, published_at=published_at, tech_profile=tech_profile)
    chunks = _split_text_chunks(full_text)
    kb = digest_footer_keyboard(topic=topic, raw_content=raw_content, digest_id=digest_id)
    cover_preview = build_digest_cover_preview(topic)
    for idx, chunk in enumerate(chunks):
        markup = kb if idx == len(chunks) - 1 else None
        preview_opts = cover_preview if idx == 0 else None
        res = await send_message_to_user_topic(
            session,
            chat_id,
            "digest",
            chunk,
            reply_markup=markup,
            link_preview_options=preview_opts,
        )
        if not res.get("ok"):
            err_code = res.get("error_code")
            desc_low = str(res.get("description") or "").lower()
            if err_code == 403 or (err_code == 400 and "chat not found" in desc_low):
                return False, True
            logging.warning(f"Ошибка отправки дайджеста {chat_id}: {res}")
            return False, False
    return True, False


async def deliver_digest_batch(
    session: ClientSession,
    topic: str,
    digest_row: dict,
    max_hour: Optional[int] = None,
    instant_only: bool = False,
) -> Tuple[int, int]:
    """Рассылает выпуск подходящим подписчикам. Возвращает (sent_count, blocked_count)."""
    digest_id = int(digest_row["id"])
    content = digest_row["content"]
    digest_region = digest_row.get("region") or "all"
    users = await sb_get_pending_subscribers(
        session,
        topic,
        digest_id,
        max_hour=max_hour,
        digest_region=digest_region,
        instant_only=instant_only,
    )
    sent = 0
    blocked = 0
    for u in users:
        uid = int(u["user_id"])
        pub_dt = _parse_iso_dt(digest_row.get("created_at"))
        t_prof = digest_region if (topic == "tech" and digest_region in ("road", "gravel")) else None
        ok, is_blk = await send_digest_to_user(
            session,
            uid,
            topic,
            content,
            published_at=pub_dt,
            user_profiles=_parse_profiles(u.get("riding_profiles")),
            tech_profile=t_prof,
            digest_id=digest_id,
        )
        if ok:
            sent_map = _parse_last_sent_ids(u.get("last_sent_ids"))
            sent_key = f"tech_{t_prof}" if t_prof else topic
            sent_map[sent_key] = digest_id
            upd: Dict[str, Any] = {"last_sent_ids": sent_map}
            if topic == "road":
                upd["last_sent_road_id"] = digest_id
            elif topic == "gravel":
                upd["last_sent_gravel_id"] = digest_id
            await sb_update_subscriber(session, uid, upd)
            sent += 1
        elif is_blk:
            await sb_update_subscriber(session, uid, {"is_blocked": True})
            blocked += 1
        await asyncio.sleep(0.05)
    return sent, blocked


def get_digest_announce_ui() -> Tuple[str, Dict[str, Any]]:
    text = (
        "📰 <b>Велодайджест Abhaz Band уже работает</b>\n\n"
        "Собираем главное из веломира без шума и дублей — по выбранным рубрикам, твоему региону и удобному часу по МСК:\n"
        "• <b>Шоссе и Гравел</b> — выходят через день;\n"
        "• <b>Клубы региона</b> — выезды под выходные, <b>Станок и Онлайн</b>, <b>Железо и тесты</b>, <b>Питание</b> и <b>Акции и скидки</b> (с режимом «⚡ Мгновенно» днём).\n\n"
        "<i>Выбери быстрый пресет ниже или открой тонкую настройку тем, региона и времени:</i>"
    )
    markup = {
        "inline_keyboard": [
            [
                {"text": "🛣️ Только Шоссе", "callback_data": "dg_quick:road"},
                {"text": "🪨 Только Гравел", "callback_data": "dg_quick:gravel"},
            ],
            [{"text": "🔥 Шоссе + Гравел", "callback_data": "dg_quick:both"}],
            [{"text": "⏰ Выбрать время доставки", "callback_data": "dg_hours"}],
            [{"text": "🔕 Не присылать дайджест", "callback_data": "dg_quick:off"}],
        ]
    }
    return text, markup


def general_broadcast_keyboard() -> Dict[str, Any]:
    return {
        "inline_keyboard": [
            [
                {"text": "🚀 Abhaz Band Hub", "web_app": {"url": f"{MINIAPP_URL}/"}},
                {"text": "📰 Велодайджест", "callback_data": "dg_menu"},
            ]
        ]
    }


async def send_general_broadcast_to_user(
    session: ClientSession,
    chat_id: int,
    raw_text: str,
    photo_file_id: Optional[str] = None,
    entities: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[bool, bool]:
    """Отправляет общее сообщение (с фото 16:9 или текстом) с разбивкой на части. Возвращает (ok, is_blocked)."""
    formatted_html = format_broadcast_html(raw_text, entities=entities)
    visible_len = len(_strip_html_tags(formatted_html))
    kb = general_broadcast_keyboard()
    if photo_file_id:
        if visible_len <= 1000:
            res = await send_photo(session, chat_id, photo_file_id, caption=formatted_html, reply_markup=kb)
            if not res.get("ok"):
                err_code = res.get("error_code")
                desc_low = str(res.get("description") or "").lower()
                if err_code == 403 or (err_code == 400 and "chat not found" in desc_low):
                    return False, True
                logging.warning(f"Ошибка фото-рассылки {chat_id}: {res}")
                return False, False
            return True, False
        # Если видимый текст длиннее 1000 символов — отправляем фото первым сообщением, а весь текст с кнопками следом
        res_p = await send_photo(session, chat_id, photo_file_id)
        if not res_p.get("ok"):
            err_code = res_p.get("error_code")
            desc_low = str(res_p.get("description") or "").lower()
            if err_code == 403 or (err_code == 400 and "chat not found" in desc_low):
                return False, True
            logging.warning(f"Ошибка фото в рассылке {chat_id}: {res_p}")
            return False, False

    chunks = _split_text_chunks(formatted_html)
    for idx, chunk in enumerate(chunks):
        markup = kb if idx == len(chunks) - 1 else None
        res = await send_message(session, chat_id, chunk, reply_markup=markup)
        if not res.get("ok"):
            err_code = res.get("error_code")
            desc_low = str(res.get("description") or "").lower()
            if err_code == 403 or (err_code == 400 and "chat not found" in desc_low):
                return False, True
            logging.warning(f"Ошибка общей рассылки {chat_id}: {res}")
            return False, False
    return True, False


async def broadcast_general_all(
    session: ClientSession,
    raw_text: str,
    photo_file_id: Optional[str] = None,
    entities: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[int, int]:
    users = await sb_get_all_active_subscribers(session)
    sent = 0
    blocked = 0
    for u in users:
        uid = int(u["user_id"])
        ok, is_blk = await send_general_broadcast_to_user(
            session,
            uid,
            raw_text,
            photo_file_id=photo_file_id,
            entities=entities,
        )
        if ok:
            sent += 1
        elif is_blk:
            await sb_update_subscriber(session, uid, {"is_blocked": True})
            blocked += 1
        await asyncio.sleep(0.05)
    return sent, blocked


async def broadcast_digest_announce_all(session: ClientSession) -> Tuple[int, int]:
    users = await sb_get_all_active_subscribers(session)
    ann_text, ann_kb = get_digest_announce_ui()
    sent = 0
    blocked = 0
    for u in users:
        uid = int(u["user_id"])
        res = await send_message(session, uid, ann_text, reply_markup=ann_kb)
        if res.get("ok"):
            sent += 1
        elif res.get("error_code") == 403:
            await sb_update_subscriber(session, uid, {"is_blocked": True})
            blocked += 1
        await asyncio.sleep(0.05)
    return sent, blocked


# ==================== РАССЫЛКА АНОНСОВ МЕРОПРИЯТИЙ ====================
PENDING_EVENT_BROADCAST: Dict[int, Dict[str, Any]] = {}

EVENT_AUDIENCE_LABELS: Dict[str, str] = {
    "all": "🌍 Всем пользователям",
    "sochi_abhazia": "🌴 Сочи / Адлер / Абхазия",
}


def _load_local_rides_fallback() -> Dict[str, dict]:
    """Читает локальный js/data.js, если RIDES_DATA ещё не загружен из GitHub."""
    local_data_js = os.path.join(REPO_BASE_DIR, "js", "data.js")
    if not os.path.isfile(local_data_js):
        return {}
    try:
        with open(local_data_js, "r", encoding="utf-8") as fh:
            _, parsed_rides = parse_js_data(fh.read())
            return parsed_rides
    except Exception as exc:
        logging.warning(f"_load_local_rides_fallback error: {exc}")
        return {}


def get_upcoming_events_for_broadcast(limit: int = 10, today_iso: Optional[str] = None) -> List[Dict[str, Any]]:
    """Возвращает актуальный список мероприятий (без прошедших) для выбора в рассылке анонсов."""
    today_str = today_iso or datetime.datetime.now(MSK_TZ).strftime("%Y-%m-%d")
    source_rides = RIDES_DATA if RIDES_DATA else _load_local_rides_fallback()
    by_id: Dict[str, Dict[str, Any]] = {}

    for date_key, r in source_rides.items():
        if not isinstance(r, dict):
            continue
        rid = str(r.get("id") or "").strip()
        if not rid:
            continue
        dates = [str(d) for d in (r.get("dates") or [date_key]) if d]
        entry = by_id.get(rid)
        if not entry:
            by_id[rid] = {
                "id": rid,
                "title": str(r.get("title") or rid),
                "rtype": str(r.get("rtype") or "social"),
                "date_display": str(r.get("date_display") or date_key),
                "dates": sorted(set(dates)),
                "subtitle": str(r.get("subtitle") or ""),
                "price": str(r.get("price") or ""),
                "price_amount": r.get("price_amount"),
                "cover_image": str(r.get("cover_image") or ""),
                "desc": str(r.get("desc") or ""),
            }
        else:
            entry["dates"] = sorted(set(entry["dates"] + dates))

    # Гарантируем наличие ключевых событий из KNOWN_RIDE_SLOTS (например, weekend_ny_2027)
    for sid, known in KNOWN_RIDE_SLOTS.items():
        if sid not in by_id:
            by_id[sid] = {
                "id": sid,
                "title": str(known.get("slot_title") or sid),
                "rtype": str(known.get("slot_type") or "weekend"),
                "date_display": str(known.get("dates") or ""),
                "dates": list(known.get("date_keys") or []),
                "subtitle": str(known.get("subtitle") or ""),
                "price": str(known.get("price") or ""),
                "price_amount": known.get("total_amount"),
                "cover_image": str(known.get("cover_image") or ""),
                "desc": str(known.get("subtitle") or ""),
            }
        else:
            if not by_id[sid].get("cover_image") and known.get("cover_image"):
                by_id[sid]["cover_image"] = str(known["cover_image"])
            if not by_id[sid].get("price") and known.get("price"):
                by_id[sid]["price"] = str(known["price"])
            if not by_id[sid].get("price_amount") and known.get("total_amount"):
                by_id[sid]["price_amount"] = known["total_amount"]

    upcoming: List[Dict[str, Any]] = []
    for ev in by_id.values():
        dates = ev.get("dates") or []
        if dates and max(dates) < today_str:
            continue
        upcoming.append(ev)

    upcoming.sort(key=lambda e: ((e.get("dates") or ["9999-12-31"])[0], e.get("id") or ""))
    return upcoming[: int(limit)]


def build_event_announcement_payload(
    event: Dict[str, Any],
    event_overrides: Optional[Dict[str, dict]] = None,
) -> Dict[str, Any]:
    """
    Формирует превью и боевой payload рассылки анонса мероприятия:
    обложка 16:9 (если файл доступен), текст анонса и inline-кнопка «📅 Открыть и записаться».
    """
    ev_id = str(event.get("id") or "").strip()
    title = str(event.get("title") or ev_id).strip()
    date_disp = str(event.get("date_display") or "").strip()
    subtitle = str(event.get("subtitle") or "").strip()
    rtype = str(event.get("rtype") or "social").strip().lower()

    pricing = get_effective_event_pricing(ev_id, event_dict=event, event_overrides=event_overrides)
    price = str(pricing.get("price_label") or event.get("price") or "").strip()
    explicit_cover = str(pricing.get("cover_image") or event.get("cover_image") or "").strip()

    type_badges = {
        "weekend": "🔴 WEEKEND ABHAZ BAND",
        "camp": "🏕 КЕМП ABHAZ BAND",
        "festival": "🏆 ФЕСТИВАЛЬ ABHAZ BAND",
        "social": "🚴 SOCIAL RIDE ABHAZ BAND",
    }
    badge = type_badges.get(rtype, "🚴 СОБЫТИЕ ABHAZ BAND")

    lines = [
        f"<b>{badge}</b>",
        f"🔥 <b>{html.escape(title)}</b>",
    ]
    if date_disp:
        lines.append(f"📅 <b>{html.escape(date_disp)}</b>")
    if subtitle:
        lines.append(f"\n{html.escape(subtitle)}")
    elif event.get("desc"):
        lines.append(f"\n{html.escape(str(event['desc']))}")
    if price:
        lines.append(f"\n💰 <b>Условия участия:</b> {html.escape(price)}")
    lines.append("\n👇 Подробности, маршруты и запись в 1 клик — в помощнике Abhaz Band:")

    deep_link = f"https://t.me/{BOT_USERNAME}?startapp=ride_{urllib.parse.quote(ev_id)}"
    cover_url = get_event_cover_url(ride_id=ev_id, rtype=rtype, explicit_cover=explicit_cover, require_local_file=True)

    return {
        "event_id": ev_id,
        "text": "\n".join(lines),
        "cover_url": cover_url,
        "deep_link": deep_link,
        "reply_markup": {
            "inline_keyboard": [
                [{"text": "📅 Открыть и записаться", "url": deep_link}],
            ]
        },
    }


def _matches_event_audience(subscriber: dict, audience: str) -> bool:
    if audience == "all":
        return True
    if audience == "sochi_abhazia":
        reg = str(subscriber.get("region") or "").strip().lower()
        city = str(subscriber.get("city") or "").strip().lower()
        combined = f"{reg} {city}".strip()
        if reg == "sochi_abhazia":
            return True
        return any(kw in combined for kw in ("сочи", "адлер", "абхаз", "гагр", "сухум", "сириус", "sochi", "abhaz"))
    return True


async def sb_get_event_broadcast_recipients(
    session: ClientSession,
    audience: str = "all",
) -> List[dict]:
    """Возвращает активных подписчиков из Supabase с фильтрацией по выбранной аудитории."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return []
    url = f"{SUPABASE_URL}/rest/v1/subscribers?is_blocked=eq.false&select=user_id,region"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=20) as resp:
            if resp.status == 200:
                rows = await resp.json()
                if not isinstance(rows, list):
                    return []
                return [
                    r for r in rows
                    if isinstance(r, dict) and r.get("user_id") and _matches_event_audience(r, audience)
                ]
            txt = await resp.text()
            logging.warning(f"sb_get_event_broadcast_recipients HTTP {resp.status}: {txt[:200]}")
    except Exception as exc:
        logging.warning(f"sb_get_event_broadcast_recipients error: {exc}")
    return []


async def send_event_announcement_to_user(
    session: ClientSession,
    chat_id: int,
    payload: Dict[str, Any],
) -> Tuple[bool, bool]:
    """Отправляет анонс мероприятия одному пользователю (с обложкой 16:9 при наличии). Возвращает (ok, is_blocked)."""
    text = str(payload.get("text") or "")
    cover_url = payload.get("cover_url")
    kb = payload.get("reply_markup")

    if cover_url and len(_strip_html_tags(text)) <= 1000:
        res = await send_photo(session, chat_id, cover_url, caption=text, reply_markup=kb)
        if res.get("ok"):
            return True, False
        err_code = res.get("error_code")
        desc_low = str(res.get("description") or "").lower()
        if err_code == 403 or (err_code == 400 and "chat not found" in desc_low):
            return False, True
        logging.warning(f"send_event_announcement photo fallback ({chat_id}): {res}")

    res_txt = await send_message(session, chat_id, text, reply_markup=kb)
    if res_txt.get("ok"):
        return True, False
    err_code = res_txt.get("error_code")
    desc_low = str(res_txt.get("description") or "").lower()
    if err_code == 403 or (err_code == 400 and "chat not found" in desc_low):
        return False, True
    logging.warning(f"send_event_announcement error ({chat_id}): {res_txt}")
    return False, False


async def broadcast_event_announcement(
    session: ClientSession,
    event: Dict[str, Any],
    audience: str = "all",
    sleep_sec: float = 0.05,
) -> Dict[str, int]:
    """Рассылает анонс мероприятия выбранной аудитории с паузой ~0.05с и пропуском заблокировавших."""
    users = await sb_get_event_broadcast_recipients(session, audience=audience)
    ov_data = await get_overrides_cached(session)
    payload = build_event_announcement_payload(event, event_overrides=ov_data.get("events"))
    sent = 0
    blocked = 0
    errors = 0

    for u in users:
        uid = int(u["user_id"])
        ok, is_blk = await send_event_announcement_to_user(session, uid, payload)
        if ok:
            sent += 1
        elif is_blk:
            await sb_update_subscriber(session, uid, {"is_blocked": True})
            blocked += 1
        else:
            errors += 1
        if sleep_sec > 0:
            await asyncio.sleep(sleep_sec)

    return {
        "total": len(users),
        "sent": sent,
        "blocked": blocked,
        "errors": errors,
    }


async def handle_event_broadcast_callback(
    session: ClientSession,
    chat_id: int,
    msg_id: int,
    cb_id: str,
    user_id: int,
    data: str,
) -> bool:
    """Обработчик админ-сценария «📢 Анонс мероприятия» (выбор события → аудитория → превью → рассылка)."""
    if user_id != ADMIN_ID:
        return False

    if data == "ev_bc_start":
        events = get_upcoming_events_for_broadcast(limit=12)
        if not events:
            kb = {"inline_keyboard": [[{"text": "⬅️ Назад в панель", "callback_data": "sys_status"}]]}
            await edit_message(
                session,
                chat_id,
                msg_id,
                "📢 <b>Анонс мероприятия</b>\n\nАктуальных предстоящих событий не найдено.",
                kb,
            )
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
            return True

        rows = []
        for ev in events:
            ev_id = str(ev.get("id") or "")
            label = f"{ev.get('title') or ev_id}"
            date_d = str(ev.get("date_display") or "").strip()
            if date_d:
                label = f"{label} ({date_d})"
            rows.append([{"text": label[:60], "callback_data": f"ev_bc_pick:{ev_id[:48]}"}])
        rows.append([{"text": "⬅️ Назад в панель", "callback_data": "sys_status"}])
        await edit_message(
            session,
            chat_id,
            msg_id,
            "📢 <b>Рассылка анонса мероприятия</b>\n\nШаг 1 из 3: выбери событие из актуального календаря:",
            {"inline_keyboard": rows},
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return True

    if data.startswith("ev_bc_pick:"):
        ev_id = data.split(":", 1)[1].strip()
        events = get_upcoming_events_for_broadcast(limit=20)
        selected = next((e for e in events if str(e.get("id") or "") == ev_id), None)
        if not selected:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Событие не найдено", "show_alert": True})
            return True

        PENDING_EVENT_BROADCAST[user_id] = {"event": selected, "audience": "all"}
        kb = {
            "inline_keyboard": [
                [{"text": EVENT_AUDIENCE_LABELS["all"], "callback_data": "ev_bc_aud:all"}],
                [{"text": EVENT_AUDIENCE_LABELS["sochi_abhazia"], "callback_data": "ev_bc_aud:sochi_abhazia"}],
                [{"text": "⬅️ Назад к событиям", "callback_data": "ev_bc_start"}],
            ]
        }
        await edit_message(
            session,
            chat_id,
            msg_id,
            (
                f"📢 <b>Рассылка анонса мероприятия</b>\n\n"
                f"Событие: <b>{html.escape(str(selected.get('title') or ev_id))}</b>\n"
                f"Даты: {html.escape(str(selected.get('date_display') or '—'))}\n\n"
                f"Шаг 2 из 3: выбери аудиторию получателей:"
            ),
            kb,
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return True

    if data.startswith("ev_bc_aud:"):
        aud = data.split(":", 1)[1].strip()
        if aud not in EVENT_AUDIENCE_LABELS:
            aud = "all"
        draft = PENDING_EVENT_BROADCAST.get(user_id)
        if not draft or not draft.get("event"):
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Сначала выбери событие", "show_alert": True})
            return True

        draft["audience"] = aud
        selected = draft["event"]
        ov_data = await get_overrides_cached(session)
        payload = build_event_announcement_payload(selected, event_overrides=ov_data.get("events"))
        recipients = await sb_get_event_broadcast_recipients(session, audience=aud)
        aud_label = EVENT_AUDIENCE_LABELS.get(aud, aud)
        cover_note = "✅ обложка 16:9 прикреплена" if payload.get("cover_url") else "ℹ️ без обложки (только текст)"

        await edit_message(
            session,
            chat_id,
            msg_id,
            f"👀 <b>Превью анонса сформировано</b>\nСобытие: <b>{html.escape(str(selected.get('title') or ''))}</b>\nАудитория: {aud_label}",
        )
        await send_event_announcement_to_user(session, chat_id, payload)

        confirm_kb = {
            "inline_keyboard": [
                [{"text": f"✅ Запустить рассылку ({len(recipients)} чел.)", "callback_data": "ev_bc_send"}],
                [
                    {"text": "🔄 Сменить аудиторию", "callback_data": f"ev_bc_pick:{selected.get('id')}"},
                    {"text": "❌ Отмена", "callback_data": "ev_bc_cancel"},
                ],
            ]
        }
        await send_message(
            session,
            chat_id,
            (
                f"📋 <b>Шаг 3 из 3 — Подтверждение рассылки</b>\n"
                f"• Событие: <b>{html.escape(str(selected.get('title') or ''))}</b>\n"
                f"• Аудитория: <b>{aud_label}</b>\n"
                f"• Получателей: <b>{len(recipients)}</b>\n"
                f"• Медиа: {cover_note}\n\n"
                f"Проверь превью выше и нажми «✅ Запустить рассылку»:"
            ),
            reply_markup=confirm_kb,
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return True

    if data == "ev_bc_send":
        draft = PENDING_EVENT_BROADCAST.pop(user_id, None)
        if not draft or not draft.get("event"):
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Черновик рассылки не найден", "show_alert": True})
            return True

        selected = draft["event"]
        aud = str(draft.get("audience") or "all")
        aud_label = EVENT_AUDIENCE_LABELS.get(aud, aud)
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"⏳ Запускаю рассылку анонса <b>{html.escape(str(selected.get('title') or ''))}</b> ({aud_label})…",
        )
        stats = await broadcast_event_announcement(session, selected, audience=aud)
        kb = {"inline_keyboard": [[{"text": "⬅️ Назад в панель", "callback_data": "sys_status"}]]}
        await edit_message(
            session,
            chat_id,
            msg_id,
            (
                f"✅ <b>Рассылка анонса завершена!</b>\n\n"
                f"Событие: <b>{html.escape(str(selected.get('title') or ''))}</b>\n"
                f"Аудитория: {aud_label}\n"
                f"• Всего получателей: <b>{stats['total']}</b>\n"
                f"• Доставлено: <b>{stats['sent']}</b>\n"
                f"• Заблокировали помощник: <b>{stats['blocked']}</b>\n"
                f"• Ошибок отправки: <b>{stats['errors']}</b>"
            ),
            kb,
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": f"Доставлено: {stats['sent']}"})
        return True

    if data == "ev_bc_cancel":
        PENDING_EVENT_BROADCAST.pop(user_id, None)
        kb = {"inline_keyboard": [[{"text": "⬅️ Назад в панель", "callback_data": "sys_status"}]]}
        await edit_message(session, chat_id, msg_id, "❌ Рассылка анонса отменена.", kb)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Отменено"})
        return True

    return False


# ==================== /panel: БЫСТРЫЕ ПРАВКИ (OVERRIDES) ====================
def _get_events_for_quick_edits(limit: int = 12) -> List[Dict[str, Any]]:
    """Возвращает основные и ближайшие события (Weekend / Social / Camp) для редактора цен."""
    events = get_upcoming_events_for_broadcast(limit=limit)
    # Приоритет: weekend_ny_2027 первым, затем ближайшие weekend / social
    events.sort(
        key=lambda e: (
            0 if e.get("id") == "weekend_ny_2027" else (1 if e.get("rtype") in ("weekend", "social") else 2),
            (e.get("dates") or ["9999-12-31"])[0],
            e.get("id") or "",
        )
    )
    return events[: int(limit)]


def _parse_quick_edit_price_input(raw_text: str) -> Optional[int]:
    """Валидирует текстовый ввод новой цены события (целое положительное число в рублях)."""
    cleaned = re.sub(r"[\s\u00a0₽рР.]+", "", str(raw_text or "").strip())
    if not cleaned or not cleaned.isdigit():
        return None
    val = int(cleaned)
    if val < 1 or val > 10_000_000:
        return None
    return val


def _validate_quick_edit_komoot_url(raw_text: str) -> Optional[str]:
    """Валидирует URL трека Komoot: обязателен префикс https:// и отсутствие пробелов."""
    url = str(raw_text or "").strip()
    if not url.startswith("https://"):
        return None
    if len(url) < 12 or any(ch.isspace() for ch in url):
        return None
    return url


async def handle_quick_edits_callback(
    session: ClientSession,
    chat_id: int,
    msg_id: int,
    cb_id: str,
    user_id: int,
    data: str,
) -> bool:
    """Обработчик админ-раздела «⚙️ Быстрые правки» (цены событий и ссылки Komoot)."""
    if int(user_id) != int(ADMIN_ID):
        return False

    if data == "qe_home":
        cur_pending = PENDING_INPUT.get(user_id)
        if isinstance(cur_pending, dict) and str(cur_pending.get("mode") or "").startswith("qe_"):
            PENDING_INPUT.pop(user_id, None)
        kb = {
            "inline_keyboard": [
                [{"text": "💰 Цена события", "callback_data": "qe_prices"}],
                [{"text": "🗺 Ссылка Komoot / трек", "callback_data": "qe_tracks"}],
                [{"text": "⬅️ Назад в панель", "callback_data": "sys_status"}],
            ]
        }
        await edit_message(
            session,
            chat_id,
            msg_id,
            (
                "⚙️ <b>Быстрые правки Abhaz Band</b>\n\n"
                "Изменения сохраняются в Supabase и сразу применяются в помощнике и Mini App без перезалива кода.\n\n"
                "Выбери раздел:"
            ),
            kb,
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return True

    if data == "qe_prices":
        ov_data = await get_overrides_cached(session, force_refresh=True)
        events = _get_events_for_quick_edits(limit=12)
        rows: List[List[Dict[str, Any]]] = []
        for ev in events:
            ev_id = str(ev.get("id") or "")
            pricing = get_effective_event_pricing(ev_id, event_dict=ev, event_overrides=ov_data.get("events"))
            price_short = f"{_fmt_rub(pricing['price_amount'])} ₽" if pricing["price_amount"] > 0 else (pricing["price_label"] or "не задана")
            title_short = str(ev.get("title") or ev_id)[:34]
            rows.append([{"text": f"{title_short} • {price_short}"[:62], "callback_data": f"qe_price_pick:{ev_id[:46]}"}])
        rows.append([{"text": "⬅️ Назад", "callback_data": "qe_home"}])
        await edit_message(
            session,
            chat_id,
            msg_id,
            "💰 <b>Быстрая правка цены события</b>\n\nВыбери событие, для которого нужно обновить стоимость:",
            {"inline_keyboard": rows},
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return True

    if data.startswith("qe_price_pick:"):
        ev_id = data.split(":", 1)[1].strip()
        events = _get_events_for_quick_edits(limit=20)
        selected = next((e for e in events if str(e.get("id") or "") == ev_id), None)
        if not selected:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Событие не найдено", "show_alert": True})
            return True

        ov_data = await get_overrides_cached(session)
        pricing = get_effective_event_pricing(ev_id, event_dict=selected, event_overrides=ov_data.get("events"))
        cur_price_disp = pricing["price_label"] or (f"{_fmt_rub(pricing['price_amount'])} ₽" if pricing["price_amount"] > 0 else "не задана")
        cur_prep_disp = f"{_fmt_rub(pricing['prepay_amount'])} ₽" if pricing["prepay_amount"] > 0 else "—"

        PENDING_INPUT[user_id] = {
            "mode": "qe_set_price",
            "event_id": ev_id,
            "event_title": str(selected.get("title") or ev_id),
            "current_label": pricing["price_label"],
            "dates_count": len(selected.get("dates") or []),
        }
        kb = {"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": "qe_cancel"}]]}
        await edit_message(
            session,
            chat_id,
            msg_id,
            (
                f"💰 <b>Изменение цены события</b>\n\n"
                f"• Событие: <b>{html.escape(str(selected.get('title') or ev_id))}</b>\n"
                f"• ID: <code>{html.escape(ev_id)}</code>\n"
                f"• Текущая цена: <b>{html.escape(cur_price_disp)}</b>\n"
                f"• Предоплата 50%: <b>{html.escape(cur_prep_disp)}</b>\n\n"
                f"Отправь новую цену числом в рублях (например, <code>8000</code>):"
            ),
            kb,
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return True

    if data == "qe_tracks":
        ov_data = await get_overrides_cached(session, force_refresh=True)
        rows = []
        for tid, meta in DEFAULT_TRACKS_CATALOG.items():
            eff = get_effective_track_info(tid, track_overrides=ov_data.get("tracks"))
            mark = "✏️ " if tid in (ov_data.get("tracks") or {}) else "🗺 "
            rows.append([{"text": f"{mark}{eff['title']}"[:60], "callback_data": f"qe_track_pick:{tid[:46]}"}])
        rows.append([{"text": "⬅️ Назад", "callback_data": "qe_home"}])
        await edit_message(
            session,
            chat_id,
            msg_id,
            "🗺 <b>Быстрая правка ссылки Komoot / трека</b>\n\nВыбери маршрут из каталога:",
            {"inline_keyboard": rows},
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return True

    if data.startswith("qe_track_pick:"):
        tid = data.split(":", 1)[1].strip()
        if tid not in DEFAULT_TRACKS_CATALOG:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Трек не найден", "show_alert": True})
            return True

        ov_data = await get_overrides_cached(session)
        eff = get_effective_track_info(tid, track_overrides=ov_data.get("tracks"))
        PENDING_INPUT[user_id] = {
            "mode": "qe_set_komoot",
            "track_id": tid,
            "track_title": eff["title"],
            "gpx_path": eff["gpx_path"],
        }
        kb = {"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": "qe_cancel"}]]}
        await edit_message(
            session,
            chat_id,
            msg_id,
            (
                f"🗺 <b>Изменение ссылки Komoot</b>\n\n"
                f"• Трек: <b>{html.escape(eff['title'])}</b>\n"
                f"• ID: <code>{html.escape(tid)}</code>\n"
                f"• GPX: <code>{html.escape(eff['gpx_path'])}</code>\n"
                f"• Текущая ссылка Komoot:\n<code>{html.escape(eff['komoot_url'] or 'не задана')}</code>\n\n"
                f"Отправь новую ссылку (должна начинаться с <code>https://</code>):"
            ),
            kb,
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return True

    if data == "qe_cancel":
        cur_pending = PENDING_INPUT.get(user_id)
        if isinstance(cur_pending, dict) and str(cur_pending.get("mode") or "").startswith("qe_"):
            PENDING_INPUT.pop(user_id, None)
        kb = {
            "inline_keyboard": [
                [{"text": "⚙️ Быстрые правки", "callback_data": "qe_home"}],
                [{"text": "⬅️ Назад в панель", "callback_data": "sys_status"}],
            ]
        }
        await edit_message(session, chat_id, msg_id, "❌ Правка отменена без сохранения.", kb)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Отменено"})
        return True

    return False


async def handle_quick_edits_text_input(
    session: ClientSession,
    chat_id: int,
    user_id: int,
    text: str,
    pending: Dict[str, Any],
    thread_id: Optional[int] = None,
) -> bool:
    """Обрабатывает текстовый ввод администратора для «⚙️ Быстрые правки» (цена события / URL Komoot)."""
    mode = str((pending or {}).get("mode") or "")
    cancel_kb = {"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": "qe_cancel"}]]}

    if mode == "qe_set_price":
        amount = _parse_quick_edit_price_input(text)
        if amount is None:
            PENDING_INPUT[user_id] = pending
            await send_message(
                session,
                chat_id,
                "⚠️ Введи корректную сумму целым положительным числом в рублях (например, <code>8000</code>):",
                reply_markup=cancel_kb,
                message_thread_id=thread_id,
            )
            return True

        ev_id = str(pending.get("event_id") or "")
        ev_title = str(pending.get("event_title") or ev_id)
        cur_label = str(pending.get("current_label") or "")
        default_suf = "за 2 дня" if int(pending.get("dates_count") or 0) == 2 else ""
        new_label = build_price_label_with_suffix(amount, cur_label, default_suffix=default_suf)
        prepay_amt = amount // 2

        ok, _saved, err = await sb_upsert_event_override(
            session=session,
            event_id=ev_id,
            price_amount=amount,
            price_label=new_label,
            prepay_amount=prepay_amt,
        )
        if not ok:
            PENDING_INPUT[user_id] = pending
            await send_message(
                session,
                chat_id,
                f"⚠️ Не удалось сохранить цену в Supabase: <code>{html.escape(err)}</code>",
                reply_markup=cancel_kb,
                message_thread_id=thread_id,
            )
            return True

        done_kb = {
            "inline_keyboard": [
                [
                    {"text": "💰 Изменить другую цену", "callback_data": "qe_prices"},
                    {"text": "⚙️ Быстрые правки", "callback_data": "qe_home"},
                ],
                [{"text": "⬅️ Назад в панель", "callback_data": "sys_status"}],
            ]
        }
        await send_message(
            session,
            chat_id,
            (
                f"✅ <b>Цена события обновлена!</b>\n\n"
                f"• Событие: <b>{html.escape(ev_title)}</b>\n"
                f"• Новая цена: <b>{html.escape(new_label)}</b>\n"
                f"• Предоплата 50%: <b>{_fmt_rub(prepay_amt)} ₽</b>\n\n"
                f"Кэш сброшен — изменения уже активны в помощнике и Mini App."
            ),
            reply_markup=done_kb,
            message_thread_id=thread_id,
        )
        return True

    if mode == "qe_set_komoot":
        new_url = _validate_quick_edit_komoot_url(text)
        if not new_url:
            PENDING_INPUT[user_id] = pending
            await send_message(
                session,
                chat_id,
                "⚠️ Некорректная ссылка. URL должен начинаться с <code>https://</code> и не содержать пробелов. Попробуй снова:",
                reply_markup=cancel_kb,
                message_thread_id=thread_id,
            )
            return True

        tid = str(pending.get("track_id") or "")
        track_title = str(pending.get("track_title") or tid)
        gpx_path = str(pending.get("gpx_path") or "")

        ok, _saved, err = await sb_upsert_track_override(
            session=session,
            track_id=tid,
            komoot_url=new_url,
            gpx_path=gpx_path,
            title=track_title,
        )
        if not ok:
            PENDING_INPUT[user_id] = pending
            await send_message(
                session,
                chat_id,
                f"⚠️ Не удалось сохранить ссылку в Supabase: <code>{html.escape(err)}</code>",
                reply_markup=cancel_kb,
                message_thread_id=thread_id,
            )
            return True

        done_kb = {
            "inline_keyboard": [
                [
                    {"text": "🗺 Изменить другой трек", "callback_data": "qe_tracks"},
                    {"text": "⚙️ Быстрые правки", "callback_data": "qe_home"},
                ],
                [{"text": "⬅️ Назад в панель", "callback_data": "sys_status"}],
            ]
        }
        await send_message(
            session,
            chat_id,
            (
                f"✅ <b>Ссылка Komoot обновлена!</b>\n\n"
                f"• Трек: <b>{html.escape(track_title)}</b> (<code>{html.escape(tid)}</code>)\n"
                f"• Новая ссылка:\n<code>{html.escape(new_url)}</code>\n\n"
                f"Кэш сброшен — Mini App подхватит обновлённую ссылку автоматически."
            ),
            reply_markup=done_kb,
            message_thread_id=thread_id,
        )
        return True

    return False


# ==================== КЛУБНЫЙ ОПЫТ (XP), УРОВНИ И АЧИВКИ ABHAZ BAND ====================
CLUB_LEVELS: List[Dict[str, Any]] = [
    {"level": 1, "name": "Гость", "min_xp": 0, "cashback_pct": 0},
    {"level": 2, "name": "Свой в пачке", "min_xp": 300, "cashback_pct": 3},
    {"level": 3, "name": "Райдер Банды", "min_xp": 1500, "cashback_pct": 5},
    {"level": 4, "name": "Горный Король", "min_xp": 4500, "cashback_pct": 7},
    {"level": 5, "name": "Легенда Abhaz Band", "min_xp": 10000, "cashback_pct": 10},
]

ACHIEVEMENT_BRANCHES: List[Dict[str, Any]] = [
    {
        "id": "camps",
        "icon": "🏕",
        "title": "Кемпы",
        "unit": "count",
        "base_xp_per_action": 1500,
        "stages": [
            {"stage": 1, "title": "Первый опыт", "target": 1, "xp_reward": 150},
            {"stage": 2, "title": "Любовь к Бэнду", "target": 2, "xp_reward": 250},
            {"stage": 3, "title": "Как домой", "target": 3, "xp_reward": 400},
            {"stage": 4, "title": "Почти прописка", "target": 5, "xp_reward": 600},
            {"stage": 5, "title": "👑 Живёт в Бэнде", "target": 7, "xp_reward": 1000},
        ],
    },
    {
        "id": "weekends",
        "icon": "🚴",
        "title": "Выходные",
        "unit": "count",
        "base_xp_per_action": 400,
        "stages": [
            {"stage": 1, "title": "Первая пачка", "target": 1, "xp_reward": 100},
            {"stage": 2, "title": "Любитель Weekend'ов", "target": 3, "xp_reward": 150},
            {"stage": 3, "title": "Фанат Weekend'ов", "target": 7, "xp_reward": 300},
            {"stage": 4, "title": "Райдлидер Бэнда", "target": 15, "xp_reward": 500},
            {"stage": 5, "title": "👑 Король выходных", "target": 25, "xp_reward": 800},
        ],
    },
    {
        "id": "races",
        "icon": "⛰",
        "title": "Гонки и фестивали",
        "unit": "count",
        "base_xp_per_action": 500,
        "stages": [
            {"stage": 1, "title": "Первый старт", "target": 1, "xp_reward": 100},
            {"stage": 2, "title": "Любитель гор", "target": 2, "xp_reward": 200},
            {"stage": 3, "title": "Фанат соревнований", "target": 4, "xp_reward": 350},
            {"stage": 4, "title": "Горный восходитель", "target": 6, "xp_reward": 500},
            {"stage": 5, "title": "👑 Король набора", "target": 10, "xp_reward": 900},
        ],
    },
    {
        "id": "gear",
        "icon": "🔧",
        "title": "Байки и железо",
        "unit": "rub",
        "base_xp_per_100_rub": 1,
        "stages": [
            {"stage": 1, "title": "Первое улучшение", "target": 1, "xp_reward": 100},
            {"stage": 2, "title": "Любитель апгрейда", "target": 25000, "xp_reward": 200},
            {"stage": 3, "title": "Фанат апгрейда", "target": 100000, "xp_reward": 350},
            {"stage": 4, "title": "Нет предела совершенству", "target": 250000, "xp_reward": 600},
            {"stage": 5, "title": "👑 Совершенство", "target": 500000, "xp_reward": 1000},
        ],
    },
    {
        "id": "merch",
        "icon": "👕",
        "title": "Мерч и экип",
        "unit": "count",
        "base_xp_per_action": 100,
        "stages": [
            {"stage": 1, "title": "В цветах Бэнда", "target": 1, "xp_reward": 100},
            {"stage": 2, "title": "На стиле", "target": 3, "xp_reward": 150},
            {"stage": 3, "title": "Укомплектован", "target": 5, "xp_reward": 300},
            {"stage": 4, "title": "Икона стиля", "target": 8, "xp_reward": 500},
            {"stage": 5, "title": "👑 Амбассадор стиля", "target": 12, "xp_reward": 800},
        ],
    },
    {
        "id": "community",
        "icon": "🤝",
        "title": "Комьюнити",
        "unit": "count",
        "base_xp_per_action": 150,
        "stages": [
            {"stage": 1, "title": "Привёл друга", "target": 1, "xp_reward": 100},
            {"stage": 2, "title": "Душа компании", "target": 3, "xp_reward": 200},
            {"stage": 3, "title": "Амбассадор", "target": 5, "xp_reward": 350},
            {"stage": 4, "title": "Магнит Бэнда", "target": 10, "xp_reward": 600},
            {"stage": 5, "title": "👑 Лицо Бэнда", "target": 15, "xp_reward": 1000},
        ],
    },
]

ACHIEVEMENT_BRANCHES_BY_ID: Dict[str, Dict[str, Any]] = {b["id"]: b for b in ACHIEVEMENT_BRANCHES}
PENDING_XP_AWARD: Dict[int, Dict[str, Any]] = {}


def compute_club_level(total_xp: int) -> Dict[str, Any]:
    """Определяет текущий уровень, следующий уровень, остаток XP и процент прогресса."""
    xp = max(0, int(total_xp or 0))
    cur = CLUB_LEVELS[0]
    nxt: Optional[Dict[str, Any]] = None

    for idx, lvl in enumerate(CLUB_LEVELS):
        if xp >= int(lvl["min_xp"]):
            cur = lvl
            nxt = CLUB_LEVELS[idx + 1] if (idx + 1) < len(CLUB_LEVELS) else None
        else:
            break

    if nxt is None:
        xp_to_next = 0
        progress_pct = 100
    else:
        xp_to_next = max(0, int(nxt["min_xp"]) - xp)
        span = max(1, int(nxt["min_xp"]) - int(cur["min_xp"]))
        progress_pct = max(0, min(100, int(round(((xp - int(cur["min_xp"])) / span) * 100))))

    return {
        "total_xp": xp,
        "current_level": dict(cur),
        "next_level": dict(nxt) if nxt else None,
        "xp_to_next": xp_to_next,
        "progress_pct": progress_pct,
    }


def _normalize_gamification_row(raw_row: Optional[dict], telegram_id: int = 0) -> Dict[str, Any]:
    row = raw_row if isinstance(raw_row, dict) else {}
    total_xp = max(0, int(row.get("total_xp") or 0))

    raw_bp = row.get("branch_progress")
    if isinstance(raw_bp, str):
        try:
            raw_bp = json.loads(raw_bp)
        except Exception:
            raw_bp = {}
    branch_progress: Dict[str, int] = {}
    if isinstance(raw_bp, dict):
        for k, v in raw_bp.items():
            try:
                branch_progress[str(k)] = max(0, int(float(v or 0)))
            except (TypeError, ValueError):
                pass

    raw_us = row.get("unlocked_stages")
    if isinstance(raw_us, str):
        try:
            raw_us = json.loads(raw_us)
        except Exception:
            raw_us = {}
    unlocked_stages: Dict[str, List[int]] = {}
    if isinstance(raw_us, dict):
        for k, v in raw_us.items():
            if isinstance(v, list):
                cleaned_stages = sorted({int(x) for x in v if str(x).isdigit()})
                unlocked_stages[str(k)] = cleaned_stages

    raw_sb = row.get("special_badges")
    if isinstance(raw_sb, str):
        try:
            raw_sb = json.loads(raw_sb)
        except Exception:
            raw_sb = []
    special_badges = list(raw_sb) if isinstance(raw_sb, list) else []

    return {
        "telegram_id": int(row.get("telegram_id") or telegram_id or 0),
        "total_xp": total_xp,
        "branch_progress": branch_progress,
        "unlocked_stages": unlocked_stages,
        "special_badges": special_badges,
    }


def build_gamification_payload(raw_row: Optional[dict], telegram_id: int = 0) -> Dict[str, Any]:
    """Формирует нормализованный блок gamification для GET /api/cabinet и помощника."""
    norm = _normalize_gamification_row(raw_row, telegram_id=telegram_id)
    lvl_info = compute_club_level(norm["total_xp"])
    return {
        "telegram_id": norm["telegram_id"],
        "total_xp": norm["total_xp"],
        "current_level": lvl_info["current_level"],
        "next_level": lvl_info["next_level"],
        "xp_to_next": lvl_info["xp_to_next"],
        "progress_pct": lvl_info["progress_pct"],
        "branch_progress": norm["branch_progress"],
        "unlocked_stages": norm["unlocked_stages"],
        "special_badges": norm["special_badges"],
    }


def calculate_xp_award(
    state: Optional[dict],
    branch_id: str,
    delta_value: int,
) -> Dict[str, Any]:
    """
    Чистый расчёт начисления XP и автоматического открытия ступеней ачивок:
    - Не допускает повторной выдачи уже открытой ступени.
    - Поддерживает переход сразу через несколько ступеней за одно действие.
    - XP только растёт (никогда не сгорает и не уменьшается).
    """
    branch = ACHIEVEMENT_BRANCHES_BY_ID.get(str(branch_id or "").strip())
    if not branch:
        raise ValueError(f"Unknown achievement branch: {branch_id}")

    delta = int(delta_value)
    if delta <= 0:
        raise ValueError("delta_value must be positive")

    norm = _normalize_gamification_row(state)
    bid = branch["id"]
    prev_total_xp = norm["total_xp"]
    prev_level_info = compute_club_level(prev_total_xp)

    branch_progress = dict(norm["branch_progress"])
    unlocked_stages = {k: list(v) for k, v in norm["unlocked_stages"].items()}
    special_badges = list(norm["special_badges"])

    prev_progress = int(branch_progress.get(bid) or 0)
    new_progress = prev_progress + delta
    branch_progress[bid] = new_progress

    if branch["unit"] == "rub":
        base_xp = delta // 100
    else:
        base_xp = delta * int(branch.get("base_xp_per_action") or 0)

    already_unlocked = set(unlocked_stages.get(bid) or [])
    newly_unlocked: List[Dict[str, Any]] = []
    stage_bonus_xp = 0

    for st in branch["stages"]:
        st_num = int(st["stage"])
        if st_num in already_unlocked:
            continue
        if new_progress >= int(st["target"]):
            already_unlocked.add(st_num)
            newly_unlocked.append(dict(st))
            stage_bonus_xp += int(st["xp_reward"])

    unlocked_stages[bid] = sorted(already_unlocked)
    total_xp_awarded = base_xp + stage_bonus_xp
    new_total_xp = prev_total_xp + total_xp_awarded
    new_level_info = compute_club_level(new_total_xp)

    # Следующая неоткрытая ступень ветки (для текста и UI)
    next_stage = next((dict(st) for st in branch["stages"] if int(st["stage"]) not in already_unlocked), None)

    new_state = {
        "telegram_id": norm["telegram_id"],
        "total_xp": new_total_xp,
        "branch_progress": branch_progress,
        "unlocked_stages": unlocked_stages,
        "special_badges": special_badges,
    }

    return {
        "branch_id": bid,
        "branch_icon": branch["icon"],
        "branch_title": branch["title"],
        "branch_unit": branch["unit"],
        "delta_value": delta,
        "prev_progress": prev_progress,
        "new_progress": new_progress,
        "base_xp": base_xp,
        "stage_bonus_xp": stage_bonus_xp,
        "total_xp_awarded": total_xp_awarded,
        "newly_unlocked_stages": newly_unlocked,
        "next_stage": next_stage,
        "prev_total_xp": prev_total_xp,
        "new_total_xp": new_total_xp,
        "prev_level": prev_level_info["current_level"],
        "new_level": new_level_info["current_level"],
        "next_level": new_level_info["next_level"],
        "xp_to_next": new_level_info["xp_to_next"],
        "leveled_up": int(new_level_info["current_level"]["level"]) > int(prev_level_info["current_level"]["level"]),
        "new_state": new_state,
    }


def parse_xp_value_and_reason(branch_id: str, raw_text: str) -> Tuple[Optional[int], str]:
    """
    Парсит ввод админа:
    - Для 'gear': обязательна сумма покупки в ₽ и опциональный комментарий (например, '7000 Стол под ноутбук').
    - Для остальных веток: число и комментарий ('2 Новогодний кемп') или только комментарий (по умолчанию 1).
    """
    text = str(raw_text or "").strip()
    if not text:
        return None, ""
    branch = ACHIEVEMENT_BRANCHES_BY_ID.get(str(branch_id or "").strip())
    if not branch:
        return None, ""

    if branch["unit"] == "rub":
        m = re.match(r"^(\d[\d\s\u00a0]*)(?:\s*[₽рР]\.?)?(?:\s+(.*))?$", text)
        if not m:
            return None, ""
        digits = re.sub(r"\D+", "", m.group(1))
        if not digits:
            return None, ""
        amount = int(digits)
        if amount < 1 or amount > 50_000_000:
            return None, ""
        reason = (m.group(2) or "").strip()[:200]
        return amount, reason

    m = re.match(r"^(\d+)(?:\s+(.*))?$", text)
    if m:
        count = int(m.group(1))
        if count < 1 or count > 1000:
            return None, ""
        reason = (m.group(2) or "").strip()[:200]
        return count, reason

    # Для не-денежных веток, если админ прислал только комментарий — считаем количество = 1
    return 1, text[:200]


async def sb_get_user_gamification(
    session: ClientSession,
    telegram_id: int,
) -> Optional[dict]:
    """Безопасно читает запись user_gamification из Supabase; при отсутствии таблицы возвращает None."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return None
    url = f"{SUPABASE_URL}/rest/v1/user_gamification?telegram_id=eq.{int(telegram_id)}&select=*&limit=1"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=10) as resp:
            if resp.status == 200:
                rows = await resp.json()
                if isinstance(rows, list) and rows:
                    return rows[0]
                return None
            txt = await resp.text()
            txt_low = txt.lower()
            if resp.status in (400, 404) and (
                "42p01" in txt_low
                or "pgrst205" in txt_low
                or "does not exist" in txt_low
                or "could not find the table" in txt_low
            ):
                return None
            logging.warning(f"sb_get_user_gamification HTTP {resp.status}: {txt[:200]}")
    except Exception as exc:
        logging.warning(f"sb_get_user_gamification error: {exc}")
    return None


async def sb_upsert_user_gamification(
    session: ClientSession,
    telegram_id: int,
    total_xp: int,
    branch_progress: Dict[str, Any],
    unlocked_stages: Dict[str, List[int]],
    special_badges: Optional[List[Any]] = None,
) -> Tuple[bool, Optional[dict], str]:
    """Сохраняет прогресс геймификации участника в Supabase user_gamification."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False, None, "Не заданы SUPABASE_URL или SUPABASE_SERVICE_KEY на Render."
    payload = {
        "telegram_id": int(telegram_id),
        "total_xp": max(0, int(total_xp)),
        "branch_progress": branch_progress or {},
        "unlocked_stages": unlocked_stages or {},
        "special_badges": special_badges if isinstance(special_badges, list) else [],
        "updated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    url = f"{SUPABASE_URL}/rest/v1/user_gamification?on_conflict=telegram_id"
    try:
        async with session.post(url, headers=_sb_headers(), json=payload, timeout=15) as resp:
            if resp.status in (200, 201):
                data = await resp.json()
                saved = data[0] if isinstance(data, list) and data else payload
                return True, saved, "OK"
            txt = await resp.text()
            txt_low = txt.lower()
            if resp.status in (400, 404) and ("42p01" in txt_low or "pgrst205" in txt_low or "does not exist" in txt_low):
                return False, None, "Таблица user_gamification ещё не создана в Supabase (примени sql/gamification_migration.sql)."
            return False, None, f"Supabase {resp.status}: {txt[:200]}"
    except Exception as exc:
        logging.warning(f"sb_upsert_user_gamification error: {exc}")
        return False, None, str(exc)


async def sb_insert_user_xp_log(
    session: ClientSession,
    telegram_id: int,
    branch: str,
    delta_value: int,
    xp_awarded: int,
    reason: str = "",
) -> bool:
    """Пишет запись о начислении XP в журнал user_xp_log."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        return False
    payload = {
        "telegram_id": int(telegram_id),
        "branch": str(branch or ""),
        "delta_value": int(delta_value),
        "xp_awarded": int(xp_awarded),
        "reason": str(reason or "").strip()[:240],
    }
    url = f"{SUPABASE_URL}/rest/v1/user_xp_log"
    try:
        headers = dict(_sb_headers())
        headers["Prefer"] = "return=representation"
        async with session.post(url, headers=headers, json=payload, timeout=15) as resp:
            if resp.status in (200, 201):
                return True
            txt = await resp.text()
            logging.warning(f"sb_insert_user_xp_log HTTP {resp.status}: {txt[:200]}")
    except Exception as exc:
        logging.warning(f"sb_insert_user_xp_log error: {exc}")
    return False


async def award_user_xp(
    session: ClientSession,
    telegram_id: int,
    branch_id: str,
    delta_value: int,
    reason: str = "",
) -> Tuple[bool, Dict[str, Any], str]:
    """Полный цикл начисления XP: читает состояние, рассчитывает ачивки, сохраняет в user_gamification и user_xp_log."""
    current = await sb_get_user_gamification(session, int(telegram_id))
    calc = calculate_xp_award(current, branch_id, delta_value)
    ns = calc["new_state"]

    ok, _saved, err = await sb_upsert_user_gamification(
        session=session,
        telegram_id=int(telegram_id),
        total_xp=ns["total_xp"],
        branch_progress=ns["branch_progress"],
        unlocked_stages=ns["unlocked_stages"],
        special_badges=ns["special_badges"],
    )
    if not ok:
        return False, calc, err

    await sb_insert_user_xp_log(
        session=session,
        telegram_id=int(telegram_id),
        branch=branch_id,
        delta_value=delta_value,
        xp_awarded=calc["total_xp_awarded"],
        reason=reason,
    )
    # Безопасная синхронизация club_xp в subscribers (не критично, если колонка отсутствует)
    try:
        await sb_update_subscriber(session, int(telegram_id), {"club_xp": int(ns["total_xp"])})
    except Exception:
        pass
    return True, calc, "OK"


def build_xp_congrats_message(award_res: Dict[str, Any], reason: str = "") -> str:
    """Формирует поздравительное сообщение участнику в Telegram после начисления XP и открытия ачивок."""
    lines = [
        f"🏆 <b>Тебе начислен клубный опыт Abhaz Band: +{_fmt_rub(award_res['total_xp_awarded'])} XP!</b>",
        "",
        f"• Ветка: {award_res['branch_icon']} <b>{html.escape(award_res['branch_title'])}</b>",
    ]
    if reason:
        lines.append(f"• За что: <i>{html.escape(reason)}</i>")
    lines.append(f"• Базовый опыт: <b>+{_fmt_rub(award_res['base_xp'])} XP</b>")

    newly = award_res.get("newly_unlocked_stages") or []
    if newly:
        lines.append("\n🎉 <b>Открыты новые ачивки:</b>")
        for st in newly:
            lines.append(f"• ⭐️ <b>{html.escape(st['title'])}</b> (+{_fmt_rub(st['xp_reward'])} XP)")

    new_lvl = award_res["new_level"]
    next_lvl = award_res.get("next_level")
    if award_res.get("leveled_up"):
        lines.append(
            f"\n🚀 <b>Новый уровень!</b> Теперь ты — <b>{html.escape(new_lvl['name'])}</b> "
            f"(кэшбэк {new_lvl['cashback_pct']}%)"
        )
    else:
        lines.append(
            f"\n⚡ Текущий опыт: <b>{_fmt_rub(award_res['new_total_xp'])} XP</b> "
            f"(уровень: <b>{html.escape(new_lvl['name'])} • {new_lvl['cashback_pct']}%</b>)"
        )

    if next_lvl:
        lines.append(
            f"📈 До уровня <b>«{html.escape(next_lvl['name'])}»</b> осталось: "
            f"<b>{_fmt_rub(award_res['xp_to_next'])} XP</b>"
        )
    else:
        lines.append("👑 Ты достиг максимального уровня <b>Легенда Abhaz Band</b>!")

    lines.append("\n<i>Клубный опыт никогда не сгорает. Посмотреть все ачивки можно в Личном кабинете Mini App.</i>")
    return "\n".join(lines)


async def _show_xp_branch_picker(
    session: ClientSession,
    chat_id: int,
    target_uid: int,
    msg_id: Optional[int] = None,
    thread_id: Optional[int] = None,
) -> None:
    sub = await sb_get_subscriber(session, target_uid)
    gam = build_gamification_payload(await sb_get_user_gamification(session, target_uid), telegram_id=target_uid)
    name_disp = _clean_display_name((sub or {}).get("first_name")) or f"ID {target_uid}"
    uname = str((sub or {}).get("username") or "").strip().lstrip("@")
    who = f"<b>{html.escape(name_disp)}</b>" + (f" (@{html.escape(uname)})" if uname else "")
    cur_lvl = gam["current_level"]

    rows: List[List[Dict[str, Any]]] = []
    for b in ACHIEVEMENT_BRANCHES:
        rows.append([{
            "text": f"{b['icon']} {b['title']}",
            "callback_data": f"xp_branch:{target_uid}:{b['id']}",
        }])
    rows.append([
        {"text": "⬅️ Другой участник", "callback_data": "xp_home"},
        {"text": "❌ Отмена", "callback_data": "xp_cancel"},
    ])
    text = (
        f"🏆 <b>Начисление XP — Шаг 2 из 3</b>\n\n"
        f"• Участник: {who} (ID: <code>{target_uid}</code>)\n"
        f"• Текущий опыт: <b>{_fmt_rub(gam['total_xp'])} XP</b> ({html.escape(cur_lvl['name'])} • {cur_lvl['cashback_pct']}%)\n\n"
        f"Выбери ветку ачивок:"
    )
    kb = {"inline_keyboard": rows}
    if msg_id:
        await edit_message(session, chat_id, msg_id, text, kb)
    else:
        await send_message(session, chat_id, text, reply_markup=kb, message_thread_id=thread_id)


async def _show_xp_award_preview(
    session: ClientSession,
    chat_id: int,
    admin_uid: int,
    target_uid: int,
    branch_id: str,
    delta_value: int,
    reason: str,
    msg_id: Optional[int] = None,
    thread_id: Optional[int] = None,
) -> None:
    sub = await sb_get_subscriber(session, target_uid)
    current_gam = await sb_get_user_gamification(session, target_uid)
    calc = calculate_xp_award(current_gam, branch_id, delta_value)

    name_disp = _clean_display_name((sub or {}).get("first_name")) or f"ID {target_uid}"
    uname = str((sub or {}).get("username") or "").strip().lstrip("@")
    who = f"<b>{html.escape(name_disp)}</b>" + (f" (@{html.escape(uname)})" if uname else "")

    PENDING_XP_AWARD[admin_uid] = {
        "target_uid": int(target_uid),
        "target_who": who,
        "branch_id": branch_id,
        "delta_value": int(delta_value),
        "reason": reason,
    }

    delta_disp = f"{_fmt_rub(delta_value)} ₽" if calc["branch_unit"] == "rub" else f"+{delta_value}"
    prog_disp = (
        f"{_fmt_rub(calc['prev_progress'])} → {_fmt_rub(calc['new_progress'])} ₽"
        if calc["branch_unit"] == "rub"
        else f"{calc['prev_progress']} → {calc['new_progress']}"
    )

    lines = [
        "📋 <b>Начисление XP — Подтверждение (Шаг 3 из 3)</b>",
        "",
        f"• Участник: {who} (ID: <code>{target_uid}</code>)",
        f"• Ветка: {calc['branch_icon']} <b>{html.escape(calc['branch_title'])}</b>",
        f"• Действие: <b>{delta_disp}</b>" + (f" — <i>{html.escape(reason)}</i>" if reason else ""),
        f"• Прогресс ветки: <b>{prog_disp}</b>",
        f"• Базовые XP: <b>+{_fmt_rub(calc['base_xp'])} XP</b>",
    ]
    if calc["newly_unlocked_stages"]:
        lines.append("• 🎉 Новые ступени:")
        for st in calc["newly_unlocked_stages"]:
            lines.append(f"  ⭐️ {html.escape(st['title'])} (+{_fmt_rub(st['xp_reward'])} XP)")
    else:
        lines.append("• Новые ступени: пока нет")

    lines.append(
        f"\n⚡️ <b>Итого к начислению: +{_fmt_rub(calc['total_xp_awarded'])} XP</b>\n"
        f"• Станет XP: <b>{_fmt_rub(calc['new_total_xp'])} XP</b> "
        f"(уровень: <b>{html.escape(calc['new_level']['name'])} • {calc['new_level']['cashback_pct']}%</b>)"
    )

    kb = {
        "inline_keyboard": [
            [{"text": f"✅ Подтвердить (+{_fmt_rub(calc['total_xp_awarded'])} XP)", "callback_data": "xp_confirm"}],
            [
                {"text": "🔄 Ввести заново", "callback_data": f"xp_branch:{target_uid}:{branch_id}"},
                {"text": "❌ Отмена", "callback_data": "xp_cancel"},
            ],
        ]
    }
    text = "\n".join(lines)
    if msg_id:
        await edit_message(session, chat_id, msg_id, text, kb)
    else:
        await send_message(session, chat_id, text, reply_markup=kb, message_thread_id=thread_id)


async def handle_xp_admin_callback(
    session: ClientSession,
    chat_id: int,
    msg_id: int,
    cb_id: str,
    user_id: int,
    data: str,
) -> bool:
    """Обработчик админ-раздела `/panel` → «🏆 Начислить XP»."""
    if int(user_id) != int(ADMIN_ID):
        return False

    if data == "xp_home":
        PENDING_XP_AWARD.pop(user_id, None)
        PENDING_INPUT[user_id] = {"mode": "xp_pick_user"}
        summary = await aggregator.sb_get_riders_summary(session)
        recent = (summary or {}).get("recent_riders") or []
        rows: List[List[Dict[str, Any]]] = []
        for r in recent[:8]:
            uid = int(r["user_id"])
            name_part = _clean_display_name(r.get("first_name")) or (f"@{r['username']}" if r.get("username") else f"ID {uid}")
            rows.append([{"text": f"👤 {name_part[:28]} ({uid})", "callback_data": f"xp_user:{uid}"}])
        rows.append([
            {"text": "❌ Отмена", "callback_data": "xp_cancel"},
            {"text": "⬅️ Назад в панель", "callback_data": "sys_status"},
        ])
        await edit_message(
            session,
            chat_id,
            msg_id,
            (
                "🏆 <b>Начисление клубного опыта (XP) — Шаг 1 из 3</b>\n\n"
                "Отправь в чат <code>@username</code>, имя или <code>telegram_id</code> участника "
                "— либо выбери из последних активных райдеров ниже:"
            ),
            {"inline_keyboard": rows},
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return True

    if data.startswith("xp_user:"):
        uid_s = data.split(":", 1)[1].strip()
        if not uid_s.isdigit():
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Некорректный ID", "show_alert": True})
            return True
        cur_p = PENDING_INPUT.get(user_id)
        if isinstance(cur_p, dict) and str(cur_p.get("mode") or "").startswith("xp_"):
            PENDING_INPUT.pop(user_id, None)
        await _show_xp_branch_picker(session, chat_id, int(uid_s), msg_id=msg_id)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return True

    if data.startswith("xp_branch:"):
        parts = data.split(":", 2)
        if len(parts) != 3 or not parts[1].isdigit() or parts[2] not in ACHIEVEMENT_BRANCHES_BY_ID:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Некорректная ветка", "show_alert": True})
            return True
        target_uid = int(parts[1])
        bid = parts[2]
        branch = ACHIEVEMENT_BRANCHES_BY_ID[bid]
        PENDING_INPUT[user_id] = {
            "mode": "xp_enter_value",
            "target_uid": target_uid,
            "branch_id": bid,
        }
        if branch["unit"] == "rub":
            prompt_hint = (
                "Отправь сумму покупки в ₽ и комментарий через пробел.\n"
                "Пример: <code>7000 Стол под ноутбук для станка</code>\n"
                "<i>Базовое начисление: 1 XP за каждые 100 ₽ + автоматические ачивки.</i>"
            )
            kb = {
                "inline_keyboard": [
                    [{"text": "⬅️ Другая ветка", "callback_data": f"xp_user:{target_uid}"}],
                    [{"text": "❌ Отмена", "callback_data": "xp_cancel"}],
                ]
            }
        else:
            base_xp = int(branch.get("base_xp_per_action") or 0)
            prompt_hint = (
                f"Отправь количество (по умолчанию <code>1</code>) и комментарий.\n"
                f"Пример: <code>1 Новогодний кемп 2027</code> (или просто комментарий — засчитается 1).\n"
                f"<i>Базовое начисление: +{_fmt_rub(base_xp)} XP за действие + автоматические ачивки.</i>"
            )
            kb = {
                "inline_keyboard": [
                    [{"text": f"⚡ +1 без комментария (+{_fmt_rub(base_xp)} XP)", "callback_data": f"xp_quick_one:{target_uid}:{bid}"}],
                    [{"text": "⬅️ Другая ветка", "callback_data": f"xp_user:{target_uid}"}],
                    [{"text": "❌ Отмена", "callback_data": "xp_cancel"}],
                ]
            }
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"🏆 <b>Ветка: {branch['icon']} {html.escape(branch['title'])}</b>\nУчастник: <code>{target_uid}</code>\n\n{prompt_hint}",
            kb,
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return True

    if data.startswith("xp_quick_one:"):
        parts = data.split(":", 2)
        if len(parts) != 3 or not parts[1].isdigit() or parts[2] not in ACHIEVEMENT_BRANCHES_BY_ID:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Некорректные данные", "show_alert": True})
            return True
        PENDING_INPUT.pop(user_id, None)
        await _show_xp_award_preview(session, chat_id, user_id, int(parts[1]), parts[2], 1, "", msg_id=msg_id)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return True

    if data == "xp_confirm":
        draft = PENDING_XP_AWARD.pop(user_id, None)
        if not draft:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Черновик начисления не найден", "show_alert": True})
            return True
        target_uid = int(draft["target_uid"])
        bid = str(draft["branch_id"])
        delta_val = int(draft["delta_value"])
        reason = str(draft.get("reason") or "")

        ok, calc, err = await award_user_xp(session, target_uid, bid, delta_val, reason=reason)
        if not ok:
            await edit_message(
                session,
                chat_id,
                msg_id,
                f"⚠️ Не удалось сохранить XP в Supabase: <code>{html.escape(err)}</code>",
                {"inline_keyboard": [[{"text": "⬅️ Назад в панель", "callback_data": "sys_status"}]]},
            )
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Ошибка сохранения", "show_alert": True})
            return True

        # Автоматическое поздравительное сообщение участнику в Telegram
        user_notified = False
        try:
            congrats = build_xp_congrats_message(calc, reason=reason)
            notify_res = await send_message(
                session,
                target_uid,
                congrats,
                reply_markup={
                    "inline_keyboard": [
                        [{"text": "🏆 Открыть ачивки в Mini App", "web_app": {"url": f"{MINIAPP_URL}/?tab=my-camp"}}],
                    ]
                },
            )
            user_notified = bool(notify_res.get("ok"))
        except Exception as exc:
            logging.warning(f"Не удалось отправить поздравление с XP участнику {target_uid}: {exc}")

        notify_line = "✉️ Участник получил поздравление в Telegram." if user_notified else "⚠️ Не удалось доставить уведомление участнику (возможно, не запускал помощник)."
        done_kb = {
            "inline_keyboard": [
                [
                    {"text": "🏆 Начислить ещё", "callback_data": "xp_home"},
                    {"text": "⬅️ Назад в панель", "callback_data": "sys_status"},
                ]
            ]
        }
        await edit_message(
            session,
            chat_id,
            msg_id,
            (
                f"✅ <b>Опыт начислен!</b>\n\n"
                f"• Участник: {draft.get('target_who') or target_uid}\n"
                f"• Ветка: {calc['branch_icon']} <b>{html.escape(calc['branch_title'])}</b>\n"
                f"• Начислено: <b>+{_fmt_rub(calc['total_xp_awarded'])} XP</b> (итого: <b>{_fmt_rub(calc['new_total_xp'])} XP</b>)\n"
                f"• Уровень: <b>{html.escape(calc['new_level']['name'])} • {calc['new_level']['cashback_pct']}%</b>\n"
                f"• {notify_line}"
            ),
            done_kb,
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": f"+{calc['total_xp_awarded']} XP начислено!"})
        return True

    if data == "xp_cancel":
        PENDING_XP_AWARD.pop(user_id, None)
        cur_p = PENDING_INPUT.get(user_id)
        if isinstance(cur_p, dict) and str(cur_p.get("mode") or "").startswith("xp_"):
            PENDING_INPUT.pop(user_id, None)
        await edit_message(
            session,
            chat_id,
            msg_id,
            "❌ Начисление XP отменено.",
            {"inline_keyboard": [[{"text": "⬅️ Назад в панель", "callback_data": "sys_status"}]]},
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Отменено"})
        return True

    return False


async def handle_xp_admin_text_input(
    session: ClientSession,
    chat_id: int,
    user_id: int,
    text: str,
    pending: Dict[str, Any],
    thread_id: Optional[int] = None,
) -> bool:
    """Обрабатывает текстовый ввод админа в сценарии `/panel` → «🏆 Начислить XP»."""
    mode = str((pending or {}).get("mode") or "")
    cancel_kb = {"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": "xp_cancel"}]]}

    if mode == "xp_pick_user":
        q = str(text or "").strip()
        found = await aggregator.sb_search_riders(session, q, limit=8)
        if not found:
            if q.isdigit():
                await _show_xp_branch_picker(session, chat_id, int(q), thread_id=thread_id)
                return True
            PENDING_INPUT[user_id] = pending
            await send_message(
                session,
                chat_id,
                "⚠️ Участник не найден. Попробуй другой <code>@username</code>, имя или <code>telegram_id</code>:",
                reply_markup=cancel_kb,
                message_thread_id=thread_id,
            )
            return True

        if len(found) == 1:
            await _show_xp_branch_picker(session, chat_id, int(found[0]["user_id"]), thread_id=thread_id)
            return True

        rows = []
        for r in found:
            uid = int(r["user_id"])
            name_part = _clean_display_name(r.get("first_name")) or (f"@{r['username']}" if r.get("username") else f"ID {uid}")
            rows.append([{"text": f"👤 {name_part[:28]} ({uid})", "callback_data": f"xp_user:{uid}"}])
        rows.append([{"text": "❌ Отмена", "callback_data": "xp_cancel"}])
        await send_message(
            session,
            chat_id,
            f"🔍 Найдено участников: <b>{len(found)}</b>. Выбери нужного:",
            reply_markup={"inline_keyboard": rows},
            message_thread_id=thread_id,
        )
        return True

    if mode == "xp_enter_value":
        target_uid = int(pending.get("target_uid") or 0)
        bid = str(pending.get("branch_id") or "")
        delta_val, reason = parse_xp_value_and_reason(bid, text)
        if delta_val is None:
            PENDING_INPUT[user_id] = pending
            branch = ACHIEVEMENT_BRANCHES_BY_ID.get(bid, {})
            hint = (
                "Введи сумму покупки в ₽ (например, <code>7000 Стол под ноутбук</code>):"
                if branch.get("unit") == "rub"
                else "Введи положительное количество и комментарий (например, <code>1 Новогодний кемп</code>):"
            )
            await send_message(
                session,
                chat_id,
                f"⚠️ Не смог распознать значение. {hint}",
                reply_markup=cancel_kb,
                message_thread_id=thread_id,
            )
            return True

        await _show_xp_award_preview(
            session=session,
            chat_id=chat_id,
            admin_uid=user_id,
            target_uid=target_uid,
            branch_id=bid,
            delta_value=delta_val,
            reason=reason,
            thread_id=thread_id,
        )
        return True

    return False


async def digest_scheduler_loop():
    """Фоновый цикл доставки дайджестов по сетке дней недели и выбранному часу МСК + автоочистка архива."""
    await asyncio.sleep(15)
    last_cleanup_day = None
    while True:
        try:
            now_msk = datetime.datetime.now(MSK_TZ)
            today_wd = now_msk.weekday()
            async with ClientSession() as session:
                for topic, _, _ in DIGEST_TOPICS:
                    if topic == "tech":
                        for t_prof, prof_days in TECH_PROFILE_WEEKDAYS.items():
                            if today_wd not in prof_days:
                                continue
                            latest = await sb_get_latest_digest(session, "tech", region=t_prof)
                            if not latest:
                                continue
                            sent, blocked = await deliver_digest_batch(
                                session,
                                "tech",
                                latest,
                                max_hour=now_msk.hour,
                                instant_only=False,
                            )
                            if sent or blocked:
                                logging.info(
                                    f"📰 Дайджест (tech/{t_prof} #{latest['id']}, sched): "
                                    f"доставлено={sent}, заблокировали={blocked}"
                                )
                        continue
                    is_scheduled_day = today_wd in DIGEST_WEEKDAYS.get(topic, set())
                    instant_fallback = (topic == "deals" and not is_scheduled_day and 9 <= now_msk.hour < 22)
                    if not is_scheduled_day and not instant_fallback:
                        continue
                    regions_to_check = ["all"] + ([r for r, _ in DIGEST_REGIONS] if topic in REGIONAL_TOPICS else [])
                    seen_ids = set()
                    for reg in regions_to_check:
                        latest = await sb_get_latest_digest(session, topic, region=None if reg == "all" else reg)
                        if not latest or latest["id"] in seen_ids:
                            continue
                        seen_ids.add(latest["id"])
                        sent, blocked = await deliver_digest_batch(
                            session,
                            topic,
                            latest,
                            max_hour=None if instant_fallback else now_msk.hour,
                            instant_only=instant_fallback,
                        )
                        if sent or blocked:
                            mode_tag = "instant" if instant_fallback else "sched"
                            logging.info(
                                f"📰 Дайджест ({topic}/{reg} #{latest['id']}, {mode_tag}): "
                                f"доставлено={sent}, заблокировали={blocked}"
                            )
                if last_cleanup_day != now_msk.date():
                    await sb_cleanup_old_digests(session)
                    await aggregator.sb_cleanup_past_events(session)
                    await aggregator.sb_cleanup_past_ride_buddies(session)
                    try:
                        ic_s, ic_ev, _ = await aggregator.sync_all_ical_sources(session)
                        if ic_s:
                            logging.info(f"🏁 Автосинк iCal: источников={ic_s}, обновлено событий={ic_ev}")
                    except Exception as ic_exc:
                        logging.warning(f"sync_all_ical_sources error: {ic_exc}")
                    last_cleanup_day = now_msk.date()
        except Exception as exc:
            logging.error(f"Ошибка digest_scheduler_loop: {exc}")
        await asyncio.sleep(300)


COLLECT_TOPIC_OPTIONS: List[Tuple[str, str]] = [
    ("road", "🛣️ Шоссе"),
    ("gravel", "🪨 Гравел"),
    ("local_clubs", "📍 Клубы региона"),
    ("online", "💻 Станок и Онлайн"),
    ("nutrition", "🥗 Питание"),
    ("tech_road", "⚙️ Железо: Шоссе"),
    ("tech_gravel", "⚙️ Железо: Гравел"),
    ("photo", "📸 Фото"),
    ("deals", "🏷️ Акции и скидки"),
]
COLLECT_TOPIC_LABELS: Dict[str, str] = {k: lbl for k, lbl in COLLECT_TOPIC_OPTIONS}


async def build_collect_menu_ui(session: ClientSession) -> Tuple[str, Dict[str, Any]]:
    """Меню выборочного сбора источников по рубрикам (включая раздельные профили Железа)."""
    sources = await aggregator.sb_list_sources(session, active_only=True)
    auto_cnt = sum(1 for s in sources if (s.get("topic") or "").strip().lower() == "auto")

    kb_rows: List[List[Dict[str, Any]]] = [
        [{"text": f"🚀 Собрать всё ({len(sources)} ист.)", "callback_data": "ag_collect_go:all"}],
    ]
    buf: List[Dict[str, Any]] = []
    for key, label in COLLECT_TOPIC_OPTIONS:
        prof_cnt = sum(
            1 for s in sources
            if (s.get("topic") or "").strip().lower() != "auto"
            and aggregator._source_matches_topic_filter(s, key)
        )
        cnt_tag = f" ({prof_cnt})" if prof_cnt > 0 else ""
        buf.append({"text": f"{label}{cnt_tag}", "callback_data": f"ag_collect_go:{key}"})
        if len(buf) == 2:
            kb_rows.append(buf)
            buf = []
    if buf:
        kb_rows.append(buf)

    kb_rows.append([
        {"text": "📡 Источники", "callback_data": "ag_sources"},
        {"text": "⬅️ Назад в панель", "callback_data": "sys_status"},
    ])
    text = (
        "🔄 <b>Выборочный сбор черновиков</b>\n\n"
        f"• Всего активных источников: <b>{len(sources)}</b> (из них 🤖 auto: <b>{auto_cnt}</b>)\n"
        "• При выборе одной рубрики бот проверит её профильные каналы и подхватит свежие посты из 🤖 auto-источников "
        "через раздельный курсор (без потери других тем и без дублей).\n\n"
        "<i>Выбери рубрику для сбора или запусти полный прогон:</i>"
    )
    return text, {"inline_keyboard": kb_rows}


async def run_aggregator_and_notify(
    session: ClientSession,
    chat_id: int = ADMIN_ID,
    thread_id: Optional[int] = None,
    silent_if_empty: bool = False,
    topic_filter: Optional[str] = None,
) -> Dict[str, Any]:
    """Запускает сбор постов из sources (полный или по одной рубрике), индексирует события и присылает сводку."""
    tf = (topic_filter or "").strip().lower() or None
    drafts, stats = await aggregator.collect_and_draft_all(session, topic_filter=tf)
    if stats.get("busy"):
        if not silent_if_empty:
            await send_message(
                session,
                chat_id,
                "⏳ <b>Сбор источников уже идёт.</b> Подожди 15–20 секунд и попробуй снова.",
                message_thread_id=thread_id,
            )
        return stats

    if not silent_if_empty or drafts or stats.get("errors") or stats.get("events_indexed"):
        published_today = await sb_get_today_published_keys(session) if drafts else set()
        err_block = ""
        if stats.get("errors"):
            err_lines = "\n".join(f"  • {html.escape(str(e)[:160])}" for e in stats["errors"][:5])
            err_block = f"\n\n⚠️ <b>Замечания:</b>\n{err_lines}"

        legend = (
            "\n\n<i>🆕 новый • 🔄 дополнен в копилке • ✅ был сегодня (выпуск уже выходил)</i>\n"
            "Нажми на любой черновик ниже, чтобы открыть, отредактировать или опубликовать:"
            if drafts
            else ""
        )
        scope_title = f" ({COLLECT_TOPIC_LABELS.get(tf, tf)})" if tf else ""
        summary = (
            f"📡 <b>Сбор источников завершён{html.escape(scope_title)}</b>\n"
            f"• Источников проверено: <b>{stats['sources_total']}</b>\n"
            f"• Новых постов обработано: <b>{stats['new_posts']}</b>\n"
            f"• Собрано / обновлено черновиков: <b>{stats['drafts_created']}</b>\n"
            f"• Событий добавлено в индекс: <b>{stats.get('events_indexed', 0)}</b>"
            f"{err_block}{legend}"
        )
        wd_now = datetime.datetime.now(MSK_TZ).weekday()
        visible_drafts = drafts if tf else [d for d in drafts if _is_draft_scheduled_for_day(d, wd_now)]
        other_days_cnt = len(drafts) - len(visible_drafts)
        kb_rows: List[List[Dict[str, Any]]] = []
        for d in visible_drafts[:15]:
            d_id = int(d["id"])
            kb_rows.append([
                {
                    "text": _format_draft_btn_label(d, published_today=published_today, show_fresh_mark=True),
                    "callback_data": f"ag_open_draft:{d_id}",
                }
            ])
        if other_days_cnt > 0:
            kb_rows.append([
                {"text": f"📂 Все черновики (ещё {other_days_cnt} на др. дни)", "callback_data": "ag_drafts_all"},
            ])
        if tf and not drafts:
            kb_rows.append([
                {"text": f"🔁 Пересобрать: {COLLECT_TOPIC_LABELS.get(tf, tf)}", "callback_data": f"ag_reparse_topic:{tf}"},
            ])
        if drafts:
            kb_rows.append([
                {"text": "🔄 Собрать ещё тему", "callback_data": "ag_collect"},
                {"text": "📝 Все черновики", "callback_data": "ag_drafts_all"},
            ])
        else:
            kb_rows.append([
                {"text": "🔄 Выбрать другую тему", "callback_data": "ag_collect"},
                {"text": "📝 Черновики", "callback_data": "ag_drafts"},
            ])
        await send_message(
            session,
            chat_id,
            summary,
            reply_markup={"inline_keyboard": kb_rows},
            message_thread_id=thread_id,
        )
    return stats


async def aggregator_scheduler_loop():
    """Автоматический сбор черновиков 2 раза в день: в 07:00 и 18:00 МСК."""
    await asyncio.sleep(45)
    last_run_slot = None
    while True:
        try:
            now_msk = datetime.datetime.now(MSK_TZ)
            slot = (now_msk.date(), now_msk.hour)
            if (
                now_msk.hour in AGGREGATOR_HOURS
                and last_run_slot != slot
                and os.getenv("GEMINI_API_KEY", "").strip()
            ):
                last_run_slot = slot
                async with ClientSession() as session:
                    await run_aggregator_and_notify(session, chat_id=ADMIN_ID, silent_if_empty=True)
        except Exception as exc:
            logging.error(f"Ошибка aggregator_scheduler_loop: {exc}")
        await asyncio.sleep(900)


_RU_WEEKDAYS_TITLE = [
    "Понедельник",
    "Вторник",
    "Среда",
    "Четверг",
    "Пятница",
    "Суббота",
    "Воскресенье",
]


async def build_admin_daily_reminder_ui(session: ClientSession) -> Tuple[str, Dict[str, Any]]:
    """Собирает утренний чек-лист админа по сегодняшним рубрикам (с кнопками готовых черновиков)."""
    now_msk = datetime.datetime.now(MSK_TZ)
    wd = now_msk.weekday()
    wd_name = _RU_WEEKDAYS_TITLE[wd]
    date_label = _format_msk_date_label(now_msk)

    published_today = await sb_get_today_published_keys(session)
    pending_drafts = await aggregator.sb_list_pending_drafts(session, limit=30)

    today_slots: List[Tuple[str, Optional[str], str]] = []
    for t_key, em, t_title in DIGEST_TOPICS:
        if t_key == "tech":
            for prof, days in TECH_PROFILE_WEEKDAYS.items():
                if wd in days:
                    today_slots.append(("tech", prof, f"{em} Железо ({'Шоссе' if prof == 'road' else 'Гравел'})"))
        elif wd in DIGEST_WEEKDAYS.get(t_key, set()):
            short_t = t_title.replace("Веломир: ", "")
            today_slots.append((t_key, None, f"{em} {short_t}"))

    lines = [
        f"⏰ <b>План публикаций на сегодня — {wd_name}, {date_label}</b>\n",
    ]
    kb_rows: List[List[Dict[str, Any]]] = []
    seen_draft_ids = set()

    urgent_drafts = [d for d in pending_drafts if (d.get("topic") or "").strip().lower() == "deals_urgent"]
    if urgent_drafts:
        u_ids = ", ".join(f"#{d['id']}" for d in urgent_drafts[:4])
        lines.append(f"• 🔥 Срочные акции (1–3 дня) — <b>📝 ждут публикации ({u_ids})</b>")
        for d in urgent_drafts[:4]:
            did = int(d["id"])
            seen_draft_ids.add(did)
            kb_rows.append([
                {
                    "text": _format_draft_btn_label(d, published_today=published_today, show_fresh_mark=False),
                    "callback_data": f"ag_open_draft:{did}",
                }
            ])

    for t_key, t_prof, label in today_slots:
        if t_key == "tech" and t_prof:
            is_pub = ("tech", t_prof) in published_today
            matching_drafts = [
                d for d in pending_drafts
                if d.get("topic") == "tech" and (d.get("region") or "").strip().lower() == t_prof
            ]
        elif t_key in REGIONAL_TOPICS:
            is_pub = any(pt == t_key for pt, _ in published_today)
            matching_drafts = [d for d in pending_drafts if d.get("topic") == t_key]
        else:
            is_pub = (t_key, "all") in published_today
            matching_drafts = [d for d in pending_drafts if d.get("topic") == t_key]

        if is_pub and not matching_drafts:
            lines.append(f"• {label} — <b>✅ уже опубликован сегодня</b>")
        elif matching_drafts:
            pub_suffix = " (сегодня уже выходил)" if is_pub else ""
            ids_str = ", ".join(f"#{d['id']}" for d in matching_drafts[:4])
            lines.append(f"• {label} — <b>📝 готовы черновики ({ids_str})</b>{pub_suffix}")
            for d in matching_drafts[:4]:
                did = int(d["id"])
                if did in seen_draft_ids:
                    continue
                seen_draft_ids.add(did)
                kb_rows.append([
                    {
                        "text": _format_draft_btn_label(d, published_today=published_today, show_fresh_mark=False),
                        "callback_data": f"ag_open_draft:{did}",
                    }
                ])
        else:
            lines.append(f"• {label} — <i>📥 пока нет черновика (загрузи через /digest или нажми «Собрать»)</i>")

    if not today_slots:
        lines.append("Сегодня по расписанию обязательных выпусков нет.")

    lines.append("\n<i>💡 Утренний автосбор прошёл в 07:00 МСК, вечерний — в 18:00 МСК.</i>")

    rem_btn_txt = "🔕 Отключить напоминалку (08:30)" if ADMIN_REMINDER_ENABLED else "🔔 Включить напоминалку (08:30)"
    kb_rows.append([
        {"text": "📝 Все черновики", "callback_data": "ag_drafts"},
        {"text": "🔄 Собрать сейчас", "callback_data": "ag_collect"},
    ])
    kb_rows.append([
        {"text": rem_btn_txt, "callback_data": "adm_rem_toggle"},
    ])
    kb_rows.append([{"text": "🏠 В панель", "callback_data": "sys_status"}])
    return "\n".join(lines), {"inline_keyboard": kb_rows}


async def admin_reminder_loop():
    """Ежедневная утренняя напоминалка админу в 08:30 МСК о сегодняшних дайджестах."""
    await asyncio.sleep(30)
    last_reminded_day = None
    while True:
        try:
            now_msk = datetime.datetime.now(MSK_TZ)
            in_window = (
                (now_msk.hour == ADMIN_REMINDER_HOUR and now_msk.minute >= ADMIN_REMINDER_MINUTE)
                or (now_msk.hour == ADMIN_REMINDER_HOUR + 1 and now_msk.minute < 30)
            )
            if ADMIN_REMINDER_ENABLED and in_window and last_reminded_day != now_msk.date():
                last_reminded_day = now_msk.date()
                async with ClientSession() as session:
                    txt, kb = await build_admin_daily_reminder_ui(session)
                    await send_message(session, ADMIN_ID, txt, reply_markup=kb)
        except Exception as exc:
            logging.error(f"Ошибка admin_reminder_loop: {exc}")
        await asyncio.sleep(60)


USER_REMINDERS_MAX_ACTIVE = 10


def _parse_msk_reminder_dt(raw_msk: str) -> Optional[datetime.datetime]:
    """Парсит строку 'YYYY-MM-DD HH:MM' как datetime в часовом поясе МСК."""
    s = (raw_msk or "").strip()
    try:
        dt_naive = datetime.datetime.strptime(s, "%Y-%m-%d %H:%M")
        return dt_naive.replace(tzinfo=MSK_TZ)
    except Exception:
        return None


def _format_msk_reminder_dt(dt_val: Any) -> str:
    """Форматирует datetime или ISO-строку в читаемую дату/время по МСК."""
    dt = _parse_iso_dt(dt_val) if isinstance(dt_val, str) else dt_val
    if not isinstance(dt, datetime.datetime):
        return str(dt_val or "")
    dt_msk = dt.astimezone(MSK_TZ)
    return f"{dt_msk.day} {_RU_MONTHS_GEN[dt_msk.month]} в {dt_msk.strftime('%H:%M')} МСК"


async def build_user_reminders_ui(session: ClientSession, user_id: int, back_to: str = "") -> Tuple[str, Dict[str, Any]]:
    """Экран «🔔 Мои напоминания» со списком активных напоминаний и отменой в 1 тап."""
    items = await aggregator.sb_list_user_reminders(session, user_id, status="pending", limit=20)
    if not items:
        text = (
            "🔔 <b>Мои напоминания</b>\n\n"
            "Активных напоминаний пока нет.\n\n"
            "<b>Как поставить напоминание:</b>\n"
            "• Нажми <b>«🔔 Напомнить о заезде»</b> в карточке любого выезда в календаре — бот напомнит накануне вечером в 19:00 МСК.\n"
            "• Или просто напиши сюда в чат своими словами, например:\n"
            "  <i>«Напомни в пятницу в 18:00 про заезд в Крылатском»</i>\n"
            "  <i>«Напомни завтра в 9:00 смазать цепь»</i>"
        )
        nav_bottom = (
            [
                {"text": "⬅️ Назад к гонкам", "callback_data": "rc_open"},
                {"text": "🏠 В меню", "callback_data": "nav_overview"},
            ]
            if back_to == "races"
            else [
                {"text": "⚡ Помощник", "callback_data": "ai_menu"},
                {"text": "🏠 В меню", "callback_data": "nav_overview"},
            ]
        )
        markup = {
            "inline_keyboard": [
                [{"text": "📅 Календарь заездов", "callback_data": f"nav_cal:{get_allowed_months()[0][0]}:{get_allowed_months()[0][1]}"}],
                nav_bottom,
            ]
        }
        return text, markup

    lines = [f"🔔 <b>Мои напоминания ({len(items)})</b>\n"]
    kb_rows: List[List[Dict[str, Any]]] = []
    for r in items[:10]:
        rid = int(r["id"])
        when_str = _format_msk_reminder_dt(r.get("remind_at"))
        r_title = (r.get("title") or "Напоминание").strip()
        ico = "🚴" if r.get("kind") == "ride" else "📌"
        lines.append(f"• {ico} <b>{html.escape(when_str)}</b>\n  {html.escape(r_title)}")
        short_btn = f"🗑 {when_str.split(' в ')[0]} • {r_title}"[:48]
        del_cb = f"rem_list_del:{rid}:{back_to}" if back_to else f"rem_list_del:{rid}"
        kb_rows.append([{"text": short_btn, "callback_data": del_cb}])

    lines.append("\n<i>Нажми на кнопку с корзиной ниже, чтобы отменить напоминание, или напиши новое прямо сюда в чат.</i>")
    if back_to == "races":
        kb_rows.append([
            {"text": "⬅️ Назад к гонкам", "callback_data": "rc_open"},
            {"text": "🏠 В меню", "callback_data": "nav_overview"},
        ])
    else:
        kb_rows.append([
            {"text": "⚡ Помощник", "callback_data": "ai_menu"},
            {"text": "🏠 В меню", "callback_data": "nav_overview"},
        ])
    return "\n".join(lines), {"inline_keyboard": kb_rows}



def _format_buddy_date_label(date_iso: str) -> str:
    try:
        d_obj = datetime.date.fromisoformat(str(date_iso)[:10])
    except Exception:
        return str(date_iso or "")
    today = datetime.datetime.now(MSK_TZ).date()
    wd = _RU_SHORT_WD[d_obj.weekday()]
    dd_mm = d_obj.strftime("%d.%m")
    if d_obj == today:
        return f"Сегодня ({wd}, {dd_mm})"
    if d_obj == today + datetime.timedelta(days=1):
        return f"Завтра ({wd}, {dd_mm})"
    return f"{wd}, {dd_mm}"


def _format_buddy_short_date(date_iso: str) -> str:
    try:
        d_obj = datetime.date.fromisoformat(str(date_iso)[:10])
        return d_obj.strftime("%d.%m")
    except Exception:
        return str(date_iso or "")[:5]


async def _find_upcoming_club_rides_hint(session: ClientSession, region: str) -> List[str]:
    """Ищет ближайшие клубные/региональные выезды на 7 дней вперёд, чтобы сразу подсказать готовую компанию."""
    today = datetime.datetime.now(MSK_TZ).date()
    week_end = today + datetime.timedelta(days=7)
    hints: List[str] = []
    seen = set()

    if region == "sochi_abhazia":
        if not RIDES_DATA:
            await load_remote_data()
        for dk in sorted(RIDES_DATA.keys()):
            try:
                d_obj = datetime.date.fromisoformat(dk)
            except Exception:
                continue
            if today <= d_obj <= week_end:
                r = RIDES_DATA[dk]
                sig = r.get("title")
                if sig in seen:
                    continue
                seen.add(sig)
                hints.append(f"• <b>{html.escape(_format_buddy_date_label(dk))}</b> — {html.escape(r.get('title') or '')} (Abhaz Band)")
                if len(hints) >= 2:
                    break

    if len(hints) < 2:
        ev_items = await aggregator.sb_list_upcoming_events(session, region=region, limit=12)
        for ev in ev_items:
            if (ev.get("region") or "all") != region:
                continue
            if (ev.get("discipline") or "") == "online":
                continue
            ev_d = ev.get("event_date")
            if ev_d:
                try:
                    d_obj = datetime.date.fromisoformat(str(ev_d)[:10])
                    if not (today <= d_obj <= week_end):
                        continue
                except Exception:
                    pass
            title = (ev.get("title") or "").strip()
            if not title or title in seen:
                continue
            seen.add(title)
            d_lbl = _format_buddy_date_label(ev_d) if ev_d else (ev.get("date_display") or "скоро")
            hints.append(f"• <b>{html.escape(str(d_lbl))}</b> — {html.escape(title)}")
            if len(hints) >= 2:
                break
    return hints


def _format_buddy_loc(region: str, city_note: str = "") -> str:
    clean_c = (city_note or "").strip()
    if clean_c:
        return f"📍 {clean_c}"
    return REGION_LABELS.get(region or "", region or "🌴 Абхазия / Сочи")


def _clean_buddy_city(raw_city: str) -> Tuple[bool, str]:
    cleaned = re.sub(r"[\r\n\t]+", " ", str(raw_city or "")).strip()
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" .,!?:;\"'«»()[]<>")
    if len(cleaned) < 2 or len(cleaned) > 40:
        return False, ""
    if "?" in raw_city or "http://" in raw_city.lower() or "https://" in raw_city.lower() or "t.me/" in raw_city.lower():
        return False, ""
    if len(cleaned.split()) > 3 or not re.search(r"[a-zа-яё]", cleaned, flags=re.IGNORECASE):
        return False, ""
    # Делаем первую букву заглавной, если написано строчными
    if cleaned[0].islower():
        cleaned = cleaned[0].upper() + cleaned[1:]
    return True, cleaned


async def build_buddies_board_ui(
    session: ClientSession,
    user_id: int,
    region: str,
) -> Tuple[str, Dict[str, Any]]:
    """Главный экран «🤝 Найти компаньона» для выбранного региона."""
    eff_reg = region if region in REGION_LABELS else "sochi_abhazia"
    reg_label = REGION_LABELS.get(eff_reg, REGION_LABELS["sochi_abhazia"])
    buddies = await aggregator.sb_list_ride_buddies(session, region=eff_reg, limit=12)
    club_hints = await _find_upcoming_club_rides_hint(session, eff_reg)

    lines = [f"🤝 <b>Найти компаньона — {html.escape(reg_label)}</b>\n"]
    if club_hints:
        lines.append("<b>🔥 Ближайшие выезды в регионе (там уже будет компания):</b>")
        lines.extend(club_hints)
        lines.append("")

    kb_rows: List[List[Dict[str, Any]]] = []
    if buddies:
        lines.append(f"<b>🚴 Ищут компанию сейчас ({len(buddies)}):</b>")
        for b in buddies[:8]:
            bid = int(b["id"])
            b_uid = int(b.get("user_id") or 0)
            b_name = _clean_display_name(b.get("display_name") or "Райдер") or "Райдер"
            d_em, d_lbl = BUDDY_DISC_META.get(b.get("discipline") or "road", ("🚴", "Выезд"))
            dt_lbl = _format_buddy_date_label(b.get("ride_date") or "")
            c_note = (b.get("city_note") or "").strip()
            city_part = f" • 📍 {html.escape(c_note)}" if c_note else ""
            det = (b.get("details") or "").strip()
            own_mark = " <i>(твоя заявка)</i>" if b_uid == user_id else ""
            lines.append(
                f"• {d_em} <b>{html.escape(dt_lbl)}</b>{city_part} • {html.escape(b_name)}{own_mark}\n"
                f"  <i>{html.escape(det)}</i>"
            )
            short_d = _format_buddy_short_date(b.get("ride_date") or "")
            if b_uid == user_id:
                kb_rows.append([{"text": f"🗑 Снять мою ({short_d} • {d_lbl})", "callback_data": f"bd_del:{bid}:{eff_reg}"}])
            else:
                kb_rows.append([{"text": f"👋 Поеду с {b_name[:18]} ({short_d} • {d_em})", "callback_data": f"bd_join:{bid}"}])
    else:
        lines.append(
            "Пока активных заявок на совместный выезд в этом регионе нет.\n"
            "Оставь свою за 10 секунд (можно указать любой свой город, например Тулу или Кабардинку) — "
            "и как только кто-то соберётся на эту дату, <b>я автоматически пришлю обоим уведомление в личку!</b>"
        )

    kb_rows.append([{"text": "➕ Оставить заявку на выезд", "callback_data": f"bd_new:{eff_reg}"}])
    kb_rows.append([{"text": "✏️ Оставить заявку по своему городу", "callback_data": "bd_new_city"}])
    kb_rows.append([
        {"text": "📋 Мои заявки", "callback_data": "bd_mine"},
        {"text": "📍 Другой регион", "callback_data": "bd_reg_menu"},
    ])
    kb_rows.append([
        {"text": "⚡ Помощник", "callback_data": "ai_menu"},
        {"text": "🏠 Меню", "callback_data": "nav_overview"},
    ])
    return "\n".join(lines)[:4000], {"inline_keyboard": kb_rows}


async def build_my_buddies_ui(session: ClientSession, user_id: int) -> Tuple[str, Dict[str, Any]]:
    items = await aggregator.sb_list_ride_buddies(session, user_id=user_id, limit=10)
    if not items:
        return (
            "📋 <b>Мои заявки на совместный выезд</b>\n\n"
            "У тебя пока нет активных заявок.\n"
            "Создай заявку — и бот сам подберёт попутчиков по твоему городу и дате!",
            {
                "inline_keyboard": [
                    [{"text": "🤝 Найти компаньона", "callback_data": "bd_board_me"}],
                    [{"text": "🏠 Меню", "callback_data": "nav_overview"}],
                ]
            },
        )
    lines = [f"📋 <b>Мои активные заявки ({len(items)})</b>\n"]
    kb_rows: List[List[Dict[str, Any]]] = []
    for b in items:
        bid = int(b["id"])
        loc_lbl = _format_buddy_loc(b.get("region") or "", b.get("city_note") or "")
        d_em, d_lbl = BUDDY_DISC_META.get(b.get("discipline") or "road", ("🚴", "Выезд"))
        dt_lbl = _format_buddy_date_label(b.get("ride_date") or "")
        lines.append(
            f"• {d_em} <b>{html.escape(dt_lbl)}</b> • {html.escape(loc_lbl)}\n"
            f"  <i>{html.escape((b.get('details') or '').strip())}</i>"
        )
        short_d = _format_buddy_short_date(b.get("ride_date") or "")
        kb_rows.append([{"text": f"🗑 Снять ({short_d} • {d_lbl})", "callback_data": f"bd_del_mine:{bid}"}])
    kb_rows.append([
        {"text": "🤝 К списку попутчиков", "callback_data": "bd_board_me"},
        {"text": "🏠 Меню", "callback_data": "nav_overview"},
    ])
    return "\n".join(lines)[:4000], {"inline_keyboard": kb_rows}


def build_buddy_region_ui(current_region: str) -> Tuple[str, Dict[str, Any]]:
    text = (
        "📍 <b>Выбери регион для поиска компаньона</b>\n\n"
        "Показать попутчиков или оставить заявку можно в любом регионе или указать свой точный город (Тула, Кабардинка, Казань и др.):"
    )
    rows = [
        [
            {
                "text": f"{'✅ ' if key == current_region else ''}{label}",
                "callback_data": f"bd_board:{key}",
            }
        ]
        for key, label in DIGEST_REGIONS
    ]
    rows.append([{"text": "✏️ Указать свой город (Тула, Казань…)", "callback_data": "bd_new_city"}])
    rows.append([{"text": "🏠 Меню", "callback_data": "nav_overview"}])
    return text, {"inline_keyboard": rows}


def build_buddy_date_ui(region: str, city_note: str = "") -> Tuple[str, Dict[str, Any]]:
    loc_lbl = _format_buddy_loc(region, city_note)
    today = datetime.datetime.now(MSK_TZ).date()
    date_btns: List[Dict[str, Any]] = []
    for offset in range(6):
        d = today + datetime.timedelta(days=offset)
        d_iso = d.isoformat()
        date_btns.append({"text": _format_buddy_date_label(d_iso), "callback_data": f"bd_date:{d_iso}"})
    city_btn_txt = f"✏️ Изменить город ({city_note[:20]})" if city_note else "✏️ Уточнить город (напр., Тула)"
    rows: List[List[Dict[str, Any]]] = [
        date_btns[0:2],
        date_btns[2:4],
        date_btns[4:6],
        [{"text": city_btn_txt, "callback_data": "bd_ask_city"}],
        [{"text": "❌ Отмена", "callback_data": f"bd_board:{region}"}],
    ]
    text = (
        f"➕ <b>Новая заявка на выезд — {html.escape(loc_lbl)}</b>\n\n"
        "<b>Шаг 1 из 3 — На какой день планируешь выезд?</b>"
    )
    return text, {"inline_keyboard": rows}


def build_buddy_disc_ui(region: str, ride_date_iso: str, city_note: str = "") -> Tuple[str, Dict[str, Any]]:
    loc_lbl = _format_buddy_loc(region, city_note)
    dt_lbl = _format_buddy_date_label(ride_date_iso)
    text = (
        f"➕ <b>Новая заявка — {html.escape(loc_lbl)} • {html.escape(dt_lbl)}</b>\n\n"
        "<b>Шаг 2 из 3 — На чём поедешь?</b>"
    )
    markup = {
        "inline_keyboard": [
            [
                {"text": "🛣️ Шоссе", "callback_data": "bd_disc:road"},
                {"text": "🪨 Гравел", "callback_data": "bd_disc:gravel"},
            ],
            [
                {"text": "🚵 МТБ", "callback_data": "bd_disc:mtb"},
                {"text": "🚴 Любой формат", "callback_data": "bd_disc:all"},
            ],
            [{"text": "❌ Отмена", "callback_data": f"bd_board:{region}"}],
        ]
    }
    return text, markup


def _format_user_contact_html(user_id: int, display_name: str, username: str) -> str:
    clean_n = html.escape(_clean_display_name(display_name) or "Райдер")
    clean_u = (username or "").strip().lstrip("@")
    if clean_u:
        return f"<b>{clean_n}</b> (@{html.escape(clean_u)})"
    return f'<a href="tg://user?id={int(user_id)}"><b>{clean_n}</b></a>'


async def _finalize_buddy_request(
    session: ClientSession,
    chat_id: int,
    user: dict,
    state: Dict[str, Any],
    details_text: str,
    thread_id: Optional[int] = None,
) -> None:
    user_id = int(user.get("id") or chat_id)
    sub = await sb_ensure_subscriber(session, user)
    display_name = _get_user_display_name(sub, user) or "Райдер"
    username = (user.get("username") or "").strip().lstrip("@")
    region = state.get("region") or (sub.get("region") if sub else None) or "sochi_abhazia"
    city_note = (state.get("city_note") or "").strip()
    discipline = state.get("discipline") or "road"
    ride_date_iso = state.get("ride_date") or datetime.datetime.now(MSK_TZ).date().isoformat()

    saved, err = await aggregator.sb_add_ride_buddy(
        session=session,
        user_id=user_id,
        chat_id=chat_id,
        display_name=display_name,
        username=username,
        region=region,
        discipline=discipline,
        ride_date_iso=ride_date_iso,
        details=details_text,
        city_note=city_note,
    )
    if not saved:
        await send_message(
            session,
            chat_id,
            f"⚠️ Не удалось сохранить заявку: <code>{html.escape(err[:160])}</code>",
            reply_markup={"inline_keyboard": [[{"text": "🤝 К попутчикам", "callback_data": f"bd_board:{region}"}]]},
            message_thread_id=thread_id,
        )
        return

    new_bid = int(saved["id"])
    loc_lbl = _format_buddy_loc(region, city_note)
    loc_field_title = "Город" if city_note else "Регион"
    d_em, d_lbl = BUDDY_DISC_META.get(discipline, ("🚴", "Выезд"))
    dt_lbl = _format_buddy_date_label(ride_date_iso)
    short_d = _format_buddy_short_date(ride_date_iso)

    # Авто-матчинг: ищем других райдеров в том же городе (или регионе) на ту же дату
    matches = await aggregator.sb_find_buddy_matches(
        session=session,
        region=region,
        discipline=discipline,
        ride_date_iso=ride_date_iso,
        exclude_user_id=user_id,
        city_note=city_note,
    )

    kb_author: List[List[Dict[str, Any]]] = []
    if matches:
        match_lines = ["\n🔥 <b>Авто-матчинг! На этот день уже есть попутчики:</b>"]
        for m in matches[:5]:
            m_id = int(m["id"])
            m_name = _clean_display_name(m.get("display_name") or "Райдер") or "Райдер"
            m_em, _ = BUDDY_DISC_META.get(m.get("discipline") or "road", ("🚴", "Выезд"))
            match_lines.append(f"• {m_em} <b>{html.escape(m_name)}</b>: <i>{html.escape((m.get('details') or '').strip())}</i>")
            kb_author.append([{"text": f"👋 Поеду с {m_name[:18]} ({short_d})", "callback_data": f"bd_join:{m_id}"}])

            # Отправляем проактивный пуш-матч уже ждущему райдеру
            m_chat = int(m.get("chat_id") or m.get("user_id") or 0)
            if m_chat:
                push_kb: List[List[Dict[str, Any]]] = [
                    [{"text": f"👋 Поеду с {display_name[:18]} ({short_d})", "callback_data": f"bd_join:{new_bid}"}],
                    [{"text": "🤝 Все попутчики", "callback_data": f"bd_board:{region}"}],
                ]
                try:
                    await send_message(
                        session,
                        m_chat,
                        f"🤝 <b>Нашёлся попутчик на {html.escape(dt_lbl)}!</b>\n\n"
                        f"• {loc_field_title}: <b>{html.escape(loc_lbl)}</b> • {d_em} {html.escape(d_lbl)}\n"
                        f"• Райдер: <b>{html.escape(display_name)}</b>\n"
                        f"• Детали: <i>{html.escape(details_text.strip()[:280])}</i>\n\n"
                        "Нажми кнопку ниже, чтобы обменяться контактами и договориться о старте 👇",
                        reply_markup={"inline_keyboard": push_kb},
                    )
                except Exception as exc:
                    logging.warning(f"buddy auto-match push error ({m_chat}): {exc}")
        match_block = "\n".join(match_lines)
    else:
        where_phrase = f"в городе «{html.escape(city_note)}»" if city_note else f"в регионе «{html.escape(loc_lbl)}»"
        match_block = (
            f"\n<i>🔔 Как только кто-то ещё {where_phrase} соберётся на {html.escape(dt_lbl)} — "
            "я сразу пришлю тебе уведомление в личку!</i>"
        )

    kb_author.append([
        {"text": "🤝 Все попутчики", "callback_data": f"bd_board:{region}"},
        {"text": "🗑 Снять заявку", "callback_data": f"bd_del:{new_bid}:{region}"},
    ])
    kb_author.append([{"text": "🏠 Меню", "callback_data": "nav_overview"}])

    await send_message(
        session,
        chat_id,
        f"✅ <b>Заявка на совместный выезд опубликована!</b>\n\n"
        f"• Дата: <b>{html.escape(dt_lbl)}</b>\n"
        f"• {loc_field_title}: <b>{html.escape(loc_lbl)}</b> • {d_em} {html.escape(d_lbl)}\n"
        f"• Детали: <i>{html.escape(details_text.strip()[:280])}</i>"
        f"{match_block}",
        reply_markup={"inline_keyboard": kb_author},
        message_thread_id=thread_id,
    )


async def user_reminders_loop():
    """Фоновый цикл отправки персональных напоминаний пользователям (проверка раз в 60 сек)."""
    await asyncio.sleep(20)
    while True:
        try:
            async with ClientSession() as session:
                due = await aggregator.sb_list_due_reminders(session, limit=40)
                for rem in due:
                    rid = int(rem["id"])
                    chat_id = int(rem.get("chat_id") or rem.get("user_id") or 0)
                    if not chat_id:
                        await aggregator.sb_update_reminder_status(session, rid, "failed")
                        continue
                    title = (rem.get("title") or "Напоминание").strip()
                    kind = (rem.get("kind") or "custom").strip().lower()
                    city_key = (rem.get("city_key") or "").strip().lower()
                    if city_key not in WEATHER_LOCATIONS:
                        city_key = "gagra" if kind == "ride" else ""

                    sub_rem = await sb_get_subscriber(session, int(rem.get("user_id") or chat_id))
                    rem_uname = _get_user_display_name(sub_rem)
                    rem_hi = f"{html.escape(rem_uname)}, " if rem_uname else ""

                    kb_rows: List[List[Dict[str, Any]]] = []
                    if kind == "ride":
                        msg_text = (
                            f"🔔 <b>{rem_hi}напоминание о заезде!</b>\n\n"
                            f"🚴 <b>{html.escape(title)}</b>\n\n"
                            "<i>Проверь вело-погоду, экипировку, давление в шинах и питание на дистанцию — всё под рукой ниже 👇</i>"
                        )
                        c_short = WEATHER_LOCATIONS[city_key]["short"]
                        kb_rows.append([
                            {"text": f"🌤 Погода ({c_short})", "callback_data": f"ai_wx:{city_key}"},
                            {"text": "⚡ Питание на заезд", "callback_data": "nt_start"},
                        ])
                    else:
                        msg_text = (
                            f"🔔 <b>{rem_hi}напоминание от Abhaz Band Hub</b>\n\n"
                            f"📌 {html.escape(title)}"
                        )
                        if city_key:
                            c_short = WEATHER_LOCATIONS[city_key]["short"]
                            kb_rows.append([{"text": f"🌤 Погода ({c_short})", "callback_data": f"ai_wx:{city_key}"}])

                    kb_rows.append([
                        {"text": "🔔 Мои напоминания", "callback_data": "rem_list"},
                        {"text": "🏠 В меню", "callback_data": "nav_overview"},
                    ])
                    res = await send_message(session, chat_id, msg_text, reply_markup={"inline_keyboard": kb_rows})
                    if res.get("ok"):
                        await aggregator.sb_update_reminder_status(session, rid, "sent")
                    else:
                        err_code = res.get("error_code")
                        desc_low = str(res.get("description") or "").lower()
                        if err_code == 403 or (err_code == 400 and "chat not found" in desc_low):
                            await aggregator.sb_update_reminder_status(session, rid, "failed")
                        else:
                            logging.warning(f"user_reminders_loop send fail (#{rid}): {res}")
                    await asyncio.sleep(0.05)
        except Exception as exc:
            logging.error(f"Ошибка user_reminders_loop: {exc}")
        await asyncio.sleep(60)


async def setup_bot_commands(session: ClientSession) -> None:
    """Настраивает выпадающее меню команд по /: базовое для всех и расширенное персональное для ADMIN_ID."""
    user_cmds = [
        {"command": "start", "description": "🏠 Главное меню Abhaz Band Hub"},
        {"command": "profile", "description": "👤 Личный кабинет и бонусы"},
        {"command": "digest", "description": "📰 Настройки велодайджеста"},
        {"command": "races", "description": "🏁 Гонки и старты (РФ и Абхазия)"},
        {"command": "buddies", "description": "🤝 Найти компаньона на выезд"},
        {"command": "onboarding", "description": "👋 Знакомство: имя, город и профиль"},
    ]
    admin_cmds = [
        {"command": "panel", "description": "🛠 Панель управления (закрепить в шапке)"},
        {"command": "users", "description": "👥 Райдеры, поиск и бонусы"},
        {"command": "bonus", "description": "💰 Начислить/списать бонусы"},
        {"command": "today", "description": "⏰ План публикаций на сегодня"},
        {"command": "drafts", "description": "📝 Ожидающие черновики (песочница)"},
        {"command": "digest", "description": "📰 Загрузить дайджест вручную / склеить"},
        {"command": "collect", "description": "🔄 Собрать черновики из источников"},
        {"command": "memory", "description": "🧠 Память бота, факты и пробелы"},
        {"command": "learn", "description": "➕ Быстро обучить бота факту"},
        {"command": "sources", "description": "📡 Список источников и брифов"},
        {"command": "last", "description": "📚 Последние опубликованные выпуски"},
        {"command": "profile", "description": "👤 Личный кабинет (глазами юзера)"},
        {"command": "cancel", "description": "❌ Сбросить активный режим ввода"},
        {"command": "start", "description": "🏠 Пользовательский виджет"},
    ]
    try:
        r_usr = await tg_request(
            session,
            "setMyCommands",
            {"commands": user_cmds, "scope": {"type": "all_private_chats"}},
        )
        r_adm = await tg_request(
            session,
            "setMyCommands",
            {"commands": admin_cmds, "scope": {"type": "chat", "chat_id": ADMIN_ID}},
        )
        logging.info(f"⚙️ setMyCommands: user={r_usr.get('ok')}, admin={r_adm.get('ok')}")
    except Exception as exc:
        logging.warning(f"⚠️ Не удалось применить setMyCommands: {exc}")


async def setup_bot_settings(session: ClientSession) -> dict:
    """Автонастройка бота через Bot API 10.5 (включаем боковую панель, отключаем создание тем для обычных пользователей)"""
    await setup_bot_commands(session)
    try:
        res = await tg_request(
            session,
            "setMySettings",
            {
                "has_topics_enabled": True,
                "has_topic_sidebar": True,
                "allows_users_to_create_topics": False,
            },
        )
        logging.info(f"⚙️ Bot API 10.5 setMySettings: {res}")
        return res
    except Exception as e:
        logging.warning(f"⚠️ Не удалось применить setMySettings: {e}")
        return {"ok": False, "error": str(e)}


# ==================== ГЕНЕРАТОРЫ ИНТЕРФЕЙСОВ ====================
def get_invite_friend_ui():
    """Экран «Позвать друга» с готовым шаблоном пересылки, ссылкой на бота и нативным botinvite."""
    bot_link = f"https://t.me/{BOT_USERNAME}"
    botinvite_link = f"https://t.me/botinvite/{BOT_USERNAME}"
    share_text = (
        "Привет! Залетай в Abhaz Band Hub — здесь велодайджест по шоссе и гравелу, "
        "выезды и кэмпы в Абхазии, календарь и полезные фичи для райдеров: "
    )
    share_url = (
        "https://t.me/share/url?"
        + urllib.parse.urlencode({"url": bot_link, "text": share_text}, quote_via=urllib.parse.quote)
    )
    text = (
        "🤝 <b>Позвать друга в Abhaz Band</b>\n\n"
        "<b>Как быстро пригласить:</b>\n"
        "1. Нажми <b>«📤 Переслать приглашение другу»</b> — откроется выбор чатов с готовым текстом.\n"
        "2. Или нажми <b>«⚡ Пригласить контакты (botinvite)»</b> — Telegram откроет твой список контактов (до 10 человек за раз) и отправит прямое приглашение в чат с ботом.\n\n"
        "<b>Текст для пересылки:</b>\n"
        f"<i>«{html.escape(share_text.strip())} {html.escape(bot_link)}»</i>"
    )
    markup = {
        "inline_keyboard": [
            [{"text": "📤 Переслать приглашение другу", "url": share_url}],
            [{"text": "⚡ Пригласить контакты (botinvite)", "url": botinvite_link}],
            [{"text": "🏠 Назад в меню", "callback_data": "nav_overview"}],
        ]
    }
    return text, markup


def get_overview_ui(user_name: Optional[str] = None, show_bday_btn: bool = False):
    cur_y, cur_m = get_allowed_months()[0]
    clean_n = _clean_display_name(user_name)
    header_line = (
        f"🏠 <b>Привет, {html.escape(clean_n)}! Это твой вело-помощник Abhaz Band Hub</b>\n\n"
        if clean_n
        else "🏠 <b>Abhaz Band Hub — твой вело-помощник</b>\n\n"
    )
    text = (
        header_line +
        "Здесь собрано всё, чтобы удобнее и с кайфом катать — и в твоём городе, и в Абхазии:\n\n"
        "• 🚴 <b>Заезды и попутчики</b> — подбираю локальные катки и помогаю найти катальцев в твоём городе\n"
        "• 🌤 <b>Погода и питание</b> — живой вело-прогноз с советом по экипировке и расчёт питания на дистанцию\n"
        "• 📰 <b>Дайджест без шума</b> — только твои рубрики (шоссе, гравел, железо, акции) в удобный час\n"
        "• 🏕 <b>Кемпы, гонки и бонусы</b> — календарь 2027, GPX-треки, розыгрыши слотов и бонусный счёт в Кабинете\n\n"
        "💬 <b>Можно просто писать в чат своими словами:</b> <i>«Погода в Гагре на выходные»</i>, "
        "<i>«Посчитай питание на 100 км»</i> или <i>«Напомни в пятницу в 19:00 про выезд»</i>.\n\n"
        "🚀 Полная экосистема с треками и фичами — в кнопке <b>«Экосистема»</b> внизу слева, а все разделы под рукой ниже 👇"
    )
    kb_rows: List[List[Dict[str, Any]]] = []
    if show_bday_btn and is_bday_promo_active():
        kb_rows.append([{"text": f"🎂 Забрать подарок +{_fmt_rub(BDAY_BONUS_AMOUNT)} ₽", "callback_data": "claim_bday_1888"}])
    kb_rows.extend([
            [
                {"text": "⚡ Быстрые запросы", "callback_data": "ai_menu"},
                {"text": "👤 Личный кабинет", "callback_data": "pf_home"},
            ],
            [
                {"text": "📅 Календарь заездов", "callback_data": f"nav_cal:{cur_y}:{cur_m}"},
                {"text": "🏕 Ближайшие кемпы", "callback_data": "nav_camps:0"},
            ],
            [
                {"text": "🏁 Гонки и старты", "callback_data": "rc_open"},
                {"text": "🤝 Найти компаньона", "callback_data": "bd_board_me"},
            ],
            [
                {"text": "🛠 Полезные фичи", "web_app": {"url": f"{MINIAPP_URL}/?tab=features"}},
                {"text": "🚀 Abhaz Band Hub", "web_app": {"url": f"{MINIAPP_URL}/"}},
            ],
            [
                {"text": "📰 Велодайджест", "callback_data": "dg_menu"},
                {"text": "🤝 Позвать друга", "callback_data": "nav_invite"},
            ],
            [
                {"text": "💬 Вопрос организатору (@Piti4)", "url": "https://t.me/Piti4"},
            ],
    ])
    markup = {"inline_keyboard": kb_rows}
    return text, markup


async def build_profile_ui(
    session: ClientSession,
    user_id: int,
    user: Optional[dict] = None,
) -> Tuple[str, Dict[str, Any]]:
    sub = await sb_get_subscriber(session, user_id)
    uname = _get_user_display_name(sub, user) or "Райдер"
    reg_key = (sub.get("region") if sub else None) or "sochi_abhazia"
    reg_lbl = REGION_LABELS.get(reg_key, REGION_LABELS["sochi_abhazia"])
    profs = _parse_profiles(sub.get("riding_profiles") if sub else None)
    profs_str = ", ".join(PROFILE_META[p][1] for p in profs if p in PROFILE_META)

    dg_en = True if not sub else bool(sub.get("digest_enabled", True))
    dg_hour = int(sub.get("digest_hour", 10)) if sub else 10
    dg_topics = _parse_topics(sub.get("digest_topics") if sub else None)
    dg_str = f"Вкл • {dg_hour:02d}:00 МСК ({len(dg_topics)} рубр.)" if dg_en else "Отключён"

    bonus_bal = int((sub or {}).get("bonus_balance") or 0)
    has_welcome = await aggregator.sb_has_bonus_code(session, user_id, "welcome_1000")
    all_slots = await supabase_list_user_slots_all(session, user_id, limit=20)
    slots = [s for s in all_slots if _is_slot_confirmed(s)]
    pending_slots = [s for s in all_slots if str(s.get("status") or "").strip().lower() == "pending"]
    rems = await aggregator.sb_list_user_reminders(session, user_id, status="pending", limit=20)
    buddies = await aggregator.sb_list_ride_buddies(session, user_id=user_id, limit=10)
    gw_entries = await aggregator.sb_list_giveaway_entries(session, user_id=user_id, limit=50)

    bonus_hint = (
        f"\n\n🎁 <i>Тебя ждёт приветственный бонус <b>+{_fmt_rub(WELCOME_BONUS_AMOUNT)} ₽</b> — "
        "пройди 15-секундное знакомство кнопкой ниже, чтобы активировать счёт!</i>"
        if not has_welcome
        else ""
    )

    tot_sum = sum(int(s.get("total_amount") or 0) for s in slots if not _extract_slot_payment_exempt(s))
    paid_sum = sum(int(s.get("paid_amount") or 0) for s in slots if not _extract_slot_payment_exempt(s))
    pay_line = ""
    if tot_sum > 0:
        rem_sum = max(0, tot_sum - paid_sum)
        if rem_sum == 0:
            pay_line = f"• 💳 Оплата по слотам: <b>{_fmt_rub(paid_sum)} ₽ — оплачено полностью ✅</b>\n"
        else:
            pay_line = f"• 💳 Оплата по слотам: <b>{_fmt_rub(paid_sum)} из {_fmt_rub(tot_sum)} ₽</b> (остаток: <b>{_fmt_rub(rem_sum)} ₽</b>)\n"
    elif paid_sum > 0:
        pay_line = f"• 💳 Внесено по слотам: <b>{_fmt_rub(paid_sum)} ₽</b>\n"

    club_disc = int((sub or {}).get("club_discount_pct") or 0)
    club_lvl_str = kit_order.format_club_level(club_disc)
    saved_meas = kit_order.parse_saved_measurements((sub or {}).get("body_measurements"))
    meas_line = f"• 📏 Замеры велоформы: <b>сохранены ({len(saved_meas)} точек) ✅</b>\n" if saved_meas else ""
    pending_line = f"• ⏳ Заявки на подтверждении: <b>{len(pending_slots)}</b>\n" if pending_slots else ""

    text = (
        f"👤 <b>Личный кабинет — {html.escape(uname)}</b>\n\n"
        f"• 🏅 Статус клуба: <b>{html.escape(club_lvl_str)}</b>\n"
        f"• 💰 Бонусный счёт: <b>{_fmt_rub(bonus_bal)} ₽</b>\n"
        f"{pay_line}"
        f"{meas_line}"
        f"• 📍 Регион: <b>{html.escape(reg_lbl)}</b>\n"
        f"• 🚴 Профиль: <b>{html.escape(profs_str)}</b>\n"
        f"• 📰 Дайджест: <b>{html.escape(dg_str)}</b>\n"
        f"• 🏕 Активные слоты: <b>{len(slots)}</b>\n"
        f"{pending_line}"
        f"• 🔔 Активные напоминания: <b>{len(rems)}</b>\n"
        f"• 🤝 Заявки на компаньона: <b>{len(buddies)}</b>\n"
        f"• 🎟 Билеты на Суперприз: <b>{len(gw_entries)}</b>"
        f"{bonus_hint}"
    )

    kb_rows: List[List[Dict[str, Any]]] = []
    if not has_welcome:
        kb_rows.append([{"text": f"🎁 Забрать +{_fmt_rub(WELCOME_BONUS_AMOUNT)} ₽ (знакомство)", "callback_data": "pf_claim_ob"}])
    kb_rows.extend([
        [
            {"text": "✏️ Имя", "callback_data": "pf_name"},
            {"text": "📍 Регион", "callback_data": "pf_reg"},
            {"text": "🚴 Профиль", "callback_data": "pf_prof"},
        ],
        [
            {"text": f"💰 Бонусы ({_fmt_rub(bonus_bal)} ₽)", "callback_data": "pf_bonus"},
            {"text": f"🏕 Мои слоты ({len(all_slots)})", "callback_data": "pf_slots"},
        ],
        [
            {"text": f"🔔 Напоминания ({len(rems)})", "callback_data": "rem_list"},
            {"text": f"🤝 Заявки ({len(buddies)})", "callback_data": "bd_mine"},
        ],
        [
            {"text": f"🎲 Розыгрыши ({len(gw_entries)})", "callback_data": "pf_giveaways"},
            {"text": "✨ Что нового", "callback_data": "cl_usr_list"},
        ],
        [
            {"text": "🎯 Найти своё", "callback_data": "sh_menu"},
            {"text": "👕 Клубная форма", "callback_data": "kit_start"},
        ],
        [
            {"text": "📰 Дайджест", "callback_data": "dg_menu"},
            {"text": "🚀 Мой кемп", "web_app": {"url": f"{MINIAPP_URL}/?tab=my-camp"}},
        ],
        [{"text": "🏠 Меню", "callback_data": "nav_overview"}],
    ])
    return text, {"inline_keyboard": kb_rows}


async def build_bonus_ui(session: ClientSession, user_id: int) -> Tuple[str, Dict[str, Any]]:
    sub = await sb_get_subscriber(session, user_id)
    bal = int((sub or {}).get("bonus_balance") or 0)
    has_welcome = await aggregator.sb_has_bonus_code(session, user_id, "welcome_1000")
    txs = await aggregator.sb_list_bonus_transactions(session, user_id, limit=8)

    lines = [
        "💰 <b>Бонусный счёт Abhaz Band</b>\n",
        f"Доступно: <b>{_fmt_rub(bal)} ₽</b>\n",
        "<b>Как использовать бонусы:</b>",
        "• 1 бонус = 1 ₽.",
        "• Можно оплатить часть стоимости кемпа Abhaz Band или подбора велосипеда в Life Ride Life.",
        "• При любой заявке в помощнике баланс автоматически подтягивается — просто скажи организатору, что хочешь списать бонусы.\n",
    ]
    if txs:
        lines.append("<b>Последние операции:</b>")
        for tx in txs[:6]:
            amt = int(tx.get("amount") or 0)
            sign = f"+{_fmt_rub(amt)}" if amt > 0 else f"−{_fmt_rub(abs(amt))}"
            dt = _parse_iso_dt(tx.get("created_at"))
            dt_s = dt.strftime("%d.%m") if dt else ""
            note = html.escape((tx.get("note") or "").strip()[:80])
            lines.append(f"• <b>{sign} ₽</b> ({dt_s}) — {note}")
    else:
        lines.append("<i>Операций пока нет.</i>")

    kb_rows: List[List[Dict[str, Any]]] = []
    if not has_welcome:
        kb_rows.append([{"text": f"🎁 Забрать +{_fmt_rub(WELCOME_BONUS_AMOUNT)} ₽", "callback_data": "pf_claim_ob"}])
    kb_rows.append([
        {"text": "👤 В кабинет", "callback_data": "pf_home"},
        {"text": "🏠 Меню", "callback_data": "nav_overview"},
    ])
    return "\n".join(lines), {"inline_keyboard": kb_rows}


async def build_profile_slots_ui(session: ClientSession, user_id: int) -> Tuple[str, Dict[str, Any]]:
    all_slots = await supabase_list_user_slots_all(session, user_id, limit=20)
    ov_data = await get_overrides_cached(session)
    event_overrides = ov_data.get("events") or {}
    confirmed_slots = [s for s in all_slots if _is_slot_confirmed(s)]
    pending_slots = [s for s in all_slots if str(s.get("status") or "").strip().lower() == "pending"]

    if not confirmed_slots and not pending_slots:
        text = (
            "🏕 <b>Мои слоты Abhaz Band</b>\n\n"
            "Пока активных слотов нет.\n"
            "После записи и подтверждения участия в выезде или кемпе Abhaz Band здесь и во вкладке <b>«Мой кемп»</b> "
            "в Mini App откроются точка базы в Гагре, GPX-треки, тайминг и чек-лист подготовки."
        )
    else:
        lines: List[str] = ["🏕 <b>Мои слоты Abhaz Band</b>\n"]
        has_confirmed_weekend_ny = False

        if confirmed_slots:
            lines.append(f"<b>✅ Активные слоты ({len(confirmed_slots)}):</b>")
            for s in confirmed_slots:
                sid = str(s.get("slot_id") or "")
                if sid == "weekend_ny_2027":
                    has_confirmed_weekend_ny = True
                ser = _serialize_cabinet_slot(s, event_overrides=event_overrides)
                title = html.escape((s.get("slot_title") or sid).strip())
                stype = html.escape((s.get("slot_type") or "").strip())
                tot = int(ser.get("total_amount") or 0)
                paid = int(ser.get("paid_amount") or 0)
                tariff = (s.get("tariff_note") or "").strip()
                is_exempt = bool(ser.get("payment_exempt"))
                grp_lbl = _format_group_label(_extract_slot_group(s))
                lines.append(f"• <b>{title}</b> ({stype}) — ✅ Слот активен")
                if grp_lbl:
                    lines.append(f"  🚴 Группа: <b>{html.escape(grp_lbl)}</b>")
                elif tariff and not is_exempt:
                    lines.append(f"  🏷 Примечание: <i>{html.escape(tariff)}</i>")
                if not is_exempt:
                    if tot > 0:
                        rem = max(0, tot - paid)
                        if rem == 0:
                            lines.append(f"  💳 Оплачено полностью: <b>{_fmt_rub(paid)} ₽</b> ✅")
                        else:
                            lines.append(f"  💳 Внесено: <b>{_fmt_rub(paid)} ₽</b> из <b>{_fmt_rub(tot)} ₽</b>")
                            lines.append(f"  ⏳ Остаток к доплате: <b>{_fmt_rub(rem)} ₽</b>")
                    elif paid > 0:
                        lines.append(f"  💳 Внесено: <b>{_fmt_rub(paid)} ₽</b>")

            base_loc = get_base_location_info()
            lines.append("\n📍 <b>Точка базы в Гагре:</b>")
            lines.append(f"{html.escape(base_loc['text'])}")
            if base_loc.get("url"):
                lines.append(f"🗺 <a href=\"{html.escape(base_loc['url'])}\">Открыть точку базы на карте</a>")

            if has_confirmed_weekend_ny:
                lines.append("\n🎒 <b>Чек-лист «Взять с собой» (Weekend New Year 2027):</b>")
                for item in WEEKEND_NY_2027_CHECKLIST:
                    lines.append(f"▫️ {html.escape(item)}")

            payments = await aggregator.sb_list_slot_payments(session, telegram_id=user_id, limit=12)
            if payments:
                lines.append("\n<b>История платежей:</b>")
                for p in payments[:6]:
                    amt = int(p.get("amount") or 0)
                    sign = f"+{_fmt_rub(amt)}" if amt > 0 else f"−{_fmt_rub(abs(amt))}"
                    dt = _parse_iso_dt(p.get("created_at"))
                    dt_s = dt.strftime("%d.%m") if dt else ""
                    note = html.escape((p.get("note") or "").strip()[:60])
                    lines.append(f"• <b>{sign} ₽</b> ({dt_s}) — {note}")

        if pending_slots:
            if confirmed_slots:
                lines.append("")
            lines.append(f"<b>⏳ Заявки на подтверждении ({len(pending_slots)}):</b>")
            for s in pending_slots:
                title = html.escape((s.get("slot_title") or s.get("slot_id") or "").strip())
                grp_lbl = _format_group_label(_extract_slot_group(s))
                grp_part = f" • группа: <b>{html.escape(grp_lbl)}</b>" if grp_lbl else ""
                lines.append(f"• <b>{title}</b>{grp_part}\n  ⏳ Заявка отправлена, ждём подтверждения")
            if not confirmed_slots:
                lines.append("\n<i>После активации слота здесь и в Mini App откроются точка базы в Гагре, треки и чек-лист подготовки.</i>")

        text = "\n".join(lines)[:4000]

    cur_y, cur_m = get_allowed_months()[0]
    markup = {
        "inline_keyboard": [
            [{"text": "🚀 Открыть «Мой кемп» в Mini App", "web_app": {"url": f"{MINIAPP_URL}/?tab=my-camp"}}],
            [
                {"text": "📅 Календарь", "callback_data": f"nav_cal:{cur_y}:{cur_m}"},
                {"text": "🏕 Кемпы", "callback_data": "nav_camps:0"},
            ],
            [
                {"text": "👤 В кабинет", "callback_data": "pf_home"},
                {"text": "🏠 Меню", "callback_data": "nav_overview"},
            ],
        ]
    }
    return text, markup


def build_profile_region_ui(current_region: str) -> Tuple[str, Dict[str, Any]]:
    rows = [
        [{"text": f"{'✅ ' if k == current_region else ''}{lbl}", "callback_data": f"pf_set_reg:{k}"}]
        for k, lbl in DIGEST_REGIONS
    ]
    rows.append([{"text": "⬅️ Назад в кабинет", "callback_data": "pf_home"}])
    return "📍 <b>Выбери основной регион профиля:</b>", {"inline_keyboard": rows}


def build_profile_disciplines_ui(selected_profiles: List[str]) -> Tuple[str, Dict[str, Any]]:
    profs = selected_profiles or ["road", "gravel"]
    prof_row = [
        {"text": f"{'✅' if key in profs else '⬜'} {em} {title}", "callback_data": f"pf_prof_tog:{key}"}
        for key, em, title in RIDING_PROFILES
    ]
    return (
        "🚴 <b>Выбери свои дисциплины</b>\n\n"
        "По ним бот подбирает новости, железо и локальные выезды:",
        {"inline_keyboard": [prof_row, [{"text": "⬅️ Назад в кабинет", "callback_data": "pf_home"}]]},
    )


def get_concierge_menu_ui(sub: Optional[dict]) -> Tuple[str, Dict[str, Any]]:
    region = (sub.get("region") if sub else None) or "sochi_abhazia"
    region_label = REGION_LABELS.get(region, REGION_LABELS["sochi_abhazia"])
    profiles = _parse_profiles(sub.get("riding_profiles") if sub else None)
    profiles_str = ", ".join(PROFILE_META[p][1] for p in profiles if p in PROFILE_META)
    uname_disp = _get_user_display_name(sub)
    name_line = f"• Имя: <b>{html.escape(uname_disp)}</b>\n" if uname_disp else ""
    text = (
        "⚡ <b>Онлайн-помощник Abhaz Band</b>\n\n"
        f"{name_line}"
        f"• Твой регион: <b>{html.escape(region_label)}</b>\n"
        f"• Дисциплины: <b>{html.escape(profiles_str)}</b>\n\n"
        "Я умею подбирать выезды под твой регион, показывать живую вело-погоду, находить онлайн-гонки, "
        "рассчитывать питание на заезд, ставить напоминания в личку и подсказывать по кэмпам Abhaz Band.\n\n"
        "💬 <b>Просто напиши любой вопрос прямо сюда в чат</b> "
        "(например: <i>«Какие выезды по шоссе в эту субботу?»</i> или <i>«Напомни в пятницу в 18:00 про выезд»</i>) "
        "— или нажми готовый запрос ниже:"
    )
    markup = {
        "inline_keyboard": [
            [
                {"text": "🏁 Гонки и старты", "callback_data": "rc_open"},
                {"text": "🛣️ Шоссе на выходные", "callback_data": "ai_q:weekend_road"},
            ],
            [{"text": "💻 Ближайшие онлайн-заезды", "callback_data": "ai_q:online"}],
            [
                {"text": "🌤 Вело-погода", "callback_data": "ai_q:weather"},
                {"text": "⚡ Питание на заезд", "callback_data": "ai_q:nutrition"},
            ],
            [
                {"text": "🤝 Найти компаньона", "callback_data": "bd_board_me"},
                {"text": "🔔 Мои напоминания", "callback_data": "rem_list"},
            ],
            [
                {"text": "🎯 Найти своё", "callback_data": "sh_menu"},
                {"text": "🏕 Кемпы Abhaz Band", "callback_data": "ai_q:camps"},
            ],
            [
                {"text": f"📍 {region_label}", "callback_data": "dg_reg_menu"},
                {"text": "🏠 В меню", "callback_data": "nav_overview"},
            ],
        ]
    }
    return text, markup


def _build_concierge_reply_keyboard(
    action: str,
    include_region_btn: bool = False,
    is_outdoor_ride: bool = False,
    weather_city: Optional[str] = None,
    created_reminder_id: Optional[int] = None,
    quick_switch_region: Optional[str] = None,
    buddy_region: Optional[str] = None,
    matched_shops: Optional[List[dict]] = None,
    shops_cat: str = "all",
    shops_region: str = "sochi_abhazia",
) -> Dict[str, Any]:
    cur_y, cur_m = get_allowed_months()[0]
    rows: List[List[Dict[str, Any]]] = []

    if created_reminder_id:
        rows.append([
            {"text": "🗑 Отменить напоминание", "callback_data": f"rem_del:{created_reminder_id}"},
            {"text": "🔔 Мои напоминания", "callback_data": "rem_list"},
        ])

    if is_outdoor_ride:
        eff_city = weather_city if (weather_city and weather_city in WEATHER_LOCATIONS) else "gagra"
        c_short = WEATHER_LOCATIONS[eff_city]["short"]
        if action == "nutrition":
            rows.append([{"text": f"🌤 Погода ({c_short})", "callback_data": f"ai_wx:{eff_city}"}])
        else:
            rows.append([
                {"text": f"🌤 Погода ({c_short})", "callback_data": f"ai_wx:{eff_city}"},
                {"text": "⚡ Питание на заезд", "callback_data": "nt_start"},
            ])

    if matched_shops:
        cat_for_btn = shops_cat if shops_cat in shops.VALID_SHOP_CATS else "service"
        for s_item in matched_shops[:6]:
            sid = int(s_item.get("id") or 0)
            if not sid:
                continue
            s_in = set(shops._clean_cat_list(s_item.get("in_stock_categories")))
            s_ico = "⭐️ " if s_item.get("is_partner") else ("🔧 " if (shops_cat == "service" or "service" in s_in) else "📍 ")
            s_nm = str(s_item.get("name") or "")[:24]
            s_ct = (s_item.get("city") or "").strip()
            lbl = f"{s_ico}{s_nm} ({s_ct[:14]})" if s_ct else f"{s_ico}{s_nm}"
            rows.append([{"text": lbl, "callback_data": f"sh_view:{sid}:{cat_for_btn}:all"}])

    if action == "shops" or matched_shops:
        map_cat_q = urllib.parse.quote(shops_cat or "all")
        map_reg_q = urllib.parse.quote(shops_region or "sochi_abhazia")
        rows.append([
            {
                "text": "📍 Найти ближайшие на карте",
                "web_app": {"url": f"{MINIAPP_URL}/?tab=shops&cat={map_cat_q}&region={map_reg_q}&geo=1"},
            }
        ])
        rows.append([{"text": "🎯 Открыть «Найти своё»", "callback_data": "sh_menu"}])
    elif action == "buddies":
        bd_cb = f"bd_board:{buddy_region}" if (buddy_region and buddy_region in REGION_LABELS) else "bd_board_me"
        rows.append([{"text": "🤝 Найти компаньона", "callback_data": bd_cb}])
    elif action == "nutrition":
        rows.append([{"text": "⚡ Открыть калькулятор питания", "callback_data": "nt_start"}])
    elif action == "camps":
        rows.append([
            {"text": "🏕 Кэмпы", "callback_data": "nav_camps:0"},
            {"text": "🚀 В мини-аппе", "web_app": {"url": f"{MINIAPP_URL}/?tab=camps"}},
        ])
    elif action == "calendar":
        rows.append([
            {"text": "📅 Календарь", "callback_data": f"nav_cal:{cur_y}:{cur_m}"},
            {"text": "🚀 В мини-аппе", "web_app": {"url": f"{MINIAPP_URL}/?tab=calendar"}},
        ])
    elif action == "digest":
        rows.append([{"text": "📰 Настроить велодайджест", "callback_data": "dg_menu"}])
    elif action == "region":
        rows.append([{"text": "📍 Сменить регион", "callback_data": "dg_reg_menu"}])
    elif action == "liferidelife":
        rows.append([{"text": "🚲 Подбор в Life Ride Life", "url": "https://t.me/liferidelife_bot/app"}])
    elif action == "piti4":
        rows.append([{"text": "💬 Написать организатору (@Piti4)", "url": "https://t.me/Piti4"}])

    if quick_switch_region and quick_switch_region in REGION_SHORT_ACCUSATIVE:
        acc_lbl = REGION_SHORT_ACCUSATIVE[quick_switch_region]
        rows.append([{"text": f"📍 Сделать {acc_lbl} основным", "callback_data": f"dg_set_reg_quick:{quick_switch_region}"}])
    elif include_region_btn and action != "region":
        rows.append([{"text": "📍 Сменить регион", "callback_data": "dg_reg_menu"}])

    rows.append([
        {"text": "⚡ Быстрые запросы", "callback_data": "ai_menu"},
        {"text": "🏠 Меню", "callback_data": "nav_overview"},
    ])
    return {"inline_keyboard": rows}


async def handle_concierge_query(
    session: ClientSession,
    chat_id: int,
    user: dict,
    query_text: str,
    thread_id: Optional[int] = None,
) -> None:
    """Гибкий маршрутизатор свободных вопросов райдера (0-токенный роутер + Gemini + самообучение)."""
    user_id = int(user.get("id") or chat_id)
    await sb_ensure_subscriber(session, user)
    sub = await sb_get_subscriber(session, user_id)
    user_region = (sub.get("region") if sub else None) or "sochi_abhazia"
    user_region_label = REGION_LABELS.get(user_region, REGION_LABELS["sochi_abhazia"])
    user_profiles = _parse_profiles(sub.get("riding_profiles") if sub else None)
    user_name = _get_user_display_name(sub, user)

    low = (query_text or "").strip().lower()

    # 1. Мгновенный слой (0 токенов Gemini) — прямые инструменты
    has_nut_word = any(w in low for w in ("питани", "гел", "углевод", "изотоник"))
    has_calc_word = any(w in low for w in ("посчита", "рассчита", "калькулятор", "на гонк", "на заезд", "на кэмп", "сколько"))
    if has_nut_word and has_calc_word:
        nutrition.CALC_STATE[user_id] = {}
        t_calc, m_calc = nutrition.get_step1_format_ui()
        await send_message(
            session,
            chat_id,
            "⚡ Запускаю калькулятор питания — ответь на 3 коротких вопроса кнопками ниже:\n\n" + t_calc,
            reply_markup=m_calc,
            message_thread_id=thread_id,
        )
        return

    if any(p in low for p in ("сменить регион", "поменять регион", "поменяй регион", "смени город", "поменять город")):
        t_reg, m_reg = get_digest_region_ui(user_region)
        await send_message(session, chat_id, t_reg, reply_markup=m_reg, message_thread_id=thread_id)
        return

    if any(p in low for p in ("настрой дайджест", "настроить дайджест", "изменить время доставки", "выбрать рубрики")):
        t_dg, m_dg = get_digest_settings_ui(sub)
        await send_message(session, chat_id, t_dg, reply_markup=m_dg, message_thread_id=thread_id)
        return

    if is_digest_schedule_query(low):
        t_sch, m_sch = await build_digest_schedule_ui(session, user_id, low)
        await send_message(session, chat_id, t_sch, reply_markup=m_sch, message_thread_id=thread_id)
        return

    if is_capabilities_query(low):
        t_cap, m_cap = get_capabilities_ui(user_name, user_region_label)
        await send_message(session, chat_id, t_cap, reply_markup=m_cap, message_thread_id=thread_id)
        return

    if is_weather_query(low):
        city_key = detect_weather_city(low, user_region)
        try:
            await tg_request(session, "sendChatAction", {"chat_id": chat_id, "action": "typing"})
        except Exception:
            pass
        wx_text, wx_err = await fetch_cycling_weather(session, city_key)
        if wx_text:
            await send_message(
                session,
                chat_id,
                wx_text,
                reply_markup=build_weather_keyboard(city_key),
                message_thread_id=thread_id,
            )
            return
        logging.warning(f"Weather fetch failed ({city_key}): {wx_err}")
        c_title = WEATHER_LOCATIONS.get(city_key, WEATHER_LOCATIONS["gagra"])["title"]
        await send_message(
            session,
            chat_id,
            f"⚠️ <b>Не удалось загрузить прогноз для {html.escape(c_title)}</b> — погодные сервисы временно не отвечают.\n\n"
            "Попробуй нажать на город ниже через пару секунд:",
            reply_markup=build_weather_keyboard(city_key),
            message_thread_id=thread_id,
        )
        return

    if any(p in low for p in ("мои напоминани", "список напоминан", "покажи напоминан", "какие напоминан")):
        t_rem, m_rem = await build_user_reminders_ui(session, user_id)
        await send_message(session, chat_id, t_rem, reply_markup=m_rem, message_thread_id=thread_id)
        return

    if is_buddy_query(low):
        target_reg = detect_explicit_region(low) or user_region
        t_bd, m_bd = await build_buddies_board_ui(session, user_id, target_reg)
        await send_message(session, chat_id, t_bd, reply_markup=m_bd, message_thread_id=thread_id)
        return

    if any(p in low for p in ("личный кабинет", "мой профиль", "мой аккаунт", "открой профиль")) or low == "профиль":
        t_pf, m_pf = await build_profile_ui(session, user_id, user)
        await send_message(session, chat_id, t_pf, reply_markup=m_pf, message_thread_id=thread_id)
        return

    if any(p in low for p in ("мои бонус", "мой баланс", "сколько бонус", "бонусный счёт", "бонусный счет")):
        t_bn, m_bn = await build_bonus_ui(session, user_id)
        await send_message(session, chat_id, t_bn, reply_markup=m_bn, message_thread_id=thread_id)
        return

    # Управление профилем живой фразой (0 токенов Gemini)
    new_nat_name = parse_natural_name_change(query_text)
    if new_nat_name:
        await sb_update_subscriber(session, user_id, {"first_name": new_nat_name})
        await send_message(
            session,
            chat_id,
            f"✅ Договорились, <b>{html.escape(new_nat_name)}</b>! Теперь буду обращаться к тебе именно так.",
            reply_markup={
                "inline_keyboard": [
                    [
                        {"text": "⚡ Быстрые запросы", "callback_data": "ai_menu"},
                        {"text": "🏠 Меню", "callback_data": "nav_overview"},
                    ]
                ]
            },
            message_thread_id=thread_id,
        )
        return

    new_nat_reg = parse_natural_region_change(low)
    if new_nat_reg and new_nat_reg in REGION_LABELS:
        await sb_update_subscriber(session, user_id, {"region": new_nat_reg})
        new_reg_lbl = REGION_LABELS[new_nat_reg]
        def_city = REGION_TO_DEFAULT_WEATHER_CITY.get(new_nat_reg, "gagra")
        await send_message(
            session,
            chat_id,
            f"📍 Готово! Твой основной регион теперь — <b>{html.escape(new_reg_lbl)}</b>.\n\n"
            "Теперь я автоматически ищу выезды, вело-погоду и локальный дайджест по нему. "
            "А если понадобится другой город — просто назови его в вопросе!",
            reply_markup={
                "inline_keyboard": [
                    [
                        {"text": f"🌤 Погода ({WEATHER_LOCATIONS[def_city]['short']})", "callback_data": f"ai_wx:{def_city}"},
                        {"text": "🏠 Меню", "callback_data": "nav_overview"},
                    ]
                ]
            },
            message_thread_id=thread_id,
        )
        return

    new_nat_hour = parse_natural_digest_hour_change(low)
    if new_nat_hour is not None:
        await sb_update_subscriber(session, user_id, {"digest_hour": new_nat_hour, "digest_enabled": True})
        await send_message(
            session,
            chat_id,
            f"⏰ Готово! Поставил доставку велодайджеста на <b>{new_nat_hour:02d}:00 МСК</b>.",
            reply_markup={
                "inline_keyboard": [
                    [
                        {"text": "📰 Настройки дайджеста", "callback_data": "dg_menu"},
                        {"text": "🏠 Меню", "callback_data": "nav_overview"},
                    ]
                ]
            },
            message_thread_id=thread_id,
        )
        return

    # 2. Умный антиспам перед обращением к Gemini
    allowed, _reason, deny_msg = check_concierge_spam(user_id, query_text)
    if not allowed:
        await send_message(
            session,
            chat_id,
            deny_msg,
            reply_markup=_build_concierge_reply_keyboard("none"),
            message_thread_id=thread_id,
        )
        return

    # Показываем статус «печатает…»
    try:
        await tg_request(session, "sendChatAction", {"chat_id": chat_id, "action": "typing"})
    except Exception:
        pass

    if not RIDES_DATA and not CAMPS_DATA:
        await load_remote_data()

    knowledge_items = await aggregator.sb_list_knowledge(session, active_only=True, limit=30)
    recent_digests = await aggregator.sb_list_digests_context(session, limit=16)
    shops_list = await shops.sb_list_shops(session, active_only=True, limit=60)

    explicit_region = detect_explicit_region(low)
    effective_region = explicit_region or user_region
    effective_region_label = REGION_LABELS.get(effective_region, user_region_label)

    chat_hist = get_concierge_history(user_id)
    record_concierge_ai_call(user_id, query_text)
    answer_text, action, gap_info, extras, err = await aggregator.answer_concierge_question(
        session=session,
        user_question=query_text,
        user_region=effective_region,
        user_region_label=effective_region_label,
        user_profiles=user_profiles,
        knowledge_items=knowledge_items,
        recent_digests=recent_digests,
        camps_data=CAMPS_DATA,
        rides_data=RIDES_DATA,
        chat_history=chat_hist,
        user_name=user_name,
        explicit_query_region=explicit_region,
        shops_blob=shops.format_shops_context(shops_list, user_region=effective_region),
    )

    if err or not answer_text:
        logging.warning(f"Concierge error for {user_id}: {err}")
        fb_cat = "all"
        if any(w in low for w in ("мастерск", "сервис", "ремонт", "то ", "почин", "настро")):
            fb_cat = "service"
        elif any(w in low for w in ("колес", "колёс", "покрыш", "обод", "резин")):
            fb_cat = "wheels"
        elif any(w in low for w in ("запчаст", "комплектующ", "трансмисс", "переключ", "di2", "axs", "цеп")):
            fb_cat = "parts"
        elif any(w in low for w in ("экип", "шлем", "туфл", "одежд", "очк", "джерси")):
            fb_cat = "gear"
        elif any(w in low for w in ("питани", "гел", "изотон", "батонч")):
            fb_cat = "nutrition"
        elif any(w in low for w in ("велосип", "вел ", "байк", "рам")):
            fb_cat = "bikes"

        fb_shops: List[dict] = []
        fb_action = "none"
        is_shop_intent = (
            fb_cat in ("service", "wheels", "parts", "gear")
            or any(w in low for w in ("магазин", "купить", "где взять", "мастерск", "сервис", "ремонт", "почин"))
        )
        if is_shop_intent:
            fb_action = "shops"
            seen_fb = set()
            # 1) Сначала ищем по явному городу в запросе
            for s_row in shops_list or []:
                if not s_row.get("is_active", True):
                    continue
                sid = int(s_row.get("id") or 0)
                if not sid or sid in seen_fb:
                    continue
                s_city = str(s_row.get("city") or "").strip().lower()
                if len(s_city) < 3:
                    continue
                city_stem = s_city[:-1] if len(s_city) >= 5 else s_city
                if city_stem not in low:
                    continue
                if fb_cat != "all":
                    s_cats = set(shops._clean_cat_list(s_row.get("in_stock_categories"))) | set(
                        shops._clean_cat_list(s_row.get("on_order_categories"))
                    )
                    if fb_cat not in s_cats:
                        continue
                seen_fb.add(sid)
                fb_shops.append(s_row)
            # 2) Если город не совпал — берём по активному региону + категории
            if not fb_shops:
                for s_row in shops_list or []:
                    if not s_row.get("is_active", True):
                        continue
                    sid = int(s_row.get("id") or 0)
                    if not sid or sid in seen_fb:
                        continue
                    s_reg = str(s_row.get("region") or "all").strip().lower()
                    if s_reg != effective_region:
                        continue
                    if fb_cat != "all":
                        s_cats = set(shops._clean_cat_list(s_row.get("in_stock_categories"))) | set(
                            shops._clean_cat_list(s_row.get("on_order_categories"))
                        )
                        if fb_cat not in s_cats:
                            continue
                    seen_fb.add(sid)
                    fb_shops.append(s_row)
        elif any(w in low for w in ("кэмп", "кемп", "сбор")):
            fb_action = "camps"
        elif any(w in low for w in ("выезд", "заезд", "календар", "гонк", "фестивал", "выходн", "суббот", "воскрес")):
            fb_action = "calendar"
        elif any(w in low for w in ("подбор", "ростовк", "геометр", "ett", "liferidelife", "life ride")):
            fb_action = "liferidelife"
        elif any(w in low for w in ("питани", "гел", "изотон", "углевод")):
            fb_action = "nutrition"
        elif any(w in low for w in ("попутчик", "компаньон", "с кем кат")):
            fb_action = "buddies"
        elif any(w in low for w in ("дайджест", "новост", "рубрик")):
            fb_action = "digest"

        fb_text = (
            "⚠️ ИИ-помощник сейчас немного перегружен, но я уже подобрал подходящие точки по твоему запросу — открывай карточки или карту ниже:"
            if fb_shops
            else "⚠️ Помощник сейчас немного перегружен — попробуй повторить вопрос через минуту или открой нужный раздел кнопками ниже:"
        )
        await send_message(
            session,
            chat_id,
            fb_text,
            reply_markup=_build_concierge_reply_keyboard(
                fb_action,
                buddy_region=effective_region,
                matched_shops=fb_shops,
                shops_cat=fb_cat,
                shops_region=effective_region,
            ),
            message_thread_id=thread_id,
        )
        return

    append_concierge_history(user_id, query_text, answer_text)

    # 3. Персональное напоминание, если пользователь попросил напомнить
    created_rem_id: Optional[int] = None
    rem_extra_note = ""
    rem_req = extras.get("reminder") if isinstance(extras, dict) else None
    if isinstance(rem_req, dict):
        dt_msk = _parse_msk_reminder_dt(rem_req.get("remind_at_msk") or "")
        now_msk = datetime.datetime.now(MSK_TZ)
        if dt_msk and dt_msk > (now_msk + datetime.timedelta(seconds=45)):
            active_rems = await aggregator.sb_list_user_reminders(session, user_id, status="pending", limit=USER_REMINDERS_MAX_ACTIVE + 1)
            if user_id != ADMIN_ID and len(active_rems) >= USER_REMINDERS_MAX_ACTIVE:
                rem_extra_note = (
                    f"\n\n⚠️ <i>Достигнут лимит активных напоминаний ({USER_REMINDERS_MAX_ACTIVE}). "
                    "Удали лишние в разделе «🔔 Мои напоминания».</i>"
                )
            else:
                rem_city = rem_req.get("city_key") or detect_explicit_weather_city(low)
                if not rem_city and rem_req.get("is_ride"):
                    rem_city = REGION_TO_DEFAULT_WEATHER_CITY.get(user_region, "gagra")
                saved_rem, rem_err = await aggregator.sb_add_user_reminder(
                    session=session,
                    user_id=user_id,
                    chat_id=chat_id,
                    title=rem_req["title"],
                    remind_at_iso=dt_msk.astimezone(datetime.timezone.utc).isoformat(),
                    kind="ride" if rem_req.get("is_ride") else "custom",
                    city_key=rem_city,
                )
                if saved_rem:
                    created_rem_id = int(saved_rem["id"])
                    rem_extra_note = (
                        f"\n\n🔔 <b>Напоминание сохранено:</b> {_format_msk_reminder_dt(dt_msk)} — "
                        f"<i>{html.escape(rem_req['title'])}</i>"
                    )
                else:
                    logging.warning(f"Failed to save concierge reminder for {user_id}: {rem_err}")
                    rem_extra_note = "\n\n⚠️ <i>Не удалось сохранить напоминание в базу — попробуй чуть позже.</i>"
        elif dt_msk:
            rem_extra_note = "\n\n⚠️ <i>Указанное время уже прошло — напиши будущую дату/время по МСК, и я сразу поставлю напоминание.</i>"

    # 4. Петля самообучения: если помощнику не хватило данных — фиксируем пробел под фактическим регионом запроса
    if gap_info and gap_info.get("needed") and not created_rem_id:
        await aggregator.sb_log_concierge_gap(
            session=session,
            user_id=user_id,
            username=user.get("username") or "",
            region=effective_region,
            question=query_text,
            reason_type=gap_info.get("reason_type") or "knowledge",
            reason_note=gap_info.get("reason_note") or "",
        )

    is_outdoor = bool(extras.get("is_outdoor_ride")) if isinstance(extras, dict) else False
    # Приоритет города для кнопки погоды: 1) явно названный в запросе -> 2) определённый консьержем (с учётом диалога) -> 3) активный регион
    eff_weather_city = (
        detect_explicit_weather_city(low)
        or (extras.get("weather_city") if isinstance(extras, dict) else None)
        or REGION_TO_DEFAULT_WEATHER_CITY.get(effective_region, "gagra")
    )

    is_geo_q = any(
        w in low
        for w in ("выезд", "заезд", "суббот", "воскрес", "выходн", "клуб", "город", "регион", "акци", "скидк", "коферайд", "где кат")
    )
    # Автоматически находим упомянутые в ответе точки из базы shops для кнопок быстрого просмотра
    detected_shops_cat = "all"
    if any(w in low for w in ("мастерск", "сервис", "ремонт", "то ", "почин", "настро")):
        detected_shops_cat = "service"
    elif any(w in low for w in ("колес", "колёс", "покрыш", "обод", "резин")):
        detected_shops_cat = "wheels"
    elif any(w in low for w in ("запчаст", "комплектующ", "трансмисс", "переключ", "di2", "axs", "цеп")):
        detected_shops_cat = "parts"
    elif any(w in low for w in ("экип", "шлем", "туфл", "одежд", "очк", "джерси")):
        detected_shops_cat = "gear"
    elif any(w in low for w in ("питани", "гел", "изотон", "батонч")):
        detected_shops_cat = "nutrition"
    elif any(w in low for w in ("велосип", "вел ", "байк", "рам")):
        detected_shops_cat = "bikes"

    ans_low = (answer_text or "").lower()
    matched_shops: List[dict] = []
    seen_sids = set()
    for s_row in shops_list or []:
        if not s_row.get("is_active", True):
            continue
        s_name = str(s_row.get("name") or "").strip()
        if len(s_name) < 3:
            continue
        if s_name.lower() in ans_low:
            sid = int(s_row.get("id") or 0)
            if sid and sid not in seen_sids:
                seen_sids.add(sid)
                matched_shops.append(s_row)

    # Страховка: если пользователь явно назвал город (напр. Адлер, Сочи, Сириус) и категорию —
    # добавляем все подходящие точки этого города в кнопки, даже если ИИ пропустил одну из них
    if (action == "shops" or matched_shops) and shops_list:
        for s_row in shops_list:
            if not s_row.get("is_active", True):
                continue
            sid = int(s_row.get("id") or 0)
            if not sid or sid in seen_sids:
                continue
            s_city = str(s_row.get("city") or "").strip().lower()
            if len(s_city) < 3:
                continue
            # Сравниваем основу названия города (адлер -> адлер, соч -> соч, москв -> москв)
            city_stem = s_city[:-1] if len(s_city) >= 5 else s_city
            if city_stem not in low:
                continue
            if detected_shops_cat != "all":
                s_cats = set(shops._clean_cat_list(s_row.get("in_stock_categories"))) | set(
                    shops._clean_cat_list(s_row.get("on_order_categories"))
                )
                if detected_shops_cat not in s_cats:
                    continue
            seen_sids.add(sid)
            matched_shops.append(s_row)

    quick_switch_reg = explicit_region if (explicit_region and explicit_region != user_region) else None
    micro_tip = _next_concierge_tip(user_id)
    footer = f"\n\n<i>{html.escape(micro_tip)}</i>"
    full_reply = f"⚡ <b>Помощник Abhaz Band</b>\n\n{html.escape(answer_text)}{rem_extra_note}{footer}"
    await send_message(
        session,
        chat_id,
        full_reply[:4050],
        reply_markup=_build_concierge_reply_keyboard(
            action,
            include_region_btn=is_geo_q,
            is_outdoor_ride=is_outdoor,
            weather_city=eff_weather_city,
            created_reminder_id=created_rem_id,
            quick_switch_region=quick_switch_reg,
            buddy_region=effective_region,
            matched_shops=matched_shops,
            shops_cat=detected_shops_cat,
            shops_region=effective_region,
        ),
        message_thread_id=thread_id,
    )


# ==================== АДМИН-CRM: РАЙДЕРЫ, БОНУСЫ И ПОПУТЧИКИ ====================
def _short_region_tag(reg_key: Optional[str]) -> str:
    lbl = REGION_LABELS.get((reg_key or "").strip().lower(), "")
    if not lbl:
        return "—"
    parts = lbl.split()
    return parts[1] if len(parts) > 1 else lbl


async def build_admin_riders_home_ui(session: ClientSession) -> Tuple[str, Dict[str, Any]]:
    st = await aggregator.sb_get_riders_summary(session)
    recent = st.get("recent_riders") or []
    text = (
        "👥 <b>Райдеры и бонусы Abhaz Band</b>\n\n"
        f"• Активных подписчиков: <b>{st['total_active']}</b>\n"
        f"• Прошли знакомство: <b>{st['onboarding_done']}</b>\n"
        f"• Активировали +1 000 ₽: <b>{st['welcome_claimed']}</b>\n"
        f"• Бонусов на руках: <b>{_fmt_rub(st['total_bonus'])} ₽</b>\n\n"
        "<i>Последние активные райдеры (нажми на любого для управления бонусами):</i>"
    )
    kb_rows: List[List[Dict[str, Any]]] = [
        [
            {"text": "🔍 Найти райдера", "callback_data": "adm_usr_search"},
            {"text": "💳 Оплаты по слотам", "callback_data": "adm_slot_pay_all"},
        ],
        [
            {"text": "📜 Журнал бонусов", "callback_data": "adm_bonus_log"},
        ],
    ]
    for r in recent[:10]:
        uid = int(r["user_id"])
        name_part = _clean_display_name(r.get("first_name")) or (f"@{r['username']}" if r.get("username") else f"ID {uid}")
        bal = int(r.get("bonus_balance") or 0)
        reg_t = _short_region_tag(r.get("region"))
        kb_rows.append([
            {
                "text": f"👤 {name_part[:20]} • {reg_t} • {_fmt_rub(bal)} ₽",
                "callback_data": f"adm_usr_view:{uid}",
            }
        ])
    kb_rows.append([
        {"text": "🔄 Обновить", "callback_data": "adm_usr_home"},
        {"text": "⬅️ Назад в панель", "callback_data": "sys_status"},
    ])
    return text, {"inline_keyboard": kb_rows}


async def build_admin_rider_card_ui(session: ClientSession, target_uid: int) -> Tuple[str, Dict[str, Any]]:
    sub = await sb_get_subscriber(session, target_uid)
    if not sub:
        return (
            f"⚠️ <b>Райдер <code>{target_uid}</code> не найден в базе subscribers.</b>",
            {
                "inline_keyboard": [
                    [{"text": "👥 К списку райдеров", "callback_data": "adm_usr_home"}],
                    [{"text": "🏠 В панель", "callback_data": "sys_status"}],
                ]
            },
        )
    name = _clean_display_name(sub.get("first_name")) or "Без имени"
    uname_str = f"@{sub['username']}" if sub.get("username") else "скрыт"
    reg_lbl = REGION_LABELS.get(sub.get("region") or "", sub.get("region") or "—")
    profs = _parse_profiles(sub.get("riding_profiles"))
    profs_str = ", ".join(PROFILE_META[p][1] for p in profs if p in PROFILE_META)
    bal = int(sub.get("bonus_balance") or 0)
    ob_mark = "✅ пройден" if sub.get("onboarding_done") else "⏳ не пройден"
    blk_mark = " 🚫 заблокировал бота" if sub.get("is_blocked") else ""

    slots = await aggregator.sb_list_user_slots(session, target_uid, status="confirmed", limit=10)
    rems = await aggregator.sb_list_user_reminders(session, target_uid, status="pending", limit=10)
    buddies = await aggregator.sb_list_ride_buddies(session, user_id=target_uid, limit=5)
    txs = await aggregator.sb_list_bonus_transactions(session, target_uid, limit=5)

    club_disc = int(sub.get("club_discount_pct") or 0)
    club_lvl_lbl = kit_order.format_club_level(club_disc)
    lines = [
        f"👤 <b>Карточка райдера — {html.escape(name)}</b>{blk_mark}\n",
        f"• ID: <code>{target_uid}</code> • {html.escape(uname_str)}",
        f"• 🏅 Статус / скидка: <b>{html.escape(club_lvl_lbl)}</b>",
        f"• 💰 Бонусный баланс: <b>{_fmt_rub(bal)} ₽</b>",
        f"• 📍 Регион: <b>{html.escape(reg_lbl)}</b>",
        f"• 🚴 Профиль: <b>{html.escape(profs_str)}</b>",
        f"• 👋 Онбординг: {ob_mark}",
        f"• 🏕 Слоты: <b>{len(slots)}</b> • 🔔 Напоминания: <b>{len(rems)}</b> • 🤝 Попутчики: <b>{len(buddies)}</b>",
    ]
    if slots:
        slot_titles = ", ".join(html.escape((s.get("slot_title") or s.get("slot_id") or "")[:40]) for s in slots[:3])
        lines.append(f"• Подтверждено: <i>{slot_titles}</i>")
        for s in slots[:3]:
            s_tot = int(s.get("total_amount") or 0)
            s_paid = int(s.get("paid_amount") or 0)
            s_tar = (s.get("tariff_note") or "").strip()
            if s_tot > 0 or s_paid > 0 or s_tar:
                s_rem = max(0, s_tot - s_paid)
                tar_part = f" • {html.escape(s_tar)}" if s_tar else ""
                if s_tot > 0:
                    rem_part = " ✅" if s_rem == 0 else f" (остаток: <b>{_fmt_rub(s_rem)} ₽</b>)"
                    lines.append(f"  💳 Оплата: <b>{_fmt_rub(s_paid)} / {_fmt_rub(s_tot)} ₽</b>{rem_part}{tar_part}")
                else:
                    lines.append(f"  💳 Внесено: <b>{_fmt_rub(s_paid)} ₽</b>{tar_part}")
    if txs:
        lines.append("\n<b>Последние бонусные операции:</b>")
        for tx in txs[:5]:
            amt = int(tx.get("amount") or 0)
            sign = f"+{_fmt_rub(amt)}" if amt > 0 else f"−{_fmt_rub(abs(amt))}"
            dt = _parse_iso_dt(tx.get("created_at"))
            dt_s = dt.strftime("%d.%m") if dt else ""
            note = html.escape((tx.get("note") or "").strip()[:65])
            lines.append(f"• <b>{sign} ₽</b> ({dt_s}) — {note}")

    kb_rows: List[List[Dict[str, Any]]] = [
        [
            {"text": "+500 ₽", "callback_data": f"adm_bn_q:{target_uid}:500"},
            {"text": "+1 000 ₽", "callback_data": f"adm_bn_q:{target_uid}:1000"},
        ],
        [
            {"text": "−500 ₽", "callback_data": f"adm_bn_q:{target_uid}:-500"},
            {"text": "−1 000 ₽", "callback_data": f"adm_bn_q:{target_uid}:-1000"},
        ],
        [{"text": "✏️ Своя сумма бонусов", "callback_data": f"adm_bn_custom:{target_uid}"}],
        [
            {"text": f"{'✅ ' if club_disc == 10 else ''}🏅 Клуб −10%", "callback_data": f"adm_disc_set:{target_uid}:10"},
            {"text": f"{'✅ ' if club_disc == 15 else ''}🏆 VIP −15%", "callback_data": f"adm_disc_set:{target_uid}:15"},
            {"text": f"{'✅ ' if club_disc == 0 else ''}⬜ 0%", "callback_data": f"adm_disc_set:{target_uid}:0"},
        ],
    ]
    if slots:
        if len(slots) == 1:
            kb_rows.append([{"text": "💳 Оплата по слоту", "callback_data": f"adm_sp_view:{slots[0]['id']}"}])
        else:
            kb_rows.append([{"text": f"💳 Оплата по слотам ({len(slots)})", "callback_data": f"adm_sp_pick:{target_uid}"}])
    if sub.get("username"):
        kb_rows.append([{"text": f"💬 Написать @{sub['username']}", "url": f"https://t.me/{sub['username']}"}])
    kb_rows.append([
        {"text": "👥 К райдерам", "callback_data": "adm_usr_home"},
        {"text": "🏠 В панель", "callback_data": "sys_status"},
    ])
    return "\n".join(lines)[:4000], {"inline_keyboard": kb_rows}


async def build_admin_bonus_log_ui(session: ClientSession) -> Tuple[str, Dict[str, Any]]:
    txs = await aggregator.sb_list_recent_bonus_transactions_all(session, limit=15)
    if not txs:
        return (
            "📜 <b>Журнал бонусных операций пуст.</b>",
            {
                "inline_keyboard": [
                    [{"text": "⬅️ К райдерам и бонусам", "callback_data": "adm_usr_home"}],
                    [{"text": "🏠 В панель", "callback_data": "sys_status"}],
                ]
            },
        )
    lines = [f"📜 <b>Последние бонусные операции клуба ({len(txs)})</b>\n"]
    for tx in txs:
        uid = int(tx.get("user_id") or 0)
        amt = int(tx.get("amount") or 0)
        sign = f"+{_fmt_rub(amt)}" if amt > 0 else f"−{_fmt_rub(abs(amt))}"
        dt = _parse_iso_dt(tx.get("created_at"))
        dt_s = dt.strftime("%d.%m %H:%M") if dt else ""
        who = _clean_display_name(tx.get("first_name")) or (f"@{tx['username']}" if tx.get("username") else f"ID {uid}")
        note = html.escape((tx.get("note") or "").strip()[:55])
        lines.append(f"• <b>{sign} ₽</b> • {html.escape(who)} (<code>{uid}</code>) • {dt_s}\n  <i>{note}</i>")
    markup = {
        "inline_keyboard": [
            [
                {"text": "🔄 Обновить", "callback_data": "adm_bonus_log"},
                {"text": "⬅️ К райдерам", "callback_data": "adm_usr_home"},
            ],
            [{"text": "🏠 В панель", "callback_data": "sys_status"}],
        ]
    }
    return "\n".join(lines)[:4000], markup


async def _notify_rider_slot_payment(
    session: ClientSession,
    slot: dict,
    delta: int,
    note: str,
) -> None:
    """Отправляет райдеру уведомление в ЛС о зачислении оплаты по слоту."""
    t_uid = int(slot.get("telegram_id") or 0)
    if not t_uid:
        return
    title = html.escape((slot.get("slot_title") or slot.get("slot_id") or "Слот Abhaz Band").strip())
    tariff = (slot.get("tariff_note") or "").strip()
    tot = int(slot.get("total_amount") or 0)
    paid = int(slot.get("paid_amount") or 0)
    sign = f"+{_fmt_rub(delta)}" if delta > 0 else f"−{_fmt_rub(abs(delta))}"
    tariff_line = f"• Тариф: <i>{html.escape(tariff)}</i>\n" if tariff else ""
    if tot > 0:
        rem = max(0, tot - paid)
        status_line = (
            "• Статус: <b>Оплачено полностью ✅</b>"
            if rem == 0
            else f"• Остаток к доплате: <b>{_fmt_rub(rem)} ₽</b>"
        )
        total_line = f"• Итого внесено: <b>{_fmt_rub(paid)} ₽ из {_fmt_rub(tot)} ₽</b>\n{status_line}"
    else:
        total_line = f"• Итого внесено: <b>{_fmt_rub(paid)} ₽</b>"

    msg = (
        f"💳 <b>Зачислена оплата — {title}</b>\n\n"
        f"{tariff_line}"
        f"• Внесено сейчас: <b>{sign} ₽</b> ({html.escape(note)})\n"
        f"{total_line}"
    )
    try:
        await send_message_to_user_topic(
            session,
            t_uid,
            "slots",
            msg,
            reply_markup={
                "inline_keyboard": [
                    [
                        {"text": "🏕 Мои слоты", "callback_data": "pf_slots"},
                        {"text": "👤 Личный кабинет", "callback_data": "pf_home"},
                    ]
                ]
            },
        )
    except Exception as exc:
        logging.warning(f"_notify_rider_slot_payment({t_uid}) error: {exc}")


async def build_admin_slot_payment_ui(session: ClientSession, slot_row_id: int) -> Tuple[str, Dict[str, Any]]:
    slot = await aggregator.sb_get_user_slot_by_id(session, slot_row_id)
    if not slot:
        return (
            f"⚠️ Слот #{slot_row_id} не найден.",
            {"inline_keyboard": [[{"text": "💳 Все оплаты", "callback_data": "adm_slot_pay_all"}]]},
        )
    t_uid = int(slot["telegram_id"])
    sub = await sb_get_subscriber(session, t_uid)
    r_name = _clean_display_name((sub or {}).get("first_name")) or (f"@{slot['username']}" if slot.get("username") else f"ID {t_uid}")
    title = (slot.get("slot_title") or slot.get("slot_id") or "").strip()
    tariff = (slot.get("tariff_note") or "").strip() or "не указан"
    tot = int(slot.get("total_amount") or 0)
    paid = int(slot.get("paid_amount") or 0)
    rem = max(0, tot - paid) if tot > 0 else 0
    txs = await aggregator.sb_list_slot_payments(session, slot_row_id=slot_row_id, limit=8)

    lines = [
        f"💳 <b>Оплата по слоту — {html.escape(r_name)}</b>\n",
        f"• Программа: <b>{html.escape(title)}</b>",
        f"• Тариф: <i>{html.escape(tariff)}</i>",
        f"• Общая стоимость: <b>{_fmt_rub(tot)} ₽</b>" if tot > 0 else "• Общая стоимость: <i>не задана</i>",
        f"• Внесено: <b>{_fmt_rub(paid)} ₽</b>",
    ]
    if tot > 0:
        if rem == 0:
            lines.append("• Остаток: <b>0 ₽ (оплачено полностью ✅)</b>")
        else:
            lines.append(f"• Остаток к доплате: <b>{_fmt_rub(rem)} ₽</b>")

    if txs:
        lines.append("\n<b>История платежей по слоту:</b>")
        for p in txs[:6]:
            amt = int(p.get("amount") or 0)
            sign = f"+{_fmt_rub(amt)}" if amt > 0 else f"−{_fmt_rub(abs(amt))}"
            dt = _parse_iso_dt(p.get("created_at"))
            dt_s = dt.strftime("%d.%m") if dt else ""
            note = html.escape((p.get("note") or "").strip()[:60])
            lines.append(f"• <b>{sign} ₽</b> ({dt_s}) — {note}")

    kb_rows: List[List[Dict[str, Any]]] = [
        [{"text": "✏️ Задать стоимость и тариф", "callback_data": f"adm_sp_terms:{slot_row_id}"}],
        [{"text": "➕ Внести оплату", "callback_data": f"adm_sp_add:{slot_row_id}"}],
    ]
    if rem > 0:
        kb_rows.append([{"text": f"✅ Закрыть остаток ({_fmt_rub(rem)} ₽)", "callback_data": f"adm_sp_close:{slot_row_id}"}])
    kb_rows.append([
        {"text": "👤 К карточке райдера", "callback_data": f"adm_usr_view:{t_uid}"},
        {"text": "💳 Все оплаты", "callback_data": "adm_slot_pay_all"},
    ])
    return "\n".join(lines)[:4000], {"inline_keyboard": kb_rows}


async def build_admin_slot_payments_overview_ui(session: ClientSession) -> Tuple[str, Dict[str, Any]]:
    slots = await aggregator.sb_list_all_slots_with_payments(session, limit=40)
    if not slots:
        return (
            "💳 <b>Подтверждённых слотов пока нет.</b>",
            {
                "inline_keyboard": [
                    [{"text": "⬅️ К райдерам", "callback_data": "adm_usr_home"}],
                    [{"text": "🏠 В панель", "callback_data": "sys_status"}],
                ]
            },
        )

    total_cost = sum(int(s.get("total_amount") or 0) for s in slots)
    total_paid = sum(int(s.get("paid_amount") or 0) for s in slots)
    total_rem = sum(max(0, int(s.get("total_amount") or 0) - int(s.get("paid_amount") or 0)) for s in slots if int(s.get("total_amount") or 0) > 0)

    # Сначала с остатком к доплате, затем без заданной цены, затем полностью оплаченные
    def _sort_key(s: dict) -> Tuple[int, int]:
        tot = int(s.get("total_amount") or 0)
        paid = int(s.get("paid_amount") or 0)
        rem = max(0, tot - paid) if tot > 0 else 0
        if rem > 0:
            return (0, -rem)
        if tot == 0:
            return (1, 0)
        return (2, 0)

    ordered = sorted(slots, key=_sort_key)
    lines = [
        f"💳 <b>Оплаты по слотам ({len(slots)} шт.)</b>\n",
        f"• Сумма по тарифам: <b>{_fmt_rub(total_cost)} ₽</b>",
        f"• Внесено всего: <b>{_fmt_rub(total_paid)} ₽</b>",
        f"• Остаток к доплате: <b>{_fmt_rub(total_rem)} ₽</b>\n",
        "<i>Нажми на участника, чтобы задать тариф или внести оплату:</i>",
    ]
    kb_rows: List[List[Dict[str, Any]]] = []
    for s in ordered[:15]:
        sid = int(s["id"])
        who = _clean_display_name(s.get("first_name")) or (f"@{s['username']}" if s.get("username") else f"ID {s.get('telegram_id')}")
        tot = int(s.get("total_amount") or 0)
        paid = int(s.get("paid_amount") or 0)
        if tot > 0:
            rem = max(0, tot - paid)
            st_lbl = "✅ оплачен" if rem == 0 else f"долг {_fmt_rub(rem)} ₽"
        elif paid > 0:
            st_lbl = f"внесено {_fmt_rub(paid)} ₽"
        else:
            st_lbl = "тариф не задан"
        kb_rows.append([{"text": f"💳 {who[:18]} • {st_lbl}", "callback_data": f"adm_sp_view:{sid}"}])

    kb_rows.append([
        {"text": "🔄 Обновить", "callback_data": "adm_slot_pay_all"},
        {"text": "⬅️ К райдерам", "callback_data": "adm_usr_home"},
    ])
    return "\n".join(lines)[:4000], {"inline_keyboard": kb_rows}


async def build_admin_buddies_ui(session: ClientSession) -> Tuple[str, Dict[str, Any]]:
    buddies = await aggregator.sb_list_ride_buddies(session, region=None, limit=20)
    if not buddies:
        return (
            "🤝 <b>Активных заявок на поиск компаньона сейчас нет.</b>\n\n"
            "Как только райдеры оставят заявки на совместные выезды, они появятся здесь для просмотра и модерации.",
            {
                "inline_keyboard": [
                    [{"text": "🔄 Обновить", "callback_data": "adm_bd_list"}],
                    [{"text": "⬅️ Назад в панель", "callback_data": "sys_status"}],
                ]
            },
        )
    lines = [f"🤝 <b>Активные попутчики по всем регионам ({len(buddies)})</b>\n"]
    kb_rows: List[List[Dict[str, Any]]] = []
    for b in buddies[:15]:
        bid = int(b["id"])
        b_uid = int(b.get("user_id") or 0)
        b_name = _clean_display_name(b.get("display_name") or "Райдер") or "Райдер"
        b_un = f" (@{b['username']})" if b.get("username") else ""
        reg_t = (b.get("city_note") or "").strip() or _short_region_tag(b.get("region"))
        d_em, _ = BUDDY_DISC_META.get(b.get("discipline") or "road", ("🚴", "Выезд"))
        dt_lbl = _format_buddy_date_label(b.get("ride_date") or "")
        short_d = _format_buddy_short_date(b.get("ride_date") or "")
        det = (b.get("details") or "").strip()
        lines.append(
            f"• <b>#{bid}</b> {d_em} <b>{html.escape(dt_lbl)}</b> [{html.escape(reg_t)}] — "
            f"{html.escape(b_name)}{html.escape(b_un)} (<code>{b_uid}</code>)\n"
            f"  <i>{html.escape(det)}</i>"
        )
        kb_rows.append([
            {"text": f"🗑 Удалить #{bid} ({short_d} • {b_name[:16]})", "callback_data": f"adm_bd_del:{bid}"},
        ])
    kb_rows.append([
        {"text": "🔄 Обновить", "callback_data": "adm_bd_list"},
        {"text": "⬅️ Назад в панель", "callback_data": "sys_status"},
    ])
    return "\n".join(lines)[:4000], {"inline_keyboard": kb_rows}


# ==================== АДМИН-ЭКРАНЫ ПАМЯТИ И ОБУЧЕНИЯ ====================
_GAP_TYPE_LABELS = {
    "source": "📡 Не хватает источника",
    "knowledge": "📚 Не хватает заметки/FAQ",
    "partner": "🛠 Нужен партнёр/сервис",
}

KB_TOPICS: List[Tuple[str, str]] = [
    ("camps", "🏕 Кэмпы и выезды"),
    ("festivals", "🏆 Фестивали и гонки"),
    ("logistics", "🚆 Логистика / Граница"),
    ("shop", "🛍 Магазин / Велоуют"),
    ("bikes", "🚲 Железо / Life Ride Life"),
    ("nutrition", "🥗 Питание и партнёры"),
    ("general", "📌 Правила и FAQ"),
]
KB_TOPIC_LABELS = {k: lbl for k, lbl in KB_TOPICS}

KB_TEMPLATES: Dict[str, str] = {
    "camps": (
        "Кэмп Abhaz Band (Сезон / Название):\n"
        "• Даты и локация: ...\n"
        "• Формат (шоссе/гравел, набор, группы): ...\n"
        "• Стоимость (ранняя/обычная, размещение): ...\n"
        "• Что включено (трансфер, техподдержка, фото, питание): ...\n"
        "• Лимит мест и бронь: @Piti4"
    ),
    "festivals": (
        "Фестиваль / Гонка Abhaz Band (Название):\n"
        "• Даты и локация: ...\n"
        "• Формат, дистанции и набор высоты: ...\n"
        "• Категории участников: ...\n"
        "• Стартовый взнос и слоты: ...\n"
        "• Регистрация и подробности: https://t.me/kom_kingofmamdzyshkha"
    ),
    "logistics": (
        "Логистика и граница Псоу (Абхазия):\n"
        "• Как добраться (аэропорт Сочи / ж/д Адлер): ...\n"
        "• Трансфер с велосипедом: ...\n"
        "• Переход границы Псоу и документы: ...\n"
        "• Связь/SIM и оплата картами РФ в Абхазии: ..."
    ),
    "shop": (
        "Мерч Abhaz Band и «Велоуют»:\n"
        "• В наличии (джерси, жилетки, кепки, мюзетты): ...\n"
        "• Цены и размерная сетка: ...\n"
        "• Сроки пошива и доставка по РФ: ...\n"
        "• Оплата бонусами и заказ: @Piti4"
    ),
    "bikes": (
        "Life Ride Life — подбор велосипедов и комплектующих:\n"
        "• Что подбираем (шоссе, гравел, рамы, Di2/AXS/WheelTop): ...\n"
        "• Условия, проверка геометрии и сроки доставки: ...\n"
        "• Каталог и подбор в боте: https://t.me/liferidelife_bot/app"
    ),
    "nutrition": (
        "Питание и партнёры Abhaz Band:\n"
        "• Партнёры и клубные промокоды: ...\n"
        "• Условия скидки для участников: ...\n"
        "• Где купить/забрать в Гагре на кэмпе: ..."
    ),
    "general": (
        "Правила и FAQ клуба Abhaz Band:\n"
        "• Правила езды в пачке и безопасность: ...\n"
        "• Прокат велосипедов в Гагре: ...\n"
        "• B2B-кэмпы для велоклубов и контакты: @Piti4"
    ),
}


def _parse_region_list(raw_region: Optional[str]) -> List[str]:
    s = (raw_region or "all").strip().lower()
    if not s or s == "all":
        return []
    return [p.strip() for p in s.split(",") if p.strip() and p.strip() in REGION_LABELS]


def _build_kb_region_keyboard(item_id: int, selected_regions: List[str]) -> Dict[str, Any]:
    rows: List[List[Dict[str, Any]]] = [
        [{"text": "🌍 Все регионы (сохранить сразу)", "callback_data": f"mem_kb_reg_all:{item_id}"}],
    ]
    for r_key, r_lbl in DIGEST_REGIONS:
        mark = "✅ " if r_key in selected_regions else "⬜ "
        rows.append([{"text": f"{mark}{r_lbl}", "callback_data": f"mem_kb_reg_tog:{item_id}:{r_key}"}])
    if selected_regions:
        rows.append([{"text": f"💾 Сохранить выбранные ({len(selected_regions)})", "callback_data": f"mem_kb_reg_save:{item_id}"}])
    rows.append([{"text": "⬅️ Назад к заметке", "callback_data": f"mem_kb_view:{item_id}"}])
    return {"inline_keyboard": rows}


def _build_kb_topic_keyboard(item_id: int, current_topic: str) -> Dict[str, Any]:
    rows: List[List[Dict[str, Any]]] = []
    buf: List[Dict[str, Any]] = []
    cur = (current_topic or "general").strip().lower()
    for t_key, t_lbl in KB_TOPICS:
        mark = "✅ " if t_key == cur else ""
        buf.append({"text": f"{mark}{t_lbl}", "callback_data": f"mem_kb_top_set:{item_id}:{t_key}"})
        if len(buf) == 2:
            rows.append(buf)
            buf = []
    if buf:
        rows.append(buf)
    rows.append([{"text": "⬅️ Назад к заметке", "callback_data": f"mem_kb_view:{item_id}"}])
    return {"inline_keyboard": rows}


def _render_kb_card(item: dict) -> Tuple[str, Dict[str, Any]]:
    iid = int(item["id"])
    reg_lbl = format_regions_label(item.get("region") or "all")
    top_key = (item.get("topic") or "general").strip().lower()
    top_lbl = KB_TOPIC_LABELS.get(top_key, top_key)
    body = html.escape((item.get("content") or "").strip()[:3000])
    text = (
        f"📚 <b>Заметка #{iid}</b>\n"
        f"• Заголовок: <b>{html.escape(item.get('title') or '')}</b>\n"
        f"• Тема: <b>{html.escape(top_lbl)}</b>\n"
        f"• Регион: <b>{html.escape(reg_lbl)}</b>\n\n"
        f"{body}"
    )
    markup = {
        "inline_keyboard": [
            [
                {"text": "✏️ Текст", "callback_data": f"mem_kb_edit:{iid}"},
                {"text": "🌍 Регион", "callback_data": f"mem_kb_reg:{iid}"},
            ],
            [
                {"text": "🏷 Тема", "callback_data": f"mem_kb_top:{iid}"},
                {"text": "🗑 Удалить", "callback_data": f"mem_kb_del_ask:{iid}"},
            ],
            [{"text": "⬅️ К списку фактов", "callback_data": "mem_kb_list"}],
        ]
    }
    return text, markup


async def build_memory_home_ui(session: ClientSession) -> Tuple[str, Dict[str, Any]]:
    kb_items = await aggregator.sb_list_knowledge(session, active_only=True, limit=50)
    gaps = await aggregator.sb_list_gaps(session, status="open", limit=30)
    closed_gaps = await aggregator.sb_list_gaps(session, status="resolved", limit=30)
    ev_items = await aggregator.sb_list_upcoming_events(session, region=None, limit=60)
    sources = await aggregator.sb_list_sources(session, active_only=True)
    briefed_cnt = sum(1 for s in sources if (s.get("custom_prompt") or "").strip())

    arch_note = f" (в архиве: {len(closed_gaps)})" if closed_gaps else ""
    text = (
        "🧠 <b>Память и самообучение Abhaz Band Hub</b>\n\n"
        f"• 📚 <b>Заметки и факты (<code>bot_knowledge</code>):</b> {len(kb_items)}\n"
        f"• 🗓 <b>Индекс событий (<code>events_index</code>):</b> {len(ev_items)} актуальных\n"
        f"• ❓ <b>Пробелы спроса (<code>concierge_gaps</code>):</b> {len(gaps)} открытых{arch_note}\n"
        f"• 📡 <b>Источники / партнёрские брифы:</b> {len(sources)} (с 💼 брифом: {briefed_cnt})\n\n"
        "<i>Здесь видно всё, что бот запомнил для ответов райдерам, и какие вопросы он пока не смог закрыть:</i>"
    )
    markup = {
        "inline_keyboard": [
            [
                {"text": f"📚 Что бот знает ({len(kb_items)})", "callback_data": "mem_kb_list"},
                {"text": f"❓ Пробелы ({len(gaps)})", "callback_data": "mem_gaps"},
            ],
            [
                {"text": f"🗓 Индекс событий ({len(ev_items)})", "callback_data": "mem_events"},
                {"text": f"📡 Брифы ({briefed_cnt} 💼)", "callback_data": "mem_briefs"},
            ],
            [
                {"text": "📋 Блоки знаний (шаблоны)", "callback_data": "mem_tpl_list"},
            ],
            [
                {"text": "➕ Обучить факту", "callback_data": "mem_kb_add"},
                {"text": "⬅️ Назад в панель", "callback_data": "sys_status"},
            ],
        ]
    }
    return text, markup


async def build_memory_templates_ui(session: ClientSession) -> Tuple[str, Dict[str, Any]]:
    kb_items = await aggregator.sb_list_knowledge(session, active_only=True, limit=100)
    counts: Dict[str, int] = {}
    for it in kb_items:
        t_k = (it.get("topic") or "general").strip().lower()
        counts[t_k] = counts.get(t_k, 0) + 1

    filled_blocks = sum(1 for k, _ in KB_TOPICS if counts.get(k, 0) > 0)
    lines = [
        f"📋 <b>Блоки знаний Abhaz Band ({filled_blocks}/{len(KB_TOPICS)} заполнено)</b>\n",
        "Выбери любой блок — бот покажет, что уже записано, и выдаст готовый шаблон для быстрого заполнения:",
    ]
    kb_rows: List[List[Dict[str, Any]]] = []
    for t_key, t_lbl in KB_TOPICS:
        cnt = counts.get(t_key, 0)
        st = f"✅ {cnt} зап." if cnt > 0 else "⬜ пусто"
        kb_rows.append([{"text": f"{t_lbl} — {st}", "callback_data": f"mem_tpl_open:{t_key}"}])
    kb_rows.append([{"text": "⬅️ Назад в память", "callback_data": "mem_home"}])
    return "\n".join(lines), {"inline_keyboard": kb_rows}


async def build_memory_template_topic_ui(session: ClientSession, topic_key: str) -> Tuple[str, Dict[str, Any]]:
    eff_key = topic_key if topic_key in KB_TOPIC_LABELS else "general"
    t_lbl = KB_TOPIC_LABELS[eff_key]
    all_items = await aggregator.sb_list_knowledge(session, active_only=True, limit=100)
    matched = [it for it in all_items if (it.get("topic") or "general").strip().lower() == eff_key]

    lines = [f"📋 <b>Блок знаний: {html.escape(t_lbl)}</b>\n"]
    kb_rows: List[List[Dict[str, Any]]] = [
        [{"text": "✍️ Заполнить по шаблону", "callback_data": f"mem_tpl_fill:{eff_key}"}]
    ]
    if matched:
        lines.append(f"<b>Уже в памяти ({len(matched)}):</b>")
        for it in matched[:8]:
            iid = int(it["id"])
            title = (it.get("title") or "Заметка").strip()
            lines.append(f"• #{iid} — {html.escape(title[:70])}")
            kb_rows.append([{"text": f"👁 Открыть #{iid}: {title[:32]}", "callback_data": f"mem_kb_view:{iid}"}])
    else:
        lines.append("<i>В этом блоке пока пусто. Нажми «✍️ Заполнить по шаблону», чтобы получить готовую заготовку.</i>")

    kb_rows.append([
        {"text": "📋 Все блоки", "callback_data": "mem_tpl_list"},
        {"text": "🧠 В память", "callback_data": "mem_home"},
    ])
    return "\n".join(lines)[:4000], {"inline_keyboard": kb_rows}


def _build_memory_kb_list_ui(items: List[dict]) -> Tuple[str, Dict[str, Any]]:
    if not items:
        return (
            "📚 <b>В базе знаний (<code>bot_knowledge</code>) пока пусто.</b>\n\n"
            "Нажми <b>«➕ Обучить факту»</b> или отправь <code>/learn текст</code>, чтобы бот запомнил нужную информацию "
            "(например, правила провоза вела, логистику, ответы по кэмпам или партнёрам).",
            {
                "inline_keyboard": [
                    [{"text": "➕ Обучить факту", "callback_data": "mem_kb_add"}],
                    [{"text": "⬅️ Назад в память", "callback_data": "mem_home"}],
                ]
            },
        )
    kb_rows: List[List[Dict[str, Any]]] = []
    for it in items[:15]:
        iid = int(it["id"])
        title = (it.get("title") or "Заметка").strip()
        reg = it.get("region") or "all"
        reg_tag = "Все" if reg == "all" else format_regions_label(reg).split(",")[0].split()[-1]
        kb_rows.append([
            {
                "text": f"#{iid} [{reg_tag}] {title[:36]}",
                "callback_data": f"mem_kb_view:{iid}",
            }
        ])
    kb_rows.append([
        {"text": "➕ Обучить факту", "callback_data": "mem_kb_add"},
        {"text": "⬅️ Назад в память", "callback_data": "mem_home"},
    ])
    return (
        f"📚 <b>Что бот знает ({len(items)} записей)</b>\n\n"
        "Нажми на любую запись, чтобы посмотреть полный текст, сменить регион/тему или удалить:",
        {"inline_keyboard": kb_rows},
    )


def _build_memory_gaps_ui(gaps: List[dict], closed_count: int = 0) -> Tuple[str, Dict[str, Any]]:
    kb_rows: List[List[Dict[str, Any]]] = []
    for g in gaps[:15]:
        gid = int(g["id"])
        cnt = int(g.get("ask_count") or 1)
        rtype = g.get("reason_type") or "knowledge"
        ico = "📡" if rtype == "source" else ("🛠" if rtype == "partner" else "📚")
        q_short = (g.get("question") or "").strip().replace("\n", " ")[:34]
        kb_rows.append([
            {
                "text": f"{ico} ×{cnt} • {q_short}",
                "callback_data": f"mem_gap_view:{gid}",
            }
        ])
    kb_rows.append([{"text": f"📦 Закрытые (архив: {closed_count})", "callback_data": "mem_gaps_arch"}])
    kb_rows.append([{"text": "⬅️ Назад в память", "callback_data": "mem_home"}])
    if not gaps:
        return (
            "❓ <b>Открытых пробелов спроса сейчас нет!</b>\n\n"
            "Как только райдеры зададут помощнику вопрос, на который в базе не окажется точных данных, "
            "бот зафиксирует его здесь и подскажет, чего именно не хватило (источника, факта или партнёра).",
            {"inline_keyboard": kb_rows},
        )
    return (
        f"❓ <b>Чему бот просит его научить ({len(gaps)} открытых)</b>\n\n"
        "Отсортировано по частоте запросов райдеров. Нажми на пункт, чтобы обучить бота или закрыть пробел:",
        {"inline_keyboard": kb_rows},
    )


def _build_memory_gaps_archive_ui(closed_gaps: List[dict]) -> Tuple[str, Dict[str, Any]]:
    kb_rows: List[List[Dict[str, Any]]] = []
    for g in closed_gaps[:15]:
        gid = int(g["id"])
        cnt = int(g.get("ask_count") or 1)
        q_short = (g.get("question") or "").strip().replace("\n", " ")[:36]
        kb_rows.append([
            {
                "text": f"📦 ×{cnt} • {q_short}",
                "callback_data": f"mem_gap_view:{gid}",
            }
        ])
    kb_rows.append([
        {"text": "⬅️ Открытые пробелы", "callback_data": "mem_gaps"},
        {"text": "🧠 В память", "callback_data": "mem_home"},
    ])
    if not closed_gaps:
        return (
            "📦 <b>Архив закрытых пробелов пуст.</b>",
            {"inline_keyboard": kb_rows},
        )
    return (
        f"📦 <b>Архив закрытых пробелов ({len(closed_gaps)})</b>\n\n"
        "Нажми на любой пункт, чтобы вернуть его в открытые или удалить навсегда:",
        {"inline_keyboard": kb_rows},
    )


def _build_topics_rows(selected: List[str], cb_prefix: str) -> List[List[Dict[str, Any]]]:
    rows: List[List[Dict[str, Any]]] = []
    buf: List[Dict[str, Any]] = []
    for key, em, title in DIGEST_TOPICS:
        mark = "✅" if key in selected else "⬜"
        short_title = title.replace("Веломир: ", "")
        buf.append({"text": f"{mark} {em} {short_title}", "callback_data": f"{cb_prefix}:{key}"})
        if len(buf) == 2:
            rows.append(buf)
            buf = []
    if buf:
        rows.append(buf)
    return rows


def get_digest_settings_ui(sub: Optional[dict]) -> Tuple[str, Dict[str, Any]]:
    enabled = True if not sub else bool(sub.get("digest_enabled", True))
    topics = _parse_topics(sub.get("digest_topics") if sub else None)
    hour = int(sub.get("digest_hour", 10)) if sub else 10
    region = (sub.get("region") if sub else None) or "sochi_abhazia"
    region_label = REGION_LABELS.get(region, REGION_LABELS["sochi_abhazia"])
    profiles = _parse_profiles(sub.get("riding_profiles") if sub else None)
    profiles_str = ", ".join(PROFILE_META[p][1] for p in profiles if p in PROFILE_META)

    status_str = "🔔 Включён" if enabled else "🔕 Отключён"
    topics_list = [TOPIC_META[t][1] for t in topics if t in TOPIC_META]
    topics_str = ", ".join(topics_list) if topics_list else "не выбраны"
    clubs_prof_line = f"• Клубы региона (формат): <b>{html.escape(profiles_str)}</b>\n" if "local_clubs" in topics else ""
    deals_inst = bool(sub.get("deals_instant", False)) if sub else False
    deals_mode_line = (
        f"• Акции и скидки: <b>{'⚡ Мгновенно' if deals_inst else '⏰ По расписанию'}</b>\n"
        if "deals" in topics
        else ""
    )

    text = (
        "📰 <b>Персональный дайджест Abhaz Band</b>\n\n"
        f"• Статус: <b>{status_str}</b>\n"
        f"• Регион: <b>{html.escape(region_label)}</b>\n"
        f"{clubs_prof_line}"
        f"{deals_mode_line}"
        f"• Рубрики: <b>{html.escape(topics_str)}</b>\n"
        f"• Время доставки: <b>{hour:02d}:00 МСК</b>\n\n"
        "<i>Переключай рубрики, регион и время в один тап (настройка формата выездов — внутри «📍 Клубы региона»):</i>"
    )
    kb_rows = _build_topics_rows(topics, "dg_toggle")
    kb_rows.extend([
        [
            {"text": f"📍 {region_label}", "callback_data": "dg_reg_menu"},
            {"text": f"⏰ {hour:02d}:00 МСК", "callback_data": "dg_hours"},
        ],
        [
            {"text": "📰 Свежий выпуск", "callback_data": "dg_latest"},
            {"text": "⏮ Прошлый выпуск", "callback_data": "dg_prev"},
        ],
        [
            {
                "text": "🔕 Отключить дайджест" if enabled else "🔔 Включить дайджест",
                "callback_data": "dg_toggle_en",
            }
        ],
        [{"text": "🏠 В главное меню", "callback_data": "nav_overview"}],
    ])
    return text, {"inline_keyboard": kb_rows}


def get_local_clubs_settings_ui(sub: Optional[dict]) -> Tuple[str, Dict[str, Any]]:
    topics = _parse_topics(sub.get("digest_topics") if sub else None)
    is_on = "local_clubs" in topics
    selected_profiles = _parse_profiles(sub.get("riding_profiles") if sub else None)
    status_lbl = "🔔 Включена" if is_on else "🔕 Отключена"
    text = (
        "📍 <b>Клубы региона — живые выезды и события</b>\n\n"
        f"• Рубрика: <b>{status_lbl}</b>\n\n"
        "Выбери форматы живых выездов в твоём регионе "
        "(виртуальные заезды на станке настраиваются в рубрике <b>«💻 Станок и Онлайн»</b>):"
    )
    rows: List[List[Dict[str, Any]]] = [
        [
            {
                "text": "✅ Рубрика «Клубы региона» включена" if is_on else "⬜ Включить «Клубы региона»",
                "callback_data": "dg_lc_toggle",
            }
        ]
    ]
    prof_row = [
        {
            "text": f"{'✅' if key in selected_profiles else '⬜'} {em} {title}",
            "callback_data": f"dg_prof_toggle:{key}",
        }
        for key, em, title in RIDING_PROFILES
    ]
    rows.append(prof_row)
    rows.append([{"text": "⬅️ Назад к настройкам", "callback_data": "dg_menu"}])
    return text, {"inline_keyboard": rows}


def get_nutrition_settings_ui(sub: Optional[dict]) -> Tuple[str, Dict[str, Any]]:
    topics = _parse_topics(sub.get("digest_topics") if sub else None)
    is_on = "nutrition" in topics
    status_lbl = "🔔 Включена" if is_on else "🔕 Отключена"
    text = (
        "🥗 <b>Питание и восстановление</b>\n\n"
        f"• Рубрика дайджеста: <b>{status_lbl}</b>\n\n"
        "В этой рубрике — разборы протоколов углеводов в час, гидратация, электролиты и восстановление.\n\n"
        "<i>Также ты можешь за 15 секунд рассчитать набор питания на заезд или кэмп:</i>"
    )
    rows: List[List[Dict[str, Any]]] = [
        [
            {
                "text": "✅ Рубрика «Питание» включена" if is_on else "⬜ Включить «Питание»",
                "callback_data": "dg_nut_toggle",
            }
        ],
        [{"text": "⚡ Калькулятор питания на заезд / кэмп", "callback_data": "nt_start"}],
        [{"text": "⬅️ Назад к настройкам", "callback_data": "dg_menu"}],
    ]
    return text, {"inline_keyboard": rows}


def get_deals_settings_ui(sub: Optional[dict]) -> Tuple[str, Dict[str, Any]]:
    topics = _parse_topics(sub.get("digest_topics") if sub else None)
    is_on = "deals" in topics
    is_inst = bool(sub.get("deals_instant", False)) if sub else False
    status_lbl = "🔔 Включена" if is_on else "🔕 Отключена"
    mode_lbl = "⚡ Мгновенно (09:00–22:00 МСК)" if is_inst else "⏰ Вместе с дайджестом по расписанию"
    text = (
        "🏷️ <b>Акции и скидки</b>\n\n"
        f"• Рубрика: <b>{status_lbl}</b>\n"
        f"• Режим доставки: <b>{mode_lbl}</b>\n\n"
        "Горячие скидки и промокоды часто действуют всего 1–2 дня. "
        "Включи <b>«⚡ Мгновенно»</b>, чтобы получать их сразу после выхода (ночью бот не беспокоит — с 22:00 до 09:00 МСК тихий режим):"
    )
    rows: List[List[Dict[str, Any]]] = [
        [
            {
                "text": "✅ Рубрика «Акции и скидки» включена" if is_on else "⬜ Включить «Акции и скидки»",
                "callback_data": "dg_deals_toggle",
            }
        ],
        [
            {
                "text": "⚡ Режим: Мгновенно (переключить на расписание)" if is_inst else "⏰ Режим: По расписанию (включить ⚡ Мгновенно)",
                "callback_data": "dg_deals_inst",
            }
        ],
        [{"text": "⬅️ Назад к настройкам", "callback_data": "dg_menu"}],
    ]
    return text, {"inline_keyboard": rows}


def get_tech_settings_ui(sub: Optional[dict]) -> Tuple[str, Dict[str, Any]]:
    topics = _parse_topics(sub.get("digest_topics") if sub else None)
    is_on = "tech" in topics
    selected_profiles = _parse_profiles(sub.get("riding_profiles") if sub else None)
    status_lbl = "🔔 Включена" if is_on else "🔕 Отключена"
    text = (
        "⚙️ <b>Железо и тесты — 2 профильных выпуска в неделю</b>\n\n"
        f"• Рубрика: <b>{status_lbl}</b>\n"
        "• <b>Пн и Чт</b> — Шоссе (патенты, тесты сликов, азиатский R&D + подбор байков)\n"
        "• <b>Сб</b> — Гравел (покрышки 45–50 мм, 1x13, байкпакинг + подбор гравийников)\n\n"
        "Выбери, какие профили железа тебе присылать:"
    )
    rows: List[List[Dict[str, Any]]] = [
        [
            {
                "text": "✅ Рубрика «Железо и тесты» включена" if is_on else "⬜ Включить «Железо и тесты»",
                "callback_data": "dg_tech_toggle",
            }
        ],
        [
            {
                "text": f"{'✅' if 'road' in selected_profiles else '⬜'} 🛣️ Шоссе (Пн)",
                "callback_data": "dg_tech_prof:road",
            },
            {
                "text": f"{'✅' if 'gravel' in selected_profiles else '⬜'} 🪨 Гравел (Сб)",
                "callback_data": "dg_tech_prof:gravel",
            },
        ],
        [{"text": "⬅️ Назад к настройкам", "callback_data": "dg_menu"}],
    ]
    return text, {"inline_keyboard": rows}


def get_digest_region_ui(current_region: str) -> Tuple[str, Dict[str, Any]]:
    text = (
        "📍 <b>Выбор региона</b>\n\n"
        "От региона зависят рубрики <b>«Клубы региона»</b> и <b>«Акции и скидки»</b> от локальных партнёров:"
    )
    rows = [
        [
            {
                "text": f"{'✅ ' if key == current_region else ''}{label}",
                "callback_data": f"dg_set_reg:{key}",
            }
        ]
        for key, label in DIGEST_REGIONS
    ]
    rows.append([{"text": "⬅️ Назад к настройкам", "callback_data": "dg_menu"}])
    return text, {"inline_keyboard": rows}


def get_onboarding_step1_ui(suggested_name: str = "") -> Tuple[str, Dict[str, Any]]:
    clean_n = _clean_display_name(suggested_name)
    rows: List[List[Dict[str, Any]]] = []
    if clean_n:
        hint = (
            f"Нажми кнопку ниже, чтобы оставить <b>{html.escape(clean_n)}</b>, "
            "или просто напиши своё имя сюда в чат:"
        )
        rows.append([{"text": f"✅ Оставить «{clean_n[:28]}»", "callback_data": "ob_name_keep"}])
    else:
        hint = "Просто напиши своё имя прямо сюда в чат (или пропусти этот шаг):"
    rows.append([{"text": "⏭ Пропустить и сразу в меню", "callback_data": "ob_skip"}])
    text = (
        "👋 <b>Привет! Я помощник Abhaz Band Hub.</b>\n"
        "Давай познакомимся за 15 секунд — так я сразу настроюсь под твой город, "
        + (
            f"стиль катания и вело-погоду, а в честь дня рождения подарю <b>+{_fmt_rub(BDAY_BONUS_AMOUNT)} ₽</b> на целый год на твой бонусный счёт!\n\n"
            if is_bday_promo_active()
            else "стиль катания и вело-погоду, а после знакомства начислю <b>+1 000 ₽</b> на твой бонусный счёт в Личном кабинете!\n\n"
        )
        + 
        "<b>Шаг 1 из 4 — Как тебя называть?</b>\n"
        f"{hint}"
    )
    return text, {"inline_keyboard": rows}


def get_onboarding_step2_region_ui(user_name: str = "") -> Tuple[str, Dict[str, Any]]:
    clean_n = _clean_display_name(user_name)
    greet = f"Отлично, <b>{html.escape(clean_n)}</b>! " if clean_n else "Отлично! "
    text = (
        "📍 <b>Шаг 2 из 4 — Где ты чаще катаешь?</b>\n\n"
        f"{greet}Выбери свой регион — я сразу буду искать локальные выезды и показывать живую вело-погоду по твоему городу:"
    )
    rows: List[List[Dict[str, Any]]] = [
        [
            {"text": DIGEST_REGIONS[0][1], "callback_data": f"ob_reg:{DIGEST_REGIONS[0][0]}"},
            {"text": DIGEST_REGIONS[1][1], "callback_data": f"ob_reg:{DIGEST_REGIONS[1][0]}"},
        ],
        [
            {"text": DIGEST_REGIONS[2][1], "callback_data": f"ob_reg:{DIGEST_REGIONS[2][0]}"},
            {"text": DIGEST_REGIONS[3][1], "callback_data": f"ob_reg:{DIGEST_REGIONS[3][0]}"},
        ],
        [{"text": DIGEST_REGIONS[4][1], "callback_data": f"ob_reg:{DIGEST_REGIONS[4][0]}"}],
        [{"text": "⏭ Пропустить и сразу в меню", "callback_data": "ob_skip"}],
    ]
    return text, {"inline_keyboard": rows}


def get_onboarding_step3_profile_ui(selected_profiles: List[str], user_name: str = "") -> Tuple[str, Dict[str, Any]]:
    profs = selected_profiles if selected_profiles else ["road", "gravel"]
    text = (
        "🚴 <b>Шаг 3 из 4 — На чём катаешь?</b>\n\n"
        "Отметь один или несколько профилей — под них я автоматически подберу новости, железо и выезды:"
    )
    prof_row = [
        {
            "text": f"{'✅' if key in profs else '⬜'} {em} {title}",
            "callback_data": f"ob_prof:{key}",
        }
        for key, em, title in RIDING_PROFILES
    ]
    rows: List[List[Dict[str, Any]]] = [
        prof_row,
        [{"text": "Далее →", "callback_data": "ob_step4"}],
    ]
    return text, {"inline_keyboard": rows}


def get_onboarding_manual_topics_ui(selected_topics: List[str]) -> Tuple[str, Dict[str, Any]]:
    text = (
        "⚙️ <b>Ручной выбор рубрик велодайджеста</b>\n\n"
        "Отметь нужные темы и нажми <b>«Далее к времени →»</b>:"
    )
    rows = _build_topics_rows(selected_topics, "ob_top")
    rows.append([{"text": "Далее к времени →", "callback_data": "ob_step4_keep"}])
    return text, {"inline_keyboard": rows}


def get_onboarding_step4_digest_ui(selected_topics: List[str], user_name: str = "") -> Tuple[str, Dict[str, Any]]:
    clean_n = _clean_display_name(user_name)
    name_part = f", {html.escape(clean_n)}" if clean_n else ""
    t_names = [TOPIC_META[t][1] for t in (selected_topics or []) if t in TOPIC_META]
    topics_str = ", ".join(t_names) if t_names else "Шоссе, Гравел, Клубы региона"
    text = (
        "📰 <b>Шаг 4 из 4 — Персональный велодайджест</b>\n\n"
        f"Готово{name_part}! Я уже собрал под тебя стартовую ленту без шума:\n"
        f"• <b>{html.escape(topics_str)}</b>\n\n"
        "Во сколько по МСК тебе удобно получать свежие выпуски?"
    )
    h_btns = [{"text": f"{h:02d}:00", "callback_data": f"ob_hour:{h}"} for h in DIGEST_HOURS]
    rows = [
        h_btns[:3],
        h_btns[3:],
        [{"text": "⚙️ Выбрать рубрики вручную", "callback_data": "ob_topics_manual"}],
        [{"text": "🔕 Без рассылки (только помощник)", "callback_data": "ob_hour:off"}],
    ]
    return text, {"inline_keyboard": rows}


def get_digest_hours_ui(current_hour: int) -> Tuple[str, Dict[str, Any]]:
    text = (
        "⏰ <b>Выбор времени доставки (МСК)</b>\n\n"
        "Выбери удобный час, когда бот будет присылать новые выпуски велодайджеста <b>Abhaz Band</b>:"
    )
    row = [
        {
            "text": f"{'✅ ' if h == current_hour else ''}{h:02d}:00",
            "callback_data": f"dg_set_h:{h}",
        }
        for h in DIGEST_HOURS
    ]
    markup = {
        "inline_keyboard": [
            row[:3],
            row[3:],
            [{"text": "⬅️ Назад к настройкам", "callback_data": "dg_menu"}],
        ]
    }
    return text, markup


def _build_month_events_summary(year: int, month: int) -> List[str]:
    """Собирает список уникальных предстоящих событий за выбранный месяц (прошедшие даты автоматически скрываются)."""
    prefix = f"{year}-{month:02d}-"
    today_msk = datetime.datetime.now(MSK_TZ).date()
    seen_titles = set()
    lines: List[str] = []
    for date_key in sorted(RIDES_DATA.keys()):
        if not date_key.startswith(prefix):
            continue
        try:
            if datetime.date.fromisoformat(date_key) < today_msk:
                continue
        except ValueError:
            pass
        item = RIDES_DATA[date_key]
        sig = (item["type"], item["title"], item.get("date_display", ""))
        if sig in seen_titles:
            continue
        seen_titles.add(sig)
        disp = html.escape(item.get("date_display", date_key))
        lines.append(f"{item['type']} <b>{disp}</b> — {html.escape(item['title'])}")
    return lines


def get_calendar_ui(year: int, month: int):
    year, month = clamp_calendar_month(year, month)
    allowed = get_allowed_months()
    idx = allowed.index((year, month))

    if idx > 0:
        py, pm = allowed[idx - 1]
        prev_btn = {"text": "◀️", "callback_data": f"nav_cal:{py}:{pm}"}
    else:
        prev_btn = {"text": "·", "callback_data": "cal_limit"}

    if idx < len(allowed) - 1:
        ny, nm = allowed[idx + 1]
        next_btn = {"text": "▶️", "callback_data": f"nav_cal:{ny}:{nm}"}
    else:
        next_btn = {"text": "·", "callback_data": "cal_limit"}

    markup = {"inline_keyboard": []}

    markup["inline_keyboard"].append([
        prev_btn,
        {"text": f"{MONTH_NAMES[month].upper()} {year}", "callback_data": "ignore"},
        next_btn,
    ])

    markup["inline_keyboard"].append([{"text": d, "callback_data": "ignore"} for d in ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]])

    today_msk = datetime.datetime.now(MSK_TZ).date()
    cal = calendar.monthcalendar(year, month)
    for week in cal:
        row = []
        for day in week:
            if day == 0:
                row.append({"text": " ", "callback_data": "ignore"})
            else:
                date_str = f"{year}-{month:02d}-{day:02d}"
                is_past = datetime.date(year, month, day) < today_msk
                if date_str in RIDES_DATA and not is_past:
                    ride_item = RIDES_DATA[date_str]
                    btn: Dict[str, Any] = {
                        "text": f"[{day}]",
                        "callback_data": f"view_ride:{date_str}",
                    }
                    if ride_item.get("style"):
                        btn["style"] = ride_item["style"]
                    row.append(btn)
                else:
                    row.append({"text": str(day), "callback_data": "ignore"})
        markup["inline_keyboard"].append(row)

    markup["inline_keyboard"].append([
        {"text": "🏠 Меню", "callback_data": "nav_overview"},
        {"text": "🗺 Полный календарь →", "web_app": {"url": f"{MINIAPP_URL}/?tab=calendar"}},
    ])

    events_lines = _build_month_events_summary(year, month)
    events_block = "\n".join(events_lines) if events_lines else "<i>В этом месяце ближайших запланированных выездов уже нет — листай на следующий месяц ▶️</i>"

    text = (
        f"📅 <b>КАЛЕНДАРЬ ЗАЕЗДОВ ({MONTH_NAMES[month]} {year})</b>\n\n"
        f"{events_block}\n\n"
        "🔴 Выезды (Weekend / Social) • 🟢 Фестивали • 🔵 Кэмпы\n"
        "<i>В сетке выделены даты [число]. Нажми на дату, чтобы открыть детали:</i>"
    )
    return text, markup




# ==================== РАЗДЕЛ «🏁 ГОНКИ И СТАРТЫ» (0 ТОКЕНОВ GEMINI) ====================
RACES_PERIOD_ORDER = ["year", "30d", "spring", "summer", "autumn"]
RACES_PERIOD_LABELS = {
    "year": "Весь сезон",
    "30d": "Ближайшие 30 дн.",
    "spring": "Весна",
    "summer": "Лето",
    "autumn": "Осень",
}
RACES_DISC_META = {
    "all": ("🏁", "Все"),
    "road": ("🛣️", "Шоссе"),
    "gravel": ("🪨", "Гравел"),
    "mtb": ("🚵", "МТБ"),
}


def _race_matches_period(ev_iso: Optional[str], period: str, today_d: datetime.date) -> bool:
    if period == "year" or not ev_iso:
        return True
    try:
        d = datetime.date.fromisoformat(str(ev_iso)[:10])
    except Exception:
        return True
    if period == "30d":
        return today_d <= d <= (today_d + datetime.timedelta(days=30))
    if period == "spring":
        return d.month in (3, 4, 5)
    if period == "summer":
        return d.month in (6, 7, 8)
    if period == "autumn":
        return d.month in (9, 10, 11)
    return True


_CITY_LOOKUP = (
    (r"(?<![а-яё])гагр", "Гагра", "sochi_abhazia"),
    (r"(?<![а-яё])сухум", "Сухум", "sochi_abhazia"),
    (r"(?<![а-яё])пицунд", "Пицунда", "sochi_abhazia"),
    (r"(?<![а-яё])красн(?:ая|ой)\s+полян", "Сочи", "sochi_abhazia"),
    (r"(?<![а-яё])адлер", "Адлер", "sochi_abhazia"),
    (r"(?<![а-яё])сириус", "Сириус", "sochi_abhazia"),
    (r"(?<![а-яё])сочи\b", "Сочи", "sochi_abhazia"),
    (r"(?<![а-яё])санкт-петербург", "Питер", "spb"),
    (r"(?<![а-яё])петербург", "Питер", "spb"),
    (r"(?<![а-яё])спб\b", "Питер", "spb"),
    (r"(?<![а-яё])ленобл", "Питер", "spb"),
    (r"(?<![а-яё])ленинградск", "Питер", "spb"),
    (r"(?<![а-яё])сосновый\s+бор", "Питер", "spb"),
    (r"(?<![а-яё])выборг", "Выборг", "spb"),
    (r"(?<![а-яё])петяярви", "Питер", "spb"),
    (r"(?<![а-яё])волосов", "Питер", "spb"),
    (r"(?<![а-яё])красногорск", "МО", "msk"),
    (r"(?<![а-яё])крылатск", "Москва", "msk"),
    (r"(?<![а-яё])садов(?:ое|ого|ом)\s+кольц", "Москва", "msk"),
    (r"(?<![а-яё])москв", "Москва", "msk"),
    (r"(?<![а-яё])подмосков", "МО", "msk"),
    (r"(?<![а-яё])московск(?:ая|ой)\s+обл", "МО", "msk"),
    (r"(?<![а-яё])дмитров", "МО", "msk"),
    (r"(?<![а-яё])серпухов", "МО", "msk"),
    (r"(?<![а-яё])коломн", "МО", "msk"),
    (r"(?<![а-яё])одинцов", "МО", "msk"),
    (r"(?<![а-яё])химк", "МО", "msk"),
    (r"(?<![а-яё])подольск", "МО", "msk"),
    (r"(?<![а-яё])истр[аеу]", "МО", "msk"),
    (r"(?<![а-яё])звенигород", "МО", "msk"),
    (r"(?<![а-яё])краснодар", "Краснодар", "krasnodar"),
    (r"(?<![а-яё])архипо-осиповк", "Юг", "krasnodar"),
    (r"(?<![а-яё])геленджик", "Геленджик", "krasnodar"),
    (r"(?<![а-яё])новоросс", "Новоросс.", "krasnodar"),
    (r"(?<![а-яё])анап[аеу]", "Анапа", "krasnodar"),
    (r"(?<![а-яё])горячий\s+ключ", "Юг", "krasnodar"),
    (r"(?<![а-яё])нижн(?:ий|ем)\s+новгород", "Нижний", "other"),
    (r"(?<![а-яё])велик(?:ий|ом)\s+новгород", "Новгород", "spb"),
    (r"(?<![а-яё])казан[ьи]", "Казань", "other"),
    (r"(?<![а-яё])екатеринбург", "Екб", "other"),
    (r"(?<![а-яё])самар[аеу]", "Самара", "other"),
    (r"(?<![а-яё])новосибирск", "Нск", "other"),
    (r"(?<![а-яё])тул[аеуы]\b", "Тула", "msk"),
    (r"(?<![а-яё])ярославл", "Ярославль", "msk"),
    (r"(?<![а-яё])твер[ьи]\b", "Тверь", "msk"),
    (r"(?<![а-яё])калуг", "Калуга", "msk"),
    (r"(?<![а-яё])ростов(?:-на-дону)?\b", "Ростов", "krasnodar"),
    (r"(?<![а-яё])карели", "Карелия", "spb"),
    (r"(?<![а-яё])петрозаводск", "Карелия", "spb"),
)

_REGION_SHORT_CITY = {
    "sochi_abhazia": "Абхазия",
    "msk": "Москва",
    "spb": "Питер",
    "krasnodar": "Юг",
}


def _detect_race_city_and_region(title: str, summary: str, fallback_region: str = "other") -> Tuple[str, str]:
    """Определяет город и регион по границам слов (сначала в локации до '—', затем по всему тексту)."""
    sum_s = (summary or "").strip()
    loc_head = sum_s.split(" — ", 1)[0].lower() if " — " in sum_s else sum_s[:90].lower()
    title_low = (title or "").lower()
    full_low = f"{title_low} {sum_s.lower()}"

    for scope in (loc_head, title_low, full_low):
        if not scope:
            continue
        for pat, city, reg in _CITY_LOOKUP:
            if re.search(pat, scope):
                return city, reg
    eff_reg = fallback_region if fallback_region in REGION_LABELS else "other"
    return _REGION_SHORT_CITY.get(eff_reg, ""), eff_reg


_DEDUP_STOP_TOKENS = {
    "гонка", "велогонка", "велозаезд", "заезд", "марафон", "веломарафон",
    "кубок", "чемпионат", "первенство", "этап", "финал", "серия", "фестиваль",
    "зимний", "зимняя", "весенний", "весенняя", "летний", "летняя", "осенний", "осенняя",
    "новогодний", "новогодняя", "любительский", "любительская", "россии", "открытый",
    "году", "года", "2026", "2027", "москва", "питер", "сочи", "гагра",
}

_DEDUP_ANCHOR_STEMS = (
    "немарафон", "марзокки", "marzocchi", "садовое", "крылатск", "стрелковк",
    "петяярви", "ёлочк", "елочк", "волосов", "grvl80", "тригор", "медн",
    "sputnik", "спутник", "xcnews", "велокросс", "истоку",
)


def _race_sig_tokens(title: str) -> set:
    words = re.findall(r"[a-zа-яё0-9]{4,}", (title or "").lower())
    return {w for w in words if w not in _DEDUP_STOP_TOKENS}


def _is_fatracing_own_event(title_low: str, blob_low: str) -> bool:
    """Определяет собственные гонки FATRACING (в отличие от чужих стартов из их общего .ics-календаря)."""
    if "fatracing" in title_low:
        return True
    return any(
        k in blob_low
        for k in (
            "чемпионат зимнего кросса",
            "весенние выходные велокросса",
            "организатор: fatracing",
            "организатор: ⚡ fatracing",
        )
    ) or bool(re.search(r"(?<![а-яё])чзк(?![а-яё])", title_low))


_OFFICIAL_ORGANIZER_CHANNELS = {
    "cyclingrace",
    "fvsr",
    "ralanpro",
    "ralan_pro",
    "granfondoru",
    "granfondo_ru",
    "lastrada_race",
    "lastradarace",
    "marzocchicup",
    "marzocchi_cup",
    "vysshaya_liga",
    "topliga",
    "horizoncycling",
    "xcnews",
    "velogearance",
}


def _extract_day_or_stage_num(title_low: str) -> Optional[str]:
    """Извлекает номер дня/этапа из названия ('1-й день', 'день 2', '2 этап'), чтобы не склеивать 2-дневки."""
    m = re.search(r"(\d+)\s*(?:-?[йяе]?\s*)?(?:день|этап|тур|заезд)", title_low)
    if m:
        return m.group(1)
    m2 = re.search(r"(?:день|этап|тур)\s*#?\s*(\d+)", title_low)
    if m2:
        return m2.group(1)
    return None


def _is_same_race_event(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    """Проверяет, описывают ли две записи одну и ту же гонку (без склейки 2-дневок и разных этапов)."""
    da = str(a.get("event_date") or "")[:10]
    db = str(b.get("event_date") or "")[:10]
    if not da or not db:
        return False
    try:
        day_diff = abs((datetime.date.fromisoformat(da) - datetime.date.fromisoformat(db)).days)
    except Exception:
        day_diff = 0 if da == db else 99
    if day_diff > 1:
        return False

    ta_low = (a.get("title") or "").lower()
    tb_low = (b.get("title") or "").lower()

    # Разные номера дней/этапов (например, 1-й день vs 2-й день) никогда не склеиваем
    num_a = _extract_day_or_stage_num(ta_low)
    num_b = _extract_day_or_stage_num(tb_low)
    if num_a and num_b and num_a != num_b:
        return False

    # Сдвиг на ±1 день разрешён ТОЛЬКО между разными источниками (например, официал перекрывает .ics)
    if day_diff > 0:
        ch_a = (a.get("source_ch") or "").strip().lower()
        ch_b = (b.get("source_ch") or "").strip().lower()
        if ch_a and ch_b and ch_a == ch_b:
            return False
        tier_a = int(a.get("source_tier", 2))
        tier_b = int(b.get("source_tier", 2))
        if tier_a == tier_b:
            return False

    na = re.sub(r"[^a-zа-яё0-9]+", "", ta_low)
    nb = re.sub(r"[^a-zа-яё0-9]+", "", tb_low)
    if na and nb and (na[:18] == nb[:18] or (len(na) >= 8 and na in nb) or (len(nb) >= 8 and nb in na)):
        return True

    for stem in _DEDUP_ANCHOR_STEMS:
        if stem in ta_low and stem in tb_low:
            return True

    if day_diff > 0:
        return False

    toks_a = _race_sig_tokens(ta_low)
    toks_b = _race_sig_tokens(tb_low)
    if toks_a and toks_b:
        inter = len(toks_a & toks_b)
        min_len = min(len(toks_a), len(toks_b))
        if inter >= 2 or (min_len > 0 and (inter / min_len) >= 0.5):
            return True

    sa_low = (a.get("summary") or "").lower()
    sb_low = (b.get("summary") or "").lower()
    for loc_anchor in ("сосновк", "красногорск", "крылатск", "садовое кольцо", "архипо-осиповк"):
        if loc_anchor in f"{ta_low} {sa_low}" and loc_anchor in f"{tb_low} {sb_low}":
            return True
    return False


def _collect_combined_races(
    indexed_events: List[dict],
    region_filter: str = "all",
    disc_filter: str = "all",
    period_filter: str = "year",
) -> List[Dict[str, Any]]:
    """
    Объединяет гонки/фестивали Abhaz Band и события из events_index с хитрым приоритетом:
    Tier 0: Abhaz Band (всегда первые, если есть в выбранном периоде/регионе)
    Tier 1: FATRACING (в приоритете после Abhaz Band, либо первые, если наших гонок в периоде нет)
    Tier 2: Все остальные старты (с умной склейкой дублей по дате и смысловым токенам).
    """
    today_d = datetime.datetime.now(MSK_TZ).date()
    items: List[Dict[str, Any]] = []
    seen_ab = set()

    for dk in sorted(RIDES_DATA.keys()):
        try:
            d_obj = datetime.date.fromisoformat(dk)
            if d_obj < today_d:
                continue
        except Exception:
            continue
        r = RIDES_DATA[dk]
        rtype = (r.get("rtype") or "").lower()
        t_low = (r.get("title") or "").lower()
        rid = str(r.get("id") or "").strip()
        if rtype == "camp" or any(k in t_low for k in ("кэмп", "кемп", "camp", "dourtour", "dour tour")):
            continue
        is_race_or_fest = (
            rtype == "festival"
            or any(k in t_low for k in ("hill climb", "velorun", "гонк"))
        )
        if not is_race_or_fest:
            continue
        sig = (r.get("title"), r.get("date_display"))
        if sig in seen_ab:
            continue
        seen_ab.add(sig)

        ab_disc = "gravel" if any(k in t_low for k in ("dour", "гравел", "gravel")) else "road"
        if region_filter != "all" and region_filter != "sochi_abhazia":
            continue
        if disc_filter != "all" and ab_disc != disc_filter:
            continue
        if not _race_matches_period(dk, period_filter, today_d):
            continue

        r_url = (
            f"https://t.me/{BOT_USERNAME}?startapp={rid}"
            if rid.startswith("ride_")
            else f"https://t.me/{BOT_USERNAME}?startapp=ride_{rid}"
        ) if rid else f"https://t.me/{BOT_USERNAME}?startapp=calendar"
        items.append({
            "key": f"ab_{dk}",
            "priority": 0,
            "badge": "🏆",
            "title": r.get("title") or "Событие Abhaz Band",
            "event_date": dk,
            "date_display": r.get("date_display") or dk,
            "region": "sochi_abhazia",
            "city": "Гагра",
            "discipline": ab_disc,
            "summary": (r.get("desc") or "").strip(),
            "source_url": r_url,
            "source_label": "Abhaz Band",
        })

    _PRO_NEWS_SOURCES = (
        "velodaily", "kamikazenews", "cyclingnews", "cyclingweekly",
        "gravelcyclist", "bikeradar", "bikerumor", "velolive", "eurosport", "gcn",
    )
    _PRO_RACE_STOPWORDS = (
        "кубок мира", "world cup", "world tour", "worldtour", "proseries", "uci",
        "тур де франс", "tour de france", "джиро", "giro d", "вуэльта", "vuelta",
        "тиррено", "адриатико", "tirreno", "париж-ницц", "париж-рубе", "милан-сан-ремо",
        "страде бьянке", "strade bianche", "тур фландрии", "льеж", "амстел голд",
        "дофине", "тур швейцарии", "ломбардия", "сан-себастьян", "каталонии",
        "тур польши", "даун андер", "омлооп", "omloop", "dwars", "e3 saxo",
        "гент-вевельгем", "флеш валлонь", "романди", "гранд-тур", "grand tour",
        "ван арт", "ван дер пул", "погачар", "вингегор", "эвенепул", "намюр", "рубе",
    )
    _NON_RACE_STOPWORDS = (
        "офп", "тренировк", "велоинтенсив", "клубная встреча", "коферайд",
        "кофе-райд", "беговой утренник", "утренник", "лекция", "семинар",
        "вебинар", "мастер-класс", "велокэмп", "велокемп",
        "новогодний заезд", "праздничный заезд", "велопрогулк", "покатушк",
    )
    _AMATEUR_RACE_MARKERS = (
        "гонк", "марафон", "гран фондо", "gran fondo", "критериум", "бревет",
        "кросс-кантри", "велокросс", "циклокросс", "офф-роуд", "off-road",
        "разделк", "фестивал", "la strada", "кубок", "чемпионат",
        "первенство", "спринт", "hill", "к истоку днепра",
    )
    _GLOBAL_EXCLUDE_TITLE = (
        "кэмп", "кемп", "велокэмп", "велокемп", " camp", "camp ",
        "велотур", "велопутешеств", "путь самурая",
        "онежская ледовая", "беговой трейл", "трейлран", "полумарафон",
        "велокульт", "выставк", "экспо", "expo",
    )
    _GLOBAL_EXCLUDE_ONLINE = (
        "онлайн", "online", "zwift", "wattattack", "rouvy", "mywhoosh",
        "крутилк", "komon", "виртуальн", "велостанок", "на станке",
    )
    _GLOBAL_EXCLUDE_FOREIGN = (
        "нидерланд", "голланди", "netherlands", "europe/amsterdam", "валкенбург",
        "испани", "spain", "итали", "italy", "франци", "france",
        "германи", "germany", "бельги", "belgium", "австри", "austria",
        "швейцар", "switzerland", "турци", "turkey", "китай", "china", "хайнань",
        "оаэ", "дубай", "dubai", "таиланд", "thailand", "грузи", "georgia",
        "армени", "armenia", "казахстан", "kazakhstan", "узбекистан", "польш", "чехи",
        "великобрит", "usa", "сша",
    )

    def _source_rank(e: dict) -> Tuple[int, int]:
        """
        Приоритет достоверности данных при склейке дублей:
        0 — официальный канал/сайт организатора (или собственная гонка FATRACING)
        1 — календарь-агрегатор FATRACING (.ics) для чужих стартов
        2 — сторонние велоканалы и репосты
        """
        ch = (e.get("source_channel") or "").strip().lower()
        u = (e.get("source_url") or "").strip().lower()
        t_l = (e.get("title") or "").strip().lower()
        b_l = f"{t_l} {(e.get('summary') or '').strip().lower()}"
        if ch in _OFFICIAL_ORGANIZER_CHANNELS:
            return (0, -len(e.get("summary") or ""))
        if ("fatracing" in ch or "fatracing.ru" in u) and _is_fatracing_own_event(t_l, b_l):
            return (0, -len(e.get("summary") or ""))
        if "fatracing" in ch or "fatracing.ru" in u:
            return (1, -len(e.get("summary") or ""))
        return (2, -len(e.get("summary") or ""))

    sorted_indexed = sorted(indexed_events or [], key=_source_rank)

    ext_items: List[Dict[str, Any]] = []
    for ev in sorted_indexed:
        src_ch = (ev.get("source_channel") or "").strip().lower()
        src_url = (ev.get("source_url") or "").strip()
        title_clean = (ev.get("title") or "Старт").strip()
        summary_clean = (ev.get("summary") or "").strip()
        t_low = title_clean.lower()
        blob_low = f"{t_low} {summary_clean.lower()}"

        # Исключаем репосты собственных событий Abhaz Band (они уже идут в Tier 0 из RIDES_DATA)
        if src_ch == "abhazbandnews" or any(
            k in blob_low for k in ("abhaz band", "abhazband", "мамдзыщх", "мамдзышх", "velorun")
        ) or ("hill climb" in blob_low and "гагр" in blob_low):
            continue

        ev_disc = (ev.get("discipline") or "all").strip().lower()
        if ev_disc in ("online", "hidden"):
            continue
        if any(w in blob_low for w in ("мтб", "mtb", "хсс", "xcc", "xco", "xcm", "кросс-кантри", "шорт-трек", "шорт трек")):
            ev_disc = "mtb"
        elif any(w in blob_low for w in ("гревел", "гравел", "гравий", "gravel", "grvl", "велокросс", "циклокросс")):
            ev_disc = "gravel"
        elif re.search(r"(?<![а-яё-])(?:велотрек|трек)(?![а-яё])", blob_low):
            ev_disc = "road"

        if any(w in t_low for w in _GLOBAL_EXCLUDE_TITLE):
            continue
        if aggregator._is_date_only_title(title_clean):
            continue
        if any(w in blob_low for w in ("велотур", "беговой трейл", "беговая ультра", "трейлраннинг", "edge ultra", "edge-ultra")):
            continue
        if any(w in blob_low for w in _GLOBAL_EXCLUDE_ONLINE):
            continue
        if any(w in blob_low for w in _GLOBAL_EXCLUDE_FOREIGN):
            continue
        if any(w in blob_low for w in _PRO_RACE_STOPWORDS):
            continue

        is_fat_feed = ("fatracing" in src_ch) or ("fatracing.ru" in src_url.lower())
        is_fat_own = _is_fatracing_own_event(t_low, blob_low)
        if not is_fat_feed and not is_fat_own:
            if any(p in src_ch for p in _PRO_NEWS_SOURCES):
                continue
            if any(w in t_low for w in _NON_RACE_STOPWORDS):
                continue
            if not any(m in blob_low for m in _AMATEUR_RACE_MARKERS):
                continue

        city_det, ev_reg = _detect_race_city_and_region(title_clean, summary_clean, fallback_region=(ev.get("region") or "other").strip().lower())
        ev_date = ev.get("event_date")
        if region_filter != "all" and ev_reg != region_filter and ev_reg != "all":
            continue
        if disc_filter != "all" and ev_disc != "all" and ev_disc != disc_filter:
            continue
        if not _race_matches_period(ev_date, period_filter, today_d):
            continue

        cand = {
            "key": f"ev_{int(ev['id'])}",
            "priority": 1 if is_fat_own else 2,
            "badge": "⚡" if is_fat_own else RACES_DISC_META.get(ev_disc, ("🏁", ""))[0],
            "title": title_clean,
            "event_date": ev_date or "9999-12-31",
            "date_display": (ev.get("date_display") or ev_date or "дата уточняется").strip(),
            "region": ev_reg,
            "city": city_det,
            "discipline": ev_disc,
            "summary": summary_clean,
            "source_url": src_url,
            "source_ch": src_ch,
            "source_tier": _source_rank(ev)[0],
            "source_label": "FATRACING" if (is_fat_feed or is_fat_own) else (f"@{src_ch}" if src_ch else "Календарь"),
        }

        if any(_is_same_race_event(existing, cand) for existing in ext_items):
            continue
        ext_items.append(cand)

    items.extend(ext_items)
    items.sort(key=lambda x: (x["priority"], x["event_date"], x["title"].lower()))
    return items


_SHORT_MONTH_MAP = {
    "январ": "янв", "феврал": "фев", "март": "мар", "апрел": "апр",
    "ма": "мая", "июн": "июн", "июл": "июл", "август": "авг",
    "сентябр": "сен", "октябр": "окт", "ноябр": "ноя", "декабр": "дек",
}


def _format_race_short_date(date_disp: str, ev_iso: str = "") -> str:
    """Оставляет только чистую компактную дату без дней недели и года: '17 апр', '18–19 сен', '9 мая'."""
    s = (date_disp or "").strip()
    s = re.sub(r"\([^)]*\)", "", s).strip()
    s = re.sub(r"\b20\d{2}\b", "", s).strip(" ,.-")
    def _abbr_m(m: re.Match) -> str:
        w = m.group(0).lower()
        for pref, short in _SHORT_MONTH_MAP.items():
            if w.startswith(pref):
                return short
        return w[:3]
    s = re.sub(r"[А-Яа-яЁё]{3,}", _abbr_m, s)
    s = re.sub(r"\s{2,}", " ", s).strip()
    if s:
        return s[:12]
    if ev_iso and re.match(r"^\d{4}-\d{2}-\d{2}$", ev_iso):
        try:
            d = datetime.date.fromisoformat(ev_iso)
            m_full = _RU_MONTHS_GEN[d.month]
            return f"{d.day} {_SHORT_MONTH_MAP.get(m_full[:5], m_full[:3])}"
        except Exception:
            pass
    return "Скоро"


def _extract_race_city(rc: Dict[str, Any]) -> str:
    if rc.get("city"):
        return str(rc["city"])
    if rc.get("priority") == 0:
        return "Гагра"
    city_det, _ = _detect_race_city_and_region(rc.get("title") or "", rc.get("summary") or "", fallback_region=rc.get("region") or "other")
    return city_det


def _shorten_race_title(title: str) -> str:
    t = (title or "").strip()
    t = re.sub(r"\b20\d{2}\s*[–\-/]\s*20\d{2}\b", "", t)
    t = re.sub(r"\b20\d{2}\b", "", t)
    t = re.sub(r"\([^)]*\)", "", t)
    t = re.sub(r"Чемпионат\s+зимнего\s+кросса(?:\s+FATRACING)?", "ЧЗК", t, flags=re.IGNORECASE)
    t = re.sub(r"Весенние\s+выходные\s+велокросса", "ВВВ", t, flags=re.IGNORECASE)
    t = re.sub(r"Зимнее\s+путешествие\s+к\s+истоку.*", "Зимний марафон", t, flags=re.IGNORECASE)
    t = re.sub(r"Новогодний\s+немарафон.*", "Новогодний немарафон", t, flags=re.IGNORECASE)
    t = re.sub(r"\bвеломарафон\b", "марафон", t, flags=re.IGNORECASE)
    t = re.sub(r"\bВечернее\s+", "Веч. ", t, flags=re.IGNORECASE)
    t = re.sub(r"^(?:Зимний|Летний|Весенний|Осенний)\s+Кубок\s+", "", t, flags=re.IGNORECASE)
    t = re.sub(r"^Любительский\s+чемпионат\s+", "Чемп. ", t, flags=re.IGNORECASE)
    t = re.sub(r"\s*[-—]\s*(\d{2,4})\s*км\b", r" \1", t, flags=re.IGNORECASE)
    if " — " in t:
        left, right = t.split(" — ", 1)
        if len(left.strip()) >= 12 and not re.search(r"\d{3}", right):
            t = left.strip()
    t = re.sub(r"\s{2,}", " ", t).strip(" ,.-—")
    return t


async def build_races_list_ui(
    session: ClientSession,
    user_id: int,
    region_filter: str = "all",
    disc_filter: str = "all",
    period_filter: str = "year",
    page: int = 0,
) -> Tuple[str, Dict[str, Any]]:
    if not RIDES_DATA:
        await load_remote_data()
    indexed = await aggregator.sb_list_upcoming_events(session, region=None, limit=500)
    races = _collect_combined_races(indexed, region_filter=region_filter, disc_filter=disc_filter, period_filter=period_filter)

    per_page = 6
    total = len(races)
    max_page = max(0, (total - 1) // per_page)
    cur_page = max(0, min(int(page), max_page))
    chunk = races[cur_page * per_page : (cur_page + 1) * per_page]

    reg_lbl = "🌍 Вся РФ и Абхазия" if region_filter == "all" else REGION_LABELS.get(region_filter, region_filter)
    disc_em, disc_lbl = RACES_DISC_META.get(disc_filter, ("🏁", "Все"))
    per_lbl = RACES_PERIOD_LABELS.get(period_filter, "Весь сезон")

    lines = [
        "🏁 <b>Гонки и старты (РФ и Абхазия)</b>\n",
        f"• Регион: <b>{html.escape(reg_lbl)}</b>",
        f"• Дисциплина: <b>{disc_em} {html.escape(disc_lbl)}</b> • Период: <b>{html.escape(per_lbl)}</b>",
        f"• Найдено стартов: <b>{total}</b>\n",
    ]

    kb_rows: List[List[Dict[str, Any]]] = []
    if chunk:
        for rc in chunk:
            d_short = _format_race_short_date(rc["date_display"], rc.get("event_date", ""))
            t_short = _shorten_race_title(rc["title"])
            city_lbl = _extract_race_city(rc)
            city_suffix = f" · {city_lbl}" if (city_lbl and city_lbl.lower() not in t_short.lower()) else ""
            max_t_len = max(12, 34 - len(d_short) - len(city_suffix))
            if len(t_short) > max_t_len:
                cut = t_short[: max_t_len - 1]
                if " " in cut and len(cut.rsplit(" ", 1)[0]) >= 8:
                    cut = cut.rsplit(" ", 1)[0]
                t_short = cut.rstrip(" .,-—") + "…"
            btn_lbl = f"{rc['badge']} {d_short} • {t_short}{city_suffix}"
            kb_rows.append([
                {"text": btn_lbl, "callback_data": f"rc_view:{rc['key']}:{region_filter}:{disc_filter}:{period_filter}:{cur_page}"}
            ])
        lines.append("<i>🏆 Abhaz Band • ⚡ FATRACING • Нажми на старт, чтобы открыть детали и поставить напоминание:</i>")
    else:
        lines.append("<i>По выбранным фильтрам стартов пока нет — попробуй переключить регион или период ниже.</i>")

    if max_page > 0:
        nav_row: List[Dict[str, Any]] = []
        if cur_page > 0:
            nav_row.append({"text": "◀️ Назад", "callback_data": f"rc_list:{region_filter}:{disc_filter}:{period_filter}:{cur_page - 1}"})
        nav_row.append({"text": f"{cur_page + 1}/{max_page + 1}", "callback_data": "ignore"})
        if cur_page < max_page:
            nav_row.append({"text": "Вперёд ▶️", "callback_data": f"rc_list:{region_filter}:{disc_filter}:{period_filter}:{cur_page + 1}"})
        kb_rows.append(nav_row)

    disc_row = []
    for dk in ("all", "road", "gravel", "mtb"):
        em, lbl = RACES_DISC_META[dk]
        mark = "✅ " if dk == disc_filter else ""
        disc_row.append({"text": f"{mark}{em} {lbl}", "callback_data": f"rc_list:{region_filter}:{dk}:{period_filter}:0"})
    kb_rows.append(disc_row[:2])
    kb_rows.append(disc_row[2:])

    next_p_idx = (RACES_PERIOD_ORDER.index(period_filter) + 1) % len(RACES_PERIOD_ORDER) if period_filter in RACES_PERIOD_ORDER else 0
    next_period = RACES_PERIOD_ORDER[next_p_idx]
    kb_rows.append([
        {"text": f"📅 {per_lbl} ↻", "callback_data": f"rc_list:{region_filter}:{disc_filter}:{next_period}:0"},
        {"text": f"📍 {reg_lbl[:18]}", "callback_data": f"rc_reg:{region_filter}:{disc_filter}:{period_filter}"},
    ])
    kb_rows.append([
        {"text": "🔔 Мои напоминания", "callback_data": "rem_list:races"},
        {"text": "🏠 Меню", "callback_data": "nav_overview"},
    ])
    return "\n".join(lines)[:4000], {"inline_keyboard": kb_rows}


def build_races_region_ui(user_region: str, current_filter: str, disc_filter: str, period_filter: str) -> Tuple[str, Dict[str, Any]]:
    my_lbl = REGION_LABELS.get(user_region, REGION_LABELS["sochi_abhazia"])
    rows: List[List[Dict[str, Any]]] = [
        [{"text": f"{'✅ ' if current_filter == user_region else ''}📍 Мой регион ({my_lbl})", "callback_data": f"rc_list:{user_region}:{disc_filter}:{period_filter}:0"}],
        [{"text": f"{'✅ ' if current_filter == 'all' else ''}🌍 Вся РФ и Абхазия", "callback_data": f"rc_list:all:{disc_filter}:{period_filter}:0"}],
    ]
    for rk, rlbl in DIGEST_REGIONS:
        if rk == user_region:
            continue
        rows.append([{"text": f"{'✅ ' if current_filter == rk else ''}{rlbl}", "callback_data": f"rc_list:{rk}:{disc_filter}:{period_filter}:0"}])
    rows.append([{"text": "⬅️ Назад к гонкам", "callback_data": f"rc_list:{current_filter}:{disc_filter}:{period_filter}:0"}])
    return "📍 <b>Выбери регион для списка гонок и стартов:</b>", {"inline_keyboard": rows}



_FATRACING_PAGE_CACHE: Dict[str, Tuple[float, Dict[str, str]]] = {}
_FATRACING_CACHE_TTL = 21600.0  # 6 часов


async def _fetch_fatracing_page_meta(session: ClientSession, url: str) -> Dict[str, str]:
    """Лёгкий парсер страницы гонки на fatracing.ru (с кэшем на 6 ч): вытаскивает тип гонки, локацию и организатора."""
    if not url or "fatracing.ru" not in url.lower():
        return {}
    now_m = time.monotonic()
    cached = _FATRACING_PAGE_CACHE.get(url)
    if cached and (now_m - cached[0]) < _FATRACING_CACHE_TTL:
        return cached[1]

    meta: Dict[str, str] = {}
    try:
        async with session.get(
            url,
            headers={"User-Agent": "Mozilla/5.0 (compatible; AbhazBandBot/1.0)"},
            timeout=4,
        ) as resp:
            if resp.status != 200:
                return {}
            raw_html = await resp.text(errors="ignore")
    except Exception:
        return {}

    # Убираем теги, оставляем чистый текст со страницы
    plain = re.sub(r"<script[^>]*>.*?</script>", " ", raw_html, flags=re.DOTALL | re.IGNORECASE)
    plain = re.sub(r"<style[^>]*>.*?</style>", " ", plain, flags=re.DOTALL | re.IGNORECASE)
    plain = re.sub(r"<[^>]+>", " ", plain)
    plain = html.unescape(plain)
    plain = re.sub(r"\s+", " ", plain).strip()
    plain_low = plain.lower()

    # 1. Тип гонки (например: "ТИП ГОНКИ ТРЕК", "· Велокросс")
    m_type = re.search(r"тип\s+гонки\s+([А-Яа-яЁёA-Za-z\-]+)", plain, flags=re.IGNORECASE)
    if m_type:
        meta["race_type"] = m_type.group(1).strip()
    elif "· трек" in plain_low:
        meta["race_type"] = "Трек"
    elif "· велокросс" in plain_low or "велокросс" in plain_low:
        meta["race_type"] = "Велокросс"

    # 2. Локация (например: "ЛОКАЦИЯ: САНКТ-ПЕТЕРБУРГ")
    m_loc = re.search(r"локация:\s*([А-Яа-яЁёA-Za-z0-9\-\s,]{3,60}?)(?=\s+(?:тип\s+гонки|из\s+анонса|подготовиться|дата|дистанц)|$)", plain, flags=re.IGNORECASE)
    if m_loc:
        meta["location"] = m_loc.group(1).strip(" ,.-")

    # 3. Организатор (ФВСР и др.)
    if "федерация велосипедного спорта россии" in plain_low or "фвср" in plain_low:
        meta["organizer"] = "ФВСР"

    _FATRACING_PAGE_CACHE[url] = (now_m, meta)
    return meta


async def build_race_card_ui(
    session: ClientSession,
    race_key: str,
    back_reg: str,
    back_disc: str,
    back_period: str,
    back_page: int,
    is_admin: bool = False,
) -> Tuple[str, Dict[str, Any]]:
    back_cb = f"rc_list:{back_reg}:{back_disc}:{back_period}:{back_page}"
    title = ""
    date_disp = ""
    ev_iso = ""
    region = "sochi_abhazia"
    disc = "road"
    summary = ""
    src_url = ""
    src_label = ""

    if race_key.startswith("ab_"):
        dk = race_key[3:]
        if not RIDES_DATA:
            await load_remote_data()
        r = RIDES_DATA.get(dk)
        if not r:
            return "⚠️ Событие не найдено.", {"inline_keyboard": [[{"text": "⬅️ К гонкам", "callback_data": back_cb}]]}
        title = r.get("title") or "Событие Abhaz Band"
        date_disp = r.get("date_display") or dk
        ev_iso = dk
        region = "sochi_abhazia"
        disc = "gravel" if any(k in title.lower() for k in ("dour", "гравел", "gravel")) else "road"
        summary = (r.get("desc") or "").strip()
        rid = str(r.get("id") or "").strip()
        src_url = (
            f"https://t.me/{BOT_USERNAME}?startapp={rid}"
            if rid.startswith("ride_")
            else f"https://t.me/{BOT_USERNAME}?startapp=ride_{rid}"
        ) if rid else f"https://t.me/{BOT_USERNAME}?startapp=calendar"
        src_label = "🏆 Abhaz Band"
    elif race_key.startswith("ev_"):
        try:
            eid = int(race_key[3:])
        except ValueError:
            return "⚠️ Событие не найдено.", {"inline_keyboard": [[{"text": "⬅️ К гонкам", "callback_data": back_cb}]]}
        ev = await aggregator.sb_get_event_by_id(session, eid)
        if not ev:
            return "⚠️ Событие не найдено или уже прошло.", {"inline_keyboard": [[{"text": "⬅️ К гонкам", "callback_data": back_cb}]]}
        title = (ev.get("title") or "Старт").strip()
        date_disp = (ev.get("date_display") or ev.get("event_date") or "дата уточняется").strip()
        ev_iso = str(ev.get("event_date") or "")
        region = (ev.get("region") or "other").strip().lower()
        disc = (ev.get("discipline") or "all").strip().lower()
        summary = (ev.get("summary") or "").strip()
        src_url = (ev.get("source_url") or "").strip()
        src_ch = (ev.get("source_channel") or "").strip()
        src_label = "⚡ FATRACING" if ("fatracing" in src_ch.lower() or "fatracing" in src_url.lower()) else (f"@{src_ch}" if src_ch else "Календарь")
    else:
        return "⚠️ Событие не найдено.", {"inline_keyboard": [[{"text": "⬅️ К гонкам", "callback_data": back_cb}]]}

    page_meta = await _fetch_fatracing_page_meta(session, src_url) if src_url else {}
    full_blob_low = f"{title} {summary} {page_meta.get('race_type', '')} {page_meta.get('location', '')}".lower()

    # Уточняем регион по границам слов (включая Красногорск / Московскую область -> msk)
    _, det_reg = _detect_race_city_and_region(title, f"{summary} {page_meta.get('location', '')}", fallback_region=region)
    if det_reg:
        region = det_reg

    # Уточняем дисциплину и подтип для шапки (Трек / Велокросс)
    disc_subtype = ""
    if any(w in full_blob_low for w in ("мтб", "mtb", "хсс", "xcc", "xco", "xcm", "кросс-кантри", "шорт-трек", "шорт трек")):
        disc = "mtb"
        if any(w in full_blob_low for w in ("шорт-трек", "шорт трек", "хсс", "xcc")):
            disc_subtype = "Шорт-трек"
    elif any(w in full_blob_low for w in ("велокросс", "циклокросс")):
        disc = "gravel"
        disc_subtype = "Велокросс"
    elif re.search(r"(?<![а-яё-])(?:велотрек|трек|track)(?![а-яё])", full_blob_low):
        disc = "road"
        disc_subtype = "Трек"
    elif any(w in full_blob_low for w in ("гревел", "гравел", "гравий", "gravel", "grvl")):
        disc = "gravel"

    real_org = ""
    clean_summary = summary
    if summary:
        m_org = re.search(
            r"Организатор:\s*([^\n]+?)(?=\s+(?:Тип|Подробнее|Календарь|Регистрация|Сайт|Источник):|$)",
            summary,
            flags=re.IGNORECASE,
        )
        if m_org:
            real_org = m_org.group(1).strip(" .;,—-")
        clean_summary = re.sub(
            r"(?:Календарь организатора:\s*)?Организатор:\s*[^\n]+?(?=\s+(?:Тип|Подробнее|Источник):|$)",
            "",
            clean_summary,
            flags=re.IGNORECASE,
        )
        clean_summary = re.sub(r"\s*Тип:\s*[^\n]+?(?=\s+(?:Подробнее|Источник):|$)", "", clean_summary, flags=re.IGNORECASE)
        clean_summary = re.sub(r"\s*Часовой пояс:\s*\S+", "", clean_summary, flags=re.IGNORECASE)
        clean_summary = re.sub(r"\s*(?:Подробнее|Источник|Календарь организатора):\s*$", "", clean_summary, flags=re.IGNORECASE)
        clean_summary = re.sub(r"[ \t]{2,}", " ", clean_summary).strip(" —-")

    if not real_org:
        if any(k in full_blob_low for k in ("садовое кольцо", "крылатские холмы", "две реки", "cyclingrace", "sputnik:")):
            real_org = "CyclingRace"
        elif page_meta.get("organizer"):
            real_org = page_meta["organizer"]
        elif "фвср" in full_blob_low or "федерация велосипедного спорта россии" in full_blob_low:
            real_org = "ФВСР"
        elif "высшая лига" in full_blob_low or "три горы" in full_blob_low:
            real_org = "Высшая Лига"
        elif "немарафон" in full_blob_low and "сосновк" in full_blob_low:
            real_org = "Ralan.pro"
        elif "fatracing" in title.lower():
            real_org = "⚡ FATRACING"

    reg_lbl = REGION_LABELS.get(region, "🌍 Вся РФ")
    d_em, d_lbl = RACES_DISC_META.get(disc, ("🏁", "Все"))
    disc_display = f"{d_em} {d_lbl} ({disc_subtype})" if disc_subtype else f"{d_em} {d_lbl}"
    lines = [
        f"🏁 <b>{html.escape(title)}</b>",
        f"📅 <b>Дата:</b> {html.escape(date_disp)}",
        f"📍 <b>Регион:</b> {html.escape(reg_lbl)} • {html.escape(disc_display)}",
    ]
    if real_org and real_org != src_label:
        lines.append(f"🏷 <b>Организатор:</b> {html.escape(real_org)}")
        lines.append(f"📡 <b>Источник:</b> {html.escape(src_label)}")
    else:
        lines.append(f"🏷 <b>Организатор:</b> {html.escape(real_org or src_label)}")
    if clean_summary:
        if len(clean_summary) >= 220 and clean_summary[-1] not in '.!?»"':
            last_end = max(clean_summary.rfind(". "), clean_summary.rfind("! "), clean_summary.rfind("? "))
            if last_end >= 80:
                clean_summary = clean_summary[: last_end + 1].strip()
        lines.append(f"\n{html.escape(clean_summary)}")
    if src_url:
        lines.append(f"\n🔗 <a href=\"{html.escape(src_url, quote=True)}\">Открыть детали / регистрацию</a>")

    kb_rows: List[List[Dict[str, Any]]] = []
    if ev_iso and re.match(r"^\d{4}-\d{2}-\d{2}$", ev_iso):
        today_d = datetime.datetime.now(MSK_TZ).date()
        try:
            days_left = (datetime.date.fromisoformat(ev_iso) - today_d).days
        except ValueError:
            days_left = 0
        rem_btns: List[Dict[str, Any]] = []
        if days_left > 30:
            rem_btns.append({"text": "🔔 За 30 дней", "callback_data": f"rc_rem:{race_key}:30"})
        if days_left > 7:
            rem_btns.append({"text": "🔔 За 7 дней", "callback_data": f"rc_rem:{race_key}:7"})
        if days_left >= 1 and not rem_btns:
            rem_btns.append({"text": "🔔 Накануне (19:00)", "callback_data": f"rc_rem:{race_key}:1"})
        if rem_btns:
            kb_rows.append(rem_btns)

    kb_rows.append([
        {"text": "⚡ Питание на гонку", "callback_data": "nt_start"},
        {"text": "🤝 Найти компаньона", "callback_data": f"bd_board:{region if region in REGION_LABELS else 'sochi_abhazia'}"},
    ])
    if is_admin and race_key.startswith("ev_"):
        kb_rows.append([{"text": "🙈 Скрыть из гонок (Админ)", "callback_data": f"rc_hide:{race_key}:{back_reg}:{back_disc}:{back_period}:{back_page}"}])
    kb_rows.append([{"text": "⬅️ К списку гонок", "callback_data": back_cb}])
    return "\n".join(lines)[:4000], {"inline_keyboard": kb_rows}


def get_ride_ui(date_str: str):
    ride = RIDES_DATA.get(date_str)
    if not ride:
        cur_y, cur_m = get_allowed_months()[0]
        return get_calendar_ui(cur_y, cur_m)

    text = (
        f"{ride['type']} <b>{ride['title']}</b>\n"
        f"📅 <b>Дата:</b> {date_str}\n\n"
        f"{ride['desc']}"
    )
    y, m, d = date_str.split("-")
    markup = {
        "inline_keyboard": [
            [{"text": "🚴 Занять слот на этот выезд", "callback_data": f"book_ride:{date_str}"}],
            [{"text": "🔔 Напомнить о заезде (выбрать время)", "callback_data": f"rem_ride:{date_str}"}],
            [
                {"text": "🌤 Погода (🌴 Гагра)", "callback_data": "ai_wx:gagra"},
                {"text": "⚡ Питание на заезд", "callback_data": "nt_start"},
            ],
            [{"text": "🔙 Назад в календарь", "callback_data": f"nav_cal:{y}:{int(m)}"}],
        ]
    }
    return text, markup


def get_camps_ui(idx: int):
    if not CAMPS_DATA:
        return "Данные кэмпов загружаются...", {"inline_keyboard": [[{"text": "🏠 Меню", "callback_data": "nav_overview"}]]}

    idx = idx % len(CAMPS_DATA)
    camp = CAMPS_DATA[idx]
    badge = "🔥 Ближайший кэмп" if idx == 0 else f"Кэмп {idx + 1} из {len(CAMPS_DATA)}"

    text = (
        f"🏕 <b>{badge}</b>\n\n"
        f"<b>{camp['title']}</b>\n"
        f"📆 <b>Даты:</b> {camp['dates']}\n\n"
        f"{camp['desc']}"
    )
    markup = {
        "inline_keyboard": [
            [{"text": "⛺ Забронировать место", "callback_data": f"book_camp:{idx}"}],
            [{"text": "📖 Полный список кэмпов →", "web_app": {"url": f"{MINIAPP_URL}/?tab=camps"}}],
            [
                {"text": "◀️", "callback_data": f"nav_camps:{(idx - 1) % len(CAMPS_DATA)}"},
                {"text": "🏠 В меню", "callback_data": "nav_overview"},
                {"text": "▶️", "callback_data": f"nav_camps:{(idx + 1) % len(CAMPS_DATA)}"},
            ],
        ]
    }
    return text, markup


# ==================== ОБРАБОТЧИКИ СОБЫТИЙ ====================
def _find_slot_by_id(slot_id: str) -> Tuple[str, str, str, str]:
    """Ищет слот по id среди KNOWN_RIDE_SLOTS, CAMPS_DATA и RIDES_DATA. Возвращает (cat_label, slot_id, slot_type, title)."""
    sid = (slot_id or "").strip()
    if sid in KNOWN_RIDE_SLOTS:
        known = KNOWN_RIDE_SLOTS[sid]
        stype = str(known.get("slot_type") or "weekend")
        cat = "Кемп" if stype == "camp" else "Заезд"
        return cat, sid, stype, str(known.get("slot_title") or sid)
    for c in CAMPS_DATA:
        if c.get("id") == sid:
            return "Кемп", sid, "camp", c.get("title", sid)
    for r in RIDES_DATA.values():
        if r.get("id") == sid:
            rtype = r.get("rtype", "social")
            cat = "Кемп" if rtype == "camp" else "Заезд"
            return cat, sid, rtype, r.get("title", sid)
    # Фоллбэк, если id не найден в кэше
    inferred_type = (
        "camp" if "camp" in sid else
        ("festival" if "festival" in sid else
         ("weekend" if "weekend" in sid or "dourtour" in sid else "social"))
    )
    cat = "Кемп" if inferred_type == "camp" else "Заезд"
    return cat, sid, inferred_type, sid


async def register_user_ride_slot(
    session: ClientSession,
    telegram_id: int,
    username: str,
    first_name: str,
    ride_id: str,
    group_code: str,
    source_label: str = "Mini App",
) -> Tuple[bool, Dict[str, Any]]:
    """
    Идемпотентная запись участника на выезд (статус pending, без дублей)
    с уведомлением администратора и inline-кнопкой «✅ Активировать слот».
    """
    clean_ride_id = (ride_id or "").strip()
    norm_group = _normalize_ride_group(group_code)
    if not clean_ride_id or not norm_group:
        return False, {"error": "Некорректные параметры записи."}

    group_label = _format_group_label(norm_group)
    cat_label, slot_id, slot_type, title = _find_slot_by_id(clean_ride_id)
    ov_data = await get_overrides_cached(session)
    event_overrides = ov_data.get("events") or {}
    pricing = get_effective_event_pricing(slot_id, event_overrides=event_overrides)
    total_amount = pricing["price_amount"] if pricing["price_amount"] > 0 else None

    existing = await supabase_get_user_slot(session, telegram_id, slot_id)
    if existing:
        ex_status = str(existing.get("status") or "").strip().lower()
        if ex_status in CONFIRMED_SLOT_STATUSES:
            return True, {
                "already_exists": True,
                "status": ex_status,
                "slot": _serialize_cabinet_slot(existing, event_overrides=event_overrides),
                "message": "Слот уже активен.",
            }
        if ex_status == "pending":
            return True, {
                "already_exists": True,
                "status": "pending",
                "slot": _serialize_cabinet_slot(existing, event_overrides=event_overrides),
                "message": "Заявка уже отправлена, ждём подтверждения.",
            }

    clean_uname = (username or "").strip().lstrip("@")
    clean_fname = (first_name or "").strip()
    await sb_ensure_subscriber(
        session,
        {"id": int(telegram_id), "username": clean_uname, "first_name": clean_fname},
    )

    tariff_note = f"Группа: {group_label}"
    ok, err = await supabase_upsert_slot(
        session=session,
        telegram_id=int(telegram_id),
        username=clean_uname,
        slot_id=slot_id,
        slot_type=slot_type,
        slot_title=title,
        status="pending",
        tariff_note=tariff_note,
        total_amount=int(total_amount) if total_amount is not None else None,
    )
    if not ok:
        return False, {"error": f"Не удалось сохранить заявку: {err}"}

    PENDING_INPUT[f"slot_meta:{int(telegram_id)}:{slot_id[:28]}"] = {
        "slot_id": slot_id,
        "slot_type": slot_type,
        "slot_title": title,
        "username": clean_uname,
        "tariff_note": tariff_note,
        "total_amount": total_amount,
    }

    saved = await supabase_get_user_slot(session, int(telegram_id), slot_id)
    if not saved:
        saved = {
            "telegram_id": int(telegram_id),
            "username": clean_uname,
            "slot_id": slot_id,
            "slot_type": slot_type,
            "slot_title": title,
            "status": "pending",
            "tariff_note": tariff_note,
            "total_amount": int(total_amount or 0),
            "paid_amount": 0,
        }

    uname_disp = f"@{clean_uname}" if clean_uname else html.escape(clean_fname or f"ID {telegram_id}")
    name_extra = f" ({html.escape(clean_fname)})" if clean_uname and clean_fname else ""
    bal_lead = await aggregator.sb_get_bonus_balance(session, int(telegram_id))
    slot_cb_key = slot_id[:28]
    eff_total = int(total_amount or 0)
    half_amt = int(pricing["prepay_amount"] or (eff_total // 2))
    half_btn_text = f"💳 Предоплата 50% ({_fmt_rub(half_amt)} ₽)" if half_amt > 0 else "💳 Предоплата 50%"
    price_line = (
        f"\n• Стоимость: <b>{html.escape(pricing['price_label'])}</b>"
        if pricing.get("price_label")
        else (f"\n• Стоимость: <b>{_fmt_rub(eff_total)} ₽</b>" if eff_total > 0 else "")
    )
    admin_rows: List[List[Dict[str, Any]]] = [
        [{"text": "✅ Активировать (100% оплачено)", "callback_data": f"slot_act_full:{int(telegram_id)}:{slot_cb_key}"}],
        [{"text": half_btn_text, "callback_data": f"slot_act_half:{int(telegram_id)}:{slot_cb_key}"}],
        [{"text": "🎁 Без оплаты / Свой", "callback_data": f"slot_act_free:{int(telegram_id)}:{slot_cb_key}"}],
        [{"text": "👤 Карточка райдера / бонусы", "callback_data": f"adm_usr_lead:{int(telegram_id)}"}],
        [{"text": "❌ Отклонить заявку", "callback_data": f"slot_no:{int(telegram_id)}:{slot_cb_key}"}],
    ]
    if clean_uname:
        admin_rows.insert(3, [{"text": f"💬 Написать @{clean_uname}", "url": f"https://t.me/{clean_uname}"}])

    await send_message(
        session,
        ADMIN_ID,
        f"🚴 <b>Новая заявка в 1 клик ({html.escape(source_label)} • {html.escape(cat_label)})!</b>\n"
        f"• Событие: <b>{html.escape(title)}</b>{price_line}\n"
        f"• Слот ID: <code>{html.escape(slot_id)}</code>\n"
        f"• Группа: <b>{html.escape(group_label)}</b>\n"
        f"• Участник: {uname_disp}{name_extra} (ID: <code>{int(telegram_id)}</code>)\n"
        f"• 💰 Бонусный баланс: <b>{_fmt_rub(bal_lead)} ₽</b>",
        reply_markup={"inline_keyboard": admin_rows},
        message_thread_id=LEADS_TOPIC_ID,
    )

    return True, {
        "already_exists": False,
        "status": "pending",
        "slot": _serialize_cabinet_slot(saved, event_overrides=event_overrides),
        "message": "Заявка отправлена, ждём подтверждения.",
    }


async def handle_slot_activate_callback(
    session: ClientSession,
    actor_user_id: int,
    chat_id: int,
    msg_id: int,
    cb_id: str,
    data: str,
    orig_text: str = "",
) -> bool:
    """
    Обработчик inline-кнопок активации слота администратором:
    - slot_act_full:<uid>:<slot_id> (и legacy slot_activate:<uid>:<slot_id>) -> 100% оплачено
    - slot_act_half:<uid>:<slot_id> -> предоплата 50% + кнопка «✅ Доплачено 100%»
    - slot_act_free:<uid>:<slot_id> -> без оплаты / свой (payment_exempt=True)
    """
    if int(actor_user_id) != int(ADMIN_ID):
        await tg_request(
            session,
            "answerCallbackQuery",
            {"callback_query_id": cb_id, "text": "Доступно только администратору.", "show_alert": True},
        )
        return False

    parts = data.split(":", 2)
    if len(parts) != 3 or not parts[1].isdigit():
        await tg_request(
            session,
            "answerCallbackQuery",
            {"callback_query_id": cb_id, "text": "Некорректные данные слота.", "show_alert": True},
        )
        return False

    prefix, req_uid_s, s_id = parts[0], parts[1], parts[2].strip()
    mode_map = {
        "slot_act_full": "full",
        "slot_activate": "full",
        "slot_act_half": "half",
        "slot_act_free": "free",
    }
    payment_mode = mode_map.get(prefix, "full")

    req_uid = int(req_uid_s)
    meta = PENDING_INPUT.pop(f"slot_meta:{req_uid}:{s_id}", None) or {}
    ok, activated_slot, err = await supabase_activate_slot(
        session,
        req_uid,
        s_id,
        fallback_meta=meta,
        payment_mode=payment_mode,
    )
    if not ok:
        await tg_request(
            session,
            "answerCallbackQuery",
            {"callback_query_id": cb_id, "text": f"Ошибка Supabase: {err[:100]}", "show_alert": True},
        )
        return False

    slot_title = str((activated_slot or {}).get("slot_title") or s_id)
    full_slot_id = str((activated_slot or {}).get("slot_id") or s_id)
    grp_lbl = _format_group_label(_extract_slot_group(activated_slot))
    grp_line = f"\n• Группа: <b>{html.escape(grp_lbl)}</b>" if grp_lbl else ""
    tot = int((activated_slot or {}).get("total_amount") or 0)
    paid = int((activated_slot or {}).get("paid_amount") or 0)
    rem = max(0, tot - paid)

    admin_markup: Optional[Dict[str, Any]] = None
    if payment_mode == "half":
        admin_status_line = (
            f"💳 <b>Слот активирован (предоплата 50%: {_fmt_rub(paid)} ₽ из {_fmt_rub(tot)} ₽, "
            f"остаток {_fmt_rub(rem)} ₽).</b>"
        )
        admin_markup = {
            "inline_keyboard": [
                [{"text": "✅ Доплачено 100%", "callback_data": f"slot_pay_full:{req_uid}:{full_slot_id[:28]}"}],
            ]
        }
        pay_user_line = f"\n• Оплата: внесено <b>{_fmt_rub(paid)} ₽</b> из <b>{_fmt_rub(tot)} ₽</b> (остаток: <b>{_fmt_rub(rem)} ₽</b>)"
        cb_toast = "💳 Активирован (предоплата 50%)!"
    elif payment_mode == "free":
        admin_status_line = "🎁 <b>Слот активирован (Без оплаты / Свой)!</b>"
        pay_user_line = ""
        cb_toast = "🎁 Активирован (Без оплаты)!"
    else:
        admin_status_line = (
            f"✅ <b>Слот активирован (100% оплачено: {_fmt_rub(paid)} ₽)!</b>"
            if paid > 0
            else "✅ <b>Слот активирован (100% оплачено)!</b>"
        )
        pay_user_line = f"\n• Оплата: <b>{_fmt_rub(paid)} ₽ — оплачено полностью ✅</b>" if paid > 0 else ""
        cb_toast = "✅ Слот активирован (100%)!"

    await edit_message(
        session,
        chat_id,
        msg_id,
        f"{html.escape(orig_text)}\n\n{admin_status_line}",
        reply_markup=admin_markup,
    )
    await tg_request(
        session,
        "answerCallbackQuery",
        {"callback_query_id": cb_id, "text": cb_toast},
    )

    try:
        await send_message_to_user_topic(
            session,
            req_uid,
            "slots",
            f"✅ <b>Слот активирован!</b>\n\n"
            f"• Событие: <b>{html.escape(slot_title)}</b>{grp_line}{pay_user_line}\n\n"
            "Точка базы в Гагре, GPX-треки и чек-лист подготовки теперь доступны в твоём личном кабинете — "
            "как здесь в помощнике Abhaz Band, так и в Mini App (раздел «Мой кемп»).",
            reply_markup={
                "inline_keyboard": [
                    [{"text": "🏕 Открыть «Мой кемп» в Mini App", "web_app": {"url": f"{MINIAPP_URL}/?tab=my-camp"}}],
                    [{"text": "👤 Мои слоты в помощнике", "callback_data": "pf_slots"}],
                ]
            },
        )
    except Exception as exc:
        logging.warning(f"Не удалось уведомить участника {req_uid} об активации слота: {exc}")

    return True


async def handle_slot_pay_full_callback(
    session: ClientSession,
    actor_user_id: int,
    chat_id: int,
    msg_id: int,
    cb_id: str,
    data: str,
    orig_text: str = "",
) -> bool:
    """Обработчик inline-кнопки администратора «✅ Доплачено 100%» (slot_pay_full:<uid>:<slot_id>)."""
    if int(actor_user_id) != int(ADMIN_ID):
        await tg_request(
            session,
            "answerCallbackQuery",
            {"callback_query_id": cb_id, "text": "Доступно только администратору.", "show_alert": True},
        )
        return False

    parts = data.split(":", 2)
    if len(parts) != 3 or not parts[1].isdigit():
        await tg_request(
            session,
            "answerCallbackQuery",
            {"callback_query_id": cb_id, "text": "Некорректные данные слота.", "show_alert": True},
        )
        return False

    req_uid = int(parts[1])
    s_id = parts[2].strip()
    ok, updated_slot, err = await supabase_mark_slot_paid_full(session, req_uid, s_id)
    if not ok:
        await tg_request(
            session,
            "answerCallbackQuery",
            {"callback_query_id": cb_id, "text": f"Ошибка Supabase: {err[:100]}", "show_alert": True},
        )
        return False

    slot_title = str((updated_slot or {}).get("slot_title") or s_id)
    tot = int((updated_slot or {}).get("total_amount") or 0)
    paid = int((updated_slot or {}).get("paid_amount") or tot)

    await edit_message(
        session,
        chat_id,
        msg_id,
        f"{html.escape(orig_text)}\n\n✅ <b>Доплачено 100% ({_fmt_rub(paid)} ₽ из {_fmt_rub(tot)} ₽) — оплачено полностью!</b>",
        reply_markup=None,
    )
    await tg_request(
        session,
        "answerCallbackQuery",
        {"callback_query_id": cb_id, "text": "✅ Доплата 100% зафиксирована!"},
    )

    try:
        await send_message_to_user_topic(
            session,
            req_uid,
            "slots",
            f"💳 <b>Оплата по слоту закрыта на 100%!</b>\n\n"
            f"• Событие: <b>{html.escape(slot_title)}</b>\n"
            f"• Статус оплаты: <b>{_fmt_rub(paid)} ₽ — оплачено полностью ✅</b>",
            reply_markup={
                "inline_keyboard": [
                    [{"text": "🏕 Открыть «Мой кемп» в Mini App", "web_app": {"url": f"{MINIAPP_URL}/?tab=my-camp"}}],
                    [{"text": "👤 Мои слоты в помощнике", "callback_data": "pf_slots"}],
                ]
            },
        )
    except Exception as exc:
        logging.warning(f"Не удалось уведомить участника {req_uid} о полной оплате: {exc}")

    return True


async def _dispatch_booking_lead(
    session: ClientSession,
    user: dict,
    slot_id: str,
    slot_type: str,
    title: str,
    cat_label: str,
    source_label: str = "пульта",
):
    req_uid = user.get("id")
    uname = f"@{user['username']}" if user.get("username") else html.escape(user.get("first_name", "Райдер"))
    if req_uid:
        PENDING_INPUT[f"slot_meta:{req_uid}:{slot_id[:28]}"] = {
            "slot_id": slot_id,
            "slot_type": slot_type,
            "slot_title": title,
            "username": user.get("username") or "",
        }
    approve_rows = [
        [{"text": "✅ Подтвердить оплату (открыть доступ)", "callback_data": f"slot_ok:{req_uid}:{slot_type}:{slot_id[:28]}"}],
    ]
    if req_uid:
        approve_rows.append([{"text": "💰 Списать бонусы райдера", "callback_data": f"adm_usr_lead:{req_uid}"}])
    approve_rows.append([{"text": "❌ Отклонить заявку", "callback_data": f"slot_no:{req_uid}:{slot_id[:28]}"}])
    approve_markup = {"inline_keyboard": approve_rows}
    bal_lead = await aggregator.sb_get_bonus_balance(session, int(req_uid)) if req_uid else 0
    await send_message(
        session,
        ADMIN_ID,
        f"🚴 <b>Новая заявка из {html.escape(source_label)} ({html.escape(cat_label)})!</b>\n"
        f"• Программа: <b>{html.escape(title)}</b>\n"
        f"• Слот ID: <code>{html.escape(slot_id)}</code>\n"
        f"• Участник: {uname} (ID: <code>{req_uid}</code>)\n"
        f"• 💰 Бонусный баланс: <b>{_fmt_rub(bal_lead)} ₽</b>",
        reply_markup=approve_markup,
        message_thread_id=LEADS_TOPIC_ID,
    )


async def handle_write_access(session: ClientSession, message: dict):
    """Обработка приглашения (Bot API 10.5: botinvite / write_access_allowed) в связке с реферальным учётом."""
    chat_id = message["chat"]["id"]
    user = message.get("from", {})
    uname = f"@{user['username']}" if user.get("username") else html.escape(user.get("first_name", "Райдер"))

    waa = message.get("write_access_allowed", {})
    inviter = waa.get("inviter") or {}
    inviter_id = inviter.get("id")

    sub_waa = await sb_ensure_subscriber(session, user)
    t, m = get_overview_ui(_get_user_display_name(sub_waa, user))
    await send_message(session, chat_id, t, reply_markup=m)

    if inviter_id == ADMIN_ID:
        await send_message(
            session,
            ADMIN_ID,
            f"✅ <b>Новый участник по твоему botinvite!</b>\n• Райдер: {uname} (ID: <code>{user.get('id')}</code>)\n• Приветственный виджет Abhaz Band отправлен.",
            message_thread_id=LEADS_TOPIC_ID,
        )
    elif inviter_id:
        inv_name = f"@{inviter['username']}" if inviter.get("username") else html.escape(inviter.get("first_name", str(inviter_id)))
        await send_message(
            session,
            ADMIN_ID,
            (
                f"🤝 <b>Клубное приглашение от участника (botinvite)!</b>\n"
                f"• Новый райдер: {uname} (ID: <code>{user.get('id')}</code>)\n"
                f"• Пригласил: {inv_name} (ID: <code>{inviter_id}</code>)"
            ),
            message_thread_id=LEADS_TOPIC_ID,
        )
        try:
            await send_message(
                session,
                int(inviter_id),
                f"🚴‍♂️ Спасибо, что позвал в <b>Abhaz Band</b>! Райдер {uname} принял приглашение и открыл виджет клуба.",
            )
        except Exception as exc:
            logging.debug(f"Не удалось отправить отметку пригласившему {inviter_id}: {exc}")
    else:
        await send_message(
            session,
            ADMIN_ID,
            f"📥 <b>Принят доступ через botinvite (без указания inviter)</b>\n• Райдер: {uname} (ID: <code>{user.get('id')}</code>)",
            message_thread_id=LEADS_TOPIC_ID,
        )


async def handle_document(session: ClientSession, message: dict):
    chat_id = message["chat"]["id"]
    thread_id = message.get("message_thread_id")
    user_id = message.get("from", {}).get("id")

    if user_id != ADMIN_ID:
        return

    doc = message["document"]
    file_info = await tg_request(session, "getFile", {"file_id": doc["file_id"]})
    if not file_info.get("ok"):
        return

    async with session.get(f"{FILE_URL}/{file_info['result']['file_path']}") as f_resp:
        if f_resp.status != 200:
            return
        raw_bytes = await f_resp.read()

    pending = PENDING_INPUT.get(user_id, {})
    target_branch = pending.get("branch")
    file_name = doc.get("file_name", "unknown")

    if target_branch and target_branch.startswith("preview/"):
        if file_name.endswith(".py"):
            try:
                compile(raw_bytes.decode("utf-8"), file_name, "exec")
            except Exception as exc:
                await send_message(
                    session,
                    chat_id,
                    f"⚠️ Ошибка синтаксиса в <code>{html.escape(file_name)}</code>:\n<code>{html.escape(str(exc))}</code>",
                    message_thread_id=thread_id,
                )
                return
        ok, msg = await upsert_file_in_branch(
            session,
            target_branch,
            file_name.lstrip("/"),
            raw_bytes,
            f"Update {file_name} in {target_branch}",
        )
        await send_message(session, chat_id, msg, reply_markup=preview_controls_keyboard(target_branch), message_thread_id=thread_id)
        return

    lower_name = os.path.basename(file_name).strip().lower()
    if lower_name.endswith(".ics"):
        ics_text = raw_bytes.decode("utf-8", errors="ignore")
        src_ch = "fatracing" if ("fatracing" in lower_name or "fatracing" in ics_text.lower()) else re.sub(r"[^a-z0-9_]+", "_", os.path.splitext(lower_name)[0])[:32]
        evs = aggregator.parse_ical_events(ics_text, default_source_channel=src_ch, default_region="other")
        if not evs:
            await send_message(
                session,
                chat_id,
                f"⚠️ В файле <code>{html.escape(file_name)}</code> не найдено предстоящих событий (VEVENT).",
                message_thread_id=thread_id,
            )
            return
        cnt = await aggregator.sb_upsert_events_index(session, evs)
        sample_lines = "\n".join(f"• {html.escape(e['date_display'])} — {html.escape(e['title'])}" for e in evs[:6])
        await send_message(
            session,
            chat_id,
            f"🏁 <b>Календарь .ics загружен!</b>\n"
            f"• Файл: <code>{html.escape(file_name)}</code> (источник: <code>{html.escape(src_ch)}</code>)\n"
            f"• Импортировано предстоящих гонок в <code>events_index</code>: <b>{cnt}</b>\n\n"
            f"<b>Примеры:</b>\n{sample_lines}",
            reply_markup={"inline_keyboard": [[{"text": "🏁 Открыть Гонки и старты", "callback_data": "rc_open"}]]},
            message_thread_id=thread_id,
        )
        return
    if lower_name in ALLOWED_COVER_UPLOAD_NAMES:
        cover_path = f"assets/covers/{lower_name}"
        ok_cov, cov_msg = await upsert_file_in_branch(
            session,
            MAIN_BRANCH,
            cover_path,
            raw_bytes,
            f"Upload digest cover {lower_name}",
        )
        if ok_cov:
            new_ver = str(int(datetime.datetime.now(datetime.timezone.utc).timestamp()))
            COVER_RUNTIME_VERSIONS[lower_name] = new_ver
            cov_url = f"{PAGES_BASE_URL}/{cover_path}?v={new_ver}"
            await send_message(
                session,
                chat_id,
                f"🖼 <b>Обложка загружена!</b>\n"
                f"• Путь: <code>{html.escape(cover_path)}</code>\n"
                f"• Версия кэша обновлена (<code>?v={new_ver}</code>)\n"
                f"• URL: <code>{html.escape(cov_url)}</code>\n\n"
                "<i>GitHub Pages опубликует файл через ~30–60 сек.</i>",
                message_thread_id=thread_id,
            )
        else:
            await send_message(session, chat_id, f"⚠️ {cov_msg}", message_thread_id=thread_id)
        return

    report_text = await process_uploaded_file(session, file_name, raw_bytes, message.get("caption", ""))
    await send_message(session, chat_id, report_text, message_thread_id=thread_id)


async def handle_photo(session: ClientSession, message: dict):
    chat_id = message["chat"]["id"]
    thread_id = message.get("message_thread_id")
    user_id = message.get("from", {}).get("id")
    if user_id != ADMIN_ID or message.get("chat", {}).get("type") != "private":
        return

    photos = message.get("photo") or []
    if not photos:
        return
    best_photo = max(photos, key=lambda p: int(p.get("file_size") or 0) or (int(p.get("width", 0)) * int(p.get("height", 0))))
    photo_file_id = best_photo.get("file_id")
    raw_caption = message.get("caption") or ""
    caption = raw_caption.strip()
    cap_entities = message.get("caption_entities") if raw_caption == caption else None

    pending = PENDING_INPUT.get(user_id)
    if pending and pending.get("mode") == "broadcast_general":
        if caption:
            PENDING_INPUT.pop(user_id, None)
            PENDING_BROADCAST[user_id] = {
                "text": caption,
                "photo_file_id": photo_file_id,
                "entities": cap_entities,
            }
            users = await sb_get_all_active_subscribers(session)
            preview_snip = html.escape(caption[:600]) + ("…" if len(caption) > 600 else "")
            len_note = "" if len(caption) <= 1000 else "\n<i>ℹ️ Текст >1000 симв.: фото уйдёт первым сообщением, текст с кнопками — следом.</i>"
            kb = {
                "inline_keyboard": [
                    [{"text": "🧪 Тест себе (Админу)", "callback_data": "bc_test"}],
                    [{"text": f"🚀 Отправить всем ({len(users)} чел.)", "callback_data": "bc_send_ask"}],
                    [{"text": "❌ Отмена", "callback_data": "bc_cancel"}],
                ]
            }
            await send_message(
                session,
                chat_id,
                f"📣 <b>Предпросмотр общей рассылки с фото</b> ({len(caption)} симв.)\n\n{preview_snip}{len_note}\n\n<i>Выбери действие:</i>",
                reply_markup=kb,
                message_thread_id=thread_id,
            )
            return
        pending["photo_file_id"] = photo_file_id
        await send_message(
            session,
            chat_id,
            "🖼 <b>Картинка прикреплена!</b>\nТеперь отправь текст рассылки следующим сообщением:",
            message_thread_id=thread_id,
        )
        return

    bc_draft = PENDING_BROADCAST.get(user_id)
    if bc_draft and isinstance(bc_draft, dict):
        bc_draft["photo_file_id"] = photo_file_id
        if caption:
            bc_draft["text"] = caption
            bc_draft["entities"] = cap_entities
        users = await sb_get_all_active_subscribers(session)
        cur_txt = bc_draft.get("text", "")
        preview_snip = html.escape(cur_txt[:600]) + ("…" if len(cur_txt) > 600 else "")
        kb = {
            "inline_keyboard": [
                [{"text": "🧪 Тест себе (Админу)", "callback_data": "bc_test"}],
                [{"text": f"🚀 Отправить всем ({len(users)} чел.)", "callback_data": "bc_send_ask"}],
                [{"text": "❌ Отмена", "callback_data": "bc_cancel"}],
            ]
        }
        await send_message(
            session,
            chat_id,
            f"🖼 <b>Фото добавлено к рассылке!</b> ({len(cur_txt)} симв.)\n\n{preview_snip}\n\n<i>Выбери действие:</i>",
            reply_markup=kb,
            message_thread_id=thread_id,
        )


def _build_del_sources_keyboard(srcs: List[dict]) -> Dict[str, Any]:
    kb_rows: List[List[Dict[str, Any]]] = []
    for s in srcs:
        ch_name = (s.get("channel_username") or "").strip()
        src_id = s.get("id")
        if not ch_name or not src_id:
            continue
        em = "🤖" if s.get("topic") == "auto" else TOPIC_META.get(s.get("topic", ""), ("📰", ""))[0]
        lbl = aggregator.format_source_label(ch_name, s.get("source_type") or "channel")
        kb_rows.append([
            {
                "text": f"🗑 {lbl} ({em})",
                "callback_data": f"ag_del_id:{src_id}",
            }
        ])
    kb_rows.append([
        {"text": "📡 К источникам", "callback_data": "ag_sources"},
        {"text": "❌ Закрыть", "callback_data": "ag_del_cancel"},
    ])
    return {"inline_keyboard": kb_rows}


def _format_draft_btn_label(d: dict, published_today: Optional[set] = None, show_fresh_mark: bool = False) -> str:
    d_id = int(d["id"])
    topic = (d.get("topic") or "").strip().lower()
    if topic == "deals_urgent":
        em, short_t = "🔥", "Срочная акция"
    else:
        em, t_title = TOPIC_META.get(topic, ("📰", topic))
        short_t = t_title.replace("Веломир: ", "")
    reg = (d.get("region") or "all").strip().lower()
    if topic == "tech" and reg in ("road", "gravel"):
        meta_short = "Шоссе" if reg == "road" else "Гравел"
    elif reg == "all":
        meta_short = "Все"
    else:
        meta_short = format_regions_label(reg).split(",")[0].split()[-1]

    prefix = ""
    if show_fresh_mark:
        prefix = "🔄 " if d.get("was_merged") else "🆕 "

    pub_mark = ""
    if published_today and topic != "deals_urgent":
        if (topic, reg) in published_today or (topic not in REGIONAL_TOPICS and topic != "tech" and (topic, "all") in published_today):
            pub_mark = " • ✅ был сегодня"

    return f"{prefix}#{d_id} {em} {short_t} ({meta_short}){pub_mark}"[:62]


def _is_draft_scheduled_for_day(d: dict, weekday: int) -> bool:
    """Проверяет, выходит ли рубрика черновика в указанный день недели (0=Пн..6=Вс)."""
    topic = (d.get("topic") or "").strip().lower()
    if topic == "deals_urgent":
        return True
    reg = (d.get("region") or "all").strip().lower()
    if topic == "tech":
        if reg in TECH_PROFILE_WEEKDAYS:
            return weekday in TECH_PROFILE_WEEKDAYS[reg]
        return weekday in DIGEST_WEEKDAYS.get("tech", set())
    return weekday in DIGEST_WEEKDAYS.get(topic, set())


def _build_pending_drafts_ui(
    drafts: List[dict],
    published_today: Optional[set] = None,
    show_all: bool = False,
) -> Tuple[str, Dict[str, Any]]:
    now_msk = datetime.datetime.now(MSK_TZ)
    wd = now_msk.weekday()
    wd_name = _RU_WEEKDAYS_TITLE[wd]

    if not drafts:
        return (
            "📝 <b>Ожидающих черновиков нет.</b>\n\n"
            "Нажми <b>«🔄 Собрать черновики»</b>, чтобы просканировать каналы и чаты.",
            {
                "inline_keyboard": [
                    [{"text": "🔄 Собрать черновики", "callback_data": "ag_collect"}],
                    [{"text": "⬅️ Назад в панель", "callback_data": "sys_status"}],
                ]
            },
        )

    today_drafts = [d for d in drafts if _is_draft_scheduled_for_day(d, wd)]
    hidden_count = len(drafts) - len(today_drafts)
    visible = drafts if show_all else today_drafts

    kb_rows: List[List[Dict[str, Any]]] = []
    for d in visible:
        d_id = int(d["id"])
        kb_rows.append([
            {
                "text": _format_draft_btn_label(d, published_today=published_today, show_fresh_mark=False),
                "callback_data": f"ag_open_draft:{d_id}",
            }
        ])

    if not show_all and hidden_count > 0:
        kb_rows.append([
            {"text": f"📂 Показать все (скрыто на др. дни: {hidden_count})", "callback_data": "ag_drafts_all"},
        ])
    elif show_all and hidden_count > 0:
        kb_rows.append([
            {"text": f"📅 Только на сегодня ({len(today_drafts)})", "callback_data": "ag_drafts"},
        ])

    if visible:
        kb_rows.append([
            {"text": "🗑 Пропустить все", "callback_data": "ag_skip_all_ask"},
            {"text": "⬅️ Назад в панель", "callback_data": "sys_status"},
        ])
    else:
        kb_rows.append([
            {"text": "🔄 Собрать черновики", "callback_data": "ag_collect"},
            {"text": "⬅️ Назад в панель", "callback_data": "sys_status"},
        ])

    if show_all:
        text = (
            f"📂 <b>Все ожидающие черновики ({len(drafts)} шт.)</b>\n"
            "<i>✅ был сегодня — выпуск по этой рубрике уже публиковался сегодня.</i>\n\n"
            "Нажми на черновик, чтобы открыть его:"
        )
    elif not visible:
        text = (
            f"📝 <b>На сегодня ({wd_name}) черновиков нет.</b>\n"
            f"<i>Скрыто черновиков на другие дни недели: <b>{hidden_count}</b> — они спокойно копятся до своего дня.</i>"
        )
    else:
        hidden_note = f"\n<i>Скрыто на другие дни: {hidden_count} шт.</i>" if hidden_count > 0 else ""
        text = (
            f"📝 <b>Черновики на сегодня — {wd_name} ({len(visible)} шт.)</b>"
            f"{hidden_note}\n"
            "<i>✅ был сегодня — выпуск по этой рубрике уже публиковался сегодня.</i>\n\n"
            "Нажми на черновик, чтобы открыть его с кнопками <b>«✏️ Редактировать»</b>, "
            "<b>«✅ В расписание»</b> и <b>«🚀 Отправить сейчас»</b>:"
        )
    return text, {"inline_keyboard": kb_rows}


def _build_recent_digests_ui(digests: List[dict]) -> Tuple[str, Dict[str, Any]]:
    if not digests:
        return (
            "📚 <b>Опубликованных выпусков пока нет.</b>",
            {"inline_keyboard": [[{"text": "⬅️ Назад в панель", "callback_data": "sys_status"}]]},
        )
    kb_rows: List[List[Dict[str, Any]]] = []
    for row in digests:
        d_id = int(row["id"])
        topic = row.get("topic") or ""
        em, t_title = TOPIC_META.get(topic, ("📰", topic))
        short_t = t_title.replace("Веломир: ", "")
        reg = row.get("region") or "all"
        if topic == "tech" and reg in ("road", "gravel"):
            meta_short = "Шоссе" if reg == "road" else "Гравел"
        else:
            meta_short = "Все" if reg == "all" else format_regions_label(reg).split(",")[0].split()[-1]
        pub_dt = _parse_iso_dt(row.get("created_at"))
        dt_short = pub_dt.strftime("%d.%m %H:%M") if pub_dt else ""
        kb_rows.append([
            {
                "text": f"#{d_id} • {em} {short_t} ({meta_short}) {dt_short}".strip(),
                "callback_data": f"dg_sent_view:{d_id}",
            }
        ])
    kb_rows.append([{"text": "⬅️ Назад в панель", "callback_data": "sys_status"}])
    text = (
        f"📚 <b>Последние опубликованные выпуски ({len(digests)} шт.)</b>\n\n"
        "Нажми на выпуск, чтобы посмотреть его полный текст и сравнить с новым черновиком:"
    )
    return text, {"inline_keyboard": kb_rows}


async def handle_text(session: ClientSession, message: dict):
    global LEADS_TOPIC_ID
    chat_id = message["chat"]["id"]
    thread_id = message.get("message_thread_id")
    chat_type = message.get("chat", {}).get("type", "private")
    text = re.sub(r"^[\s\u200b-\u200d\ufeff\u2060]+|[\s\u200b-\u200d\ufeff\u2060]+$", "", message.get("text") or "")
    user = message.get("from", {})
    user_id = user.get("id")

    if text.startswith("/group_menu") and user_id == ADMIN_ID and chat_type in ("group", "supergroup"):
        await tg_request(session, "deleteMessage", {"chat_id": chat_id, "message_id": message["message_id"]})
        text_ui, markup = get_overview_ui()
        await send_message(session, chat_id, text_ui, reply_markup=markup)
        return

    if chat_type in ("group", "supergroup"):
        if is_partner_chat(message.get("chat") or {}):
            return
        await chat_assistant.handle_group_message(
            tg_request,
            session,
            message,
            ADMIN_ID,
            RIDES_DATA,
            CAMPS_DATA,
            BOT_USERNAME,
        )
        return

    if chat_type != "private":
        return

    if text.startswith("/"):
        PENDING_ONBOARDING_NAME.pop(user_id, None)
        PENDING_BUDDY_INPUT.pop(user_id, None)
        PENDING_PROFILE_NAME.pop(user_id, None)
        kit_order.KIT_ORDER_STATE.pop(user_id, None)
        PENDING_SHOP_SUGGEST.pop(user_id, None)

    if user_id == ADMIN_ID:
        pending = PENDING_INPUT.get(user_id)
        if pending and not text.startswith("/"):
            mode = pending.get("mode")
            PENDING_INPUT.pop(user_id, None)
            if mode in ("qe_set_price", "qe_set_komoot"):
                handled = await handle_quick_edits_text_input(
                    session, chat_id, user_id, text, pending, thread_id=thread_id
                )
                if handled:
                    return
            if mode in ("xp_pick_user", "xp_enter_value"):
                handled = await handle_xp_admin_text_input(
                    session, chat_id, user_id, text, pending, thread_id=thread_id
                )
                if handled:
                    return
            if mode == "create_preview":
                ok, msg = await create_preview_branch(session, text)
                branch = f"preview/{slugify_branch(text)}"
                markup = preview_controls_keyboard(branch) if ok else admin_panel_keyboard()
                await send_message(session, chat_id, msg, reply_markup=markup, message_thread_id=thread_id)
                return
            if mode == "note_preview":
                branch = pending.get("branch", "")
                ok, msg = await upsert_file_in_branch(
                    session,
                    branch,
                    "PREVIEW_NOTES.md",
                    f"# Заметка к ветке `{branch}`\n\n{text}\n".encode("utf-8"),
                    f"Update notes in {branch}",
                )
                await send_message(
                    session,
                    chat_id,
                    f"📝 Заметка для <code>{html.escape(branch)}</code>:\n<i>{html.escape(text)}</i>\n{msg}",
                    reply_markup=preview_controls_keyboard(branch),
                    message_thread_id=thread_id,
                )
                return
            if mode == "upload_digest":
                PENDING_DIGEST[user_id] = text
                preview_snip = html.escape(text[:600]) + ("…" if len(text) > 600 else "")
                save_rows: List[List[Dict[str, Any]]] = []
                buf_s: List[Dict[str, Any]] = []
                for t_key, t_em, t_title in DIGEST_TOPICS:
                    short_t = t_title.replace("Веломир: ", "")
                    buf_s.append({"text": f"{t_em} {short_t}", "callback_data": f"dg_save:{t_key}"})
                    if len(buf_s) == 2:
                        save_rows.append(buf_s)
                        buf_s = []
                if buf_s:
                    save_rows.append(buf_s)
                save_rows.append([{"text": "📣 Разослать всем (общее)", "callback_data": "dg_as_bc"}])
                save_rows.append([{"text": "❌ Отмена", "callback_data": "dg_cancel"}])
                kb = {"inline_keyboard": save_rows}
                await send_message(
                    session,
                    chat_id,
                    f"📰 <b>Предпросмотр дайджеста</b> ({len(text)} симв.)\n\n{preview_snip}\n\n<i>Выбери дисциплину для сохранения:</i>",
                    reply_markup=kb,
                    message_thread_id=thread_id,
                )
                return
            if mode == "add_source_ch":
                ch = aggregator.normalize_channel(text)
                if not ch or not re.match(r"^[a-z0-9_]{3,64}$", ch):
                    PENDING_INPUT[user_id] = {"mode": "add_source_ch"}
                    await send_message(
                        session,
                        chat_id,
                        "⚠️ Не смог распознать канал. Отправь <code>@username</code> или ссылку вида <code>https://t.me/username</code> (без @ перед https):",
                        message_thread_id=thread_id,
                    )
                    return
                existing_srcs = await aggregator.sb_list_sources(session, active_only=False)
                dup_src = next(
                    (
                        s for s in existing_srcs
                        if aggregator.normalize_channel(s.get("channel_username") or "") == ch
                    ),
                    None,
                )
                PENDING_INPUT[user_id] = {"mode": "add_source_topic", "channel": ch}
                if dup_src:
                    cur_top = (dup_src.get("topic") or "").strip().lower()
                    cur_top_lbl = (
                        "🤖 Авто-распределение"
                        if cur_top == "auto"
                        else f"{TOPIC_META[cur_top][0]} {TOPIC_META[cur_top][1]}"
                        if cur_top in TOPIC_META
                        else cur_top or "—"
                    )
                    cur_reg_lbl = format_regions_label(dup_src.get("region") or "all")
                    cur_status = "✅ Активен" if dup_src.get("is_active", True) else "⏸ Отключён"
                    await send_message(
                        session,
                        chat_id,
                        f"⚠️ <b>Канал <code>@{html.escape(ch)}</code> уже есть в базе источников!</b>\n\n"
                        f"• Текущая рубрика: <b>{html.escape(cur_top_lbl)}</b>\n"
                        f"• Текущий регион: <b>{html.escape(cur_reg_lbl)}</b>\n"
                        f"• Статус: <b>{cur_status}</b>\n\n"
                        "Хочешь обновить его рубрику и регион или оставить как есть?",
                        reply_markup={
                            "inline_keyboard": [
                                [{"text": "🔄 Обновить рубрику / регион", "callback_data": "ag_add_overwrite"}],
                                [{"text": "❌ Оставить как есть", "callback_data": "ag_add_cancel"}],
                            ]
                        },
                        message_thread_id=thread_id,
                    )
                    return
                await send_message(
                    session,
                    chat_id,
                    f"📡 Канал: <code>@{html.escape(ch)}</code>\n\n<b>Шаг 2 из 3 — Выбери рубрику:</b>",
                    reply_markup=_build_add_source_topic_keyboard(),
                    message_thread_id=thread_id,
                )
                return
            if mode == "broadcast_general":
                photo_fid = pending.get("photo_file_id")
                raw_msg_text = message.get("text") or ""
                msg_entities = message.get("entities") if raw_msg_text.strip() == text else None
                PENDING_BROADCAST[user_id] = {
                    "text": text,
                    "photo_file_id": photo_fid,
                    "entities": msg_entities,
                }
                users = await sb_get_all_active_subscribers(session)
                preview_snip = html.escape(text[:600]) + ("…" if len(text) > 600 else "")
                pic_badge = " + 🖼 фото" if photo_fid else ""
                len_note = (
                    "\n<i>ℹ️ Текст >1000 симв.: фото уйдёт первым сообщением, текст с кнопками — следом.</i>"
                    if (photo_fid and len(text) > 1000)
                    else ""
                )
                kb = {
                    "inline_keyboard": [
                        [{"text": "🧪 Тест себе (Админу)", "callback_data": "bc_test"}],
                        [{"text": f"🚀 Отправить всем ({len(users)} чел.)", "callback_data": "bc_send_ask"}],
                        [{"text": "❌ Отмена", "callback_data": "bc_cancel"}],
                    ]
                }
                await send_message(
                    session,
                    chat_id,
                    f"📣 <b>Предпросмотр общей рассылки{pic_badge}</b> ({len(text)} симв.)\n\n{preview_snip}{len_note}\n\n<i>Выбери действие:</i>",
                    reply_markup=kb,
                    message_thread_id=thread_id,
                )
                return
            if mode == "edit_draft":
                draft_id = int(pending.get("draft_id") or 0)
                orig_chat_id = pending.get("orig_chat_id")
                orig_msg_id = pending.get("orig_msg_id")
                draft = await aggregator.sb_get_draft(session, draft_id)
                if not draft:
                    await send_message(session, chat_id, f"⚠️ Черновик #{draft_id} не найден.", message_thread_id=thread_id)
                    return
                ok_upd = await aggregator.sb_update_draft_content(session, draft_id, text)
                if not ok_upd:
                    await send_message(session, chat_id, f"⚠️ Не удалось сохранить правки черновика #{draft_id} в Supabase.", message_thread_id=thread_id)
                    return
                if orig_chat_id and orig_msg_id:
                    try:
                        await edit_message(
                            session,
                            int(orig_chat_id),
                            int(orig_msg_id),
                            f"✏️ <b>Черновик #{draft_id} отредактирован</b> — актуальная версия ниже.",
                        )
                    except Exception:
                        pass
                topic = draft["topic"]
                reg = draft.get("region") or "all"
                reg_label = format_regions_label(reg)
                formatted = format_digest_text(topic, text)
                draft_kind_lbl = "🔥 Срочный черновик (1–3 дня)" if topic == "deals_urgent" else "🤖 Черновик дайджеста"
                header = (
                    f"<b>{draft_kind_lbl} #{draft_id} (обновлён)</b>\n"
                    f"• Регион: <b>{html.escape(reg_label)}</b>\n\n"
                )
                await send_message(
                    session,
                    chat_id,
                    header + formatted,
                    reply_markup=aggregator.draft_review_keyboard(draft_id),
                    message_thread_id=thread_id,
                    link_preview_options=build_digest_cover_preview(topic),
                )
                return
            if mode == "mem_add_kb":
                gap_id = pending.get("gap_id")
                kb_reg = pending.get("region") or "all"
                kb_topic = pending.get("topic") or "general"
                saved_kb, kb_err = await aggregator.sb_add_knowledge(session, text, topic=kb_topic, region=kb_reg)
                if not saved_kb:
                    await send_message(session, chat_id, f"⚠️ Не удалось сохранить в память:\n<code>{html.escape(kb_err)}</code>", message_thread_id=thread_id)
                    return
                sid = int(saved_kb["id"])
                kb_rows_out: List[List[Dict[str, Any]]] = []
                if gap_id:
                    if kb_reg != "all":
                        kb_rows_out.append([
                            {"text": "🌍 Сделать для всех регионов", "callback_data": f"mem_kb_reg_all:{sid}"},
                        ])
                        kb_rows_out.append([
                            {"text": f"📍 Оставить: {format_regions_label(kb_reg)}", "callback_data": f"mem_kb_view:{sid}"},
                        ])
                    kb_rows_out.append([
                        {"text": f"✅ Закрыть пробел #{gap_id}", "callback_data": f"mem_gap_close:{gap_id}"},
                    ])
                    kb_rows_out.append([
                        {"text": f"👁 Заметка #{sid}", "callback_data": f"mem_kb_view:{sid}"},
                        {"text": "❓ К пробелам", "callback_data": "mem_gaps"},
                    ])
                    gap_note = f"\n• Пробел #{gap_id} пока <b>остаётся открытым</b> — закрой его кнопкой ниже, когда будешь уверен."
                else:
                    kb_rows_out.append([
                        {"text": f"👁 Открыть #{sid}", "callback_data": f"mem_kb_view:{sid}"},
                        {"text": "🌍 Регион", "callback_data": f"mem_kb_reg:{sid}"},
                    ])
                    kb_rows_out.append([
                        {"text": "📚 Что бот знает", "callback_data": "mem_kb_list"},
                        {"text": "🧠 В память", "callback_data": "mem_home"},
                    ])
                    gap_note = ""
                await send_message(
                    session,
                    chat_id,
                    f"🧠 <b>Запомнил новый факт (#{sid})!</b>\n"
                    f"• Блок: <b>{html.escape(KB_TOPIC_LABELS.get(kb_topic, kb_topic))}</b>\n"
                    f"• Заголовок: <b>{html.escape(saved_kb.get('title') or '')}</b>\n"
                    f"• Регион: <b>{html.escape(format_regions_label(kb_reg))}</b>{gap_note}\n\n"
                    "Теперь помощник будет использовать эту информацию при ответах райдерам.",
                    reply_markup={"inline_keyboard": kb_rows_out},
                    message_thread_id=thread_id,
                )
                return
            if mode == "mem_edit_kb":
                item_id = int(pending.get("item_id") or 0)
                ok_upd = await aggregator.sb_update_knowledge(session, item_id, text)
                if not ok_upd:
                    await send_message(session, chat_id, f"⚠️ Не удалось обновить заметку #{item_id}.", message_thread_id=thread_id)
                    return
                await send_message(
                    session,
                    chat_id,
                    f"✅ <b>Заметка #{item_id} в памяти обновлена!</b>",
                    reply_markup={
                        "inline_keyboard": [
                            [
                                {"text": f"👁 Открыть #{item_id}", "callback_data": f"mem_kb_view:{item_id}"},
                                {"text": "📚 Все заметки", "callback_data": "mem_kb_list"},
                            ]
                        ]
                    },
                    message_thread_id=thread_id,
                )
                return
            if mode == "adm_usr_search":
                found = await aggregator.sb_search_riders(session, text, limit=10)
                if not found:
                    await send_message(
                        session,
                        chat_id,
                        f"🔍 По запросу <code>{html.escape(text[:60])}</code> райдеры не найдены.",
                        reply_markup={
                            "inline_keyboard": [
                                [{"text": "🔍 Искать ещё раз", "callback_data": "adm_usr_search"}],
                                [{"text": "👥 К списку райдеров", "callback_data": "adm_usr_home"}],
                            ]
                        },
                        message_thread_id=thread_id,
                    )
                    return
                if len(found) == 1:
                    t_card, m_card = await build_admin_rider_card_ui(session, int(found[0]["user_id"]))
                    await send_message(session, chat_id, t_card, reply_markup=m_card, message_thread_id=thread_id)
                    return
                kb_f: List[List[Dict[str, Any]]] = []
                for r in found[:10]:
                    ruid = int(r["user_id"])
                    rname = _clean_display_name(r.get("first_name")) or (f"@{r['username']}" if r.get("username") else f"ID {ruid}")
                    rbal = int(r.get("bonus_balance") or 0)
                    rreg = _short_region_tag(r.get("region"))
                    kb_f.append([{"text": f"👤 {rname[:20]} • {rreg} • {_fmt_rub(rbal)} ₽", "callback_data": f"adm_usr_view:{ruid}"}])
                kb_f.append([{"text": "👥 К списку райдеров", "callback_data": "adm_usr_home"}])
                await send_message(
                    session,
                    chat_id,
                    f"🔍 <b>Найдено райдеров: {len(found)}</b>\nВыбери нужного:",
                    reply_markup={"inline_keyboard": kb_f},
                    message_thread_id=thread_id,
                )
                return
            if mode == "adm_bn_custom":
                t_uid = int(pending.get("target_uid") or 0)
                delta, parsed_note = _parse_amount_and_note(text, allow_signed=True)
                if delta is None:
                    PENDING_INPUT[user_id] = {"mode": "adm_bn_custom", "target_uid": t_uid}
                    await send_message(
                        session,
                        chat_id,
                        "⚠️ Не смог распознать сумму. Напиши в формате <code>-700 Оплата мерча</code> или <code>+1 000 За друга</code>:",
                        reply_markup={"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": f"adm_usr_view:{t_uid}"}]]},
                        message_thread_id=thread_id,
                    )
                    return
                note = parsed_note or ("Начисление от клуба" if delta > 0 else "Списание бонусов")
                ok_b, new_bal, msg_b = await aggregator.sb_adjust_bonus(
                    session,
                    t_uid,
                    delta,
                    note=note,
                    code="admin_adjust",
                    expires_days=90 if delta > 0 else None,
                )
                if not ok_b:
                    await send_message(
                        session,
                        chat_id,
                        f"⚠️ Не удалось изменить баланс: <code>{html.escape(msg_b)}</code>",
                        reply_markup={"inline_keyboard": [[{"text": "⬅️ К карточке райдера", "callback_data": f"adm_usr_view:{t_uid}"}]]},
                        message_thread_id=thread_id,
                    )
                    return
                sign = f"+{_fmt_rub(delta)}" if delta > 0 else f"−{_fmt_rub(abs(delta))}"
                try:
                    await send_message(
                        session,
                        t_uid,
                        f"💰 <b>Обновление бонусного счёта Abhaz Band</b>\n\n"
                        f"• Операция: <b>{sign} ₽</b> ({html.escape(note)})\n"
                        f"• Текущий баланс: <b>{_fmt_rub(new_bal)} ₽</b>",
                        reply_markup={"inline_keyboard": [[{"text": "👤 Открыть Личный кабинет", "callback_data": "pf_home"}]]},
                    )
                except Exception:
                    pass
                t_card, m_card = await build_admin_rider_card_ui(session, t_uid)
                await send_message(
                    session,
                    chat_id,
                    f"✅ <b>Операция выполнена: {sign} ₽</b> ({html.escape(note)})\n\n{t_card}",
                    reply_markup=m_card,
                    message_thread_id=thread_id,
                )
                return
            if mode == "adm_sp_terms":
                slot_row_id = int(pending.get("slot_row_id") or 0)
                tot_val, parsed_tar = _parse_amount_and_note(text, allow_signed=False)
                if tot_val is None:
                    PENDING_INPUT[user_id] = {"mode": "adm_sp_terms", "slot_row_id": slot_row_id}
                    await send_message(
                        session,
                        chat_id,
                        "⚠️ Не смог распознать сумму. Напиши в формате <code>150 000 Кэмп за 2 человек</code> или <code>150 тыс Кэмп за 2 человек</code>:",
                        reply_markup={"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": f"adm_sp_view:{slot_row_id}"}]]},
                        message_thread_id=thread_id,
                    )
                    return
                tar_note = parsed_tar if parsed_tar else None
                ok_t, _, msg_t = await aggregator.sb_update_slot_terms(session, slot_row_id, tot_val, tariff_note=tar_note)
                if not ok_t:
                    await send_message(session, chat_id, f"⚠️ Ошибка сохранения тарифа: <code>{html.escape(msg_t)}</code>", message_thread_id=thread_id)
                    return
                t_sp, m_sp = await build_admin_slot_payment_ui(session, slot_row_id)
                await send_message(session, chat_id, f"✅ <b>Стоимость и тариф сохранены!</b>\n\n{t_sp}", reply_markup=m_sp, message_thread_id=thread_id)
                return
            if mode == "adm_sh_edit":
                sid = int(pending.get("shop_id") or 0)
                parsed_sh, err_sh = shops.parse_admin_shop_text(text)
                if not parsed_sh:
                    PENDING_INPUT[user_id] = {"mode": "adm_sh_edit", "shop_id": sid}
                    await send_message(
                        session,
                        chat_id,
                        f"⚠️ {html.escape(err_sh)}\n\nОтправь исправленный текст карточки или нажми отмену:",
                        reply_markup={"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": f"adm_sh_view:{sid}"}]]},
                        message_thread_id=thread_id,
                    )
                    return
                updated_sh, sb_err = await shops.sb_update_shop(session, sid, parsed_sh)
                if not updated_sh:
                    await send_message(
                        session,
                        chat_id,
                        f"⚠️ Ошибка обновления в Supabase: <code>{html.escape(sb_err)}</code>",
                        reply_markup={"inline_keyboard": [[{"text": "⬅️ К карточке", "callback_data": f"adm_sh_view:{sid}"}]]},
                        message_thread_id=thread_id,
                    )
                    return
                s_txt, s_kb = shops.build_admin_shop_card_ui(updated_sh)
                await send_message(
                    session,
                    chat_id,
                    f"✅ <b>Карточка #{sid} обновлена!</b>\n\n{s_txt}",
                    reply_markup=s_kb,
                    message_thread_id=thread_id,
                )
                return
            if mode == "cl_new":
                await tg_request(session, "sendChatAction", {"chat_id": chat_id, "action": "typing"})
                prev_rows = await changelog.sb_list_changelogs(session, status="published", limit=8)
                prev_titles = [str(r.get("title") or "") for r in prev_rows if r.get("title")]
                title, fmt_text, cta_type, gen_note = await changelog.generate_changelog_post(
                    session, text, previous_titles=prev_titles
                )
                saved_cl, sb_err = await changelog.sb_create_changelog(
                    session, raw_notes=text, formatted_text=fmt_text, cta_type=cta_type, title=title, status="draft"
                )
                if not saved_cl:
                    await send_message(
                        session,
                        chat_id,
                        f"⚠️ Не удалось сохранить в <code>bot_changelog</code>: <code>{html.escape(sb_err)}</code>\n"
                        "Проверь, выполнена ли SQL-миграция таблицы <code>bot_changelog</code> в Supabase.",
                        reply_markup={"inline_keyboard": [[{"text": "🆕 К обновлениям", "callback_data": "cl_home"}]]},
                        message_thread_id=thread_id,
                    )
                    return
                active_cnt = len(await sb_get_all_active_subscribers(session))
                cl_txt, cl_kb = changelog.build_admin_changelog_card_ui(saved_cl, active_users_count=active_cnt, miniapp_url=MINIAPP_URL)
                note_line = "" if gen_note == "OK" else f"\n<i>ℹ️ Использован резервный шаблон ({html.escape(gen_note)})</i>"
                await send_message(session, chat_id, cl_txt + note_line, reply_markup=cl_kb, message_thread_id=thread_id)
                return
            if mode == "cl_rewrite":
                eid = int(pending.get("entry_id") or 0)
                cur_entry = await changelog.sb_get_changelog(session, eid)
                if not cur_entry:
                    await send_message(session, chat_id, f"⚠️ Выпуск #{eid} не найден.", message_thread_id=thread_id)
                    return
                await tg_request(session, "sendChatAction", {"chat_id": chat_id, "action": "typing"})
                title, fmt_text, cta_type, gen_note = await changelog.generate_changelog_post(
                    session,
                    raw_notes=cur_entry.get("raw_notes") or "",
                    user_instruction=text,
                    current_text=cur_entry.get("formatted_text") or "",
                )
                upd_cl, sb_err = await changelog.sb_update_changelog(
                    session, eid, {"title": title, "formatted_text": fmt_text, "cta_type": cta_type}
                )
                if not upd_cl:
                    await send_message(session, chat_id, f"⚠️ Ошибка обновления: <code>{html.escape(sb_err)}</code>", message_thread_id=thread_id)
                    return
                active_cnt = len(await sb_get_all_active_subscribers(session))
                cl_txt, cl_kb = changelog.build_admin_changelog_card_ui(upd_cl, active_users_count=active_cnt, miniapp_url=MINIAPP_URL)
                await send_message(session, chat_id, f"✏️ <b>Выпуск #{eid} переписан!</b>\n\n{cl_txt}", reply_markup=cl_kb, message_thread_id=thread_id)
                return
            if mode == "adm_sh_add":
                parsed_sh, err_sh = shops.parse_admin_shop_text(text)
                if not parsed_sh:
                    PENDING_INPUT[user_id] = {"mode": "adm_sh_add"}
                    await send_message(
                        session,
                        chat_id,
                        f"⚠️ {html.escape(err_sh)}\n\nОтправь исправленный текст по шаблону или нажми отмену:",
                        reply_markup={"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": "adm_sh_list"}]]},
                        message_thread_id=thread_id,
                    )
                    return
                saved_sh, sb_err = await shops.sb_add_shop(session, parsed_sh)
                if not saved_sh:
                    await send_message(
                        session,
                        chat_id,
                        f"⚠️ Ошибка сохранения магазина в Supabase: <code>{html.escape(sb_err)}</code>",
                        reply_markup={"inline_keyboard": [[{"text": "🛒 К списку магазинов", "callback_data": "adm_sh_list"}]]},
                        message_thread_id=thread_id,
                    )
                    return
                s_txt, s_kb = shops.build_admin_shop_card_ui(saved_sh)
                await send_message(
                    session,
                    chat_id,
                    f"✅ <b>Магазин добавлен в каталог!</b>\n\n{s_txt}",
                    reply_markup=s_kb,
                    message_thread_id=thread_id,
                )
                return
            if mode == "adm_sh_disc":
                sid = int(pending.get("shop_id") or 0)
                clean_d = "" if text.strip().lower() in ("-", "clear", "удалить", "очистить", "нет") else text.strip()[:120]
                ok_d, err_d = await shops.sb_update_shop_discount(session, sid, clean_d)
                if not ok_d:
                    await send_message(
                        session,
                        chat_id,
                        f"⚠️ Не удалось обновить скидку в Supabase: <code>{html.escape(err_d)}</code>",
                        reply_markup={"inline_keyboard": [[{"text": "⬅️ К карточке магазина", "callback_data": f"adm_sh_view:{sid}"}]]},
                        message_thread_id=thread_id,
                    )
                    return
                row = await shops.sb_get_shop(session, sid)
                if row:
                    s_txt, s_kb = shops.build_admin_shop_card_ui(row)
                    status_hdr = f"✅ <b>Скидка клуба Abhaz Band сохранена:</b> {html.escape(clean_d)}" if clean_d else "🗑 <b>Скидка очищена.</b>"
                    await send_message(session, chat_id, f"{status_hdr}\n\n{s_txt}", reply_markup=s_kb, message_thread_id=thread_id)
                else:
                    await send_message(session, chat_id, "✅ Скидка обновлена.", message_thread_id=thread_id)
                return
            if mode == "adm_sh_geo":
                sid = int(pending.get("shop_id") or 0)
                lat_v, lon_v, c_st = shops.parse_coords_text(text)
                if c_st not in ("OK", "CLEAR"):
                    PENDING_INPUT[user_id] = {"mode": "adm_sh_geo", "shop_id": sid}
                    await send_message(
                        session,
                        chat_id,
                        f"⚠️ {html.escape(c_st)}\n\nПришли координаты из Яндекс Карт одной строкой (например: <code>43.5855, 39.7231</code>) или <code>-</code> чтобы очистить:",
                        reply_markup={"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": f"adm_sh_view:{sid}"}]]},
                        message_thread_id=thread_id,
                    )
                    return
                ok_g, err_g = await shops.sb_update_shop_coords(session, sid, lat_v, lon_v)
                if not ok_g:
                    await send_message(
                        session,
                        chat_id,
                        f"⚠️ Не удалось сохранить координаты в Supabase: <code>{html.escape(err_g)}</code>",
                        reply_markup={"inline_keyboard": [[{"text": "⬅️ К карточке магазина", "callback_data": f"adm_sh_view:{sid}"}]]},
                        message_thread_id=thread_id,
                    )
                    return
                row = await shops.sb_get_shop(session, sid)
                if row:
                    s_txt, s_kb = shops.build_admin_shop_card_ui(row)
                    hdr = f"✅ <b>Координаты сохранены:</b> <code>{lat_v}, {lon_v}</code>" if c_st == "OK" else "🗑 <b>Координаты очищены.</b>"
                    await send_message(session, chat_id, f"{hdr}\n\n{s_txt}", reply_markup=s_kb, message_thread_id=thread_id)
                else:
                    await send_message(session, chat_id, "✅ Координаты обновлены.", message_thread_id=thread_id)
                return
            if mode == "gw_set_url":
                gid = pending.get("gid") or ACTIVE_DAILY_GIVEAWAY_ID
                clean_u = text.strip()
                if clean_u.lower() in ("-", "clear", "удалить", "очистить"):
                    GIVEAWAY_POST_URLS.pop(gid, None)
                    g_txt, g_kb = await build_admin_giveaway_card_ui(session, gid)
                    await send_message(session, chat_id, f"🗑 Ссылка на пост очищена.\n\n{g_txt}", reply_markup=g_kb, message_thread_id=thread_id)
                    return
                if not clean_u.startswith(("https://t.me/", "http://t.me/", "https://")):
                    PENDING_INPUT[user_id] = {"mode": "gw_set_url", "gid": gid}
                    await send_message(
                        session,
                        chat_id,
                        "⚠️ Пришли полную ссылку вида <code>https://t.me/AbhazBandNews/123</code> (или <code>-</code> чтобы очистить):",
                        reply_markup={"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": f"gw_adm_view:{gid}"}]]},
                        message_thread_id=thread_id,
                    )
                    return
                GIVEAWAY_POST_URLS[gid] = clean_u
                g_txt, g_kb = await build_admin_giveaway_card_ui(session, gid)
                await send_message(session, chat_id, f"✅ Ссылка на пост сохранена!\n\n{g_txt}", reply_markup=g_kb, message_thread_id=thread_id)
                return
            if mode == "adm_sp_add":
                slot_row_id = int(pending.get("slot_row_id") or 0)
                delta, parsed_note = _parse_amount_and_note(text, allow_signed=True)
                if delta is None:
                    PENDING_INPUT[user_id] = {"mode": "adm_sp_add", "slot_row_id": slot_row_id}
                    await send_message(
                        session,
                        chat_id,
                        "⚠️ Не смог распознать сумму. Напиши в формате <code>75 000 Предоплата</code>, <code>75 тыс Предоплата</code> или <code>-5 000 Корректировка</code>:",
                        reply_markup={"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": f"adm_sp_view:{slot_row_id}"}]]},
                        message_thread_id=thread_id,
                    )
                    return
                note = parsed_note or ("Оплата по слоту" if delta > 0 else "Корректировка оплаты")
                ok_p, updated_slot, msg_p = await aggregator.sb_add_slot_payment(session, slot_row_id, delta, note=note)
                if not ok_p or not updated_slot:
                    await send_message(
                        session,
                        chat_id,
                        f"⚠️ Не удалось провести оплату: <code>{html.escape(msg_p)}</code>",
                        reply_markup={"inline_keyboard": [[{"text": "⬅️ К слоту", "callback_data": f"adm_sp_view:{slot_row_id}"}]]},
                        message_thread_id=thread_id,
                    )
                    return
                await _notify_rider_slot_payment(session, updated_slot, delta, note)
                sign = f"+{_fmt_rub(delta)}" if delta > 0 else f"−{_fmt_rub(abs(delta))}"
                t_sp, m_sp = await build_admin_slot_payment_ui(session, slot_row_id)
                await send_message(
                    session,
                    chat_id,
                    f"✅ <b>Оплата {sign} ₽ проведена, уведомление отправлено райдеру!</b>\n\n{t_sp}",
                    reply_markup=m_sp,
                    message_thread_id=thread_id,
                )
                return

        if text.startswith("/sync_races"):
            await send_message(session, chat_id, "⏳ Синхронизирую официальные календари (CyclingRace, Горизонт)...", message_thread_id=thread_id)
            s_ok, s_cnt, s_errs = await aggregator.sync_official_race_calendars(session)
            err_blk = ("\n⚠️ Замечания:\n" + "\n".join(f"• {html.escape(e)}" for e in s_errs)) if s_errs else ""
            await send_message(
                session,
                chat_id,
                f"🏁 <b>Синхронизация календарей организаторов завершена!</b>\n"
                f"• Источников обновлено: <b>{s_ok}/2</b>\n"
                f"• Загружено/обновлено стартов: <b>{s_cnt}</b>{err_blk}",
                reply_markup={"inline_keyboard": [[{"text": "🏁 Открыть Гонки и старты", "callback_data": "rc_open"}]]},
                message_thread_id=thread_id,
            )
            return

        if text.startswith("/test_105"):
            set_res = await setup_bot_settings(session)
            me_res = await tg_request(session, "getMe", {})
            set_json = html.escape(json.dumps(set_res, ensure_ascii=False, indent=2)[:1500])
            me_json = html.escape(json.dumps(me_res, ensure_ascii=False, indent=2)[:1500])
            await send_message(
                session,
                chat_id,
                f"🧪 <b>Диагностика Bot API 10.5</b>\n\n"
                f"<b>1. setMySettings:</b>\n<pre>{set_json}</pre>\n\n"
                f"<b>2. getMe (BotFullInfo):</b>\n<pre>{me_json}</pre>",
                message_thread_id=thread_id,
            )
            return

        if text.startswith("/new_topic"):
            parts = text.split(maxsplit=1)
            t_name = parts[1].strip() if len(parts) > 1 and parts[1].strip() else "🚴 Заявки"
            new_tid = await create_chat_topic(session, chat_id, t_name)
            if new_tid:
                await send_message(
                    session,
                    chat_id,
                    f"✅ <b>Ветка «{html.escape(t_name)}» создана!</b>\n"
                    f"• ID темы: <code>{new_tid}</code>\n\n"
                    f"Если это ветка для заявок, зайди в неё и отправь <code>/set_leads</code> (или добавь <code>LEADS_TOPIC_ID={new_tid}</code> в Render).",
                    message_thread_id=new_tid,
                )
            else:
                await send_message(
                    session,
                    chat_id,
                    "⚠️ Не удалось создать ветку через <code>createForumTopic</code>. Проверь <code>/test_105</code>.",
                    message_thread_id=thread_id,
                )
            return

        if text.startswith("/set_leads"):
            LEADS_TOPIC_ID = thread_id
            if thread_id:
                await send_message(
                    session,
                    chat_id,
                    f"✅ <b>Эта тема назначена для заявок райдеров и логов botinvite!</b>\n"
                    f"ID темы: <code>{thread_id}</code>\n\n"
                    f"<i>Чтобы не сбрасывалось при рестарте Render, добавь в Environment Variables:</i>\n"
                    f"<code>LEADS_TOPIC_ID={thread_id}</code>",
                    message_thread_id=thread_id,
                )
            else:
                await send_message(
                    session,
                    chat_id,
                    "ℹ️ Заявки переключены в основной чат (без привязки к конкретной теме).",
                )
            return

        if text.startswith("/grant"):
            parts = text.split(maxsplit=3)
            if len(parts) < 3:
                await send_message(
                    session,
                    chat_id,
                    "Формат: <code>/grant &lt;telegram_id&gt; &lt;slot_id&gt; [camp|weekend|social]</code>\n"
                    "Пример: <code>/grant 123456789 camp_ny_2027 camp</code>",
                    message_thread_id=thread_id,
                )
                return
            try:
                target_uid = int(parts[1])
            except ValueError:
                await send_message(session, chat_id, "⚠️ telegram_id должен быть числом.", message_thread_id=thread_id)
                return
            slot_id = parts[2].strip()
            slot_type = parts[3].strip().lower() if len(parts) >= 4 else (
                "camp" if "camp" in slot_id else ("weekend" if "weekend" in slot_id or "dourtour" in slot_id else "social")
            )
            ok, err = await supabase_upsert_slot(session, target_uid, "", slot_id, slot_type, slot_id, "confirmed")
            if ok:
                await send_message(
                    session,
                    chat_id,
                    f"✅ Доступ к слоту <code>{html.escape(slot_id)}</code> ({slot_type}) выдан пользователю <code>{target_uid}</code>.",
                    message_thread_id=thread_id,
                )
                try:
                    await send_message_to_user_topic(
                        session,
                        target_uid,
                        "slots",
                        "✅ <b>Доступ в личный кабинет «Мой кэмп» открыт!</b>\nНажми кнопку ниже, чтобы открыть треки, тайминг и чек-лист:",
                        reply_markup={"inline_keyboard": [[{"text": "🏕 Открыть Мой кэмп", "web_app": {"url": f"{MINIAPP_URL}/?tab=my-camp"}}]]},
                    )
                except Exception:
                    pass
            else:
                await send_message(session, chat_id, f"⚠️ Ошибка Supabase: <code>{html.escape(err)}</code>", message_thread_id=thread_id)
            return

        if text.startswith("/revoke"):
            parts = text.split(maxsplit=2)
            if len(parts) < 3:
                await send_message(session, chat_id, "Формат: <code>/revoke &lt;telegram_id&gt; &lt;slot_id&gt;</code>", message_thread_id=thread_id)
                return
            try:
                target_uid = int(parts[1])
            except ValueError:
                await send_message(session, chat_id, "⚠️ telegram_id должен быть числом.", message_thread_id=thread_id)
                return
            slot_id = parts[2].strip()
            ok, err = await supabase_revoke_slot(session, target_uid, slot_id)
            msg_out = f"🚫 Доступ к <code>{html.escape(slot_id)}</code> отозван у <code>{target_uid}</code>." if ok else f"⚠️ Ошибка: <code>{html.escape(err)}</code>"
            await send_message(session, chat_id, msg_out, message_thread_id=thread_id)
            return

        if text.startswith("/users"):
            t_u, m_u = await build_admin_riders_home_ui(session)
            await send_message(session, chat_id, t_u, reply_markup=m_u, message_thread_id=thread_id)
            return

        if text.startswith("/bonus"):
            parts = text.split(maxsplit=3)
            if len(parts) < 3:
                await send_message(
                    session,
                    chat_id,
                    "Формат: <code>/bonus &lt;user_id&gt; &lt;+500|-1000&gt; [комментарий]</code>\n"
                    "Пример: <code>/bonus 123456789 -1000 Списание на кэмп</code>",
                    message_thread_id=thread_id,
                )
                return
            try:
                t_uid = int(parts[1])
                delta = int(parts[2].replace("+", ""))
            except ValueError:
                await send_message(session, chat_id, "⚠️ user_id и сумма должны быть целыми числами.", message_thread_id=thread_id)
                return
            note = parts[3].strip() if len(parts) >= 4 else ("Начисление от клуба" if delta > 0 else "Списание бонусов")
            ok_b, new_bal, msg_b = await aggregator.sb_adjust_bonus(
                session,
                t_uid,
                delta,
                note=note,
                code="admin_adjust",
                expires_days=90 if delta > 0 else None,
            )
            if not ok_b:
                await send_message(session, chat_id, f"⚠️ Не удалось изменить баланс: <code>{html.escape(msg_b)}</code>", message_thread_id=thread_id)
                return
            sign = f"+{_fmt_rub(delta)}" if delta > 0 else f"−{_fmt_rub(abs(delta))}"
            await send_message(
                session,
                chat_id,
                f"✅ Баланс <code>{t_uid}</code> обновлён: <b>{sign} ₽</b>\n"
                f"• Текущий баланс: <b>{_fmt_rub(new_bal)} ₽</b>\n"
                f"• Комментарий: {html.escape(note)}",
                message_thread_id=thread_id,
            )
            try:
                await send_message(
                    session,
                    t_uid,
                    f"💰 <b>Обновление бонусного счёта Abhaz Band</b>\n\n"
                    f"• Операция: <b>{sign} ₽</b> ({html.escape(note)})\n"
                    f"• Текущий баланс: <b>{_fmt_rub(new_bal)} ₽</b>",
                    reply_markup={"inline_keyboard": [[{"text": "👤 Открыть Личный кабинет", "callback_data": "pf_home"}]]},
                )
            except Exception:
                pass
            return

        if text.startswith("/panel"):
            async with ClientSession() as gh_session:
                st_text = await build_status_text(gh_session)
            res_p = await send_message(session, chat_id, st_text, reply_markup=admin_panel_keyboard(), message_thread_id=thread_id)
            if res_p.get("ok") and isinstance(res_p.get("result"), dict):
                panel_mid = res_p["result"].get("message_id")
                if panel_mid:
                    try:
                        await tg_request(
                            session,
                            "pinChatMessage",
                            {
                                "chat_id": chat_id,
                                "message_id": int(panel_mid),
                                "disable_notification": True,
                            },
                        )
                    except Exception as exc:
                        logging.warning(f"Не удалось закрепить /panel: {exc}")
            return

        if text.startswith("/preview"):
            parts = text.split(maxsplit=1)
            slug = parts[1] if len(parts) > 1 else "task"
            async with ClientSession() as gh_session:
                ok, msg = await create_preview_branch(gh_session, slug)
            branch = f"preview/{slugify_branch(slug)}"
            markup = preview_controls_keyboard(branch) if ok else admin_panel_keyboard()
            await send_message(session, chat_id, msg, reply_markup=markup, message_thread_id=thread_id)
            return

        if text.startswith("/status"):
            async with ClientSession() as gh_session:
                st_text = await build_status_text(gh_session)
            await send_message(session, chat_id, st_text, reply_markup=admin_panel_keyboard(), message_thread_id=thread_id)
            return

        if text.startswith("/models"):
            cur_primary = os.getenv("GEMINI_MODEL", aggregator.GEMINI_MODEL).strip() or "—"
            cur_fallback = os.getenv("GEMINI_FALLBACK_MODEL", aggregator.GEMINI_FALLBACK_MODEL).strip() or "не задана"
            models_list, m_err = await aggregator.list_available_gemini_models(session)
            if m_err:
                await send_message(
                    session,
                    chat_id,
                    f"⚠️ Не удалось получить список моделей Gemini: <code>{html.escape(m_err)}</code>",
                    message_thread_id=thread_id,
                )
                return
            m_lines = "\n".join(f"• <code>{html.escape(m)}</code>" for m in models_list[:35]) or "<i>Список пуст</i>"
            await send_message(
                session,
                chat_id,
                f"🤖 <b>Доступные модели Gemini API ({len(models_list)})</b>\n\n"
                f"• Сейчас на Render (<code>GEMINI_MODEL</code>): <code>{html.escape(cur_primary)}</code>\n"
                f"• Резерв (<code>GEMINI_FALLBACK_MODEL</code>): <code>{html.escape(cur_fallback)}</code>\n\n"
                f"<b>Поддерживают generateContent:</b>\n{m_lines}",
                message_thread_id=thread_id,
            )
            return

        if text.startswith("/add_source"):
            parts = text.split()
            if len(parts) < 3:
                topics_help = ", ".join(f"<code>{k}</code>" for k, _, _ in DIGEST_TOPICS)
                regs_help = ", ".join(f"<code>{k}</code>" for k, _ in DIGEST_REGIONS)
                await send_message(
                    session,
                    chat_id,
                    "Формат: <code>/add_source @канал рубрика [регион]</code>\n\n"
                    f"<b>Рубрики:</b> {topics_help}\n"
                    f"<b>Регионы (опционально):</b> <code>all</code>, {regs_help}\n\n"
                    "Примеры:\n"
                    "• <code>/add_source @ugli_sport nutrition</code>\n"
                    "• <code>/add_source @sochiveloclub local_clubs sochi_abhazia</code>",
                    message_thread_id=thread_id,
                )
                return
            ch_raw = parts[1]
            topic_arg = parts[2].strip().lower()
            region_arg = parts[3].strip().lower() if len(parts) >= 4 else "all"
            if topic_arg != "auto" and topic_arg not in VALID_TOPIC_KEYS:
                await send_message(
                    session,
                    chat_id,
                    f"⚠️ Неизвестная рубрика <code>{html.escape(topic_arg)}</code>.\n"
                    f"Доступны: auto, {', '.join(VALID_TOPIC_KEYS)}",
                    message_thread_id=thread_id,
                )
                return
            reg_parts = [p.strip() for p in region_arg.split(",") if p.strip()]
            if not reg_parts or ("all" not in reg_parts and any(p not in REGION_LABELS for p in reg_parts)):
                await send_message(
                    session,
                    chat_id,
                    f"⚠️ Неизвестный регион <code>{html.escape(region_arg)}</code>.\n"
                    f"Доступны: all, {', '.join(REGION_LABELS.keys())} (можно через запятую, напр. <code>msk,other</code>)",
                    message_thread_id=thread_id,
                )
                return
            region_arg = "all" if "all" in reg_parts else ",".join(dict.fromkeys(reg_parts))
            ok, res_msg = await aggregator.sb_add_source(session, ch_raw, topic_arg, region_arg)
            if ok:
                t_name = "🤖 Авто-распределение" if topic_arg == "auto" else TOPIC_META.get(topic_arg, ("📰", topic_arg))[1]
                r_name = format_regions_label(region_arg)
                await send_message(
                    session,
                    chat_id,
                    f"✅ Источник <code>@{html.escape(res_msg)}</code> добавлен!\n"
                    f"• Рубрика: <b>{html.escape(t_name)}</b>\n"
                    f"• Регион: <b>{html.escape(r_name)}</b>",
                    message_thread_id=thread_id,
                )
            else:
                await send_message(session, chat_id, f"⚠️ Ошибка: <code>{html.escape(res_msg)}</code>", message_thread_id=thread_id)
            return

        if text.startswith("/add_chat"):
            parts = text.split()
            if len(parts) < 3:
                topics_help = ", ".join(f"<code>{k}</code>" for k, _, _ in DIGEST_TOPICS)
                await send_message(
                    session,
                    chat_id,
                    "Формат: <code>/add_chat @чат рубрика [регион]</code>\n\n"
                    f"<b>Рубрики:</b> <code>auto</code>, {topics_help}\n"
                    "Пример: <code>/add_chat @craftgel auto all</code>",
                    message_thread_id=thread_id,
                )
                return
            ch_raw = parts[1]
            topic_arg = parts[2].strip().lower()
            region_arg = parts[3].strip().lower() if len(parts) >= 4 else "all"
            if topic_arg != "auto" and topic_arg not in VALID_TOPIC_KEYS:
                await send_message(
                    session,
                    chat_id,
                    f"⚠️ Неизвестная рубрика <code>{html.escape(topic_arg)}</code>.",
                    message_thread_id=thread_id,
                )
                return
            if region_arg != "all" and region_arg not in REGION_LABELS:
                await send_message(
                    session,
                    chat_id,
                    f"⚠️ Неизвестный регион <code>{html.escape(region_arg)}</code>.",
                    message_thread_id=thread_id,
                )
                return
            ok, res_msg = await aggregator.sb_add_source(session, ch_raw, topic_arg, region_arg, source_type="chat")
            if ok:
                await refresh_partner_chats(session)
                t_name = "🤖 Авто-распределение" if topic_arg == "auto" else TOPIC_META.get(topic_arg, ("📰", topic_arg))[1]
                r_name = format_regions_label(region_arg)
                await send_message(
                    session,
                    chat_id,
                    f"✅ Партнёрский чат <code>@{html.escape(res_msg)}</code> добавлен в тихий режим!\n"
                    f"• Рубрика: <b>{html.escape(t_name)}</b>\n"
                    f"• Регион: <b>{html.escape(r_name)}</b>\n"
                    "<i>Капча и автоответчик в этом чате отключены.</i>",
                    message_thread_id=thread_id,
                )
            else:
                await send_message(session, chat_id, f"⚠️ Ошибка: <code>{html.escape(res_msg)}</code>", message_thread_id=thread_id)
            return

        if text.startswith("/set_brief"):
            parts = text.split(maxsplit=2)
            if len(parts) < 3:
                await send_message(
                    session,
                    chat_id,
                    "Формат: <code>/set_brief @канал Текст партнёрского брифа</code>\n\n"
                    "Пример для Углей:\n"
                    "<code>/set_brief @craftgel Освещать #отзыв о продукте, посты про то, как купить дешевле, новинки и коллаборации.</code>\n\n"
                    "<i>Чтобы удалить бриф:</i> <code>/set_brief @канал clear</code>",
                    message_thread_id=thread_id,
                )
                return
            ch_raw = parts[1].strip()
            brief_txt = parts[2].strip()
            ok, res_msg = await aggregator.sb_set_source_brief(session, ch_raw, brief_txt)
            if ok:
                if brief_txt.lower() in ("clear", "off", "удалить", "-"):
                    await send_message(session, chat_id, f"🗑 Партнёрский бриф для <code>@{html.escape(res_msg)}</code> очищен.", message_thread_id=thread_id)
                else:
                    await send_message(
                        session,
                        chat_id,
                        f"💼 <b>Партнёрский бриф сохранён для <code>@{html.escape(res_msg)}</code>!</b>\n\n"
                        f"<i>{html.escape(brief_txt)}</i>\n\n"
                        "Теперь Gemini будет учитывать эти пожелания при каждом сборе.",
                        message_thread_id=thread_id,
                    )
            else:
                await send_message(session, chat_id, f"⚠️ Ошибка: <code>{html.escape(res_msg)}</code>", message_thread_id=thread_id)
            return

        if text.startswith("/add_ical"):
            parts = text.split()
            if len(parts) < 2:
                await send_message(
                    session,
                    chat_id,
                    "Формат: <code>/add_ical &lt;URL_файла.ics&gt; [регион]</code>\n\n"
                    "Пример: <code>/add_ical https://fatracing.ru/calendar.ics other</code>\n"
                    "<i>Или просто отправь .ics-файл документом прямо сюда в чат!</i>",
                    message_thread_id=thread_id,
                )
                return
            ical_url = parts[1].strip()
            reg_arg = parts[2].strip().lower() if len(parts) >= 3 else "other"
            ok_ic, res_ic = await aggregator.sb_add_source(session, ical_url, "local_clubs", reg_arg, source_type="ical")
            if not ok_ic:
                await send_message(session, chat_id, f"⚠️ Ошибка: <code>{html.escape(res_ic)}</code>", message_thread_id=thread_id)
                return
            evs, ic_err = await aggregator.fetch_ical_events(session, ical_url, default_region=reg_arg)
            if ic_err:
                await send_message(session, chat_id, f"⚠️ Источник сохранён, но не удалось скачать .ics: <code>{html.escape(ic_err)}</code>", message_thread_id=thread_id)
                return
            cnt = await aggregator.sb_upsert_events_index(session, evs)
            await send_message(
                session,
                chat_id,
                f"✅ <b>iCal-календарь подключён!</b>\n"
                f"• URL: <code>{html.escape(ical_url[:90])}</code>\n"
                f"• Импортировано предстоящих гонок: <b>{cnt}</b> (будет обновляться автоматически раз в сутки).",
                reply_markup={"inline_keyboard": [[{"text": "🏁 Открыть Гонки и старты", "callback_data": "rc_open"}]]},
                message_thread_id=thread_id,
            )
            return

        if text.startswith("/add_rss"):
            parts = text.split()
            if len(parts) < 3:
                topics_help = "<code>auto</code>, " + ", ".join(f"<code>{k}</code>" for k, _, _ in DIGEST_TOPICS)
                await send_message(
                    session,
                    chat_id,
                    "Формат: <code>/add_rss URL рубрика [регион]</code>\n\n"
                    f"<b>Рубрики:</b> {topics_help}\n"
                    "Для мультитематичных СМИ и YouTube (например, GCN) используй <code>auto all</code>.\n"
                    "Для <code>tech</code> можно указать профиль: <code>road</code> или <code>gravel</code>.\n"
                    "Пример: <code>/add_rss https://www.youtube.com/feeds/videos.xml?channel_id=... auto all</code>",
                    message_thread_id=thread_id,
                )
                return
            rss_url = parts[1].strip()
            topic_arg = parts[2].strip().lower()
            region_arg = parts[3].strip().lower() if len(parts) >= 4 else "all"
            if topic_arg != "auto" and topic_arg not in VALID_TOPIC_KEYS:
                await send_message(
                    session,
                    chat_id,
                    f"⚠️ Неизвестная рубрика <code>{html.escape(topic_arg)}</code>.\n"
                    f"Доступны: auto, {', '.join(VALID_TOPIC_KEYS)}",
                    message_thread_id=thread_id,
                )
                return
            ok, res_msg = await aggregator.sb_add_source(session, rss_url, topic_arg, region_arg, source_type="rss")
            if ok:
                t_name = "🤖 Авто-распределение" if topic_arg == "auto" else TOPIC_META.get(topic_arg, ("📰", topic_arg))[1]
                lbl = aggregator.format_source_label(res_msg, "rss")
                await send_message(
                    session,
                    chat_id,
                    f"✅ RSS-источник <code>{html.escape(lbl)}</code> добавлен!\n"
                    f"• Рубрика: <b>{html.escape(t_name)}</b> ({html.escape(region_arg)})",
                    message_thread_id=thread_id,
                )
            else:
                await send_message(session, chat_id, f"⚠️ Ошибка: <code>{html.escape(res_msg)}</code>", message_thread_id=thread_id)
            return

        if text.startswith("/seed_rss"):
            added, errs = await aggregator.sb_seed_default_rss(session)
            err_note = ("\n⚠️ Ошибки:\n" + "\n".join(f"• {html.escape(e[:120])}" for e in errs[:5])) if errs else ""
            await send_message(
                session,
                chat_id,
                f"🌐 <b>Стартовая база RSS подключена!</b>\n"
                f"• Добавлено/обновлено фидов: <b>{added}</b> (Cyclingnews, Cycling Weekly, Gravel Cyclist, BikeRadar, Bikerumor, GCN Tech)\n"
                f"<i>Жми «🔄 Собрать черновики» или /collect для проверки.</i>{err_note}",
                message_thread_id=thread_id,
            )
            return

        if text.startswith("/del_source"):
            parts = text.split(maxsplit=1)
            if len(parts) < 2 or not parts[1].strip():
                srcs = await aggregator.sb_list_sources(session, active_only=False)
                if not srcs:
                    await send_message(
                        session,
                        chat_id,
                        "🗑 <b>Список источников пуст — удалять нечего.</b>",
                        message_thread_id=thread_id,
                    )
                    return
                await send_message(
                    session,
                    chat_id,
                    "🗑 <b>Выбери канал для удаления из списка источников:</b>",
                    reply_markup=_build_del_sources_keyboard(srcs),
                    message_thread_id=thread_id,
                )
                return
            ok, res_msg = await aggregator.sb_delete_source(session, parts[1])
            msg_out = (
                f"🗑 Источник <code>@{html.escape(res_msg)}</code> удалён."
                if ok
                else f"⚠️ Ошибка: <code>{html.escape(res_msg)}</code>"
            )
            await send_message(session, chat_id, msg_out, message_thread_id=thread_id)
            return

        if text == "/source" or text.startswith("/source ") or text.startswith("/source@") or text.startswith("/sources"):
            srcs = await aggregator.sb_list_sources(session, active_only=False)
            if not srcs:
                await send_message(
                    session,
                    chat_id,
                    "📡 <b>Источников пока нет.</b>\nДобавь первый командой:\n<code>/add_source @канал рубрика [регион]</code>",
                    message_thread_id=thread_id,
                )
                return
            lines = ["📡 <b>Каналы-источники агрегатора:</b>\n"]
            for s in srcs:
                em, t_title = ("🤖", "Авто-распределение") if s["topic"] == "auto" else TOPIC_META.get(s["topic"], ("📰", s["topic"]))
                reg = s.get("region") or "all"
                reg_lbl = format_regions_label(reg)
                st = s.get("source_type") or "channel"
                kind_tag = (" [чат]" if st == "chat" else (" [RSS]" if st == "rss" else "")) + (" 💼" if (s.get("custom_prompt") or "").strip() else "")
                src_lbl = aggregator.format_source_label(s["channel_username"], st)
                lines.append(
                    f"• <code>{html.escape(src_lbl)}</code>{kind_tag} — {em} {html.escape(t_title)} "
                    f"({html.escape(reg_lbl)})"
                )
            lines.append("\n<i>Добавить: /add_source @канал рубрика [регион]\nУдалить: /del_source @канал</i>")
            await send_message(session, chat_id, "\n".join(lines), message_thread_id=thread_id)
            return

        if text.startswith("/collect"):
            parts = text.split(maxsplit=1)
            arg = parts[1].strip().lower() if len(parts) > 1 else ""
            if not arg:
                c_txt, c_kb = await build_collect_menu_ui(session)
                await send_message(session, chat_id, c_txt, reply_markup=c_kb, message_thread_id=thread_id)
                return
            if arg == "all":
                await send_message(session, chat_id, "⏳ Сканирую все источники и собираю черновики через Gemini…", message_thread_id=thread_id)
                await run_aggregator_and_notify(session, chat_id=chat_id, thread_id=thread_id, silent_if_empty=False, topic_filter=None)
                return
            if arg in COLLECT_TOPIC_LABELS:
                lbl = COLLECT_TOPIC_LABELS[arg]
                await send_message(session, chat_id, f"⏳ Собираю черновик по теме <b>{html.escape(lbl)}</b>…", message_thread_id=thread_id)
                await run_aggregator_and_notify(session, chat_id=chat_id, thread_id=thread_id, silent_if_empty=False, topic_filter=arg)
                return
            valid_keys = ", ".join(f"<code>{k}</code>" for k, _ in COLLECT_TOPIC_OPTIONS)
            await send_message(
                session,
                chat_id,
                f"⚠️ Неизвестная тема <code>{html.escape(arg)}</code>.\nДоступны: <code>all</code>, {valid_keys}",
                message_thread_id=thread_id,
            )
            return

        if text.startswith("/reparse"):
            await send_message(
                session,
                chat_id,
                "🔁 <b>Пересобрать все новости заново?</b>\n\n"
                "Бот сбросит курсоры (<code>last_post_id = 0</code>) у всех активных источников, "
                "возьмёт до 5 последних актуальных постов с каждого и соберёт свежие черновики.",
                reply_markup={
                    "inline_keyboard": [
                        [
                            {"text": "✅ Да, пересобрать всё", "callback_data": "ag_reparse_go"},
                            {"text": "❌ Отмена", "callback_data": "ag_del_cancel"},
                        ]
                    ]
                },
                message_thread_id=thread_id,
            )
            return

        if text.startswith("/today"):
            rem_txt, rem_kb = await build_admin_daily_reminder_ui(session)
            await send_message(session, chat_id, rem_txt, reply_markup=rem_kb, message_thread_id=thread_id)
            return

        if text.startswith("/drafts"):
            drafts = await aggregator.sb_list_pending_drafts(session, limit=25)
            pub_today = await sb_get_today_published_keys(session) if drafts else set()
            d_txt, d_kb = _build_pending_drafts_ui(drafts, published_today=pub_today)
            await send_message(session, chat_id, d_txt, reply_markup=d_kb, message_thread_id=thread_id)
            return

        if text.startswith("/last"):
            recents = await sb_list_recent_digests(session, limit=12)
            r_txt, r_kb = _build_recent_digests_ui(recents)
            await send_message(session, chat_id, r_txt, reply_markup=r_kb, message_thread_id=thread_id)
            return

        if text.startswith("/cancel"):
            PENDING_INPUT.pop(user_id, None)
            PENDING_DIGEST.pop(user_id, None)
            PENDING_BROADCAST.pop(user_id, None)
            await send_message(session, chat_id, "✅ Текущий режим ввода сброшен.", message_thread_id=thread_id)
            return

        if text.startswith("/memory"):
            m_txt, m_kb = await build_memory_home_ui(session)
            await send_message(session, chat_id, m_txt, reply_markup=m_kb, message_thread_id=thread_id)
            return

        if text.startswith("/learn"):
            parts = text.split(maxsplit=1)
            if len(parts) < 2 or not parts[1].strip():
                PENDING_INPUT[user_id] = {"mode": "mem_add_kb", "gap_id": None, "region": "all"}
                await send_message(
                    session,
                    chat_id,
                    "🧠 <b>Обучение бота новому факту</b>\n\n"
                    "Отправь следующим сообщением текст заметки (можно в формате <code>Заголовок: суть</code>) — я сохраню её в память <code>bot_knowledge</code>:",
                    reply_markup={"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": "mem_input_cancel"}]]},
                    message_thread_id=thread_id,
                )
                return
            saved_kb, kb_err = await aggregator.sb_add_knowledge(session, parts[1].strip(), topic="general", region="all")
            if saved_kb:
                await send_message(
                    session,
                    chat_id,
                    f"🧠 <b>Запомнил факт #{saved_kb['id']}!</b>\n• <b>{html.escape(saved_kb.get('title') or '')}</b>",
                    reply_markup={"inline_keyboard": [[{"text": "🧠 Открыть память", "callback_data": "mem_home"}]]},
                    message_thread_id=thread_id,
                )
            else:
                await send_message(session, chat_id, f"⚠️ Ошибка: <code>{html.escape(kb_err)}</code>", message_thread_id=thread_id)
            return

        if text.startswith("/set_partner_tg"):
            parts = text.split()
            if len(parts) < 3:
                await send_message(
                    session,
                    chat_id,
                    "Формат: <code>/set_partner_tg &lt;код_партнёра&gt; &lt;telegram_id&gt;</code>\n"
                    "Пример: <code>/set_partner_tg ugli 123456789</code>\n"
                    "<i>Передай 0 вместо ID, чтобы вернуть заявки себе.</i>",
                    message_thread_id=thread_id,
                )
                return
            p_code = parts[1].strip().lower()
            try:
                tg_val = int(parts[2].strip())
            except ValueError:
                await send_message(session, chat_id, "⚠️ telegram_id должен быть числом.", message_thread_id=thread_id)
                return
            seller_id = tg_val if tg_val > 0 else None
            ok, res_msg = await nutrition.sb_set_partner_tg(session, p_code, seller_id)
            if ok:
                target_lbl = f"<code>{seller_id}</code>" if seller_id else "сброшен (заявки идут админу)"
                await send_message(
                    session,
                    chat_id,
                    f"✅ Партнёр <code>{html.escape(res_msg)}</code> обновлён: продавец → {target_lbl}.",
                    message_thread_id=thread_id,
                )
            else:
                await send_message(session, chat_id, f"⚠️ Ошибка: <code>{html.escape(res_msg)}</code>", message_thread_id=thread_id)
            return

    if text.startswith("/digest"):
        await sb_ensure_subscriber(session, user)
        if user_id == ADMIN_ID:
            PENDING_INPUT[user_id] = {"mode": "upload_digest"}
            await send_message(
                session,
                chat_id,
                "📰 <b>Режим загрузки дайджеста</b>\n\nОтправь или перешли готовый текст дайджеста следующим сообщением (Шоссе или Гравел).",
                message_thread_id=thread_id,
            )
            return
        sub = await sb_get_subscriber(session, user_id)
        t_ui, m_ui = get_digest_settings_ui(sub)
        await send_message(session, chat_id, t_ui, reply_markup=m_ui, message_thread_id=thread_id)
        return

    if text.startswith("/profile"):
        await sb_ensure_subscriber(session, user)
        t_pf, m_pf = await build_profile_ui(session, user_id, user)
        await send_message(session, chat_id, t_pf, reply_markup=m_pf, message_thread_id=thread_id)
        return

    if text.startswith("/buddies"):
        sub_bd = await sb_ensure_subscriber(session, user)
        u_reg = (sub_bd.get("region") if sub_bd else None) or "sochi_abhazia"
        t_bd, m_bd = await build_buddies_board_ui(session, user_id, u_reg)
        await send_message(session, chat_id, t_bd, reply_markup=m_bd, message_thread_id=thread_id)
        return

    if text.startswith("/whatsnew") or (text.startswith("/changelog") and user_id != ADMIN_ID):
        await sb_ensure_subscriber(session, user)
        pub_entries = await changelog.sb_list_changelogs(session, status="published", limit=8)
        u_txt, u_kb = changelog.build_user_changelog_ui(pub_entries, miniapp_url=MINIAPP_URL, bot_username=BOT_USERNAME)
        await send_message(session, chat_id, u_txt, reply_markup=u_kb, message_thread_id=thread_id)
        return

    if text.startswith("/changelog") and user_id == ADMIN_ID:
        all_entries = await changelog.sb_list_changelogs(session, limit=15)
        cl_txt, cl_kb = changelog.build_admin_changelog_home_ui(all_entries)
        await send_message(session, chat_id, cl_txt, reply_markup=cl_kb, message_thread_id=thread_id)
        return

    if text.startswith("/races"):
        sub_rc = await sb_ensure_subscriber(session, user)
        t_rc, m_rc = await build_races_list_ui(session, user_id, region_filter="all", disc_filter="all", period_filter="year", page=0)
        await send_message(session, chat_id, t_rc, reply_markup=m_rc, message_thread_id=thread_id)
        return

    if text.startswith("/shops"):
        sub_sh = await sb_ensure_subscriber(session, user)
        u_reg = (sub_sh.get("region") if sub_sh else None) or "sochi_abhazia"
        t_sh, m_sh = shops.build_shops_menu_ui(u_reg, miniapp_url=MINIAPP_URL)
        await send_message(session, chat_id, t_sh, reply_markup=m_sh, message_thread_id=thread_id)
        return

    if text.startswith("/onboarding"):
        PENDING_INPUT.pop(user_id, None)
        sub_ob = await sb_ensure_subscriber(session, user)
        suggested_n = _get_user_display_name(sub_ob, user)
        t_ob, m_ob = get_onboarding_step1_ui(suggested_n)
        PENDING_ONBOARDING_NAME[user_id] = {"ts": time.monotonic(), "chat_id": chat_id}
        await send_message(session, chat_id, t_ob, reply_markup=m_ob, message_thread_id=thread_id)
        return

    if text.startswith("/start") or text.startswith("/widget") or text.startswith("/test"):
        parts = text.split(maxsplit=1)
        payload = parts[1].strip() if len(parts) > 1 else ""
        is_brand_new_user = False
        if text.startswith("/start") and payload.lower().startswith("drop_ref_") and user_id:
            is_brand_new_user = (await sb_get_subscriber(session, user_id)) is None
        await sb_ensure_subscriber(session, user)
        if text.startswith("/start") and payload.lower().startswith("drop_"):
            pl_low = payload.lower()
            if pl_low.startswith("drop_ref_"):
                raw_ref = pl_low[len("drop_ref_"):].strip()
                ref_uid = int(raw_ref) if raw_ref.isdigit() else None
                await handle_giveaway_entry(
                    session,
                    chat_id,
                    user,
                    ACTIVE_DAILY_GIVEAWAY_ID,
                    thread_id=thread_id,
                    ref_inviter_id=ref_uid,
                    is_brand_new_user=is_brand_new_user,
                )
                return
            if pl_low in GIVEAWAYS_CONFIG:
                await handle_giveaway_entry(session, chat_id, user, pl_low, thread_id=thread_id)
                return
        if text.startswith("/start") and payload.startswith("book_"):
            raw_slot_id = urllib.parse.unquote(payload[len("book_"):]).strip()
            if not RIDES_DATA and not CAMPS_DATA:
                await load_remote_data()
            if "__" in raw_slot_id:
                rid_part, grp_part = raw_slot_id.rsplit("__", 1)
                norm_grp = _normalize_ride_group(grp_part)
                if norm_grp and user.get("id"):
                    ok_reg, reg_res = await register_user_ride_slot(
                        session=session,
                        telegram_id=int(user["id"]),
                        username=user.get("username") or "",
                        first_name=user.get("first_name") or "",
                        ride_id=rid_part.strip(),
                        group_code=norm_grp,
                        source_label="Abhaz Band Hub",
                    )
                    slot_info = reg_res.get("slot") or {}
                    s_title = slot_info.get("slot_title") or rid_part
                    s_status = reg_res.get("status") or ("pending" if ok_reg else "error")
                    status_msg = (
                        "✅ <b>Слот уже активен!</b>\nТочка базы в Гагре, треки и чек-лист открыты в личном кабинете."
                        if s_status in CONFIRMED_SLOT_STATUSES
                        else (
                            f"⏳ <b>Заявка отправлена, ждём подтверждения!</b>\n\n"
                            f"• Событие: <b>{html.escape(str(s_title))}</b>\n"
                            f"• Группа: <b>{html.escape(_format_group_label(norm_grp))}</b>\n\n"
                            "После активации слота помощник Abhaz Band пришлёт уведомление, а точка базы в Гагре и чек-лист подготовки откроются в личном кабинете."
                        )
                    )
                    user_kb = {
                        "inline_keyboard": [
                            [{"text": "🏕 Открыть «Мой кемп» в Mini App", "web_app": {"url": f"{MINIAPP_URL}/?tab=my-camp"}}],
                            [{"text": "👤 Мои слоты", "callback_data": "pf_slots"}],
                            [{"text": "💬 Написать организатору (@Piti4)", "url": "https://t.me/Piti4"}],
                        ]
                    }
                    await send_message_to_user_topic(session, chat_id, "slots", status_msg, reply_markup=user_kb)
                    return

            cat_label, slot_id, slot_type, title = _find_slot_by_id(raw_slot_id)
            await _dispatch_booking_lead(
                session,
                user,
                slot_id,
                slot_type,
                title,
                cat_label,
                source_label="Abhaz Band Hub",
            )
            user_kb = {
                "inline_keyboard": [
                    [{"text": "💬 Написать организатору (@Piti4)", "url": "https://t.me/Piti4"}],
                    [{"text": "🏠 Главное меню", "callback_data": "nav_overview"}],
                ]
            }
            await send_message_to_user_topic(
                session,
                chat_id,
                "slots",
                f"✅ <b>Заявка отправлена!</b>\n\n"
                f"• Программа: <b>{html.escape(title)}</b>\n"
                f"• Слот: <code>{html.escape(slot_id)}</code>\n\n"
                f"После подтверждения оплаты у @Piti4 откроется доступ во вкладку <b>«Мой кемп»</b> с треками, таймингом и чек-листом.",
                reply_markup=user_kb,
            )
            return
        if text.startswith("/start") and payload.lower() in ("suggest", "add_point", "add_shop"):
            t_sug, m_sug = shops.build_suggest_type_ui()
            await send_message(session, chat_id, t_sug, reply_markup=m_sug, message_thread_id=thread_id)
            return
        if text.startswith("/start") and payload.lower().startswith("shop_"):
            raw_sid = payload[5:].strip()
            row_sh = await shops.sb_get_shop(session, int(raw_sid)) if raw_sid.isdigit() else None
            if row_sh:
                t_det, m_det = shops.build_shop_detail_ui(
                    row_sh,
                    back_category="service",
                    back_mode="all",
                    bot_username=BOT_USERNAME,
                    miniapp_url=MINIAPP_URL,
                )
                await send_message(session, chat_id, t_det, reply_markup=m_det, message_thread_id=thread_id)
            else:
                sub_sh = await sb_get_subscriber(session, user_id)
                u_reg = (sub_sh.get("region") if sub_sh else None) or "sochi_abhazia"
                t_sh, m_sh = shops.build_shops_menu_ui(u_reg, miniapp_url=MINIAPP_URL)
                await send_message(session, chat_id, t_sh, reply_markup=m_sh, message_thread_id=thread_id)
            return
        if text.startswith("/start") and payload in ("calc", "nutrition"):
            nutrition.CALC_STATE[user_id] = {}
            t_calc, m_calc = nutrition.get_step1_format_ui()
            await send_message(session, chat_id, t_calc, reply_markup=m_calc, message_thread_id=thread_id)
            return
        if text.startswith("/start") and payload.lower() in ("bday", "bday2026", "birthday", "gift"):
            ok_bd, new_bal, bd_status = await grant_bday_bonus_if_eligible(session, user_id)
            sub_bd = await sb_get_subscriber(session, user_id)
            uname_bd = _get_user_display_name(sub_bd, user)
            hi_bd = f"{html.escape(uname_bd)}, с" if uname_bd else "С"
            need_ob = bool(sub_bd and not sub_bd.get("onboarding_done", False))
            kb_bd: List[List[Dict[str, Any]]] = []
            if need_ob:
                kb_bd.append([{"text": "👋 Настроить город и интересы (15 сек)", "callback_data": "pf_claim_ob"}])
            kb_bd.append([
                {"text": "👤 Личный кабинет", "callback_data": "pf_home"},
                {"text": "🚀 Abhaz Band Hub", "web_app": {"url": f"{MINIAPP_URL}/"}},
            ])
            kb_bd.append([{"text": "🏠 Главное меню", "callback_data": "nav_overview"}])
            if ok_bd:
                msg_bd = (
                    f"🎂 <b>Подарок +{_fmt_rub(BDAY_BONUS_AMOUNT)} ₽ зачислен на твой счёт!</b>\n\n"
                    f"{hi_bd}пасибо, что ты с <b>Abhaz Band</b>!\n"
                    f"• 💰 Текущий баланс: <b>{_fmt_rub(new_bal)} ₽</b>\n"
                    f"• ⏳ Срок действия подарка: <b>1 год (365 дней)</b>\n"
                    f"• 🚴 Можно потратить на любые события клуба — от гонок и Social Rides до кэмпов (и на подбор велосипеда в Life Ride Life).\n\n"
                    "<i>Загляни в Личный кабинет или открой мини-апп Abhaz Band Hub ниже 👇</i>"
                )
            elif bd_status == "already_granted":
                msg_bd = (
                    f"🎂 <b>Ты уже забрал праздничные +{_fmt_rub(BDAY_BONUS_AMOUNT)} ₽!</b>\n\n"
                    f"• 💰 Твой текущий баланс: <b>{_fmt_rub(new_bal)} ₽</b>\n"
                    "• ⏳ Бонусы действуют целый год на любые события <b>Abhaz Band</b>."
                )
            else:
                msg_bd = (
                    "⏰ <b>Праздничная акция на 1 888 ₽ уже завершилась.</b>\n\n"
                    f"• 💰 Твой текущий баланс: <b>{_fmt_rub(new_bal)} ₽</b>"
                )
            await send_message(session, chat_id, msg_bd, reply_markup={"inline_keyboard": kb_bd}, message_thread_id=thread_id)
            return
        if text.startswith("/start") and payload in ("kit", "form", "forma", "equip"):
            sub_k = await sb_get_subscriber(session, user_id)
            disc_k = int((sub_k or {}).get("club_discount_pct") or 0)
            saved_m = kit_order.parse_saved_measurements((sub_k or {}).get("body_measurements"))
            kit_order.KIT_ORDER_STATE[user_id] = {
                "ts": time.monotonic(),
                "stage": "select",
                "selected": [],
                "measurements": saved_m,
                "target_steps": [],
                "discount_pct": disc_k,
            }
            t_kit, m_kit = kit_order.get_kit_selection_ui(
                [],
                discount_pct=disc_k,
                existing_measurements=saved_m,
                miniapp_url=MINIAPP_URL,
                bot_username=BOT_USERNAME,
            )
            await send_message(session, chat_id, t_kit, reply_markup=m_kit, message_thread_id=thread_id)
            return
        if text.startswith("/start") and payload.startswith("digest_id_"):
            raw_did = payload[len("digest_id_"):].strip()
            row = await sb_get_digest_by_id(session, int(raw_did)) if raw_did.isdigit() else None
            if row:
                dg_topic = row.get("topic") or "road"
                reg = row.get("region") or "all"
                t_prof = reg if (dg_topic == "tech" and reg in ("road", "gravel")) else None
                pub_dt = _parse_iso_dt(row.get("created_at"))
                sub = await sb_get_subscriber(session, user_id)
                await send_digest_to_user(
                    session,
                    chat_id,
                    dg_topic,
                    row["content"],
                    published_at=pub_dt,
                    user_profiles=_parse_profiles(sub.get("riding_profiles") if sub else None),
                    tech_profile=t_prof,
                    digest_id=int(row["id"]),
                )
            else:
                sub = await sb_get_subscriber(session, user_id)
                t_ui, m_ui = get_digest_settings_ui(sub)
                await send_message(session, chat_id, t_ui, reply_markup=m_ui, message_thread_id=thread_id)
            return
        if text.startswith("/start") and payload.startswith("digest_"):
            dg_topic = payload[len("digest_"):].strip().lower()
            if dg_topic in VALID_TOPIC_KEYS:
                sub = await sb_get_subscriber(session, user_id)
                user_reg = (sub.get("region") if sub else None) or "sochi_abhazia"
                latest = await sb_get_latest_digest(session, dg_topic, region=user_reg)
                if not latest and dg_topic in REGIONAL_TOPICS:
                    latest = await sb_get_latest_digest(session, dg_topic, region=None)
                if latest:
                    reg = latest.get("region") or "all"
                    t_prof = reg if (dg_topic == "tech" and reg in ("road", "gravel")) else None
                    pub_dt = _parse_iso_dt(latest.get("created_at"))
                    await send_digest_to_user(
                        session,
                        chat_id,
                        dg_topic,
                        latest["content"],
                        published_at=pub_dt,
                        user_profiles=_parse_profiles(sub.get("riding_profiles") if sub else None),
                        tech_profile=t_prof,
                        digest_id=int(latest["id"]),
                    )
                else:
                    t_ui, m_ui = get_digest_settings_ui(sub)
                    await send_message(session, chat_id, t_ui, reply_markup=m_ui, message_thread_id=thread_id)
                return
        sub_now = await sb_get_subscriber(session, user_id)
        if text.startswith("/start") and not payload:
            if sub_now and not sub_now.get("onboarding_done", False):
                suggested_n = _get_user_display_name(sub_now, user)
                t_ob, m_ob = get_onboarding_step1_ui(suggested_n)
                PENDING_ONBOARDING_NAME[user_id] = {"ts": time.monotonic(), "chat_id": chat_id}
                await send_message(session, chat_id, t_ob, reply_markup=m_ob, message_thread_id=thread_id)
                return
        show_bday = False
        if is_bday_promo_active() and user_id:
            show_bday = not (user_id in BDAY_CLAIMED_CACHE or await aggregator.sb_has_bonus_code(session, user_id, BDAY_BONUS_CODE))
        text_ui, markup = get_overview_ui(_get_user_display_name(sub_now, user), show_bday_btn=show_bday)
        await send_message(session, chat_id, text_ui, reply_markup=markup, message_thread_id=thread_id)
        return

    if text and not text.startswith("/"):
        ob_state = PENDING_ONBOARDING_NAME.get(user_id)
        if ob_state:
            if (time.monotonic() - float(ob_state.get("ts") or 0)) < ONBOARDING_NAME_TTL_SEC:
                ok_name, clean_n = _is_valid_custom_name(text)
                if not ok_name:
                    sub_tmp = await sb_get_subscriber(session, user_id)
                    sug_n = _get_user_display_name(sub_tmp, user)
                    retry_rows: List[List[Dict[str, Any]]] = []
                    if sug_n:
                        retry_rows.append([{"text": f"✅ Оставить «{sug_n[:28]}»", "callback_data": "ob_name_keep"}])
                    retry_rows.append([{"text": "⏭ Пропустить знакомство", "callback_data": "ob_skip"}])
                    await send_message(
                        session,
                        chat_id,
                        "🙂 Похоже, это не имя. Напиши просто имя (1–2 слова) или выбери кнопку ниже:",
                        reply_markup={"inline_keyboard": retry_rows},
                        message_thread_id=thread_id,
                    )
                    return
                PENDING_ONBOARDING_NAME.pop(user_id, None)
                await sb_ensure_subscriber(session, user)
                await sb_update_subscriber(session, user_id, {"first_name": clean_n})
                t_step2, m_step2 = get_onboarding_step2_region_ui(clean_n)
                await send_message(session, chat_id, t_step2, reply_markup=m_step2, message_thread_id=thread_id)
                return
            PENDING_ONBOARDING_NAME.pop(user_id, None)
        bd_state = PENDING_BUDDY_INPUT.get(user_id)
        if bd_state:
            if (time.monotonic() - float(bd_state.get("ts") or 0)) < BUDDY_INPUT_TTL_SEC:
                b_step = bd_state.get("step")
                if b_step == "city":
                    ok_c, clean_city = _clean_buddy_city(text)
                    if not ok_c:
                        await send_message(
                            session,
                            chat_id,
                            "🙂 Напиши просто название города (например: <i>Тула</i>, <i>Кабардинка</i> или <i>Казань</i>):",
                            reply_markup={"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": f"bd_board:{bd_state.get('region') or 'sochi_abhazia'}"}]]},
                            message_thread_id=thread_id,
                        )
                        return
                    inferred_reg = detect_explicit_region(clean_city.lower()) or bd_state.get("region") or "other"
                    PENDING_BUDDY_INPUT[user_id] = {
                        "ts": time.monotonic(),
                        "region": inferred_reg,
                        "city_note": clean_city,
                        "step": "date",
                    }
                    t_dt, m_dt = build_buddy_date_ui(inferred_reg, city_note=clean_city)
                    await send_message(session, chat_id, t_dt, reply_markup=m_dt, message_thread_id=thread_id)
                    return
                if b_step == "details":
                    clean_det = text.strip()
                    if len(clean_det) < 4:
                        await send_message(
                            session,
                            chat_id,
                            "🙂 Напиши чуть подробнее (хотя бы маршрут/район и примерный темп или время старта) — или нажми отмену:",
                            reply_markup={"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": f"bd_board:{bd_state.get('region') or 'sochi_abhazia'}"}]]},
                            message_thread_id=thread_id,
                        )
                        return
                    PENDING_BUDDY_INPUT.pop(user_id, None)
                    await _finalize_buddy_request(session, chat_id, user, bd_state, clean_det, thread_id=thread_id)
                    return
                # Если пользователь на шаге выбора кнопки (date/disc) написал живой вопрос — сбрасываем ожидание и отдаём консьержу
                PENDING_BUDDY_INPUT.pop(user_id, None)
            else:
                PENDING_BUDDY_INPUT.pop(user_id, None)
        sug_state = PENDING_SHOP_SUGGEST.get(user_id)
        if sug_state:
            if (time.monotonic() - float(sug_state.get("ts") or 0)) < SHOP_SUGGEST_TTL_SEC:
                if sug_state.get("stage") in ("cats", "region", "preview"):
                    pass
                else:
                    if len(text.strip()) < 6:
                        await send_message(
                            session,
                            chat_id,
                            "🙂 Напиши чуть подробнее: название, город, адрес или ссылку (и по желанию координаты с Яндекс Карт).",
                            reply_markup={"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": "sh_sug_cancel"}]]},
                            message_thread_id=thread_id,
                        )
                        return
                    sub_s = await sb_ensure_subscriber(session, user)
                    cats = shops._clean_cat_list(sug_state.get("cats"))
                    if not cats:
                        sug_type_fb = sug_state.get("type") or "friendly"
                        cats = list(shops.SUGGEST_TYPES.get(sug_type_fb, {}).get("cats") or ["friendly"])
                    u_reg = sug_state.get("region") or detect_explicit_region(text.lower()) or (sub_s.get("region") if sub_s else None) or "sochi_abhazia"
                    primary_type = "clubs" if "clubs" in cats else ("service" if "service" in cats else ("friendly" if "friendly" in cats else "shop"))
                    parsed_payload = await shops.enrich_user_suggestion(session, text, primary_type, default_region=u_reg)
                    parsed_payload["region"] = u_reg
                    parsed_payload["in_stock_categories"] = cats
                    parsed_payload["tags"] = [
                        f"{shops.SHOP_CAT_META[k][0]} {shops.SHOP_CAT_META[k][1]}"
                        for k in cats if k in shops.SHOP_CAT_META
                    ][:4]
                    sug_state["ts"] = time.monotonic()
                    sug_state["stage"] = "preview"
                    sug_state["cats"] = cats
                    sug_state["region"] = u_reg
                    sug_state["raw_text"] = text
                    sug_state["payload"] = parsed_payload
                    PENDING_SHOP_SUGGEST[user_id] = sug_state
                    p_txt, p_kb = shops.build_suggest_preview_ui(parsed_payload, bonus_amount=SHOP_SUGGEST_BONUS_AMOUNT)
                    await send_message(session, chat_id, p_txt, reply_markup=p_kb, message_thread_id=thread_id)
                    return
            else:
                PENDING_SHOP_SUGGEST.pop(user_id, None)
        pf_state = PENDING_PROFILE_NAME.get(user_id)
        if pf_state:
            if (time.monotonic() - float(pf_state.get("ts") or 0)) < PROFILE_NAME_TTL_SEC:
                ok_n, clean_n = _is_valid_custom_name(text)
                if not ok_n:
                    await send_message(
                        session,
                        chat_id,
                        "🙂 Напиши просто имя (1–2 слова) или вернись в кабинет:",
                        reply_markup={"inline_keyboard": [[{"text": "⬅️ В кабинет", "callback_data": "pf_home"}]]},
                        message_thread_id=thread_id,
                    )
                    return
                PENDING_PROFILE_NAME.pop(user_id, None)
                await sb_ensure_subscriber(session, user)
                await sb_update_subscriber(session, user_id, {"first_name": clean_n})
                t_pf, m_pf = await build_profile_ui(session, user_id, user)
                await send_message(session, chat_id, f"✅ Имя обновлено!\n\n{t_pf}", reply_markup=m_pf, message_thread_id=thread_id)
                return
            PENDING_PROFILE_NAME.pop(user_id, None)
        k_state = kit_order.KIT_ORDER_STATE.get(user_id)
        if k_state and k_state.get("stage") == "measuring":
            if (time.monotonic() - float(k_state.get("ts") or 0)) < kit_order.KIT_STATE_TTL_SEC:
                target_steps = k_state.get("target_steps") or kit_order.get_required_steps(k_state.get("selected") or [])
                parsed_m, m_err = kit_order.parse_bulk_measurements(text, target_steps)
                if m_err or not parsed_m:
                    await send_message(
                        session,
                        chat_id,
                        f"⚠️ {m_err or 'Не удалось разобрать замеры.'}",
                        reply_markup={
                            "inline_keyboard": [
                                [
                                    {"text": "⬅️ К выбору экипа", "callback_data": "kit_start"},
                                    {"text": "❌ Отмена", "callback_data": "kit_cancel"},
                                ]
                            ]
                        },
                        message_thread_id=thread_id,
                    )
                    return
                k_state["ts"] = time.monotonic()
                k_state.setdefault("measurements", {}).update(parsed_m)
                k_state["stage"] = "confirm"
                t_cf, m_cf = kit_order.get_order_confirm_ui(k_state)
                await send_message(session, chat_id, t_cf, reply_markup=m_cf, message_thread_id=thread_id)
                return
            kit_order.KIT_ORDER_STATE.pop(user_id, None)
        await handle_concierge_query(session, chat_id, user, text, thread_id=thread_id)
        return


async def _safe_handle_callback_query(session: ClientSession, callback_query: dict):
    try:
        await handle_callback_query(session, callback_query)
    except Exception as exc:
        logging.exception(f"handle_callback_query error ({callback_query.get('data')}): {exc}")
        cb_id = callback_query.get("id")
        if cb_id:
            try:
                await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Временная ошибка, попробуй ещё раз."})
            except Exception:
                pass


async def handle_callback_query(session: ClientSession, callback_query: dict):
    cb_id = callback_query["id"]
    data = callback_query.get("data", "")
    msg = callback_query.get("message", {})
    user = callback_query.get("from", {})
    user_id = user.get("id")

    if data.startswith("cap_ok:"):
        await moderation.handle_captcha_callback(
            tg_request, edit_message, session, callback_query, MINIAPP_URL
        )
        return

    if data.startswith("mod_unban:"):
        await moderation.handle_unban_callback(
            tg_request, edit_message, session, callback_query, ADMIN_ID
        )
        return

    if data == "ignore":
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if data == "cal_limit":
        await tg_request(
            session,
            "answerCallbackQuery",
            {
                "callback_query_id": cb_id,
                "text": "В виджете показаны 4 ближайших месяца. Остальные даты — в кнопке «Полный календарь».",
                "show_alert": False,
            },
        )
        return

    if not msg:
        return

    chat_id = msg["chat"]["id"]
    msg_id = msg["message_id"]
    thread_id = msg.get("message_thread_id")
    if user_id:
        PENDING_ONBOARDING_NAME.pop(user_id, None)
        if not data.startswith("bd_"):
            PENDING_BUDDY_INPUT.pop(user_id, None)
        if not data.startswith("pf_"):
            PENDING_PROFILE_NAME.pop(user_id, None)
        if not data.startswith("kit_"):
            kit_order.KIT_ORDER_STATE.pop(user_id, None)

    if data == "sh_sug_start":
        PENDING_SHOP_SUGGEST[user_id] = {"ts": time.monotonic(), "stage": "cats", "cats": [], "region": ""}
        t_sug, m_sug = shops.build_suggest_cats_ui([])
        await edit_message(session, chat_id, msg_id, t_sug, m_sug)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if data.startswith("sh_sug_type:"):
        s_type = data.split(":", 1)[1].strip().lower()
        if s_type not in shops.SUGGEST_TYPES:
            s_type = "friendly"
        cats_init = list(shops.SUGGEST_TYPES[s_type]["cats"])
        sub_s = await sb_get_subscriber(session, user_id)
        def_reg = (sub_s.get("region") if sub_s else None) or "sochi_abhazia"
        PENDING_SHOP_SUGGEST[user_id] = {"ts": time.monotonic(), "stage": "region", "cats": cats_init, "region": def_reg}
        t_reg, m_reg = shops.build_suggest_region_ui(def_reg)
        await edit_message(session, chat_id, msg_id, t_reg, m_reg)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if data.startswith("sh_sug_cat:"):
        c_key = data.split(":", 1)[1].strip().lower()
        st = PENDING_SHOP_SUGGEST.get(user_id) or {"ts": time.monotonic(), "stage": "cats", "cats": [], "region": ""}
        cats = shops._clean_cat_list(st.get("cats"))
        if c_key in shops.VALID_SHOP_CATS:
            if c_key in cats:
                cats.remove(c_key)
            else:
                cats.append(c_key)
        st["ts"] = time.monotonic()
        st["cats"] = cats
        if isinstance(st.get("payload"), dict) and cats:
            st["payload"]["in_stock_categories"] = cats
            st["payload"]["tags"] = [
                f"{shops.SHOP_CAT_META[k][0]} {shops.SHOP_CAT_META[k][1]}"
                for k in cats if k in shops.SHOP_CAT_META
            ][:4]
        PENDING_SHOP_SUGGEST[user_id] = st
        t_sug, m_sug = shops.build_suggest_cats_ui(cats, edit_mode=bool(st.get("edit_from_preview")))
        await edit_message(session, chat_id, msg_id, t_sug, m_sug)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if data == "sh_sug_cats_next":
        st = PENDING_SHOP_SUGGEST.get(user_id) or {}
        cats = shops._clean_cat_list(st.get("cats"))
        if not cats:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Выбери хотя бы один формат", "show_alert": True})
            return
        sub_s = await sb_get_subscriber(session, user_id)
        def_reg = st.get("region") or (sub_s.get("region") if sub_s else None) or "sochi_abhazia"
        st["ts"] = time.monotonic()
        st["stage"] = "region"
        st["cats"] = cats
        st["region"] = def_reg
        PENDING_SHOP_SUGGEST[user_id] = st
        t_reg, m_reg = shops.build_suggest_region_ui(def_reg)
        await edit_message(session, chat_id, msg_id, t_reg, m_reg)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if data == "sh_sug_cats_back":
        st = PENDING_SHOP_SUGGEST.get(user_id) or {"ts": time.monotonic(), "cats": []}
        st["ts"] = time.monotonic()
        st["stage"] = "cats"
        st["edit_from_preview"] = False
        PENDING_SHOP_SUGGEST[user_id] = st
        t_sug, m_sug = shops.build_suggest_cats_ui(st.get("cats") or [])
        await edit_message(session, chat_id, msg_id, t_sug, m_sug)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if data.startswith("sh_sug_reg:"):
        r_key = data.split(":", 1)[1].strip().lower()
        if r_key not in shops.SHOP_REGIONS:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Некорректный регион", "show_alert": True})
            return
        st = PENDING_SHOP_SUGGEST.get(user_id) or {"ts": time.monotonic(), "cats": ["friendly"]}
        st["ts"] = time.monotonic()
        st["region"] = r_key
        if st.get("edit_from_preview") and isinstance(st.get("payload"), dict):
            st["edit_from_preview"] = False
            st["stage"] = "preview"
            st["payload"]["region"] = r_key
            PENDING_SHOP_SUGGEST[user_id] = st
            p_txt, p_kb = shops.build_suggest_preview_ui(st["payload"], bonus_amount=SHOP_SUGGEST_BONUS_AMOUNT)
            await edit_message(session, chat_id, msg_id, p_txt, p_kb)
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Регион обновлён"})
            return
        st["stage"] = "input"
        PENDING_SHOP_SUGGEST[user_id] = st
        t_in, m_in = shops.build_suggest_input_multi_ui(st.get("cats") or [], r_key)
        await edit_message(session, chat_id, msg_id, t_in, m_in)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if data == "sh_sug_reg_back":
        st = PENDING_SHOP_SUGGEST.get(user_id) or {"ts": time.monotonic(), "cats": [], "region": "sochi_abhazia"}
        st["ts"] = time.monotonic()
        st["stage"] = "region"
        st["edit_from_preview"] = False
        PENDING_SHOP_SUGGEST[user_id] = st
        t_reg, m_reg = shops.build_suggest_region_ui(st.get("region") or "sochi_abhazia")
        await edit_message(session, chat_id, msg_id, t_reg, m_reg)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if data == "sh_sug_edit_cats":
        st = PENDING_SHOP_SUGGEST.get(user_id)
        if not st:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Сессия истекла", "show_alert": True})
            return
        st["ts"] = time.monotonic()
        st["stage"] = "cats"
        st["edit_from_preview"] = True
        PENDING_SHOP_SUGGEST[user_id] = st
        t_sug, m_sug = shops.build_suggest_cats_ui(st.get("cats") or [], edit_mode=True)
        await edit_message(session, chat_id, msg_id, t_sug, m_sug)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if data == "sh_sug_edit_reg":
        st = PENDING_SHOP_SUGGEST.get(user_id)
        if not st:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Сессия истекла", "show_alert": True})
            return
        st["ts"] = time.monotonic()
        st["stage"] = "region"
        st["edit_from_preview"] = True
        PENDING_SHOP_SUGGEST[user_id] = st
        t_reg, m_reg = shops.build_suggest_region_ui(st.get("region") or "sochi_abhazia", edit_mode=True)
        await edit_message(session, chat_id, msg_id, t_reg, m_reg)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if data == "sh_sug_edit_text":
        st = PENDING_SHOP_SUGGEST.get(user_id)
        if not st:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Сессия истекла", "show_alert": True})
            return
        st["ts"] = time.monotonic()
        st["stage"] = "input"
        st["edit_from_preview"] = False
        PENDING_SHOP_SUGGEST[user_id] = st
        t_in, m_in = shops.build_suggest_input_multi_ui(st.get("cats") or [], st.get("region") or "sochi_abhazia")
        await edit_message(session, chat_id, msg_id, t_in, m_in)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if data == "sh_sug_preview_back":
        st = PENDING_SHOP_SUGGEST.get(user_id)
        if not st or not isinstance(st.get("payload"), dict):
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Сессия истекла", "show_alert": True})
            return
        cats = shops._clean_cat_list(st.get("cats"))
        if not cats:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Выбери хотя бы один формат", "show_alert": True})
            return
        st["edit_from_preview"] = False
        st["stage"] = "preview"
        PENDING_SHOP_SUGGEST[user_id] = st
        p_txt, p_kb = shops.build_suggest_preview_ui(st["payload"], bonus_amount=SHOP_SUGGEST_BONUS_AMOUNT)
        await edit_message(session, chat_id, msg_id, p_txt, p_kb)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if data == "sh_sug_confirm":
        st = PENDING_SHOP_SUGGEST.pop(user_id, None)
        if not st or not isinstance(st.get("payload"), dict):
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Сессия истекла, начни заново", "show_alert": True})
            return
        parsed_payload = st["payload"]
        raw_txt = st.get("raw_text") or parsed_payload.get("notes") or ""
        u_reg = parsed_payload.get("region") or "sochi_abhazia"
        cats = shops._clean_cat_list(parsed_payload.get("in_stock_categories"))
        saved_row, sb_err = await shops.sb_add_shop(session, parsed_payload)
        if not saved_row:
            await edit_message(session, chat_id, msg_id, f"⚠️ Не удалось отправить заявку ({html.escape(sb_err[:120])}). Попробуй ещё раз чуть позже.")
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
            return
        sid = int(saved_row["id"])
        sub_s = await sb_ensure_subscriber(session, user)
        u_disp = f"@{user['username']}" if user.get("username") else html.escape(_get_user_display_name(sub_s, user) or f"ID {user_id}")
        coords_line = (
            f"• Координаты: <code>{saved_row['lat']}, {saved_row['lon']}</code> ✅"
            if saved_row.get("lat") is not None and saved_row.get("lon") is not None
            else "• Координаты: <i>не указаны</i>"
        )
        cats_lbl = ", ".join(f"{shops.SHOP_CAT_META[k][0]} {shops.SHOP_CAT_META[k][1]}" for k in cats if k in shops.SHOP_CAT_META) or "—"
        adm_rows: List[List[Dict[str, Any]]] = [
            [{"text": f"✅ Опубликовать (+{SHOP_SUGGEST_BONUS_AMOUNT} ₽ автору)", "callback_data": f"sh_sug_ok:{sid}:{user_id}"}],
            [{"text": "📍 Задать координаты", "callback_data": f"adm_sh_geo:{sid}"}],
        ]
        if "clubs" in cats:
            m_ch = re.search(r"(?:https?://t\.me/|@)([a-zA-Z0-9_]{4,64})", raw_txt, flags=re.IGNORECASE)
            if m_ch:
                ch_u = m_ch.group(1).lower()
                adm_rows.append([{"text": f"📡 Добавить @{ch_u} в источники", "callback_data": f"sh_sug_src:{ch_u}:{u_reg}"}])
        adm_rows.append([{"text": "❌ Отклонить и удалить", "callback_data": f"sh_sug_no:{sid}:{user_id}"}])

        adm_msg = (
            f"📍 <b>Новая точка от райдера (на модерации #{sid})</b>\n\n"
            f"• Форматы: <b>{html.escape(cats_lbl)}</b>\n"
            f"• От: {u_disp} (ID: <code>{user_id}</code>)\n"
            f"• Название: <b>{html.escape(saved_row.get('name') or '')}</b>\n"
            f"• Регион / город: <b>{html.escape(u_reg)}</b> / {html.escape(saved_row.get('city') or '—')}\n"
            f"{coords_line}\n"
            f"• Текст:\n<i>{html.escape(raw_txt[:600])}</i>"
        )
        await send_message(session, ADMIN_ID, adm_msg, reply_markup={"inline_keyboard": adm_rows}, message_thread_id=LEADS_TOPIC_ID)
        await edit_message(
            session,
            chat_id,
            msg_id,
            "✅ <b>Спасибо! Точка отправлена на проверку.</b>\n\n"
            f"Как только организатор одобрит её — она появится на карте <b>Abhaz Band Hub</b>, "
            f"а на твой бонусный счёт автоматически прилетит <b>+{SHOP_SUGGEST_BONUS_AMOUNT} ₽</b>!",
            {
                "inline_keyboard": [
                    [{"text": "🗺 Открыть карту точек", "web_app": {"url": f"{MINIAPP_URL}/?tab=shops&region={urllib.parse.quote(u_reg)}"}}],
                    [{"text": "🏠 Главное меню", "callback_data": "nav_overview"}],
                ]
            },
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "✅ Заявка отправлена!"})
        return

    if data == "sh_sug_cancel":
        PENDING_SHOP_SUGGEST.pop(user_id, None)
        sub_s = await sb_get_subscriber(session, user_id)
        u_reg = (sub_s.get("region") if sub_s else None) or "sochi_abhazia"
        t_sh, m_sh = shops.build_shops_menu_ui(u_reg, miniapp_url=MINIAPP_URL)
        await edit_message(session, chat_id, msg_id, t_sh, m_sh)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Отменено"})
        return

    if user_id == ADMIN_ID and data.startswith("sh_sug_ok:"):
        parts = data.split(":")
        sid = int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else 0
        author_uid = int(parts[2]) if len(parts) >= 3 and parts[2].isdigit() else 0
        row = await shops.sb_get_shop(session, sid) if sid else None
        if not row:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Точка не найдена", "show_alert": True})
            return
        ok_act = await shops.sb_set_shop_active(session, sid, True)
        if not ok_act:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Ошибка публикации в Supabase", "show_alert": True})
            return
        bonus_note = ""
        if author_uid:
            ok_b, new_bal, _ = await aggregator.sb_adjust_bonus(
                session,
                author_uid,
                SHOP_SUGGEST_BONUS_AMOUNT,
                note=f"Бонус за добавление точки «{(row.get('name') or '')[:40]}»",
                code=f"shop_sug_{sid}",
                expires_days=180,
            )
            if ok_b:
                bonus_note = f"\n💰 Автору (<code>{author_uid}</code>) начислено <b>+{SHOP_SUGGEST_BONUS_AMOUNT} ₽</b> (баланс: {_fmt_rub(new_bal)} ₽)."
                try:
                    await send_message(
                        session,
                        author_uid,
                        f"🎉 <b>Твоя точка «{html.escape(row.get('name') or '')}» добавлена на карту Abhaz Band!</b>\n\n"
                        f"• 💰 Начислено <b>+{SHOP_SUGGEST_BONUS_AMOUNT} ₽</b> на бонусный счёт (текущий баланс: <b>{_fmt_rub(new_bal)} ₽</b>).\n"
                        "Спасибо за вклад в вело-сообщество! ❤️🤍💚",
                        reply_markup={
                            "inline_keyboard": [
                                [{"text": "🗺 Посмотреть на карте", "web_app": {"url": f"{MINIAPP_URL}/?tab=shops&region={urllib.parse.quote(row.get('region') or 'sochi_abhazia')}"}}],
                                [{"text": "📤 Поделиться точкой с друзьями", "url": shops.build_shop_share_url(row, bot_username=BOT_USERNAME)}],
                                [{"text": "👤 Личный кабинет", "callback_data": "pf_home"}],
                            ]
                        },
                    )
                except Exception:
                    pass
        row["is_active"] = True
        s_txt, s_kb = shops.build_admin_shop_card_ui(row)
        await edit_message(session, chat_id, msg_id, f"✅ <b>Опубликовано на карте!</b>{bonus_note}\n\n{s_txt}", s_kb)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Опубликовано!"})
        return

    if user_id == ADMIN_ID and data.startswith("sh_sug_no:"):
        parts = data.split(":")
        sid = int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else 0
        if sid:
            await shops.sb_delete_shop(session, sid)
        await edit_message(session, chat_id, msg_id, f"❌ <b>Заявка #{sid} отклонена и удалена.</b>")
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Отклонено"})
        return

    if user_id == ADMIN_ID and data.startswith("sh_sug_src:"):
        parts = data.split(":")
        ch_u = parts[1].strip() if len(parts) >= 2 else ""
        reg_u = parts[2].strip() if len(parts) >= 3 else "all"
        ok_src, res_src = await aggregator.sb_add_source(session, ch_u, "local_clubs", reg_u, source_type="channel")
        ans_txt = f"@{ch_u} добавлен в источники!" if ok_src else f"Ошибка: {res_src[:80]}"
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": ans_txt, "show_alert": True})
        return

    if data == "rc_open":
        await sb_ensure_subscriber(session, user)
        t_rc, m_rc = await build_races_list_ui(session, user_id, region_filter="all", disc_filter="all", period_filter="year", page=0)
        await edit_message(session, chat_id, msg_id, t_rc, m_rc)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if data.startswith("rc_list:"):
        parts_rc = data.split(":")
        r_f = parts_rc[1] if len(parts_rc) > 1 else "all"
        d_f = parts_rc[2] if len(parts_rc) > 2 else "all"
        p_f = parts_rc[3] if len(parts_rc) > 3 else "year"
        pg = int(parts_rc[4]) if len(parts_rc) > 4 and parts_rc[4].isdigit() else 0
        t_rc, m_rc = await build_races_list_ui(session, user_id, region_filter=r_f, disc_filter=d_f, period_filter=p_f, page=pg)
        await edit_message(session, chat_id, msg_id, t_rc, m_rc)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if data.startswith("rc_reg:"):
        parts_rc = data.split(":")
        r_f = parts_rc[1] if len(parts_rc) > 1 else "all"
        d_f = parts_rc[2] if len(parts_rc) > 2 else "all"
        p_f = parts_rc[3] if len(parts_rc) > 3 else "year"
        sub_rc = await sb_ensure_subscriber(session, user)
        u_reg = (sub_rc.get("region") if sub_rc else None) or "sochi_abhazia"
        t_rg, m_rg = build_races_region_ui(u_reg, r_f, d_f, p_f)
        await edit_message(session, chat_id, msg_id, t_rg, m_rg)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if data.startswith("rc_view:"):
        parts_rc = data.split(":")
        r_key = parts_rc[1] if len(parts_rc) > 1 else ""
        b_reg = parts_rc[2] if len(parts_rc) > 2 else "all"
        b_disc = parts_rc[3] if len(parts_rc) > 3 else "all"
        b_per = parts_rc[4] if len(parts_rc) > 4 else "year"
        b_pg = int(parts_rc[5]) if len(parts_rc) > 5 and parts_rc[5].isdigit() else 0
        t_c, m_c = await build_race_card_ui(session, r_key, b_reg, b_disc, b_per, b_pg, is_admin=(user_id == ADMIN_ID))
        await edit_message(session, chat_id, msg_id, t_c, m_c)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if data.startswith("rc_hide:") and user_id == ADMIN_ID:
        parts_rc = data.split(":")
        r_key = parts_rc[1] if len(parts_rc) > 1 else ""
        b_reg = parts_rc[2] if len(parts_rc) > 2 else "all"
        b_disc = parts_rc[3] if len(parts_rc) > 3 else "all"
        b_per = parts_rc[4] if len(parts_rc) > 4 else "year"
        b_pg = int(parts_rc[5]) if len(parts_rc) > 5 and parts_rc[5].isdigit() else 0
        hidden_ok = False
        if r_key.startswith("ev_") and r_key[3:].isdigit() and SUPABASE_URL and SUPABASE_SERVICE_KEY:
            eid = int(r_key[3:])
            try:
                async with session.patch(
                    f"{SUPABASE_URL}/rest/v1/events_index?id=eq.{eid}",
                    headers=_sb_headers(),
                    json={"discipline": "hidden"},
                    timeout=15,
                ) as resp_h:
                    hidden_ok = resp_h.status in (200, 204)
            except Exception as exc_h:
                logging.warning(f"rc_hide error ({eid}): {exc_h}")
        t_rc, m_rc = await build_races_list_ui(session, user_id, region_filter=b_reg, disc_filter=b_disc, period_filter=b_per, page=b_pg)
        await edit_message(session, chat_id, msg_id, t_rc, m_rc)
        await tg_request(
            session,
            "answerCallbackQuery",
            {"callback_query_id": cb_id, "text": "🙈 Событие скрыто из гонок" if hidden_ok else "⚠️ Не удалось скрыть событие"},
        )
        return

    if data.startswith("rc_rem:"):
        parts_rc = data.split(":")
        r_key = parts_rc[1] if len(parts_rc) > 1 else ""
        days_before = int(parts_rc[2]) if len(parts_rc) > 2 and parts_rc[2].isdigit() else 7
        ev_title = ""
        ev_iso = ""
        ev_reg = "sochi_abhazia"
        if r_key.startswith("ab_"):
            dk = r_key[3:]
            r_obj = RIDES_DATA.get(dk)
            if r_obj:
                ev_title = r_obj.get("title") or "Событие Abhaz Band"
                ev_iso = dk
        elif r_key.startswith("ev_") and r_key[3:].isdigit():
            ev_obj = await aggregator.sb_get_event_by_id(session, int(r_key[3:]))
            if ev_obj:
                ev_title = ev_obj.get("title") or "Гонка"
                ev_iso = str(ev_obj.get("event_date") or "")
                ev_reg = (ev_obj.get("region") or "other").strip().lower()
        if not ev_title or not re.match(r"^\d{4}-\d{2}-\d{2}$", ev_iso):
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "⚠️ Не удалось определить дату старта.", "show_alert": True})
            return
        d_start = datetime.date.fromisoformat(ev_iso)
        rem_d = d_start - datetime.timedelta(days=days_before)
        rem_dt_msk = datetime.datetime(rem_d.year, rem_d.month, rem_d.day, 19, 0, tzinfo=MSK_TZ)
        if rem_dt_msk <= datetime.datetime.now(MSK_TZ):
            rem_dt_msk = datetime.datetime.now(MSK_TZ) + datetime.timedelta(hours=1)
        c_key = REGION_TO_DEFAULT_WEATHER_CITY.get(ev_reg, "gagra")
        saved_r, r_err = await aggregator.sb_add_user_reminder(
            session=session,
            user_id=user_id,
            chat_id=chat_id,
            title=f"{ev_title} (старт {ev_iso})",
            remind_at_iso=rem_dt_msk.astimezone(datetime.timezone.utc).isoformat(),
            kind="ride",
            city_key=c_key,
            ride_date=ev_iso,
        )
        if saved_r:
            await tg_request(
                session,
                "answerCallbackQuery",
                {"callback_query_id": cb_id, "text": f"🔔 Напомню {_format_msk_reminder_dt(rem_dt_msk)}!", "show_alert": True},
            )
        else:
            await tg_request(
                session,
                "answerCallbackQuery",
                {"callback_query_id": cb_id, "text": f"⚠️ Ошибка: {r_err[:80]}", "show_alert": True},
            )
        return

    if data == "sh_menu":
        sub_sh = await sb_ensure_subscriber(session, user)
        u_reg = (sub_sh.get("region") if sub_sh else None) or "sochi_abhazia"
        t_sh, m_sh = shops.build_shops_menu_ui(u_reg, miniapp_url=MINIAPP_URL)
        await edit_message(session, chat_id, msg_id, t_sh, m_sh)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if data.startswith("sh_ask:"):
        cat_k = data.split(":", 1)[1].strip().lower()
        sub_sh = await sb_ensure_subscriber(session, user)
        u_reg = (sub_sh.get("region") if sub_sh else None) or "sochi_abhazia"
        sh_list = await shops.sb_list_shops(session, active_only=True, limit=100)
        t_ask, m_ask, h_pair = shops.build_shop_narrow_prompt_ui(sh_list, cat_k, u_reg)
        if user_id and h_pair:
            append_concierge_history(int(user_id), h_pair[0], h_pair[1])
        await edit_message(session, chat_id, msg_id, t_ask, m_ask)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if data.startswith("sh_cat:"):
        parts = data.split(":")
        cat_k = parts[1].strip().lower() if len(parts) >= 2 else "wheels"
        mode_k = parts[2].strip().lower() if len(parts) >= 3 else "all"
        sub_sh = await sb_ensure_subscriber(session, user)
        u_reg = (sub_sh.get("region") if sub_sh else None) or "sochi_abhazia"
        sh_list = await shops.sb_list_shops(session, active_only=True, limit=100)
        t_sh, m_sh = shops.build_shops_results_ui(sh_list, cat_k, u_reg, mode=mode_k, miniapp_url=MINIAPP_URL)
        dlg_meta = shops.SHOP_DIALOG_PROMPTS.get(cat_k)
        if user_id and dlg_meta:
            reg_lbl = shops.SHOP_REGIONS.get(u_reg, u_reg)
            append_concierge_history(
                int(user_id),
                f"{dlg_meta['history_user']} (регион: {reg_lbl})",
                f"Показал список магазинов по {dlg_meta['dative']} в регионе {reg_lbl}. Жду уточнений, если нужно сузить выбор.",
            )
        await edit_message(session, chat_id, msg_id, t_sh, m_sh)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if data.startswith("sh_view:"):
        parts = data.split(":")
        sid_s = parts[1].strip() if len(parts) >= 2 else ""
        back_cat = parts[2].strip().lower() if len(parts) >= 3 else "wheels"
        back_mode = parts[3].strip().lower() if len(parts) >= 4 else "all"
        row = await shops.sb_get_shop(session, int(sid_s)) if sid_s.isdigit() else None
        if not row:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Точка не найдена", "show_alert": True})
            return
        t_det, m_det = shops.build_shop_detail_ui(
            row,
            back_category=back_cat,
            back_mode=back_mode,
            bot_username=BOT_USERNAME,
            miniapp_url=MINIAPP_URL,
        )
        await edit_message(session, chat_id, msg_id, t_det, m_det)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if data == "cl_usr_list":
        pub_entries = await changelog.sb_list_changelogs(session, status="published", limit=8)
        u_txt, u_kb = changelog.build_user_changelog_ui(pub_entries, miniapp_url=MINIAPP_URL, bot_username=BOT_USERNAME)
        await edit_message(session, chat_id, msg_id, u_txt, u_kb)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if data.startswith("cl_usr_view:"):
        eid_s = data.split(":", 1)[1].strip()
        row_cl = await changelog.sb_get_changelog(session, int(eid_s)) if eid_s.isdigit() else None
        if not row_cl:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Выпуск не найден", "show_alert": True})
            return
        u_txt, u_kb = changelog.build_user_changelog_detail_ui(row_cl, miniapp_url=MINIAPP_URL, bot_username=BOT_USERNAME)
        await edit_message(session, chat_id, msg_id, u_txt, u_kb)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if user_id == ADMIN_ID and data == "cl_home":
        PENDING_INPUT.pop(user_id, None)
        all_entries = await changelog.sb_list_changelogs(session, limit=15)
        cl_txt, cl_kb = changelog.build_admin_changelog_home_ui(all_entries)
        await edit_message(session, chat_id, msg_id, cl_txt, cl_kb)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if user_id == ADMIN_ID and data == "cl_cancel":
        PENDING_INPUT.pop(user_id, None)
        all_entries = await changelog.sb_list_changelogs(session, limit=15)
        cl_txt, cl_kb = changelog.build_admin_changelog_home_ui(all_entries)
        await edit_message(session, chat_id, msg_id, cl_txt, cl_kb)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Отменено"})
        return

    if user_id == ADMIN_ID and data == "cl_new":
        PENDING_INPUT[user_id] = {"mode": "cl_new"}
        await edit_message(
            session,
            chat_id,
            msg_id,
            "🆕 <b>Новый пост об обновлениях</b>\n\n"
            "Напиши 2–4 пункта своими словами — что нового появилось или улучшилось в боте и мини-аппе.\n\n"
            "<i>Пример:\n"
            "- Добавили карту точек с маршрутами в Яндекс Картах\n"
            "- Теперь можно предложить свою мастерскую или кафе и получить +100 ₽\n"
            "- Кнопка «Поделиться местом» сразу открывает карточку в мини-аппе</i>",
            {"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": "cl_cancel"}]]},
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if user_id == ADMIN_ID and data.startswith("cl_view:"):
        eid_s = data.split(":", 1)[1].strip()
        row_cl = await changelog.sb_get_changelog(session, int(eid_s)) if eid_s.isdigit() else None
        if not row_cl:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Выпуск не найден", "show_alert": True})
            return
        active_cnt = len(await sb_get_all_active_subscribers(session))
        cl_txt, cl_kb = changelog.build_admin_changelog_card_ui(row_cl, active_users_count=active_cnt, miniapp_url=MINIAPP_URL)
        await edit_message(session, chat_id, msg_id, cl_txt, cl_kb)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if user_id == ADMIN_ID and data.startswith("cl_test:"):
        eid_s = data.split(":", 1)[1].strip()
        row_cl = await changelog.sb_get_changelog(session, int(eid_s)) if eid_s.isdigit() else None
        if not row_cl:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Выпуск не найден", "show_alert": True})
            return
        post_kb = changelog.build_post_keyboard(row_cl.get("cta_type") or "hub", MINIAPP_URL, BOT_USERNAME)
        await send_message(session, ADMIN_ID, row_cl.get("formatted_text") or "", reply_markup=post_kb)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "🧪 Тестовый пост отправлен!"})
        return

    if user_id == ADMIN_ID and data.startswith("cl_copy:"):
        eid_s = data.split(":", 1)[1].strip()
        row_cl = await changelog.sb_get_changelog(session, int(eid_s)) if eid_s.isdigit() else None
        if not row_cl:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Выпуск не найден", "show_alert": True})
            return
        clean_txt = row_cl.get("formatted_text") or ""
        await send_message(
            session,
            chat_id,
            f"📋 <b>Чистый текст для канала / чата:</b>\n\n{clean_txt}\n\n"
            f"👉 <b>Запустить Abhaz Band Hub:</b> https://t.me/{BOT_USERNAME}",
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Отправлено ниже для копирования"})
        return

    if user_id == ADMIN_ID and data.startswith("cl_rewrite:"):
        eid_s = data.split(":", 1)[1].strip()
        if not eid_s.isdigit():
            return
        eid = int(eid_s)
        PENDING_INPUT[user_id] = {"mode": "cl_rewrite", "entry_id": eid}
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"✏️ <b>Переписать выпуск #{eid}</b>\n\n"
            "Напиши, что поправить — например: <i>«короче»</i>, <i>«больше акцента на бонус +100 ₽»</i> или <i>«добавь пункт про вело-погоду»</i>:",
            {"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": f"cl_view:{eid}"}]]},
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if user_id == ADMIN_ID and data.startswith("cl_mark_pub:"):
        eid_s = data.split(":", 1)[1].strip()
        if not eid_s.isdigit():
            return
        eid = int(eid_s)
        upd_cl, _ = await changelog.sb_update_changelog(session, eid, {"status": "published"})
        if upd_cl:
            active_cnt = len(await sb_get_all_active_subscribers(session))
            cl_txt, cl_kb = changelog.build_admin_changelog_card_ui(upd_cl, active_users_count=active_cnt, miniapp_url=MINIAPP_URL)
            await edit_message(session, chat_id, msg_id, cl_txt, cl_kb)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "✅ Добавлено в «✨ Что нового»", "show_alert": True})
        return

    if user_id == ADMIN_ID and data.startswith("cl_pub_ask:"):
        eid_s = data.split(":", 1)[1].strip()
        if not eid_s.isdigit():
            return
        eid = int(eid_s)
        active_cnt = len(await sb_get_all_active_subscribers(session))
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"📣 <b>Отправить выпуск #{eid} всем активным подписчикам ({active_cnt} чел.)?</b>\n\n"
            "Он также автоматически сохранится в разделе <b>«✨ Что нового»</b>.",
            {
                "inline_keyboard": [
                    [{"text": f"🚀 Да, разослать ({active_cnt} чел.)", "callback_data": f"cl_pub_go:{eid}"}],
                    [{"text": "❌ Отмена", "callback_data": f"cl_view:{eid}"}],
                ]
            },
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if user_id == ADMIN_ID and data.startswith("cl_pub_go:"):
        eid_s = data.split(":", 1)[1].strip()
        row_cl = await changelog.sb_get_changelog(session, int(eid_s)) if eid_s.isdigit() else None
        if not row_cl:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Выпуск не найден", "show_alert": True})
            return
        eid = int(row_cl["id"])
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "🚀 Запускаю рассылку…"})
        await edit_message(session, chat_id, msg_id, f"⏳ Рассылаю выпуск #{eid} всем подписчикам…")
        post_text = row_cl.get("formatted_text") or ""
        post_kb = changelog.build_post_keyboard(row_cl.get("cta_type") or "hub", MINIAPP_URL, BOT_USERNAME)
        users = await sb_get_all_active_subscribers(session)
        sent = 0
        blocked = 0
        for u in users:
            uid_t = int(u["user_id"])
            res_s = await send_message(session, uid_t, post_text, reply_markup=post_kb)
            if res_s.get("ok"):
                sent += 1
            elif res_s.get("error_code") == 403 or "chat not found" in str(res_s.get("description") or "").lower():
                await sb_update_subscriber(session, uid_t, {"is_blocked": True})
                blocked += 1
            await asyncio.sleep(0.05)
        upd_cl, _ = await changelog.sb_update_changelog(
            session, eid, {"status": "published", "sent_count": int(row_cl.get("sent_count") or 0) + sent}
        )
        await send_message(
            session,
            chat_id,
            f"✅ <b>Выпуск #{eid} опубликован!</b>\n"
            f"• Доставлено: <b>{sent}</b>\n"
            f"• Заблокировали бота: <b>{blocked}</b>\n"
            "• Раздел «✨ Что нового» обновлён.",
            reply_markup={"inline_keyboard": [[{"text": f"👁 Открыть выпуск #{eid}", "callback_data": f"cl_view:{eid}"}], [{"text": "🆕 Все обновления", "callback_data": "cl_home"}]]},
        )
        return

    if user_id == ADMIN_ID and data.startswith("cl_del:"):
        eid_s = data.split(":", 1)[1].strip()
        if eid_s.isdigit():
            await changelog.sb_delete_changelog(session, int(eid_s))
        all_entries = await changelog.sb_list_changelogs(session, limit=15)
        cl_txt, cl_kb = changelog.build_admin_changelog_home_ui(all_entries)
        await edit_message(session, chat_id, msg_id, cl_txt, cl_kb)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "🗑 Удалено"})
        return

    if user_id == ADMIN_ID and data == "adm_sh_list":
        PENDING_INPUT.pop(user_id, None)
        sh_list = await shops.sb_list_shops(session, active_only=False, limit=50)
        t_sh, m_sh = shops.build_admin_shops_ui(sh_list, bot_username=BOT_USERNAME)
        await edit_message(session, chat_id, msg_id, t_sh, m_sh)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if user_id == ADMIN_ID and data == "adm_sh_add":
        PENDING_INPUT[user_id] = {"mode": "adm_sh_add"}
        await edit_message(
            session,
            chat_id,
            msg_id,
            "➕ <b>Добавление магазина в каталог</b>\n\n"
            f"{shops.SHOP_CATEGORIES_CHEATSHEET}\n\n"
            "Скопируй и заполни шаблон ниже:\n\n"
            f"<pre>{html.escape(shops.ADMIN_SHOP_TEMPLATE)}</pre>",
            {"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": "adm_sh_list"}]]},
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if user_id == ADMIN_ID and data.startswith("adm_sh_edit:"):
        sid_s = data.split(":", 1)[1].strip()
        row = await shops.sb_get_shop(session, int(sid_s)) if sid_s.isdigit() else None
        if not row:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Карточка не найдена", "show_alert": True})
            return
        sid = int(row["id"])
        PENDING_INPUT[user_id] = {"mode": "adm_sh_edit", "shop_id": sid}
        tpl = shops.format_shop_as_edit_template(row)
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"✏️ <b>Редактирование карточки #{sid}</b>\n\n"
            "Скопируй шаблон ниже, поправь нужные строки и отправь обратно одним сообщением:\n\n"
            f"<pre>{html.escape(tpl)}</pre>",
            {"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": f"adm_sh_view:{sid}"}]]},
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if user_id == ADMIN_ID and data.startswith("adm_sh_reg:"):
        sid_s = data.split(":", 1)[1].strip()
        row = await shops.sb_get_shop(session, int(sid_s)) if sid_s.isdigit() else None
        if not row:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Карточка не найдена", "show_alert": True})
            return
        r_txt, r_kb = shops.build_admin_shop_region_ui(row)
        await edit_message(session, chat_id, msg_id, r_txt, r_kb)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if user_id == ADMIN_ID and data.startswith("adm_sh_reg_set:"):
        parts = data.split(":")
        sid_s, reg_key = (parts[1], parts[2]) if len(parts) >= 3 else ("", "")
        if not sid_s.isdigit() or reg_key not in shops.SHOP_REGIONS:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Некорректный регион", "show_alert": True})
            return
        updated, err = await shops.sb_update_shop_fields(session, int(sid_s), {"region": reg_key})
        if not updated:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": f"Ошибка: {err[:60]}", "show_alert": True})
            return
        r_txt, r_kb = shops.build_admin_shop_region_ui(updated)
        await edit_message(session, chat_id, msg_id, r_txt, r_kb)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": f"Регион: {shops.SHOP_REGIONS[reg_key]}"})
        return

    if user_id == ADMIN_ID and data.startswith("adm_sh_cats:"):
        sid_s = data.split(":", 1)[1].strip()
        row = await shops.sb_get_shop(session, int(sid_s)) if sid_s.isdigit() else None
        if not row:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Карточка не найдена", "show_alert": True})
            return
        c_txt, c_kb = shops.build_admin_shop_cats_ui(row)
        await edit_message(session, chat_id, msg_id, c_txt, c_kb)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if user_id == ADMIN_ID and data.startswith("adm_sh_cat_tog:"):
        parts = data.split(":")
        sid_s, cat_key = (parts[1], parts[2]) if len(parts) >= 3 else ("", "")
        if not sid_s.isdigit() or cat_key not in shops.VALID_SHOP_CATS:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Некорректная категория", "show_alert": True})
            return
        row = await shops.sb_get_shop(session, int(sid_s))
        if not row:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Карточка не найдена", "show_alert": True})
            return
        cur_cats = shops._clean_cat_list(row.get("in_stock_categories"))
        if cat_key in cur_cats:
            if len(cur_cats) <= 1:
                await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Должен остаться хотя бы один формат", "show_alert": True})
                return
            cur_cats.remove(cat_key)
        else:
            cur_cats.append(cat_key)
        updated, err = await shops.sb_update_shop_fields(session, int(sid_s), {"in_stock_categories": cur_cats})
        if not updated:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": f"Ошибка: {err[:60]}", "show_alert": True})
            return
        c_txt, c_kb = shops.build_admin_shop_cats_ui(updated)
        await edit_message(session, chat_id, msg_id, c_txt, c_kb)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Форматы обновлены"})
        return

    if user_id == ADMIN_ID and data.startswith("adm_sh_view:"):
        sid_s = data.split(":", 1)[1].strip()
        row = await shops.sb_get_shop(session, int(sid_s)) if sid_s.isdigit() else None
        if not row:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Магазин не найден", "show_alert": True})
            return
        t_sh, m_sh = shops.build_admin_shop_card_ui(row)
        await edit_message(session, chat_id, msg_id, t_sh, m_sh)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if user_id == ADMIN_ID and data.startswith("adm_sh_part:"):
        parts = data.split(":")
        if len(parts) >= 3 and parts[1].isdigit():
            sid = int(parts[1])
            new_p = parts[2] == "1"
            await shops.sb_toggle_shop_partner(session, sid, new_p)
            row = await shops.sb_get_shop(session, sid)
            if row:
                t_sh, m_sh = shops.build_admin_shop_card_ui(row)
                await edit_message(session, chat_id, msg_id, t_sh, m_sh)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "✅ Статус партнёра обновлён"})
        return

    if user_id == ADMIN_ID and data.startswith("adm_sh_disc:"):
        sid_s = data.split(":", 1)[1].strip()
        if not sid_s.isdigit():
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
            return
        sid = int(sid_s)
        PENDING_INPUT[user_id] = {"mode": "adm_sh_disc", "shop_id": sid}
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"🎁 <b>Скидка клуба Abhaz Band для магазина #{sid}</b>\n\n"
            "Пришли следующим сообщением текст скидки (например: <code>5%</code> или <code>5% на компоненты и ТО</code>).\n"
            "<i>Чтобы убрать скидку — отправь <code>-</code>.</i>",
            {"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": f"adm_sh_view:{sid}"}]]},
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if user_id == ADMIN_ID and data.startswith("adm_sh_geo:"):
        sid_s = data.split(":", 1)[1].strip()
        if not sid_s.isdigit():
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
            return
        sid = int(sid_s)
        PENDING_INPUT[user_id] = {"mode": "adm_sh_geo", "shop_id": sid}
        await edit_message(
            session,
            chat_id,
            msg_id,
            "📍 <b>Задать координаты точки (для карты в мини-аппе)</b>\n\n"
            "Скопируй координаты из Яндекс Карт и отправь следующим сообщением, например:\n"
            "<code>43.5855, 39.7231</code>\n\n"
            "<i>Чтобы очистить координаты, отправь <code>-</code>.</i>",
            {"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": f"adm_sh_view:{sid}"}]]},
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return

    if user_id == ADMIN_ID and data.startswith("adm_sh_del:"):
        sid_s = data.split(":", 1)[1].strip()
        if sid_s.isdigit():
            await shops.sb_delete_shop(session, int(sid_s))
        sh_list = await shops.sb_list_shops(session, active_only=False, limit=50)
        t_sh, m_sh = shops.build_admin_shops_ui(sh_list)
        await edit_message(session, chat_id, msg_id, t_sh, m_sh)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "🗑 Магазин удалён"})
        return

    if data == "nav_overview":
        is_private_cb = (msg.get("chat", {}).get("type") == "private")
        uname_ov = None
        show_bday_ov = False
        if is_private_cb and user_id:
            sub_ov = await sb_get_subscriber(session, user_id)
            uname_ov = _get_user_display_name(sub_ov, user)
            if is_bday_promo_active():
                show_bday_ov = not (user_id in BDAY_CLAIMED_CACHE or await aggregator.sb_has_bonus_code(session, user_id, BDAY_BONUS_CODE))
        t, m = get_overview_ui(uname_ov, show_bday_btn=show_bday_ov)
        res_ov = await edit_message(session, chat_id, msg_id, t, m)
        if not res_ov.get("ok") and "message is not modified" not in str(res_ov.get("description") or "").lower():
            await send_message(session, chat_id, t, reply_markup=m, message_thread_id=thread_id)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data == "claim_bday_1888":
        await sb_ensure_subscriber(session, user)
        ok_bd, new_bal, bd_status = await grant_bday_bonus_if_eligible(session, user_id)
        kb_bd = {
            "inline_keyboard": [
                [
                    {"text": "👤 Личный кабинет", "callback_data": "pf_home"},
                    {"text": "🚀 Abhaz Band Hub", "web_app": {"url": f"{MINIAPP_URL}/"}},
                ],
                [{"text": "🏠 Главное меню", "callback_data": "nav_overview"}],
            ]
        }
        if ok_bd:
            await edit_message(
                session,
                chat_id,
                msg_id,
                f"🎂 <b>Подарок +{_fmt_rub(BDAY_BONUS_AMOUNT)} ₽ зачислен на твой счёт!</b>\n\n"
                f"• 💰 Текущий баланс: <b>{_fmt_rub(new_bal)} ₽</b>\n"
                f"• ⏳ Срок действия подарка: <b>1 год (365 дней)</b>\n"
                "• 🚴 Можно потратить на любые события <b>Abhaz Band</b> — от гонок до кэмпов (и на подбор в Life Ride Life).",
                kb_bd,
            )
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": f"🎂 +{_fmt_rub(BDAY_BONUS_AMOUNT)} ₽ начислены!"})
        elif bd_status == "already_granted":
            await edit_message(
                session,
                chat_id,
                msg_id,
                f"🎂 <b>Ты уже забрал праздничные +{_fmt_rub(BDAY_BONUS_AMOUNT)} ₽!</b>\n\n"
                f"• 💰 Твой текущий баланс: <b>{_fmt_rub(new_bal)} ₽</b>",
                kb_bd,
            )
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Подарок уже на твоём счёте!"})
        else:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Акция уже завершилась.", "show_alert": True})
        return
    elif user_id == ADMIN_ID and data == "gw_adm_home":
        g_txt, g_kb = await build_admin_giveaways_ui(session)
        await edit_message(session, chat_id, msg_id, g_txt, g_kb)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data.startswith("gw_adm_view:"):
        gid = data.split(":", 1)[1].strip()
        g_txt, g_kb = await build_admin_giveaway_card_ui(session, gid)
        await edit_message(session, chat_id, msg_id, g_txt, g_kb)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data.startswith("gw_adm_url:"):
        gid = data.split(":", 1)[1].strip()
        PENDING_INPUT[user_id] = {"mode": "gw_set_url", "gid": gid}
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"🔗 <b>Ссылка на пост для «{html.escape((GIVEAWAYS_CONFIG.get(gid) or {}).get('short', gid))}»</b>\n\n"
            "Пришли следующим сообщением ссылку на пост в канале (например, <code>https://t.me/AbhazBandNews/123</code>) "
            "или отправь <code>-</code>, чтобы убрать ссылку:",
            {"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": f"gw_adm_view:{gid}"}]]},
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data.startswith("gw_adm_draw:"):
        gid = data.split(":", 1)[1].strip()
        ok_dr, dr_text = await execute_giveaway_draw(session, gid)
        if not ok_dr:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": dr_text[:180], "show_alert": True})
            return
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "🎉 Победители выбраны!"})
        g_txt, g_kb = await build_admin_giveaway_card_ui(session, gid)
        await edit_message(session, chat_id, msg_id, g_txt, g_kb)
        await send_message(session, chat_id, dr_text, message_thread_id=thread_id)
        return
    elif data == "nav_invite":
        t, m = get_invite_friend_ui()
        await edit_message(session, chat_id, msg_id, t, m)
    elif data == "ai_menu":
        await sb_ensure_subscriber(session, user)
        sub = await sb_get_subscriber(session, user_id)
        t_ai, m_ai = get_concierge_menu_ui(sub)
        await edit_message(session, chat_id, msg_id, t_ai, m_ai)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data.startswith("ai_q:"):
        q_key = data.split(":", 1)[1].strip()
        await sb_ensure_subscriber(session, user)
        if q_key == "weather":
            sub = await sb_get_subscriber(session, user_id)
            user_reg = (sub.get("region") if sub else None) or "sochi_abhazia"
            city_key = REGION_TO_DEFAULT_WEATHER_CITY.get(user_reg, "gagra")
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Загружаю прогноз…"})
            wx_text, _ = await fetch_cycling_weather(session, city_key)
            if wx_text:
                await edit_message(session, chat_id, msg_id, wx_text, build_weather_keyboard(city_key))
            else:
                await edit_message(
                    session,
                    chat_id,
                    msg_id,
                    "⚠️ Не удалось загрузить прогноз погоды — попробуй чуть позже.",
                    build_weather_keyboard(city_key),
                )
            return
        if q_key == "nutrition":
            nutrition.CALC_STATE[user_id] = {}
            t_ui, m_ui = nutrition.get_step1_format_ui()
            await edit_message(session, chat_id, msg_id, t_ui, m_ui)
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
            return
        if q_key == "camps":
            if not CAMPS_DATA:
                await load_remote_data()
            t_ui, m_ui = get_camps_ui(0)
            await edit_message(session, chat_id, msg_id, t_ui, m_ui)
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
            return
        quick_map = {
            "weekend_road": "Какие выезды по шоссе планируются на эти выходные в моём регионе?",
            "online": "Покажи ближайшие онлайн-заезды и гонки на велостанках.",
        }
        q_txt = quick_map.get(q_key)
        if q_txt:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Ищу ответ…"})
            await handle_concierge_query(session, chat_id, user, q_txt, thread_id=thread_id)
            return
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data.startswith("ai_wx:"):
        city_key = data.split(":", 1)[1].strip().lower()
        if city_key not in WEATHER_LOCATIONS:
            city_key = "gagra"
        wx_text, wx_err = await fetch_cycling_weather(session, city_key)
        if wx_text:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": f"Прогноз: {WEATHER_LOCATIONS[city_key]['short']}"})
            await edit_message(session, chat_id, msg_id, wx_text, build_weather_keyboard(city_key))
        else:
            logging.warning(f"ai_wx callback failed ({city_key}): {wx_err}")
            await tg_request(
                session,
                "answerCallbackQuery",
                {"callback_query_id": cb_id, "text": "Погодный сервис временно не отвечает, попробуй через пару секунд.", "show_alert": True},
            )
            await edit_message(
                session,
                chat_id,
                msg_id,
                f"⚠️ <b>Не удалось загрузить прогноз ({html.escape(WEATHER_LOCATIONS[city_key]['title'])})</b> — серверы погоды временно не отвечают.\n\n"
                "Нажми на нужный город ниже, чтобы повторить:",
                build_weather_keyboard(city_key),
            )
        return
    elif data == "kit_start":
        sub_k = await sb_ensure_subscriber(session, user)
        disc_k = int((sub_k or {}).get("club_discount_pct") or 0)
        saved_m = kit_order.parse_saved_measurements((sub_k or {}).get("body_measurements"))
        prev_st = kit_order.KIT_ORDER_STATE.get(user_id) or {}
        prev_sel = list(prev_st.get("selected") or [])
        merged_m = dict(saved_m)
        merged_m.update(prev_st.get("measurements") or {})
        kit_order.KIT_ORDER_STATE[user_id] = {
            "ts": time.monotonic(),
            "stage": "select",
            "selected": prev_sel,
            "measurements": merged_m,
            "target_steps": [],
            "discount_pct": disc_k,
        }
        t_k, m_k = kit_order.get_kit_selection_ui(
            prev_sel,
            discount_pct=disc_k,
            existing_measurements=merged_m,
            miniapp_url=MINIAPP_URL,
        )
        await edit_message(session, chat_id, msg_id, t_k, m_k)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data.startswith("kit_tog:"):
        item_key = data.split(":", 1)[1].strip()
        sub_k = await sb_ensure_subscriber(session, user)
        disc_k = int((sub_k or {}).get("club_discount_pct") or 0)
        saved_m = kit_order.parse_saved_measurements((sub_k or {}).get("body_measurements"))
        st_k = kit_order.KIT_ORDER_STATE.get(user_id) or {
            "ts": time.monotonic(),
            "stage": "select",
            "selected": [],
            "measurements": saved_m,
            "target_steps": [],
            "discount_pct": disc_k,
        }
        sel = list(st_k.get("selected") or [])
        if item_key in sel:
            sel = [x for x in sel if x != item_key]
        elif item_key in kit_order.KIT_ITEMS_BY_KEY:
            sel.append(item_key)
        st_k["selected"] = sel
        st_k["stage"] = "select"
        st_k["ts"] = time.monotonic()
        st_k["discount_pct"] = disc_k
        kit_order.KIT_ORDER_STATE[user_id] = st_k
        t_k, m_k = kit_order.get_kit_selection_ui(
            sel,
            discount_pct=disc_k,
            existing_measurements=st_k.get("measurements") or {},
            miniapp_url=MINIAPP_URL,
        )
        await edit_message(session, chat_id, msg_id, t_k, m_k)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data == "kit_to_confirm":
        st_k = kit_order.KIT_ORDER_STATE.get(user_id)
        if not st_k or not st_k.get("selected"):
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Сначала выбери хотя бы одну позицию.", "show_alert": True})
            return
        req_steps = kit_order.get_required_steps(st_k["selected"])
        meas = st_k.get("measurements") or {}
        if any(s not in meas for s in req_steps):
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Нужно дозаполнить недостающие замеры.", "show_alert": True})
            return
        st_k["stage"] = "confirm"
        st_k["ts"] = time.monotonic()
        t_cf, m_cf = kit_order.get_order_confirm_ui(st_k)
        await edit_message(session, chat_id, msg_id, t_cf, m_cf)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data in ("kit_go_meas_all", "kit_go_meas_missing", "kit_go_meas", "kit_restart_meas"):
        st_k = kit_order.KIT_ORDER_STATE.get(user_id)
        if not st_k or not st_k.get("selected"):
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Сначала выбери хотя бы одну позицию.", "show_alert": True})
            return
        all_steps = kit_order.get_required_steps(st_k["selected"])
        meas = st_k.get("measurements") or {}
        is_partial = (data == "kit_go_meas_missing")
        target_steps = [s for s in all_steps if s not in meas] if is_partial else all_steps
        if not target_steps:
            st_k["stage"] = "confirm"
            t_cf, m_cf = kit_order.get_order_confirm_ui(st_k)
            await edit_message(session, chat_id, msg_id, t_cf, m_cf)
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
            return
        st_k["target_steps"] = target_steps
        st_k["stage"] = "measuring"
        st_k["ts"] = time.monotonic()
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Отправь замеры одним сообщением"})
        need_body = any(s != "head" for s in target_steps)
        if need_body:
            guide_url = f"{PAGES_BASE_URL}/assets/size_guide.jpg"
            await send_photo(
                session,
                chat_id,
                guide_url,
                caption="📐 <b>Шпаргалка для снятия замеров Abhaz Band</b>\n<i>Ориентируйся на номера точек (1)–(9) на схеме.</i>",
                message_thread_id=thread_id,
            )
        t_ms, m_ms = kit_order.get_bulk_measurements_ui(target_steps, is_partial=is_partial)
        await send_message(session, chat_id, t_ms, reply_markup=m_ms, message_thread_id=thread_id)
        return
    elif data == "kit_cancel":
        kit_order.KIT_ORDER_STATE.pop(user_id, None)
        await edit_message(
            session,
            chat_id,
            msg_id,
            "❌ <b>Заполнение заявки на велоформу отменено.</b>",
            {
                "inline_keyboard": [
                    [
                        {"text": "👤 В кабинет", "callback_data": "pf_home"},
                        {"text": "🏠 Меню", "callback_data": "nav_overview"},
                    ]
                ]
            },
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data == "kit_submit":
        st_k = kit_order.KIT_ORDER_STATE.pop(user_id, None)
        if not st_k or not st_k.get("selected"):
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Заявка уже отправлена или устарела.", "show_alert": True})
            return
        selected_k = list(st_k["selected"])
        meas_k = dict(st_k.get("measurements") or {})
        disc_k = int(st_k.get("discount_pct") or 0)
        subtotal_k, pct_k, final_k = kit_order.calc_kit_totals(selected_k, disc_k)
        tpl_text = kit_order.format_order_template(selected_k, meas_k, pct_k)

        # Синхронизация с Supabase: сохраняем замеры в профиль и заказ в kit_orders
        if user_id and meas_k:
            sub_cur = await sb_get_subscriber(session, int(user_id))
            old_m = kit_order.parse_saved_measurements((sub_cur or {}).get("body_measurements"))
            old_m.update(meas_k)
            await sb_update_subscriber(session, int(user_id), {"body_measurements": old_m})

        saved_order = await sb_save_kit_order(
            session=session,
            user_id=int(user_id),
            username=user.get("username") or "",
            items=selected_k,
            measurements=meas_k,
            subtotal=subtotal_k,
            discount_pct=pct_k,
            final_total=final_k,
            formatted_text=tpl_text,
        )
        ord_badge = f" #{saved_order['id']}" if (saved_order and saved_order.get("id")) else ""

        uname_k = f"@{user['username']}" if user.get("username") else html.escape(user.get("first_name", "Райдер"))
        bal_k = await aggregator.sb_get_bonus_balance(session, int(user_id)) if user_id else 0
        admin_rows_k: List[List[Dict[str, Any]]] = [
            [{"text": "👤 Карточка райдера / скидка / бонусы", "callback_data": f"adm_usr_lead:{user_id}"}],
        ]
        if user.get("username"):
            admin_rows_k.append([{"text": f"💬 Написать @{user['username']}", "url": f"https://t.me/{user['username']}"}])
        await send_message(
            session,
            ADMIN_ID,
            f"👕 <b>Новая заявка на велоформу Abhaz Band{ord_badge}!</b>\n"
            f"• Райдер: {uname_k} (ID: <code>{user_id}</code>)\n"
            f"• 💰 Бонусный баланс: <b>{_fmt_rub(bal_k)} ₽</b>\n\n"
            f"<pre>{html.escape(tpl_text)}</pre>",
            reply_markup={"inline_keyboard": admin_rows_k},
            message_thread_id=LEADS_TOPIC_ID,
        )
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"✅ <b>Заявка на велоформу{ord_badge} отправлена!</b>\n\n"
            f"<pre>{html.escape(tpl_text)}</pre>\n\n"
            "Замеры сохранены в твоём Личном кабинете — при следующем заказе в боте или мини-аппе они подставятся автоматически.\n"
            "Организатор (@Piti4) скоро свяжется с тобой для подтверждения дизайна и деталей заказа.",
            {
                "inline_keyboard": [
                    [{"text": "💬 Написать организатору (@Piti4)", "url": "https://t.me/Piti4"}],
                    [
                        {"text": "👤 Личный кабинет", "callback_data": "pf_home"},
                        {"text": "🏠 Меню", "callback_data": "nav_overview"},
                    ],
                ]
            },
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "✅ Заявка отправлена!"})
        return
    elif data == "pf_home":
        PENDING_PROFILE_NAME.pop(user_id, None)
        await sb_ensure_subscriber(session, user)
        t_pf, m_pf = await build_profile_ui(session, user_id, user)
        await edit_message(session, chat_id, msg_id, t_pf, m_pf)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data == "pf_bonus":
        await sb_ensure_subscriber(session, user)
        t_bn, m_bn = await build_bonus_ui(session, user_id)
        await edit_message(session, chat_id, msg_id, t_bn, m_bn)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data == "pf_giveaways":
        await sb_ensure_subscriber(session, user)
        t_gw, m_gw = await build_user_giveaways_ui(session, user_id)
        await edit_message(session, chat_id, msg_id, t_gw, m_gw)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data.startswith("gw_claim:"):
        gid = data.split(":", 1)[1].strip()
        await sb_ensure_subscriber(session, user)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "🎟 Регистрирую билет..."})
        await handle_giveaway_entry(session, chat_id, user, gid, thread_id=thread_id)
        return
    elif data == "pf_slots":
        await sb_ensure_subscriber(session, user)
        t_sl, m_sl = await build_profile_slots_ui(session, user_id)
        await edit_message(session, chat_id, msg_id, t_sl, m_sl)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data == "pf_claim_ob":
        sub_ob = await sb_ensure_subscriber(session, user)
        t_ob, m_ob = get_onboarding_step1_ui(_get_user_display_name(sub_ob, user))
        PENDING_ONBOARDING_NAME[user_id] = {"ts": time.monotonic(), "chat_id": chat_id}
        await edit_message(session, chat_id, msg_id, t_ob, m_ob)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data == "pf_name":
        PENDING_PROFILE_NAME[user_id] = {"ts": time.monotonic()}
        await edit_message(
            session,
            chat_id,
            msg_id,
            "✏️ <b>Смена имени</b>\n\nНапиши новое имя прямо сюда в чат:",
            {"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": "pf_home"}]]},
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data == "pf_reg":
        sub_r = await sb_get_subscriber(session, user_id)
        cur_r = (sub_r.get("region") if sub_r else None) or "sochi_abhazia"
        t_rg, m_rg = build_profile_region_ui(cur_r)
        await edit_message(session, chat_id, msg_id, t_rg, m_rg)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data.startswith("pf_set_reg:"):
        new_r = data.split(":", 1)[1].strip().lower()
        if new_r in REGION_LABELS:
            await sb_ensure_subscriber(session, user)
            await sb_update_subscriber(session, user_id, {"region": new_r})
        t_pf, m_pf = await build_profile_ui(session, user_id, user)
        await edit_message(session, chat_id, msg_id, t_pf, m_pf)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Регион обновлён"})
        return
    elif data == "pf_prof":
        sub_p = await sb_get_subscriber(session, user_id)
        profs = _parse_profiles(sub_p.get("riding_profiles") if sub_p else None)
        t_pr, m_pr = build_profile_disciplines_ui(profs)
        await edit_message(session, chat_id, msg_id, t_pr, m_pr)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data.startswith("pf_prof_tog:"):
        prof = data.split(":", 1)[1].strip().lower()
        await sb_ensure_subscriber(session, user)
        sub_p = await sb_get_subscriber(session, user_id)
        profs = _parse_profiles(sub_p.get("riding_profiles") if sub_p else None)
        if prof in profs and len(profs) > 1:
            profs = [p for p in profs if p != prof]
        elif prof in VALID_PROFILE_KEYS and prof not in profs:
            profs.append(prof)
        await sb_update_subscriber(session, user_id, {"riding_profiles": profs})
        t_pr, m_pr = build_profile_disciplines_ui(profs)
        await edit_message(session, chat_id, msg_id, t_pr, m_pr)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Профиль обновлён"})
        return
    elif data == "bd_board_me":
        PENDING_BUDDY_INPUT.pop(user_id, None)
        sub_b = await sb_ensure_subscriber(session, user)
        u_reg = (sub_b.get("region") if sub_b else None) or "sochi_abhazia"
        t_bd, m_bd = await build_buddies_board_ui(session, user_id, u_reg)
        await edit_message(session, chat_id, msg_id, t_bd, m_bd)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data.startswith("bd_board:"):
        PENDING_BUDDY_INPUT.pop(user_id, None)
        target_reg = data.split(":", 1)[1].strip().lower()
        if target_reg not in REGION_LABELS:
            target_reg = "sochi_abhazia"
        await sb_ensure_subscriber(session, user)
        t_bd, m_bd = await build_buddies_board_ui(session, user_id, target_reg)
        await edit_message(session, chat_id, msg_id, t_bd, m_bd)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data == "bd_reg_menu":
        PENDING_BUDDY_INPUT.pop(user_id, None)
        sub_b = await sb_get_subscriber(session, user_id)
        cur_reg = (sub_b.get("region") if sub_b else None) or "sochi_abhazia"
        t_rg, m_rg = build_buddy_region_ui(cur_reg)
        await edit_message(session, chat_id, msg_id, t_rg, m_rg)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data == "bd_mine":
        PENDING_BUDDY_INPUT.pop(user_id, None)
        await sb_ensure_subscriber(session, user)
        t_m, m_m = await build_my_buddies_ui(session, user_id)
        await edit_message(session, chat_id, msg_id, t_m, m_m)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data == "bd_new_city":
        await sb_ensure_subscriber(session, user)
        my_active = await aggregator.sb_list_ride_buddies(session, user_id=user_id, limit=RIDE_BUDDIES_MAX_ACTIVE + 1)
        if user_id != ADMIN_ID and len(my_active) >= RIDE_BUDDIES_MAX_ACTIVE:
            await tg_request(
                session,
                "answerCallbackQuery",
                {
                    "callback_query_id": cb_id,
                    "text": f"У тебя уже {RIDE_BUDDIES_MAX_ACTIVE} активных заявки. Сними старую в «📋 Мои заявки».",
                    "show_alert": True,
                },
            )
            return
        PENDING_BUDDY_INPUT[user_id] = {"ts": time.monotonic(), "region": "other", "city_note": "", "step": "city"}
        await edit_message(
            session,
            chat_id,
            msg_id,
            "📍 <b>Укажи свой город для совместного выезда</b>\n\n"
            "Напиши название города прямо сюда в чат (например: <i>Тула</i>, <i>Кабардинка</i> или <i>Казань</i>):",
            {"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": "bd_board_me"}]]},
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data == "bd_ask_city":
        st_b = PENDING_BUDDY_INPUT.get(user_id) or {}
        cur_reg = st_b.get("region") or "other"
        PENDING_BUDDY_INPUT[user_id] = {"ts": time.monotonic(), "region": cur_reg, "city_note": "", "step": "city"}
        await edit_message(
            session,
            chat_id,
            msg_id,
            "📍 <b>Уточни свой город</b>\n\n"
            "Напиши название города прямо сюда в чат (например: <i>Тула</i>, <i>Кабардинка</i> или <i>Воронеж</i>):",
            {"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": f"bd_board:{cur_reg}"}]]},
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data.startswith("bd_new:"):
        target_reg = data.split(":", 1)[1].strip().lower()
        if target_reg not in REGION_LABELS:
            target_reg = "sochi_abhazia"
        await sb_ensure_subscriber(session, user)
        my_active = await aggregator.sb_list_ride_buddies(session, user_id=user_id, limit=RIDE_BUDDIES_MAX_ACTIVE + 1)
        if user_id != ADMIN_ID and len(my_active) >= RIDE_BUDDIES_MAX_ACTIVE:
            await tg_request(
                session,
                "answerCallbackQuery",
                {
                    "callback_query_id": cb_id,
                    "text": f"У тебя уже {RIDE_BUDDIES_MAX_ACTIVE} активных заявки. Сними старую в «📋 Мои заявки».",
                    "show_alert": True,
                },
            )
            return
        if target_reg == "other":
            PENDING_BUDDY_INPUT[user_id] = {"ts": time.monotonic(), "region": "other", "city_note": "", "step": "city"}
            await edit_message(
                session,
                chat_id,
                msg_id,
                "📍 <b>Укажи свой город</b>\n\n"
                "Напиши название города прямо сюда в чат (например: <i>Тула</i>, <i>Казань</i> или <i>Екатеринбург</i>):",
                {"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": "bd_board:other"}]]},
            )
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
            return
        PENDING_BUDDY_INPUT[user_id] = {"ts": time.monotonic(), "region": target_reg, "city_note": "", "step": "date"}
        t_dt, m_dt = build_buddy_date_ui(target_reg)
        await edit_message(session, chat_id, msg_id, t_dt, m_dt)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data.startswith("bd_date:"):
        d_iso = data.split(":", 1)[1].strip()[:10]
        st_b = PENDING_BUDDY_INPUT.get(user_id) or {}
        target_reg = st_b.get("region") or "sochi_abhazia"
        c_note = (st_b.get("city_note") or "").strip()
        PENDING_BUDDY_INPUT[user_id] = {
            "ts": time.monotonic(),
            "region": target_reg,
            "city_note": c_note,
            "ride_date": d_iso,
            "step": "disc",
        }
        t_dc, m_dc = build_buddy_disc_ui(target_reg, d_iso, city_note=c_note)
        await edit_message(session, chat_id, msg_id, t_dc, m_dc)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data.startswith("bd_disc:"):
        disc = data.split(":", 1)[1].strip().lower()
        if disc not in BUDDY_DISC_META:
            disc = "road"
        st_b = PENDING_BUDDY_INPUT.get(user_id)
        if not st_b or not st_b.get("ride_date"):
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Сессия истекла, начни заново.", "show_alert": True})
            return
        target_reg = st_b.get("region") or "sochi_abhazia"
        c_note = (st_b.get("city_note") or "").strip()
        d_iso = st_b["ride_date"]
        PENDING_BUDDY_INPUT[user_id] = {
            "ts": time.monotonic(),
            "region": target_reg,
            "city_note": c_note,
            "ride_date": d_iso,
            "discipline": disc,
            "step": "details",
        }
        loc_lbl = _format_buddy_loc(target_reg, c_note)
        d_em, d_lbl = BUDDY_DISC_META[disc]
        dt_lbl = _format_buddy_date_label(d_iso)
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"➕ <b>Новая заявка — {html.escape(loc_lbl)} • {html.escape(dt_lbl)} • {d_em} {html.escape(d_lbl)}</b>\n\n"
            "<b>Шаг 3 из 3 — Напиши в 1–2 строки детали выезда прямо сюда в чат:</b>\n"
            "<i>Например: «Старт в 09:00 от центра, 60–80 км, темп 28–30»</i>",
            {"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": f"bd_board:{target_reg}"}]]},
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Жду детали выезда в чат"})
        return
    elif data.startswith("bd_del:"):
        parts = data.split(":", 2)
        bid_s = parts[1] if len(parts) >= 2 else ""
        ret_reg = parts[2] if len(parts) >= 3 else "sochi_abhazia"
        if bid_s.isdigit():
            await aggregator.sb_cancel_ride_buddy(session, int(bid_s), user_id=user_id)
        t_bd, m_bd = await build_buddies_board_ui(session, user_id, ret_reg)
        await edit_message(session, chat_id, msg_id, t_bd, m_bd)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "🗑 Заявка снята"})
        return
    elif data.startswith("bd_del_mine:"):
        bid_s = data.split(":", 1)[1].strip()
        if bid_s.isdigit():
            await aggregator.sb_cancel_ride_buddy(session, int(bid_s), user_id=user_id)
        t_m, m_m = await build_my_buddies_ui(session, user_id)
        await edit_message(session, chat_id, msg_id, t_m, m_m)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "🗑 Заявка снята"})
        return
    elif data.startswith("bd_join:"):
        bid_s = data.split(":", 1)[1].strip()
        if not bid_s.isdigit():
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Заявка не найдена", "show_alert": True})
            return
        bid = int(bid_s)
        buddy = await aggregator.sb_get_ride_buddy(session, bid)
        if not buddy or buddy.get("status") != "active":
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Эта заявка уже неактивна.", "show_alert": True})
            return
        author_uid = int(buddy.get("user_id") or 0)
        if author_uid == user_id:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Это твоя собственная заявка 🙂", "show_alert": False})
            return
        join_key = (user_id, bid)
        if join_key in BUDDY_JOINED_CACHE:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Ты уже откликнулся на этот выезд — автор получил твои контакты!", "show_alert": True})
            return

        sub_resp = await sb_ensure_subscriber(session, user)
        resp_name = _get_user_display_name(sub_resp, user) or "Райдер"
        resp_uname = (user.get("username") or "").strip().lstrip("@")
        resp_profs = _parse_profiles(sub_resp.get("riding_profiles") if sub_resp else None)
        resp_prof_str = ", ".join(PROFILE_META[p][1] for p in resp_profs if p in PROFILE_META)

        author_chat = int(buddy.get("chat_id") or author_uid)
        author_name = _clean_display_name(buddy.get("display_name") or "Райдер") or "Райдер"
        author_uname = (buddy.get("username") or "").strip().lstrip("@")
        dt_lbl = _format_buddy_date_label(buddy.get("ride_date") or "")
        reg_lbl = _format_buddy_loc(buddy.get("region") or "", buddy.get("city_note") or "")

        resp_contact_html = _format_user_contact_html(user_id, resp_name, resp_uname)
        author_kb: List[List[Dict[str, Any]]] = []
        if resp_uname:
            author_kb.append([{"text": f"💬 Написать {resp_name[:20]}", "url": f"https://t.me/{resp_uname}"}])
        author_kb.append([{"text": "📋 Мои заявки", "callback_data": "bd_mine"}])

        res_dm = await send_message(
            session,
            author_chat,
            f"👋 <b>{html.escape(author_name)}, на твой выезд нашёлся компаньон!</b>\n\n"
            f"• Выезд: <b>{html.escape(dt_lbl)}</b> • {html.escape(reg_lbl)}\n"
            f"• Откликнулся: {resp_contact_html} ({html.escape(resp_prof_str)})\n\n"
            "Спишитесь в личке, чтобы договориться о точке старта и времени!",
            reply_markup={"inline_keyboard": author_kb},
        )
        if not res_dm.get("ok"):
            await tg_request(
                session,
                "answerCallbackQuery",
                {"callback_query_id": cb_id, "text": "Не удалось достучаться до автора заявки (возможно, он остановил бота).", "show_alert": True},
            )
            return

        BUDDY_JOINED_CACHE.add(join_key)
        await tg_request(
            session,
            "answerCallbackQuery",
            {"callback_query_id": cb_id, "text": f"👋 Отклик отправлен {author_name}!", "show_alert": False},
        )
        user_confirm_kb: List[List[Dict[str, Any]]] = []
        if author_uname:
            user_confirm_kb.append([{"text": f"💬 Написать {author_name[:20]}", "url": f"https://t.me/{author_uname}"}])
            contact_note = f"Можешь сразу написать автору: @{html.escape(author_uname)} или нажать кнопку ниже 👇"
        else:
            contact_note = f"У автора скрыт @username, но я уже передал ему твой контакт — {html.escape(author_name)} сам напишет тебе в личку!"
        user_confirm_kb.append([
            {"text": "🤝 Все попутчики", "callback_data": f"bd_board:{buddy.get('region') or 'sochi_abhazia'}"},
            {"text": "🏠 Меню", "callback_data": "nav_overview"},
        ])
        await send_message(
            session,
            chat_id,
            f"✅ <b>Отклик отправлен!</b>\n\n"
            f"• Выезд: <b>{html.escape(dt_lbl)}</b> • {html.escape(reg_lbl)}\n"
            f"• Автор: <b>{html.escape(author_name)}</b> — <i>{html.escape((buddy.get('details') or '').strip())}</i>\n\n"
            f"{contact_note}",
            reply_markup={"inline_keyboard": user_confirm_kb},
            message_thread_id=thread_id,
        )
        return
    elif data == "rem_list" or data.startswith("rem_list:"):
        back_to = data.split(":", 1)[1].strip() if ":" in data else ""
        await sb_ensure_subscriber(session, user)
        t_rem, m_rem = await build_user_reminders_ui(session, user_id, back_to=back_to)
        await edit_message(session, chat_id, msg_id, t_rem, m_rem)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data.startswith("rem_list_del:"):
        parts_rd = data.split(":")
        rid_s = parts_rd[1].strip() if len(parts_rd) > 1 else ""
        back_to = parts_rd[2].strip() if len(parts_rd) > 2 else ""
        if rid_s.isdigit():
            await aggregator.sb_cancel_user_reminder(session, int(rid_s), user_id=user_id)
        t_rem, m_rem = await build_user_reminders_ui(session, user_id, back_to=back_to)
        await edit_message(session, chat_id, msg_id, t_rem, m_rem)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "🗑 Напоминание отменено"})
        return
    elif data.startswith("rem_del:"):
        rid_s = data.split(":", 1)[1].strip()
        ok_c = await aggregator.sb_cancel_user_reminder(session, int(rid_s), user_id=user_id) if rid_s.isdigit() else False
        await edit_message(
            session,
            chat_id,
            msg_id,
            "🗑 <b>Напоминание отменено.</b>" if ok_c else "ℹ️ Напоминание уже отменено или не найдено.",
            {
                "inline_keyboard": [
                    [
                        {"text": "🔔 Мои напоминания", "callback_data": "rem_list"},
                        {"text": "🏠 В меню", "callback_data": "nav_overview"},
                    ]
                ]
            },
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Отменено"})
        return
    elif data.startswith("rem_ride:"):
        date_str = data.split(":", 1)[1].strip()
        ride = RIDES_DATA.get(date_str)
        if not ride:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Заезд не найден в календаре.", "show_alert": True})
            return
        try:
            d_ride = datetime.date.fromisoformat(date_str)
        except Exception:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Некорректная дата заезда.", "show_alert": True})
            return

        now_msk = datetime.datetime.now(MSK_TZ)
        days_left = (d_ride - now_msk.date()).days
        if days_left < 0:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Этот заезд уже прошёл.", "show_alert": True})
            return

        kb_pick: List[List[Dict[str, Any]]] = [
            [
                {"text": "🌅 Накануне 09:00", "callback_data": f"rem_ride_set:{date_str}:1:9"},
                {"text": "☀️ Накануне 13:00", "callback_data": f"rem_ride_set:{date_str}:1:13"},
            ],
            [
                {"text": "🌆 Накануне 19:00", "callback_data": f"rem_ride_set:{date_str}:1:19"},
            ],
        ]
        extra_row: List[Dict[str, Any]] = []
        if days_left > 3:
            extra_row.append({"text": "📅 За 3 дня (19:00)", "callback_data": f"rem_ride_set:{date_str}:3:19"})
        if days_left > 7:
            extra_row.append({"text": "📅 За 7 дней (10:00)", "callback_data": f"rem_ride_set:{date_str}:7:10"})
        if extra_row:
            kb_pick.append(extra_row)
        kb_pick.append([{"text": "🔙 Назад к заезду", "callback_data": f"view_ride:{date_str}"}])

        await edit_message(
            session,
            chat_id,
            msg_id,
            f"🔔 <b>Когда напомнить о заезде?</b>\n\n"
            f"🚴 <b>{html.escape(ride.get('title') or '')}</b>\n"
            f"📅 Дата: <b>{html.escape(ride.get('date_display') or date_str)}</b>\n\n"
            "<i>Выбери удобное время по МСК:</i>",
            {"inline_keyboard": kb_pick},
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data.startswith("rem_ride_set:"):
        parts_rs = data.split(":")
        date_str = parts_rs[1].strip() if len(parts_rs) > 1 else ""
        days_before = int(parts_rs[2]) if len(parts_rs) > 2 and parts_rs[2].isdigit() else 1
        rem_hour = int(parts_rs[3]) if len(parts_rs) > 3 and parts_rs[3].isdigit() else 19
        await sb_ensure_subscriber(session, user)
        ride = RIDES_DATA.get(date_str)
        if not ride:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Заезд не найден в календаре.", "show_alert": True})
            return
        try:
            d_ride = datetime.date.fromisoformat(date_str)
        except Exception:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Некорректная дата заезда.", "show_alert": True})
            return

        now_msk = datetime.datetime.now(MSK_TZ)
        d_target = d_ride - datetime.timedelta(days=days_before)
        target_msk = datetime.datetime(d_target.year, d_target.month, d_target.day, rem_hour, 0, tzinfo=MSK_TZ)
        if target_msk <= now_msk:
            if d_ride > now_msk.date():
                target_msk = datetime.datetime(d_ride.year, d_ride.month, d_ride.day, 7, 30, tzinfo=MSK_TZ)
            elif d_ride == now_msk.date() and now_msk.hour < 8:
                target_msk = datetime.datetime(d_ride.year, d_ride.month, d_ride.day, 8, 0, tzinfo=MSK_TZ)
            else:
                await tg_request(
                    session,
                    "answerCallbackQuery",
                    {"callback_query_id": cb_id, "text": "Выбранное время уже прошло — выбери другой вариант.", "show_alert": True},
                )
                return

        active_rems = await aggregator.sb_list_user_reminders(session, user_id, status="pending", limit=20)
        if user_id != ADMIN_ID and len(active_rems) >= USER_REMINDERS_MAX_ACTIVE:
            await tg_request(
                session,
                "answerCallbackQuery",
                {"callback_query_id": cb_id, "text": f"Лимит активных напоминаний ({USER_REMINDERS_MAX_ACTIVE}). Удали лишние в «Мои напоминания».", "show_alert": True},
            )
            return

        r_title = f"{ride.get('title')} ({ride.get('date_display') or date_str})"
        saved_rem, rem_err = await aggregator.sb_add_user_reminder(
            session=session,
            user_id=user_id,
            chat_id=chat_id,
            title=r_title,
            remind_at_iso=target_msk.astimezone(datetime.timezone.utc).isoformat(),
            kind="ride",
            city_key="gagra",
            ride_date=date_str,
        )
        if not saved_rem:
            await tg_request(
                session,
                "answerCallbackQuery",
                {"callback_query_id": cb_id, "text": f"Не удалось сохранить напоминание: {rem_err[:90]}", "show_alert": True},
            )
            return

        when_lbl = _format_msk_reminder_dt(target_msk)
        await tg_request(
            session,
            "answerCallbackQuery",
            {"callback_query_id": cb_id, "text": f"🔔 Напомню {when_lbl}!", "show_alert": False},
        )
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"🔔 <b>Напоминание о заезде установлено!</b>\n\n"
            f"• Заезд: <b>{html.escape(r_title)}</b>\n"
            f"• Когда: <b>{html.escape(when_lbl)}</b>\n\n"
            "Пришлю в личку сводку, погоду и кнопку расчёта питания.",
            {
                "inline_keyboard": [
                    [
                        {"text": "🗑 Отменить", "callback_data": f"rem_del:{saved_rem['id']}"},
                        {"text": "🔔 Мои напоминания", "callback_data": "rem_list"},
                    ],
                    [{"text": "🔙 Назад к заезду", "callback_data": f"view_ride:{date_str}"}],
                ]
            },
        )
        return
    elif user_id == ADMIN_ID and data == "mem_home":
        m_txt, m_kb = await build_memory_home_ui(session)
        await edit_message(session, chat_id, msg_id, m_txt, m_kb)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data == "mem_tpl_list":
        t_tp, m_tp = await build_memory_templates_ui(session)
        await edit_message(session, chat_id, msg_id, t_tp, m_tp)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data.startswith("mem_tpl_open:"):
        t_key = data.split(":", 1)[1].strip().lower()
        t_tp, m_tp = await build_memory_template_topic_ui(session, t_key)
        await edit_message(session, chat_id, msg_id, t_tp, m_tp)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data.startswith("mem_tpl_fill:"):
        t_key = data.split(":", 1)[1].strip().lower()
        if t_key not in KB_TOPIC_LABELS:
            t_key = "general"
        t_lbl = KB_TOPIC_LABELS[t_key]
        tpl_body = KB_TEMPLATES.get(t_key, "Заголовок:\n• ...")
        PENDING_INPUT[user_id] = {"mode": "mem_add_kb", "gap_id": None, "region": "all", "topic": t_key}
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Скопируй шаблон и отправь"})
        await send_message(
            session,
            chat_id,
            f"✍️ <b>Заполнение блока «{html.escape(t_lbl)}»</b>\n\n"
            "Нажми на шаблон ниже, чтобы скопировать, заполни детали и отправь следующим сообщением:\n\n"
            f"<pre>{html.escape(tpl_body)}</pre>",
            reply_markup={"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": "mem_input_cancel"}]]},
            message_thread_id=thread_id,
        )
        return
    elif user_id == ADMIN_ID and data == "mem_kb_list":
        items = await aggregator.sb_list_knowledge(session, active_only=True, limit=30)
        t_kb, m_kb = _build_memory_kb_list_ui(items)
        await edit_message(session, chat_id, msg_id, t_kb, m_kb)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data.startswith("mem_kb_view:"):
        iid_s = data.split(":", 1)[1].strip()
        item = await aggregator.sb_get_knowledge(session, int(iid_s)) if iid_s.isdigit() else None
        if not item:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Заметка не найдена", "show_alert": True})
            return
        PENDING_INPUT.pop(f"kb_reg:{user_id}:{iid_s}", None)
        t_card, m_card = _render_kb_card(item)
        await edit_message(session, chat_id, msg_id, t_card, m_card)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data == "mem_kb_add":
        PENDING_INPUT[user_id] = {"mode": "mem_add_kb", "gap_id": None, "region": "all"}
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Жду текст заметки"})
        await send_message(
            session,
            chat_id,
            "🧠 <b>Добавить факт в память бота</b>\n\n"
            "Отправь следующим сообщением текст заметки (лучше в формате <code>Заголовок: суть факта</code>):",
            reply_markup={"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": "mem_input_cancel"}]]},
            message_thread_id=thread_id,
        )
        return
    elif user_id == ADMIN_ID and data.startswith("mem_kb_edit:"):
        iid_s = data.split(":", 1)[1].strip()
        item = await aggregator.sb_get_knowledge(session, int(iid_s)) if iid_s.isdigit() else None
        if not item:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Заметка не найдена", "show_alert": True})
            return
        PENDING_INPUT[user_id] = {"mode": "mem_edit_kb", "item_id": int(iid_s)}
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Жду обновлённый текст"})
        await send_message(
            session,
            chat_id,
            f"✏️ <b>Редактирование заметки #{iid_s}</b>\n\n"
            f"Скопируй текст ниже, поправь и отправь следующим сообщением:\n\n"
            f"<pre>{html.escape((item.get('content') or '')[:3000])}</pre>",
            reply_markup={"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": "mem_input_cancel"}]]},
            message_thread_id=thread_id,
        )
        return
    elif user_id == ADMIN_ID and data.startswith("mem_kb_reg:"):
        iid_s = data.split(":", 1)[1].strip()
        item = await aggregator.sb_get_knowledge(session, int(iid_s)) if iid_s.isdigit() else None
        if not item:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Заметка не найдена", "show_alert": True})
            return
        iid = int(iid_s)
        sel = _parse_region_list(item.get("region"))
        PENDING_INPUT[f"kb_reg:{user_id}:{iid}"] = sel
        sel_txt = format_regions_label(",".join(sel)) if sel else "Все регионы"
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"🌍 <b>Регион действия заметки #{iid}</b>\n"
            f"• Заметка: <b>{html.escape(item.get('title') or '')}</b>\n"
            f"• Сейчас: <b>{html.escape(sel_txt)}</b>\n\n"
            "Выбери «Все регионы» или отметь нужные города и нажми «💾 Сохранить»:",
            _build_kb_region_keyboard(iid, sel),
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data.startswith("mem_kb_reg_all:"):
        iid_s = data.split(":", 1)[1].strip()
        if not iid_s.isdigit():
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Некорректный ID", "show_alert": True})
            return
        iid = int(iid_s)
        PENDING_INPUT.pop(f"kb_reg:{user_id}:{iid}", None)
        ok_u = await aggregator.sb_update_knowledge(session, iid, region="all")
        item = await aggregator.sb_get_knowledge(session, iid)
        if ok_u and item:
            t_card, m_card = _render_kb_card(item)
            await edit_message(session, chat_id, msg_id, "🌍 <b>Установлено: Все регионы!</b>\n\n" + t_card, m_card)
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Сохранено: Все регионы!"})
        else:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Не удалось обновить регион", "show_alert": True})
        return
    elif user_id == ADMIN_ID and data.startswith("mem_kb_reg_tog:"):
        parts = data.split(":", 2)
        if len(parts) != 3 or not parts[1].isdigit():
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
            return
        iid = int(parts[1])
        r_key = parts[2].strip().lower()
        state_key = f"kb_reg:{user_id}:{iid}"
        sel = list(PENDING_INPUT.get(state_key) or [])
        if r_key in sel:
            sel = [x for x in sel if x != r_key]
        elif r_key in REGION_LABELS:
            sel.append(r_key)
        PENDING_INPUT[state_key] = sel
        item = await aggregator.sb_get_knowledge(session, iid)
        title_s = (item.get("title") or f"#{iid}") if item else f"#{iid}"
        sel_txt = format_regions_label(",".join(sel)) if sel else "не выбраны (будет Все регионы)"
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"🌍 <b>Регион действия заметки #{iid}</b>\n"
            f"• Заметка: <b>{html.escape(title_s)}</b>\n"
            f"• Выбрано: <b>{html.escape(sel_txt)}</b>\n\n"
            "Отметь нужные регионы и нажми «💾 Сохранить»:",
            _build_kb_region_keyboard(iid, sel),
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data.startswith("mem_kb_reg_save:"):
        iid_s = data.split(":", 1)[1].strip()
        if not iid_s.isdigit():
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
            return
        iid = int(iid_s)
        sel = list(PENDING_INPUT.pop(f"kb_reg:{user_id}:{iid}", None) or [])
        new_reg = ",".join(sel) if sel else "all"
        ok_u = await aggregator.sb_update_knowledge(session, iid, region=new_reg)
        item = await aggregator.sb_get_knowledge(session, iid)
        if ok_u and item:
            t_card, m_card = _render_kb_card(item)
            await edit_message(session, chat_id, msg_id, f"✅ <b>Регион обновлён: {html.escape(format_regions_label(new_reg))}</b>\n\n" + t_card, m_card)
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Регион сохранён!"})
        else:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Ошибка сохранения", "show_alert": True})
        return
    elif user_id == ADMIN_ID and data.startswith("mem_kb_top:"):
        iid_s = data.split(":", 1)[1].strip()
        item = await aggregator.sb_get_knowledge(session, int(iid_s)) if iid_s.isdigit() else None
        if not item:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Заметка не найдена", "show_alert": True})
            return
        iid = int(iid_s)
        cur_top = item.get("topic") or "general"
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"🏷 <b>Тема заметки #{iid}</b>\n"
            f"• Заметка: <b>{html.escape(item.get('title') or '')}</b>\n\n"
            "Выбери категорию:",
            _build_kb_topic_keyboard(iid, cur_top),
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data.startswith("mem_kb_top_set:"):
        parts = data.split(":", 2)
        if len(parts) != 3 or not parts[1].isdigit():
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
            return
        iid = int(parts[1])
        t_key = parts[2].strip().lower()
        if t_key not in KB_TOPIC_LABELS:
            t_key = "general"
        ok_u = await aggregator.sb_update_knowledge(session, iid, topic=t_key)
        item = await aggregator.sb_get_knowledge(session, iid)
        if ok_u and item:
            t_card, m_card = _render_kb_card(item)
            await edit_message(session, chat_id, msg_id, f"🏷 <b>Тема обновлена: {html.escape(KB_TOPIC_LABELS[t_key])}</b>\n\n" + t_card, m_card)
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Тема сохранена!"})
        else:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Ошибка сохранения", "show_alert": True})
        return
    elif user_id == ADMIN_ID and (data.startswith("mem_kb_del_ask:") or data.startswith("mem_kb_del:")):
        iid_s = data.split(":", 1)[1].strip()
        item = await aggregator.sb_get_knowledge(session, int(iid_s)) if iid_s.isdigit() else None
        if not item:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Заметка не найдена", "show_alert": True})
            return
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"⚠️ <b>Удалить заметку #{item['id']} навсегда?</b>\n\n"
            f"• <b>{html.escape(item.get('title') or '')}</b>\n\n"
            "Бот перестанет использовать этот факт при ответах.",
            {
                "inline_keyboard": [
                    [
                        {"text": "✅ Да, удалить", "callback_data": f"mem_kb_del_go:{item['id']}"},
                        {"text": "❌ Отмена", "callback_data": f"mem_kb_view:{item['id']}"},
                    ]
                ]
            },
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data.startswith("mem_kb_del_go:"):
        iid_s = data.split(":", 1)[1].strip()
        if iid_s.isdigit():
            await aggregator.sb_delete_knowledge(session, int(iid_s))
        items = await aggregator.sb_list_knowledge(session, active_only=True, limit=30)
        t_kb, m_kb = _build_memory_kb_list_ui(items)
        await edit_message(session, chat_id, msg_id, "🗑 Заметка удалена.\n\n" + t_kb, m_kb)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Удалено"})
        return
    elif user_id == ADMIN_ID and data == "mem_input_cancel":
        PENDING_INPUT.pop(user_id, None)
        await edit_message(session, chat_id, msg_id, "❌ Ввод в память отменён.")
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data == "mem_gaps":
        gaps = await aggregator.sb_list_gaps(session, status="open", limit=20)
        closed_gaps = await aggregator.sb_list_gaps(session, status="resolved", limit=30)
        t_gp, m_gp = _build_memory_gaps_ui(gaps, closed_count=len(closed_gaps))
        await edit_message(session, chat_id, msg_id, t_gp, m_gp)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data == "mem_gaps_arch":
        closed_gaps = await aggregator.sb_list_gaps(session, status="resolved", limit=20)
        t_ar, m_ar = _build_memory_gaps_archive_ui(closed_gaps)
        await edit_message(session, chat_id, msg_id, t_ar, m_ar)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data.startswith("mem_gap_view:"):
        gid_s = data.split(":", 1)[1].strip()
        gap = await aggregator.sb_get_gap(session, int(gid_s)) if gid_s.isdigit() else None
        if not gap:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Пробел не найден", "show_alert": True})
            return
        rtype_lbl = _GAP_TYPE_LABELS.get(gap.get("reason_type") or "knowledge", "📚 Не хватает данных")
        reg_lbl = format_regions_label(gap.get("region") or "all")
        note = (gap.get("reason_note") or "").strip() or "Бот не нашёл точного ответа в текущей базе."
        uname = f"@{gap['username']}" if gap.get("username") else f"ID {gap.get('user_id') or '?'}"
        is_closed = (gap.get("status") or "open") != "open"
        status_line = "• <b>Статус:</b> 📦 В архиве (закрыт)\n" if is_closed else "• <b>Статус:</b> 🟢 Открыт\n"
        if is_closed:
            gap_kb = {
                "inline_keyboard": [
                    [{"text": "↩️ Вернуть в открытые", "callback_data": f"mem_gap_reopen:{gap['id']}"}],
                    [{"text": "✍️ Записать ответ в память", "callback_data": f"mem_gap_teach:{gap['id']}"}],
                    [
                        {"text": "🗑 Удалить навсегда", "callback_data": f"mem_gap_del_ask:{gap['id']}"},
                        {"text": "⬅️ К архиву", "callback_data": "mem_gaps_arch"},
                    ],
                ]
            }
        else:
            gap_kb = {
                "inline_keyboard": [
                    [{"text": "✍️ Записать ответ в память", "callback_data": f"mem_gap_teach:{gap['id']}"}],
                    [{"text": "📡 Добавить канал-источник", "callback_data": "ag_add_start"}],
                    [
                        {"text": "✅ Закрыть в архив", "callback_data": f"mem_gap_close:{gap['id']}"},
                        {"text": "🗑 Удалить", "callback_data": f"mem_gap_del_ask:{gap['id']}"},
                    ],
                    [{"text": "⬅️ К пробелам", "callback_data": "mem_gaps"}],
                ]
            }
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"❓ <b>Пробел спроса #{gap['id']}</b> (спросили: <b>{gap.get('ask_count', 1)}×</b>)\n\n"
            f"{status_line}"
            f"• <b>Вопрос райдера:</b> <i>«{html.escape(gap.get('question') or '')}»</i>\n"
            f"• <b>Регион:</b> {html.escape(reg_lbl)} ({html.escape(uname)})\n"
            f"• <b>Причина:</b> {html.escape(rtype_lbl)}\n"
            f"• <b>Что нужно для обучения:</b> {html.escape(note)}",
            gap_kb,
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data.startswith("mem_gap_teach:"):
        gid_s = data.split(":", 1)[1].strip()
        gap = await aggregator.sb_get_gap(session, int(gid_s)) if gid_s.isdigit() else None
        if not gap:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Пробел не найден", "show_alert": True})
            return
        PENDING_INPUT[user_id] = {
            "mode": "mem_add_kb",
            "gap_id": int(gid_s),
            "region": gap.get("region") or "all",
        }
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Жду ответ для памяти"})
        await send_message(
            session,
            chat_id,
            f"✍️ <b>Обучаем бота по пробелу #{gid_s}</b>\n\n"
            f"Вопрос был: <i>«{html.escape(gap.get('question') or '')}»</i>\n\n"
            "Напиши правильный факт/ответ следующим сообщением — я сохраню его в память <code>bot_knowledge</code> "
            "(после сохранения ты сам выберешь охват по регионам и решишь, закрывать ли пробел):",
            reply_markup={"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": "mem_input_cancel"}]]},
            message_thread_id=thread_id,
        )
        return
    elif user_id == ADMIN_ID and data.startswith("mem_gap_close:"):
        gid_s = data.split(":", 1)[1].strip()
        if gid_s.isdigit():
            await aggregator.sb_update_gap_status(session, int(gid_s), "resolved")
        gaps = await aggregator.sb_list_gaps(session, status="open", limit=20)
        closed_gaps = await aggregator.sb_list_gaps(session, status="resolved", limit=30)
        t_gp, m_gp = _build_memory_gaps_ui(gaps, closed_count=len(closed_gaps))
        await edit_message(session, chat_id, msg_id, "📦 Пробел перенесён в архив.\n\n" + t_gp, m_gp)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Перенесено в архив"})
        return
    elif user_id == ADMIN_ID and data.startswith("mem_gap_reopen:"):
        gid_s = data.split(":", 1)[1].strip()
        if gid_s.isdigit():
            await aggregator.sb_update_gap_status(session, int(gid_s), "open")
        gaps = await aggregator.sb_list_gaps(session, status="open", limit=20)
        closed_gaps = await aggregator.sb_list_gaps(session, status="resolved", limit=30)
        t_gp, m_gp = _build_memory_gaps_ui(gaps, closed_count=len(closed_gaps))
        await edit_message(session, chat_id, msg_id, "↩️ Пробел возвращён в открытые!\n\n" + t_gp, m_gp)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Возвращено в открытые"})
        return
    elif user_id == ADMIN_ID and data.startswith("mem_gap_del_ask:"):
        gid_s = data.split(":", 1)[1].strip()
        gap = await aggregator.sb_get_gap(session, int(gid_s)) if gid_s.isdigit() else None
        if not gap:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Пробел не найден", "show_alert": True})
            return
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"⚠️ <b>Удалить пробел #{gap['id']} навсегда?</b>\n\n"
            f"<i>«{html.escape(gap.get('question') or '')}»</i>",
            {
                "inline_keyboard": [
                    [
                        {"text": "✅ Да, удалить", "callback_data": f"mem_gap_del_go:{gap['id']}"},
                        {"text": "❌ Отмена", "callback_data": f"mem_gap_view:{gap['id']}"},
                    ]
                ]
            },
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data.startswith("mem_gap_del_go:"):
        gid_s = data.split(":", 1)[1].strip()
        if gid_s.isdigit():
            await aggregator.sb_delete_gap(session, int(gid_s))
        gaps = await aggregator.sb_list_gaps(session, status="open", limit=20)
        closed_gaps = await aggregator.sb_list_gaps(session, status="resolved", limit=30)
        t_gp, m_gp = _build_memory_gaps_ui(gaps, closed_count=len(closed_gaps))
        await edit_message(session, chat_id, msg_id, "🗑 Пробел удалён навсегда.\n\n" + t_gp, m_gp)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Удалено"})
        return
    elif user_id == ADMIN_ID and data == "mem_events":
        ev_items = await aggregator.sb_list_upcoming_events(session, region=None, limit=30)
        if not ev_items:
            await edit_message(
                session,
                chat_id,
                msg_id,
                "🗓 <b>Индекс событий (<code>events_index</code>) пока пуст.</b>\n\n"
                "События попадают сюда автоматически при сборе источников (<code>/collect</code> или <code>/reparse</code>) "
                "с автоматической привязкой к региону (Москва, СПб, Сочи/Абхазия, Краснодар и др.).",
                {
                    "inline_keyboard": [
                        [{"text": "🔄 Собрать черновики и события", "callback_data": "ag_collect"}],
                        [{"text": "⬅️ Назад в память", "callback_data": "mem_home"}],
                    ]
                },
            )
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
            return
        lines = [f"🗓 <b>Индекс предстоящих событий ({len(ev_items)} актуальных)</b>\n"]
        for ev in ev_items[:20]:
            reg_lbl = format_regions_label(ev.get("region") or "all")
            d_disp = ev.get("date_display") or ev.get("event_date") or "дата уточняется"
            disc = ev.get("discipline") or "all"
            lines.append(
                f"• <b>[{html.escape(reg_lbl)} • {html.escape(disc)}]</b> "
                f"{html.escape(str(d_disp))} — {html.escape(ev.get('title') or '')}"
            )
        await edit_message(
            session,
            chat_id,
            msg_id,
            "\n".join(lines)[:3950],
            {
                "inline_keyboard": [
                    [{"text": "⬅️ Назад в память", "callback_data": "mem_home"}],
                ]
            },
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data == "mem_briefs":
        srcs = await aggregator.sb_list_sources(session, active_only=True)
        briefed = [s for s in srcs if (s.get("custom_prompt") or "").strip()]
        lines = [f"📡 <b>Источники и партнёрские брифы ({len(srcs)} активных)</b>\n"]
        if briefed:
            lines.append("<b>💼 Что бот помнит по партнёрам:</b>")
            for s in briefed:
                lbl = aggregator.format_source_label(s["channel_username"], s.get("source_type") or "channel")
                lines.append(f"• <code>{html.escape(lbl)}</code>:\n  <i>{html.escape((s.get('custom_prompt') or '').strip()[:260])}</i>")
        else:
            lines.append("<i>Партнёрских брифов пока нет. Добавить: <code>/set_brief @канал текст</code></i>")
        # Сводка покрытия по регионам
        reg_counts: Dict[str, int] = {}
        for s in srcs:
            r_raw = (s.get("region") or "all").strip().lower()
            for r_part in [p.strip() for p in r_raw.split(",") if p.strip()]:
                reg_counts[r_part] = reg_counts.get(r_part, 0) + 1
        if reg_counts:
            lines.append("\n<b>🌍 Покрытие источниками по регионам:</b>")
            for rk, rcnt in sorted(reg_counts.items(), key=lambda x: -x[1]):
                lines.append(f"• {html.escape(format_regions_label(rk))}: <b>{rcnt}</b>")
        await edit_message(
            session,
            chat_id,
            msg_id,
            "\n".join(lines)[:3950],
            {
                "inline_keyboard": [
                    [{"text": "📡 Управление источниками", "callback_data": "ag_sources"}],
                    [{"text": "⬅️ Назад в память", "callback_data": "mem_home"}],
                ]
            },
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data.startswith("nav_cal:"):
        _, y, m = data.split(":")
        t, markup = get_calendar_ui(int(y), int(m))
        await edit_message(session, chat_id, msg_id, t, markup)
    elif data.startswith("view_ride:"):
        date_str = data.split(":")[1]
        t, markup = get_ride_ui(date_str)
        await edit_message(session, chat_id, msg_id, t, markup)
    elif data.startswith("nav_camps:"):
        idx = int(data.split(":")[1])
        t, markup = get_camps_ui(idx)
        await edit_message(session, chat_id, msg_id, t, markup)
    elif data.startswith("book_ride:") or data.startswith("book_camp:"):
        cat = "Заезд" if "ride" in data else "Кэмп"
        param = data.split(":", 1)[1]
        if cat == "Заезд":
            r_obj = RIDES_DATA.get(param, {})
            title = r_obj.get("title", param)
            slot_id = r_obj.get("id", f"ride_{param}")
            slot_type = r_obj.get("rtype", "social")
        else:
            c_idx = int(param) if param.isdigit() else 0
            c_obj = CAMPS_DATA[c_idx] if c_idx < len(CAMPS_DATA) else {}
            title = c_obj.get("title", "Кэмп Abhaz Band")
            slot_id = c_obj.get("id", f"camp_{param}")
            slot_type = "camp"

        req_uid = user.get("id")
        uname = f"@{user['username']}" if user.get("username") else html.escape(user.get("first_name", "Райдер"))
        # Храним title в PENDING_INPUT для админа, чтобы при подтверждении записать в user_slots реальное slot_title
        if req_uid:
            PENDING_INPUT[f"slot_meta:{req_uid}:{slot_id[:28]}"] = {
                "slot_id": slot_id,
                "slot_type": slot_type,
                "slot_title": title,
                "username": user.get("username") or "",
            }
        approve_rows = [
            [{"text": "✅ Подтвердить оплату (открыть доступ)", "callback_data": f"slot_ok:{req_uid}:{slot_type}:{slot_id[:28]}"}],
        ]
        if req_uid:
            approve_rows.append([{"text": "💰 Списать бонусы райдера", "callback_data": f"adm_usr_lead:{req_uid}"}])
        approve_rows.append([{"text": "❌ Отклонить заявку", "callback_data": f"slot_no:{req_uid}:{slot_id[:28]}"}])
        approve_markup = {"inline_keyboard": approve_rows}

        bal_lead = await aggregator.sb_get_bonus_balance(session, int(req_uid)) if req_uid else 0
        await send_message(
            session,
            ADMIN_ID,
            f"🚴 <b>Новая заявка из пульта ({cat})!</b>\n"
            f"• Программа: <b>{html.escape(title)}</b>\n"
            f"• Слот ID: <code>{html.escape(slot_id)}</code>\n"
            f"• Участник: {uname} (ID: <code>{req_uid}</code>)\n"
            f"• 💰 Бонусный баланс: <b>{_fmt_rub(bal_lead)} ₽</b>",
            reply_markup=approve_markup,
            message_thread_id=LEADS_TOPIC_ID,
        )
        await tg_request(
            session,
            "answerCallbackQuery",
            {"callback_query_id": cb_id, "text": "✅ Заявка отправлена! После подтверждения оплаты у @Piti4 откроется доступ в «Мой кэмп».", "show_alert": True},
        )
        return
    elif user_id == ADMIN_ID and data.startswith("slot_ok:"):
        parts = data.split(":", 3)
        if len(parts) == 4:
            _, req_uid_s, s_type, s_id = parts
            req_uid = int(req_uid_s)
            orig_text = msg.get("text", "")
            meta = PENDING_INPUT.pop(f"slot_meta:{req_uid}:{s_id}", None) or {}
            full_slot_id = meta.get("slot_id") or s_id
            full_slot_title = meta.get("slot_title") or full_slot_id
            full_uname = meta.get("username") or ""
            ok, err = await supabase_upsert_slot(session, req_uid, full_uname, full_slot_id, s_type, full_slot_title, "confirmed")
            if ok:
                await edit_message(session, chat_id, msg_id, f"{html.escape(orig_text)}\n\n✅ <b>Оплата подтверждена — доступ в «Мой кэмп» открыт!</b>")
                await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "✅ Доступ открыт!"})
                try:
                    await send_message_to_user_topic(
                        session,
                        req_uid,
                        "slots",
                        "✅ <b>Оплата подтверждена!</b>\nДоступ в личный кабинет <b>«Мой кэмп»</b> открыт — внутри тебя ждут треки, тайминг, чек-лист и памятка.",
                        reply_markup={"inline_keyboard": [[{"text": "🏕 Открыть Мой кэмп", "web_app": {"url": f"{MINIAPP_URL}/?tab=my-camp"}}]]},
                    )
                except Exception as exc:
                    logging.warning(f"Не удалось уведомить участника {req_uid}: {exc}")
            else:
                await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": f"Ошибка Supabase: {err[:100]}", "show_alert": True})
        return
    elif data.startswith(("slot_act_full:", "slot_act_half:", "slot_act_free:", "slot_activate:")):
        await handle_slot_activate_callback(
            session=session,
            actor_user_id=user_id,
            chat_id=chat_id,
            msg_id=msg_id,
            cb_id=cb_id,
            data=data,
            orig_text=msg.get("text", ""),
        )
        return
    elif data.startswith("slot_pay_full:"):
        await handle_slot_pay_full_callback(
            session=session,
            actor_user_id=user_id,
            chat_id=chat_id,
            msg_id=msg_id,
            cb_id=cb_id,
            data=data,
            orig_text=msg.get("text", ""),
        )
        return
    elif user_id == ADMIN_ID and data.startswith("slot_no:"):
        parts = data.split(":", 2)
        if len(parts) == 3:
            _, req_uid_s, s_id = parts
            await supabase_revoke_slot(session, int(req_uid_s), s_id)
            orig_text = msg.get("text", "")
            await edit_message(session, chat_id, msg_id, f"{html.escape(orig_text)}\n\n❌ <b>Заявка отклонена.</b>")
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Отклонено"})
        return
    elif user_id == ADMIN_ID and data == "sys_new_pv":
        PENDING_INPUT[user_id] = {"mode": "create_preview"}
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Введите название ветки"})
        await send_message(
            session,
            chat_id,
            "Напишите короткое название задачи для preview-ветки (например: <code>calendar-2027</code>):",
            message_thread_id=thread_id,
        )
        return
    elif user_id == ADMIN_ID and data == "sys_list_pv":
        async with ClientSession() as gh_session:
            branches = await list_preview_branches(gh_session)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        if not branches:
            await edit_message(session, chat_id, msg_id, "Активных preview-веток нет.", admin_panel_keyboard())
        else:
            lines = ["<b>Активные preview-ветки:</b>"]
            buttons = []
            for b in branches:
                short = b[len("preview/") :]
                lines.append(f"• <code>{html.escape(b)}</code>")
                buttons.append([
                    {"text": f"🔍 {short}", "web_app": {"url": preview_url_for(b)}},
                    {"text": "🚀 В main", "callback_data": f"pv_push:{short}"},
                    {"text": "🗑", "callback_data": f"pv_close:{short}"},
                ])
            buttons.append([{"text": "⬅️ Назад", "callback_data": "sys_status"}])
            await edit_message(session, chat_id, msg_id, "\n".join(lines), {"inline_keyboard": buttons})
        return
    elif user_id == ADMIN_ID and data == "sys_status":
        async with ClientSession() as gh_session:
            st_text = await build_status_text(gh_session)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        await edit_message(session, chat_id, msg_id, st_text, admin_panel_keyboard())
        return
    elif user_id == ADMIN_ID and data == "sys_cmds":
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        await edit_message(
            session,
            chat_id,
            msg_id,
            build_admin_commands_text(),
            {"inline_keyboard": [[{"text": "⬅️ Назад в панель", "callback_data": "sys_status"}]]},
        )
        return
    elif user_id == ADMIN_ID and data == "sys_rb_ask":
        async with ClientSession() as gh_session:
            prev_sha = await get_previous_main_sha(gh_session)
        if not prev_sha:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Нет коммита для отката", "show_alert": True})
            return
        PENDING_ROLLBACK[user_id] = prev_sha
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"⚠️ Откатить <code>{html.escape(MAIN_BRANCH)}</code> к коммиту <code>{prev_sha[:7]}</code>?",
            {
                "inline_keyboard": [
                    [
                        {"text": "✅ Да, откатить", "callback_data": "sys_rb_yes"},
                        {"text": "❌ Отмена", "callback_data": "sys_status"},
                    ]
                ]
            },
        )
        return
    elif user_id == ADMIN_ID and data == "sys_rb_yes":
        PENDING_ROLLBACK.pop(user_id, None)
        async with ClientSession() as gh_session:
            ok, msg_txt = await rollback_main(gh_session)
            st_text = await build_status_text(gh_session)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Готово" if ok else "Ошибка"})
        await edit_message(session, chat_id, msg_id, f"{msg_txt}\n\n{st_text}", admin_panel_keyboard())
        return
    elif user_id == ADMIN_ID and data.startswith("pv_note:"):
        short = data.split(":", 1)[1]
        branch = f"preview/{short}"
        PENDING_INPUT[user_id] = {"mode": "note_preview", "branch": branch}
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Жду текст заметки"})
        await send_message(
            session,
            chat_id,
            f"Напишите правку/заметку для <code>{html.escape(branch)}</code> следующим сообщением:",
            message_thread_id=thread_id,
        )
        return
    elif user_id == ADMIN_ID and data.startswith("pv_push:"):
        short = data.split(":", 1)[1]
        branch = f"preview/{short}"
        async with ClientSession() as gh_session:
            ok, msg_txt = await merge_preview_to_main(gh_session, branch)
            st_text = await build_status_text(gh_session)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Выложено" if ok else "Ошибка"})
        await edit_message(session, chat_id, msg_id, f"{msg_txt}\n\n{st_text}", admin_panel_keyboard())
        return
    elif user_id == ADMIN_ID and data.startswith("pv_close:"):
        short = data.split(":", 1)[1]
        branch = f"preview/{short}"
        async with ClientSession() as gh_session:
            ok, msg_txt = await close_preview_branch(gh_session, branch)
            st_text = await build_status_text(gh_session)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Закрыта" if ok else "Ошибка"})
        await edit_message(session, chat_id, msg_id, f"{msg_txt}\n\n{st_text}", admin_panel_keyboard())
        return
    elif data == "dg_menu":
        await sb_ensure_subscriber(session, user)
        sub = await sb_get_subscriber(session, user_id)
        t_ui, m_ui = get_digest_settings_ui(sub)
        await edit_message(session, chat_id, msg_id, t_ui, m_ui)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data.startswith("dg_toggle:"):
        topic = data.split(":", 1)[1]
        await sb_ensure_subscriber(session, user)
        sub = await sb_get_subscriber(session, user_id)
        if topic == "local_clubs":
            t_ui, m_ui = get_local_clubs_settings_ui(sub)
            await edit_message(session, chat_id, msg_id, t_ui, m_ui)
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
            return
        if topic == "nutrition":
            t_ui, m_ui = get_nutrition_settings_ui(sub)
            await edit_message(session, chat_id, msg_id, t_ui, m_ui)
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
            return
        if topic == "deals":
            t_ui, m_ui = get_deals_settings_ui(sub)
            await edit_message(session, chat_id, msg_id, t_ui, m_ui)
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
            return
        if topic == "tech":
            t_ui, m_ui = get_tech_settings_ui(sub)
            await edit_message(session, chat_id, msg_id, t_ui, m_ui)
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
            return
        topics = _parse_topics(sub.get("digest_topics") if sub else None)
        if topic in topics:
            topics = [t for t in topics if t != topic]
        else:
            topics.append(topic)
        await sb_update_subscriber(session, user_id, {"digest_topics": topics})
        sub = await sb_get_subscriber(session, user_id)
        t_ui, m_ui = get_digest_settings_ui(sub)
        await edit_message(session, chat_id, msg_id, t_ui, m_ui)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Темы обновлены"})
        return
    elif data == "dg_nut_toggle":
        await sb_ensure_subscriber(session, user)
        sub = await sb_get_subscriber(session, user_id)
        topics = _parse_topics(sub.get("digest_topics") if sub else None)
        if "nutrition" in topics:
            topics = [t for t in topics if t != "nutrition"]
            toast = "Рубрика «Питание» отключена"
        else:
            topics.append("nutrition")
            toast = "Рубрика «Питание» включена"
        await sb_update_subscriber(session, user_id, {"digest_topics": topics})
        sub = await sb_get_subscriber(session, user_id)
        t_ui, m_ui = get_nutrition_settings_ui(sub)
        await edit_message(session, chat_id, msg_id, t_ui, m_ui)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": toast})
        return
    elif data == "dg_deals_toggle":
        await sb_ensure_subscriber(session, user)
        sub = await sb_get_subscriber(session, user_id)
        topics = _parse_topics(sub.get("digest_topics") if sub else None)
        if "deals" in topics:
            topics = [t for t in topics if t != "deals"]
            toast = "Рубрика «Акции и скидки» отключена"
        else:
            topics.append("deals")
            toast = "Рубрика «Акции и скидки» включена"
        await sb_update_subscriber(session, user_id, {"digest_topics": topics})
        sub = await sb_get_subscriber(session, user_id)
        t_ui, m_ui = get_deals_settings_ui(sub)
        await edit_message(session, chat_id, msg_id, t_ui, m_ui)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": toast})
        return
    elif data == "dg_deals_inst":
        await sb_ensure_subscriber(session, user)
        sub = await sb_get_subscriber(session, user_id)
        cur_inst = bool(sub.get("deals_instant", False)) if sub else False
        new_inst = not cur_inst
        upd: Dict[str, Any] = {"deals_instant": new_inst}
        # Если включают мгновенный режим — автоматически включаем и саму рубрику deals
        if new_inst:
            topics = _parse_topics(sub.get("digest_topics") if sub else None)
            if "deals" not in topics:
                topics.append("deals")
                upd["digest_topics"] = topics
        await sb_update_subscriber(session, user_id, upd)
        sub = await sb_get_subscriber(session, user_id)
        t_ui, m_ui = get_deals_settings_ui(sub)
        await edit_message(session, chat_id, msg_id, t_ui, m_ui)
        await tg_request(
            session,
            "answerCallbackQuery",
            {"callback_query_id": cb_id, "text": "⚡ Включены мгновенные акции!" if new_inst else "⏰ Акции переведены на расписание"},
        )
        return
    elif data == "dg_tech_toggle":
        await sb_ensure_subscriber(session, user)
        sub = await sb_get_subscriber(session, user_id)
        topics = _parse_topics(sub.get("digest_topics") if sub else None)
        if "tech" in topics:
            topics = [t for t in topics if t != "tech"]
            toast = "Рубрика «Железо и тесты» отключена"
        else:
            topics.append("tech")
            toast = "Рубрика «Железо и тесты» включена"
        await sb_update_subscriber(session, user_id, {"digest_topics": topics})
        sub = await sb_get_subscriber(session, user_id)
        t_ui, m_ui = get_tech_settings_ui(sub)
        await edit_message(session, chat_id, msg_id, t_ui, m_ui)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": toast})
        return
    elif data.startswith("dg_tech_prof:"):
        prof = data.split(":", 1)[1]
        await sb_ensure_subscriber(session, user)
        sub = await sb_get_subscriber(session, user_id)
        profs = _parse_profiles(sub.get("riding_profiles") if sub else None)
        if prof in profs and len(profs) > 1:
            profs = [p for p in profs if p != prof]
        elif prof in ("road", "gravel") and prof not in profs:
            profs.append(prof)
        await sb_update_subscriber(session, user_id, {"riding_profiles": profs})
        sub = await sb_get_subscriber(session, user_id)
        t_ui, m_ui = get_tech_settings_ui(sub)
        await edit_message(session, chat_id, msg_id, t_ui, m_ui)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Профиль железа обновлён"})
        return
    elif data == "dg_lc_toggle":
        await sb_ensure_subscriber(session, user)
        sub = await sb_get_subscriber(session, user_id)
        topics = _parse_topics(sub.get("digest_topics") if sub else None)
        if "local_clubs" in topics:
            topics = [t for t in topics if t != "local_clubs"]
            toast = "Клубы региона отключены"
        else:
            topics.append("local_clubs")
            toast = "Клубы региона включены"
        await sb_update_subscriber(session, user_id, {"digest_topics": topics})
        sub = await sb_get_subscriber(session, user_id)
        t_ui, m_ui = get_local_clubs_settings_ui(sub)
        await edit_message(session, chat_id, msg_id, t_ui, m_ui)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": toast})
        return
    elif data == "dg_toggle_en":
        await sb_ensure_subscriber(session, user)
        sub = await sb_get_subscriber(session, user_id)
        cur_en = True if not sub else bool(sub.get("digest_enabled", True))
        await sb_update_subscriber(session, user_id, {"digest_enabled": not cur_en})
        sub = await sb_get_subscriber(session, user_id)
        t_ui, m_ui = get_digest_settings_ui(sub)
        await edit_message(session, chat_id, msg_id, t_ui, m_ui)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Статус обновлён"})
        return
    elif data == "dg_hours":
        sub = await sb_get_subscriber(session, user_id)
        cur_h = int(sub.get("digest_hour", 10)) if sub else 10
        t_ui, m_ui = get_digest_hours_ui(cur_h)
        await edit_message(session, chat_id, msg_id, t_ui, m_ui)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data.startswith("dg_set_h:"):
        new_h = int(data.split(":", 1)[1])
        if new_h in DIGEST_HOURS:
            await sb_ensure_subscriber(session, user)
            await sb_update_subscriber(session, user_id, {"digest_hour": new_h})
        sub = await sb_get_subscriber(session, user_id)
        t_ui, m_ui = get_digest_settings_ui(sub)
        await edit_message(session, chat_id, msg_id, t_ui, m_ui)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": f"Время: {new_h:02d}:00 МСК"})
        return
    elif data == "dg_prof_menu":
        sub = await sb_get_subscriber(session, user_id)
        t_ui, m_ui = get_local_clubs_settings_ui(sub)
        await edit_message(session, chat_id, msg_id, t_ui, m_ui)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data.startswith("dg_prof_toggle:"):
        prof = data.split(":", 1)[1]
        await sb_ensure_subscriber(session, user)
        sub = await sb_get_subscriber(session, user_id)
        profs = _parse_profiles(sub.get("riding_profiles") if sub else None)
        if prof in profs and len(profs) > 1:
            profs = [p for p in profs if p != prof]
        elif prof in VALID_PROFILE_KEYS and prof not in profs:
            profs.append(prof)
        await sb_update_subscriber(session, user_id, {"riding_profiles": profs})
        sub = await sb_get_subscriber(session, user_id)
        t_ui, m_ui = get_local_clubs_settings_ui(sub)
        await edit_message(session, chat_id, msg_id, t_ui, m_ui)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Формат обновлён"})
        return
    elif data == "dg_reg_menu":
        sub = await sb_get_subscriber(session, user_id)
        cur_reg = (sub.get("region") if sub else None) or "sochi_abhazia"
        t_ui, m_ui = get_digest_region_ui(cur_reg)
        await edit_message(session, chat_id, msg_id, t_ui, m_ui)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data.startswith("dg_set_reg:"):
        new_reg = data.split(":", 1)[1]
        if new_reg in REGION_LABELS:
            await sb_ensure_subscriber(session, user)
            await sb_update_subscriber(session, user_id, {"region": new_reg})
        sub = await sb_get_subscriber(session, user_id)
        t_ui, m_ui = get_digest_settings_ui(sub)
        await edit_message(session, chat_id, msg_id, t_ui, m_ui)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": f"Регион: {REGION_LABELS.get(new_reg, new_reg)}"})
        return
    elif data.startswith("dg_set_reg_quick:"):
        new_reg = data.split(":", 1)[1].strip().lower()
        if new_reg in REGION_LABELS:
            await sb_ensure_subscriber(session, user)
            await sb_update_subscriber(session, user_id, {"region": new_reg})
            reg_lbl = REGION_LABELS[new_reg]
            await tg_request(
                session,
                "answerCallbackQuery",
                {"callback_query_id": cb_id, "text": f"📍 Основной регион: {reg_lbl}!", "show_alert": False},
            )
            await send_message(
                session,
                chat_id,
                f"📍 <b>Основной регион обновлён:</b> {html.escape(reg_lbl)}\n"
                "Теперь локальные выезды, вело-погода и дайджест будут подбираться по нему автоматически.",
                reply_markup={
                    "inline_keyboard": [
                        [
                            {"text": "🚀 Открыть Экосистему", "web_app": {"url": f"{MINIAPP_URL}/"}},
                            {"text": "🏠 Меню", "callback_data": "nav_overview"},
                        ]
                    ]
                },
                message_thread_id=thread_id,
            )
        else:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data == "ob_skip":
        sub = await sb_ensure_subscriber(session, user)
        await sb_update_subscriber(session, user_id, {"onboarding_done": True})
        t_ov, m_ov = get_overview_ui(_get_user_display_name(sub, user))
        has_w = await aggregator.sb_has_bonus_code(session, user_id, "welcome_1000")
        skip_note = (
            f"🎁 <b>Кстати, твой приветственный бонус +{_fmt_rub(WELCOME_BONUS_AMOUNT)} ₽ всё ещё ждёт тебя!</b>\n"
            "Забери его в любой момент за 15 секунд в разделе <b>«👤 Личный кабинет»</b>.\n\n"
            if not has_w
            else ""
        )
        await edit_message(session, chat_id, msg_id, skip_note + t_ov, m_ov)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data == "ob_name_keep":
        sub = await sb_ensure_subscriber(session, user)
        uname_ob = _get_user_display_name(sub, user)
        if uname_ob:
            await sb_update_subscriber(session, user_id, {"first_name": uname_ob})
        t_ui, m_ui = get_onboarding_step2_region_ui(uname_ob)
        await edit_message(session, chat_id, msg_id, t_ui, m_ui)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data.startswith("ob_reg:"):
        chosen_reg = data.split(":", 1)[1]
        sub = await sb_ensure_subscriber(session, user)
        if chosen_reg in REGION_LABELS:
            await sb_update_subscriber(session, user_id, {"region": chosen_reg})
        sub = await sb_get_subscriber(session, user_id) or sub
        profs = _parse_profiles(sub.get("riding_profiles") if sub else None)
        uname_ob = _get_user_display_name(sub, user)
        t_ui, m_ui = get_onboarding_step3_profile_ui(profs, uname_ob)
        await edit_message(session, chat_id, msg_id, t_ui, m_ui)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data.startswith("ob_prof:"):
        prof = data.split(":", 1)[1].strip().lower()
        sub = await sb_ensure_subscriber(session, user)
        profs = _parse_profiles(sub.get("riding_profiles") if sub else None)
        if prof in profs and len(profs) > 1:
            profs = [p for p in profs if p != prof]
        elif prof in VALID_PROFILE_KEYS and prof not in profs:
            profs.append(prof)
        await sb_update_subscriber(session, user_id, {"riding_profiles": profs})
        uname_ob = _get_user_display_name(sub, user)
        t_ui, m_ui = get_onboarding_step3_profile_ui(profs, uname_ob)
        await edit_message(session, chat_id, msg_id, t_ui, m_ui)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data == "ob_step4":
        sub = await sb_ensure_subscriber(session, user)
        profs = _parse_profiles(sub.get("riding_profiles") if sub else None)
        auto_topics = _derive_topics_from_profiles(profs)
        await sb_update_subscriber(session, user_id, {"digest_topics": auto_topics})
        uname_ob = _get_user_display_name(sub, user)
        t_ui, m_ui = get_onboarding_step4_digest_ui(auto_topics, uname_ob)
        await edit_message(session, chat_id, msg_id, t_ui, m_ui)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data == "ob_topics_manual":
        sub = await sb_ensure_subscriber(session, user)
        topics = _parse_topics(sub.get("digest_topics") if sub else None)
        t_ui, m_ui = get_onboarding_manual_topics_ui(topics)
        await edit_message(session, chat_id, msg_id, t_ui, m_ui)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data.startswith("ob_top:"):
        topic = data.split(":", 1)[1]
        sub = await sb_ensure_subscriber(session, user)
        topics = _parse_topics(sub.get("digest_topics") if sub else None)
        if topic in topics:
            topics = [t for t in topics if t != topic]
        elif topic in VALID_TOPIC_KEYS:
            topics.append(topic)
        await sb_update_subscriber(session, user_id, {"digest_topics": topics})
        t_ui, m_ui = get_onboarding_manual_topics_ui(topics)
        await edit_message(session, chat_id, msg_id, t_ui, m_ui)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data in ("ob_step4_keep", "ob_step3"):
        sub = await sb_ensure_subscriber(session, user)
        topics = _parse_topics(sub.get("digest_topics") if sub else None)
        uname_ob = _get_user_display_name(sub, user)
        t_ui, m_ui = get_onboarding_step4_digest_ui(topics, uname_ob)
        await edit_message(session, chat_id, msg_id, t_ui, m_ui)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data.startswith("ob_hour:"):
        choice = data.split(":", 1)[1]
        sub = await sb_ensure_subscriber(session, user)
        if choice == "off":
            await sb_update_subscriber(session, user_id, {"digest_enabled": False, "onboarding_done": True})
        elif choice.isdigit() and int(choice) in DIGEST_HOURS:
            await sb_update_subscriber(session, user_id, {"digest_enabled": True, "digest_hour": int(choice), "onboarding_done": True})
        else:
            await sb_update_subscriber(session, user_id, {"onboarding_done": True})
        if is_bday_promo_active():
            granted, new_bal, _ = await grant_bday_bonus_if_eligible(session, user_id)
            awarded_amt = BDAY_BONUS_AMOUNT
            awarded_note = " (действует 1 год)"
        else:
            has_bday = await aggregator.sb_has_bonus_code(session, user_id, BDAY_BONUS_CODE)
            if has_bday:
                granted, new_bal = False, await aggregator.sb_get_bonus_balance(session, user_id)
            else:
                granted, new_bal, _ = await aggregator.sb_grant_welcome_bonus(
                    session,
                    user_id,
                    WELCOME_BONUS_AMOUNT,
                    expires_days=90,
                )
            awarded_amt = WELCOME_BONUS_AMOUNT
            awarded_note = ""
        uname_ob = _get_user_display_name(sub, user)
        t_ov, m_ov = get_overview_ui(uname_ob, show_bday_btn=False)
        done_name = f", {html.escape(uname_ob)}" if uname_ob else ""
        bonus_line = (
            f"🎁 <b>На твой бонусный счёт начислено +{_fmt_rub(awarded_amt)} ₽{awarded_note}!</b> "
            f"(Баланс: {_fmt_rub(new_bal)} ₽ — смотри в «👤 Личный кабинет»)\n\n"
            if granted
            else ""
        )
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"✅ <b>Готово{done_name}, всё настроено под тебя!</b>\n\n{bonus_line}{t_ov}",
            m_ov,
        )
        await tg_request(
            session,
            "answerCallbackQuery",
            {"callback_query_id": cb_id, "text": f"🎁 +{_fmt_rub(awarded_amt)} ₽ начислены!" if granted else "Настройки сохранены!"},
        )
        return
    elif data == "dg_latest":
        await sb_ensure_subscriber(session, user)
        sub = await sb_get_subscriber(session, user_id)
        topics = _parse_topics(sub.get("digest_topics") if sub else None)
        user_region = (sub.get("region") if sub else None) or "sochi_abhazia"
        user_profiles = _parse_profiles(sub.get("riding_profiles") if sub else None)
        if not topics:
            await tg_request(
                session,
                "answerCallbackQuery",
                {"callback_query_id": cb_id, "text": "Сначала выбери хотя бы одну рубрику.", "show_alert": True},
            )
            return
        sent_map = _parse_last_sent_ids(sub.get("last_sent_ids") if sub else None)
        upd_fields: Dict[str, Any] = {}
        sent_any = False
        has_any_digest = False
        for topic in topics:
            if topic == "tech":
                tech_profs = [p for p in user_profiles if p in ("road", "gravel")] or ["road"]
                for t_prof in tech_profs:
                    latest = await sb_get_latest_digest(session, "tech", region=t_prof)
                    if not latest:
                        continue
                    has_any_digest = True
                    d_id = int(latest["id"])
                    sent_key = f"tech_{t_prof}"
                    if sent_map.get(sent_key, 0) >= d_id:
                        continue
                    pub_dt = _parse_iso_dt(latest.get("created_at"))
                    ok, _ = await send_digest_to_user(
                        session, chat_id, "tech", latest["content"],
                        published_at=pub_dt, user_profiles=user_profiles, tech_profile=t_prof, digest_id=d_id,
                    )
                    if ok:
                        sent_map[sent_key] = d_id
                        sent_any = True
                continue
            latest = await sb_get_latest_digest(session, topic, region=user_region)
            if not latest:
                continue
            has_any_digest = True
            d_id = int(latest["id"])
            last_id = sent_map.get(topic, 0)
            if topic == "road":
                last_id = max(last_id, int((sub or {}).get("last_sent_road_id") or 0))
            elif topic == "gravel":
                last_id = max(last_id, int((sub or {}).get("last_sent_gravel_id") or 0))
            if last_id >= d_id:
                continue
            pub_dt = _parse_iso_dt(latest.get("created_at"))
            ok, _ = await send_digest_to_user(
                session, chat_id, topic, latest["content"],
                published_at=pub_dt, user_profiles=user_profiles, digest_id=d_id,
            )
            if ok:
                sent_map[topic] = d_id
                if topic == "road":
                    upd_fields["last_sent_road_id"] = d_id
                elif topic == "gravel":
                    upd_fields["last_sent_gravel_id"] = d_id
                sent_any = True
        if sent_any:
            upd_fields["last_sent_ids"] = sent_map
            await sb_update_subscriber(session, user_id, upd_fields)
            toast_txt = "Свежий дайджест отправлен!"
        elif has_any_digest:
            toast_txt = "Все свежие выпуски уже у тебя! Чтобы перечитать прошлый — нажми «⏮ Прошлый выпуск»."
        else:
            toast_txt = "Свежих выпусков по выбранным темам пока нет."
        await tg_request(
            session,
            "answerCallbackQuery",
            {"callback_query_id": cb_id, "text": toast_txt, "show_alert": not sent_any},
        )
        return
    elif data == "dg_prev":
        await sb_ensure_subscriber(session, user)
        sub = await sb_get_subscriber(session, user_id)
        topics = _parse_topics(sub.get("digest_topics") if sub else None)
        user_region = (sub.get("region") if sub else None) or "sochi_abhazia"
        user_profiles = _parse_profiles(sub.get("riding_profiles") if sub else None)
        if not topics:
            await tg_request(
                session,
                "answerCallbackQuery",
                {"callback_query_id": cb_id, "text": "Сначала выбери хотя бы одну рубрику.", "show_alert": True},
            )
            return
        sent_any = False
        for topic in topics:
            if topic == "tech":
                tech_profs = [p for p in user_profiles if p in ("road", "gravel")] or ["road"]
                for t_prof in tech_profs:
                    latest = await sb_get_latest_digest(session, "tech", region=t_prof)
                    if latest:
                        pub_dt = _parse_iso_dt(latest.get("created_at"))
                        ok, _ = await send_digest_to_user(
                            session, chat_id, "tech", latest["content"],
                            published_at=pub_dt, user_profiles=user_profiles, tech_profile=t_prof, digest_id=int(latest["id"]),
                        )
                        if ok:
                            sent_any = True
                continue
            latest = await sb_get_latest_digest(session, topic, region=user_region)
            if latest:
                pub_dt = _parse_iso_dt(latest.get("created_at"))
                ok, _ = await send_digest_to_user(
                    session, chat_id, topic, latest["content"],
                    published_at=pub_dt, user_profiles=user_profiles, digest_id=int(latest["id"]),
                )
                if ok:
                    sent_any = True
        await tg_request(
            session,
            "answerCallbackQuery",
            {
                "callback_query_id": cb_id,
                "text": "Прошлый выпуск загружен!" if sent_any else "Опубликованных выпусков по выбранным темам пока нет.",
                "show_alert": not sent_any,
            },
        )
        return
    elif data == "nt_start":
        await sb_ensure_subscriber(session, user)
        nutrition.CALC_STATE[user_id] = {}
        t_ui, m_ui = nutrition.get_step1_format_ui()
        res_nt = await edit_message(session, chat_id, msg_id, t_ui, m_ui)
        if not res_nt.get("ok") and "message is not modified" not in str(res_nt.get("description") or "").lower():
            await send_message(session, chat_id, t_ui, reply_markup=m_ui, message_thread_id=thread_id)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data.startswith("nt_fmt:"):
        fmt_key = data.split(":", 1)[1]
        if fmt_key not in nutrition.RIDE_FORMATS:
            fmt_key = "med"
        st = nutrition.CALC_STATE.setdefault(user_id, {})
        st["fmt"] = fmt_key
        t_ui, m_ui = nutrition.get_step2_extra_ui(fmt_key)
        await edit_message(session, chat_id, msg_id, t_ui, m_ui)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data.startswith("nt_extra:"):
        raw_g = data.split(":", 1)[1]
        extra_g = int(raw_g) if raw_g.isdigit() else 0
        st = nutrition.CALC_STATE.setdefault(user_id, {})
        fmt_key = st.get("fmt") or "med"
        st["fmt"] = fmt_key
        st["extra"] = extra_g
        sub = await sb_get_subscriber(session, user_id)
        user_reg = (sub.get("region") if sub else None) or "sochi_abhazia"
        st["region"] = user_reg
        reg_lbl = REGION_LABELS.get(user_reg, REGION_LABELS["sochi_abhazia"])
        t_ui, m_ui = nutrition.get_step3_delivery_ui(fmt_key, extra_g, reg_lbl)
        await edit_message(session, chat_id, msg_id, t_ui, m_ui)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data.startswith("nt_mode:"):
        mode = data.split(":", 1)[1]
        if mode not in ("local", "delivery"):
            mode = "delivery"
        st = nutrition.CALC_STATE.setdefault(user_id, {})
        fmt_key = st.get("fmt") or "med"
        extra_g = int(st.get("extra", 0))
        sub = await sb_get_subscriber(session, user_id)
        user_reg = (sub.get("region") if sub else None) or "sochi_abhazia"
        st["region"] = user_reg
        st["mode"] = mode
        partners = await nutrition.sb_get_partners(session)
        products = await nutrition.sb_get_products(session)
        matched, fb_delivery = nutrition.filter_relevant_products(partners, products, user_reg, mode)
        st["eff_mode"] = "delivery" if fb_delivery else mode
        reg_lbl = REGION_LABELS.get(user_reg, REGION_LABELS["sochi_abhazia"])
        t_ui, m_ui = nutrition.get_step4_products_ui(fmt_key, extra_g, mode, reg_lbl, matched, fb_delivery)
        await edit_message(session, chat_id, msg_id, t_ui, m_ui)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data.startswith("nt_prod:") or data == "nt_caff_toggle":
        st = nutrition.CALC_STATE.setdefault(user_id, {})
        if data.startswith("nt_prod:"):
            st["prod_code"] = data.split(":", 1)[1]
            st["with_caff"] = False
        else:
            st["with_caff"] = not bool(st.get("with_caff", False))
        prod_code = st.get("prod_code")
        fmt_key = st.get("fmt") or "med"
        extra_g = int(st.get("extra", 0))
        user_reg = st.get("region") or "sochi_abhazia"
        eff_mode = st.get("eff_mode") or st.get("mode") or "delivery"

        partners = await nutrition.sb_get_partners(session)
        products = await nutrition.sb_get_products(session)
        partner_map = {p["partner_code"]: p for p in partners}
        prod = next((p for p in products if p.get("code") == prod_code), None)
        if not prod:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Позиция не найдена, пересчитай заново.", "show_alert": True})
            return
        partner = partner_map.get(prod["partner_code"]) or {"partner_code": prod["partner_code"], "title": prod["partner_code"]}
        caff_candidates = [p for p in products if p.get("texture") == "caffeine" and p.get("partner_code") == prod["partner_code"]]
        if not caff_candidates:
            caff_candidates = [p for p in products if p.get("texture") == "caffeine"]
        caff_prod = caff_candidates[0] if (st.get("with_caff") and caff_candidates) else None

        plan = nutrition.calculate_plan(fmt_key, extra_g, prod, caffeine_product=caff_prod)
        reg_lbl = REGION_LABELS.get(user_reg, REGION_LABELS["sochi_abhazia"])
        t_ui, m_ui = nutrition.get_result_ui(
            plan=plan,
            product=prod,
            partner=partner,
            region=user_reg,
            region_label=reg_lbl,
            delivery_mode=eff_mode,
            caffeine_product=caff_prod,
            has_caffeine_option=bool(caff_candidates),
        )
        await edit_message(session, chat_id, msg_id, t_ui, m_ui)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif data == "nt_order":
        st = nutrition.CALC_STATE.get(user_id)
        if not st or not st.get("prod_code"):
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Сессия расчёта истекла, нажми «Заново».", "show_alert": True})
            return
        fmt_key = st.get("fmt") or "med"
        extra_g = int(st.get("extra", 0))
        user_reg = st.get("region") or "sochi_abhazia"
        eff_mode = st.get("eff_mode") or st.get("mode") or "delivery"
        prod_code = st["prod_code"]

        partners = await nutrition.sb_get_partners(session)
        products = await nutrition.sb_get_products(session)
        partner_map = {p["partner_code"]: p for p in partners}
        prod = next((p for p in products if p.get("code") == prod_code), None)
        if not prod:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Товар не найден.", "show_alert": True})
            return
        partner = partner_map.get(prod["partner_code"]) or {"partner_code": prod["partner_code"], "title": prod["partner_code"]}
        caff_candidates = [p for p in products if p.get("texture") == "caffeine" and p.get("partner_code") == prod["partner_code"]]
        if not caff_candidates:
            caff_candidates = [p for p in products if p.get("texture") == "caffeine"]
        caff_prod = caff_candidates[0] if (st.get("with_caff") and caff_candidates) else None

        plan = nutrition.calculate_plan(fmt_key, extra_g, prod, caffeine_product=caff_prod)
        reg_lbl = REGION_LABELS.get(user_reg, REGION_LABELS["sochi_abhazia"])
        mode_lbl = "Локальная выдача / на месте" if eff_mode == "local" else "Доставка"
        uname = f"@{user['username']}" if user.get("username") else html.escape(user.get("first_name", "Райдер"))

        caff_title_esc = html.escape(caff_prod["title"]) if caff_prod else ""
        caff_txt = f"\n• Буст: 1 пач. × {caff_title_esc} ({caff_prod['price_rub']} ₽)" if caff_prod else ""
        lead_text = (
            f"⚡ <b>Заявка на питание из Abhaz Band Hub</b>\n\n"
            f"• Партнёр: <b>{html.escape(partner.get('title', ''))}</b>\n"
            f"• Райдер: {uname} (ID: <code>{user_id}</code>)\n"
            f"• Регион: <b>{html.escape(reg_lbl)}</b>\n"
            f"• Получение: <b>{mode_lbl}</b>\n"
            f"• Формат: {html.escape(plan['fmt']['label'])} ({plan['target_g_h']} г/ч)\n\n"
            f"<b>Состав подбора:</b>\n"
            f"• База: {html.escape(prod['title'])} — {plan['packs_needed']} пач. ({html.escape(prod.get('format_label', ''))}){caff_txt}\n"
            f"💰 <b>Ориентировочно: {plan['est_sum']} ₽</b>"
        )

        target_tg_id, is_admin_route = nutrition.resolve_lead_recipient(partner, user_reg, eff_mode, ADMIN_ID)
        if not is_admin_route:
            res_send = await send_message(session, target_tg_id, lead_text)
            if not res_send.get("ok"):
                target_tg_id = ADMIN_ID
                is_admin_route = True
                lead_text += "\n\n<i>⚠️ Не удалось доставить напрямую продавцу (он не запускал бота) — переслано админу.</i>"
                await send_message(session, ADMIN_ID, lead_text, message_thread_id=LEADS_TOPIC_ID)
        else:
            if partner.get("partner_code") != "abhaz_gel" and not (eff_mode == "local" and user_reg == "sochi_abhazia") and not partner.get("seller_telegram_id"):
                lead_text += f"\n\n<i>ℹ️ Продавец <code>{html.escape(partner.get('partner_code', ''))}</code> пока не привязан — подключи через /set_partner_tg.</i>"
            await send_message(session, ADMIN_ID, lead_text, message_thread_id=LEADS_TOPIC_ID)

        await nutrition.sb_save_lead(
            session=session,
            partner_code=partner.get("partner_code", ""),
            user_id=user_id,
            username=user.get("username") or "",
            region=user_reg,
            delivery_mode=eff_mode,
            summary_text=f"{prod['title']} x{plan['packs_needed']}" + (f" + {caff_prod['title']}" if caff_prod else ""),
            est_sum_rub=plan["est_sum"],
            sent_to_tg_id=target_tg_id,
        )

        confirm_rows: List[List[Dict[str, Any]]] = []
        shop_url = (partner.get("shop_url") or "").strip()
        if shop_url:
            confirm_rows.append([{"text": f"🛒 Перейти на сайт {partner.get('title', '')}", "url": shop_url}])
        confirm_rows.append([{"text": "🔄 Новый расчёт", "callback_data": "nt_start"}])
        confirm_rows.append([{"text": "⬅️ В меню дайджеста", "callback_data": "dg_menu"}])

        caff_confirm = f" + {caff_title_esc}" if caff_prod else ""
        delivery_word = "выдачи" if eff_mode == "local" else "доставки"
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"✅ <b>Заявка на питание отправлена!</b>\n\n"
            f"• Набор: <b>{html.escape(prod['title'])}</b> ({plan['packs_needed']} пач.){caff_confirm}\n"
            f"• Ориентировочно: <b>{plan['est_sum']} ₽</b>\n\n"
            f"Продавец свяжется с тобой в Telegram для подтверждения наличия и {delivery_word}.",
            {"inline_keyboard": confirm_rows},
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Заявка отправлена!"})
        return
    elif user_id == ADMIN_ID and data == "adm_usr_home":
        PENDING_INPUT.pop(user_id, None)
        t_u, m_u = await build_admin_riders_home_ui(session)
        await edit_message(session, chat_id, msg_id, t_u, m_u)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data == "adm_usr_search":
        PENDING_INPUT[user_id] = {"mode": "adm_usr_search"}
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Жду имя, @username или ID"})
        await send_message(
            session,
            chat_id,
            "🔍 <b>Поиск райдера</b>\n\nНапиши <code>@username</code>, имя или числовой <code>Telegram ID</code>:",
            reply_markup={"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": "adm_usr_cancel"}]]},
            message_thread_id=thread_id,
        )
        return
    elif user_id == ADMIN_ID and data == "adm_usr_cancel":
        PENDING_INPUT.pop(user_id, None)
        await edit_message(session, chat_id, msg_id, "❌ Поиск отменён.", {"inline_keyboard": [[{"text": "👥 К райдерам", "callback_data": "adm_usr_home"}]]})
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data.startswith("adm_usr_view:"):
        PENDING_INPUT.pop(user_id, None)
        uid_s = data.split(":", 1)[1].strip()
        if not uid_s.isdigit():
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Некорректный ID", "show_alert": True})
            return
        t_c, m_c = await build_admin_rider_card_ui(session, int(uid_s))
        await edit_message(session, chat_id, msg_id, t_c, m_c)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data.startswith("adm_usr_lead:"):
        uid_s = data.split(":", 1)[1].strip()
        if not uid_s.isdigit():
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Некорректный ID", "show_alert": True})
            return
        t_c, m_c = await build_admin_rider_card_ui(session, int(uid_s))
        await send_message(session, chat_id, t_c, reply_markup=m_c, message_thread_id=thread_id)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Открыта карточка райдера"})
        return
    elif user_id == ADMIN_ID and data.startswith("adm_disc_set:"):
        parts = data.split(":")
        if len(parts) != 3 or not parts[1].isdigit() or not parts[2].isdigit():
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
            return
        t_uid = int(parts[1])
        new_pct = int(parts[2])
        ok_d = await sb_update_subscriber(session, t_uid, {"club_discount_pct": new_pct})
        if not ok_d:
            await tg_request(
                session,
                "answerCallbackQuery",
                {
                    "callback_query_id": cb_id,
                    "text": "Не удалось сохранить. Добавь колонку club_discount_pct в Supabase!",
                    "show_alert": True,
                },
            )
            return
        lvl_lbl = kit_order.format_club_level(new_pct)
        if new_pct > 0:
            try:
                await send_message(
                    session,
                    t_uid,
                    f"🎉 <b>Поздравляем! Твой статус в Abhaz Band обновлён:</b>\n\n"
                    f"• Новый уровень: <b>{html.escape(lvl_lbl)}</b>\n"
                    f"• Клубная скидка <b>−{new_pct}%</b> теперь автоматически применяется при заказе велоформы в боте!",
                    reply_markup={
                        "inline_keyboard": [
                            [{"text": "👕 Заказать велоформу со скидкой", "callback_data": "kit_start"}],
                            [{"text": "👤 Личный кабинет", "callback_data": "pf_home"}],
                        ]
                    },
                )
            except Exception:
                pass
        t_card, m_card = await build_admin_rider_card_ui(session, t_uid)
        await edit_message(session, chat_id, msg_id, f"✅ <b>Статус обновлён: {html.escape(lvl_lbl)}</b>\n\n{t_card}", m_card)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": f"Установлено: {lvl_lbl}"})
        return
    elif user_id == ADMIN_ID and data.startswith("adm_bn_q:"):
        parts = data.split(":", 2)
        if len(parts) != 3 or not parts[1].isdigit():
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Некорректные параметры", "show_alert": True})
            return
        t_uid = int(parts[1])
        try:
            delta = int(parts[2])
        except ValueError:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Некорректная сумма", "show_alert": True})
            return
        note = "Начисление от клуба Abhaz Band" if delta > 0 else "Списание бонусов Abhaz Band"
        ok_b, new_bal, msg_b = await aggregator.sb_adjust_bonus(
            session,
            t_uid,
            delta,
            note=note,
            code="admin_adjust",
            expires_days=90 if delta > 0 else None,
        )
        if not ok_b:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": msg_b[:140], "show_alert": True})
            return
        sign = f"+{_fmt_rub(delta)}" if delta > 0 else f"−{_fmt_rub(abs(delta))}"
        try:
            await send_message(
                session,
                t_uid,
                f"💰 <b>Обновление бонусного счёта Abhaz Band</b>\n\n"
                f"• Операция: <b>{sign} ₽</b> ({html.escape(note)})\n"
                f"• Текущий баланс: <b>{_fmt_rub(new_bal)} ₽</b>",
                reply_markup={"inline_keyboard": [[{"text": "👤 Открыть Личный кабинет", "callback_data": "pf_home"}]]},
            )
        except Exception:
            pass
        t_c, m_c = await build_admin_rider_card_ui(session, t_uid)
        await edit_message(session, chat_id, msg_id, f"✅ <b>Выполнено: {sign} ₽</b>\n\n{t_c}", m_c)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": f"{sign} ₽ (баланс: {_fmt_rub(new_bal)} ₽)"})
        return
    elif user_id == ADMIN_ID and data.startswith("adm_bn_custom:"):
        uid_s = data.split(":", 1)[1].strip()
        if not uid_s.isdigit():
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Некорректный ID", "show_alert": True})
            return
        t_uid = int(uid_s)
        PENDING_INPUT[user_id] = {"mode": "adm_bn_custom", "target_uid": t_uid}
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Жду сумму и комментарий"})
        await send_message(
            session,
            chat_id,
            f"✏️ <b>Изменение бонусов для <code>{t_uid}</code></b>\n\n"
            "Напиши сумму и комментарий следующим сообщением:\n"
            "• Списать: <code>-700 Оплата мерча Велоуют</code>\n"
            "• Начислить: <code>+500 За приведённого друга</code>",
            reply_markup={"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": f"adm_usr_view:{t_uid}"}]]},
            message_thread_id=thread_id,
        )
        return
    elif user_id == ADMIN_ID and data == "adm_slot_pay_all":
        PENDING_INPUT.pop(user_id, None)
        t_all, m_all = await build_admin_slot_payments_overview_ui(session)
        await edit_message(session, chat_id, msg_id, t_all, m_all)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data.startswith("adm_sp_pick:"):
        uid_s = data.split(":", 1)[1].strip()
        if not uid_s.isdigit():
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Некорректный ID", "show_alert": True})
            return
        t_uid = int(uid_s)
        slots_u = await aggregator.sb_list_user_slots(session, t_uid, status="confirmed", limit=15)
        kb_p: List[List[Dict[str, Any]]] = []
        for s in slots_u:
            sid = int(s["id"])
            stitle = (s.get("slot_title") or s.get("slot_id") or "")[:28]
            spaid = int(s.get("paid_amount") or 0)
            stot = int(s.get("total_amount") or 0)
            lbl = f"{stitle} ({_fmt_rub(spaid)}/{_fmt_rub(stot)} ₽)" if stot > 0 else stitle
            kb_p.append([{"text": f"💳 {lbl}", "callback_data": f"adm_sp_view:{sid}"}])
        kb_p.append([{"text": "⬅️ К карточке райдера", "callback_data": f"adm_usr_view:{t_uid}"}])
        await edit_message(session, chat_id, msg_id, "💳 <b>Выбери слот для учёта оплаты:</b>", {"inline_keyboard": kb_p})
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data.startswith("adm_sp_view:"):
        PENDING_INPUT.pop(user_id, None)
        sid_s = data.split(":", 1)[1].strip()
        if not sid_s.isdigit():
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Некорректный слот", "show_alert": True})
            return
        t_sp, m_sp = await build_admin_slot_payment_ui(session, int(sid_s))
        await edit_message(session, chat_id, msg_id, t_sp, m_sp)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data.startswith("adm_sp_terms:"):
        sid_s = data.split(":", 1)[1].strip()
        if not sid_s.isdigit():
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Некорректный слот", "show_alert": True})
            return
        sid = int(sid_s)
        PENDING_INPUT[user_id] = {"mode": "adm_sp_terms", "slot_row_id": sid}
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Жду стоимость и тариф"})
        await send_message(
            session,
            chat_id,
            "✏️ <b>Задать общую стоимость и тариф</b>\n\n"
            "Напиши одной строкой сумму и (опционально) описание тарифа:\n"
            "<i>Пример:</i> <code>95000 Одноместное размещение</code>",
            reply_markup={"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": f"adm_sp_view:{sid}"}]]},
            message_thread_id=thread_id,
        )
        return
    elif user_id == ADMIN_ID and data.startswith("adm_sp_add:"):
        sid_s = data.split(":", 1)[1].strip()
        if not sid_s.isdigit():
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Некорректный слот", "show_alert": True})
            return
        sid = int(sid_s)
        PENDING_INPUT[user_id] = {"mode": "adm_sp_add", "slot_row_id": sid}
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Жду сумму оплаты"})
        await send_message(
            session,
            chat_id,
            "➕ <b>Внести оплату по слоту</b>\n\n"
            "Напиши сумму и комментарий (райдер сразу получит уведомление в ЛС):\n"
            "• <code>75000 Предоплата</code>\n"
            "• <code>20000 Доплата остатка</code>\n"
            "• <code>-5000 Корректировка</code>",
            reply_markup={"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": f"adm_sp_view:{sid}"}]]},
            message_thread_id=thread_id,
        )
        return
    elif user_id == ADMIN_ID and data.startswith("adm_sp_close:"):
        sid_s = data.split(":", 1)[1].strip()
        if not sid_s.isdigit():
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Некорректный слот", "show_alert": True})
            return
        sid = int(sid_s)
        slot_cur = await aggregator.sb_get_user_slot_by_id(session, sid)
        if not slot_cur:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Слот не найден", "show_alert": True})
            return
        rem = max(0, int(slot_cur.get("total_amount") or 0) - int(slot_cur.get("paid_amount") or 0))
        if rem <= 0:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Остаток уже равен 0 ₽!", "show_alert": True})
            return
        ok_p, updated_slot, msg_p = await aggregator.sb_add_slot_payment(session, sid, rem, note="Доплата остатка")
        if not ok_p or not updated_slot:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": msg_p[:140], "show_alert": True})
            return
        await _notify_rider_slot_payment(session, updated_slot, rem, "Доплата остатка")
        t_sp, m_sp = await build_admin_slot_payment_ui(session, sid)
        await edit_message(session, chat_id, msg_id, f"✅ <b>Остаток {_fmt_rub(rem)} ₽ закрыт, уведомление отправлено райдеру!</b>\n\n{t_sp}", m_sp)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Остаток закрыт!"})
        return
    elif user_id == ADMIN_ID and data == "adm_bonus_log":
        t_log, m_log = await build_admin_bonus_log_ui(session)
        await edit_message(session, chat_id, msg_id, t_log, m_log)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data == "adm_bd_list":
        t_bd, m_bd = await build_admin_buddies_ui(session)
        await edit_message(session, chat_id, msg_id, t_bd, m_bd)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data.startswith("adm_bd_del:"):
        bid_s = data.split(":", 1)[1].strip()
        if bid_s.isdigit():
            await aggregator.sb_cancel_ride_buddy(session, int(bid_s), user_id=None)
        t_bd, m_bd = await build_admin_buddies_ui(session)
        await edit_message(session, chat_id, msg_id, "🗑 Заявка удалена.\n\n" + t_bd, m_bd)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "🗑 Удалено"})
        return
    elif user_id == ADMIN_ID and data == "nt_admin_leads":
        partners, leads = await nutrition.sb_get_leads_stats(session)
        rep = nutrition.build_admin_leads_report(partners, leads)
        await edit_message(
            session,
            chat_id,
            msg_id,
            rep,
            {"inline_keyboard": [[{"text": "⬅️ Назад в панель", "callback_data": "sys_status"}]]},
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data == "ag_collect":
        c_txt, c_kb = await build_collect_menu_ui(session)
        await edit_message(session, chat_id, msg_id, c_txt, c_kb)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data.startswith("ag_collect_go:"):
        target_key = data.split(":", 1)[1].strip().lower()
        if aggregator.is_collect_running():
            await tg_request(
                session,
                "answerCallbackQuery",
                {"callback_query_id": cb_id, "text": "⏳ Сбор уже идёт, подожди 15–20 сек.", "show_alert": True},
            )
            return
        if target_key == "all":
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Запускаю полный сбор…"})
            await send_message(session, chat_id, "⏳ Сканирую все источники и собираю черновики через Gemini…", message_thread_id=thread_id)
            await run_aggregator_and_notify(session, chat_id=chat_id, thread_id=thread_id, silent_if_empty=False, topic_filter=None)
            return
        if target_key in COLLECT_TOPIC_LABELS:
            lbl = COLLECT_TOPIC_LABELS[target_key]
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": f"Собираю: {lbl}"})
            await send_message(session, chat_id, f"⏳ Собираю черновик по теме <b>{html.escape(lbl)}</b>…", message_thread_id=thread_id)
            await run_aggregator_and_notify(session, chat_id=chat_id, thread_id=thread_id, silent_if_empty=False, topic_filter=target_key)
            return
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Неизвестная рубрика"})
        return
    elif user_id == ADMIN_ID and data.startswith("ag_reparse_topic:"):
        target_key = data.split(":", 1)[1].strip().lower()
        if target_key not in COLLECT_TOPIC_LABELS:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Неизвестная рубрика"})
            return
        if aggregator.is_collect_running():
            await tg_request(
                session,
                "answerCallbackQuery",
                {"callback_query_id": cb_id, "text": "⏳ Сбор уже идёт, подожди 15–20 сек.", "show_alert": True},
            )
            return
        lbl = COLLECT_TOPIC_LABELS[target_key]
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": f"Сбрасываю курсоры: {lbl}"})
        ok_rst, rst_cnt = await aggregator.sb_reset_topic_cursors(session, target_key)
        if not ok_rst:
            await send_message(session, chat_id, "⚠️ Не удалось сбросить курсоры по теме.", message_thread_id=thread_id)
            return
        await send_message(
            session,
            chat_id,
            f"⏳ Курсоры по теме <b>{html.escape(lbl)}</b> сброшены ({rst_cnt} ист.). Запускаю пересбор…",
            message_thread_id=thread_id,
        )
        await run_aggregator_and_notify(session, chat_id=chat_id, thread_id=thread_id, silent_if_empty=False, topic_filter=target_key)
        return
    elif user_id == ADMIN_ID and data == "ag_reparse_ask":
        await edit_message(
            session,
            chat_id,
            msg_id,
            "🔁 <b>Пересобрать все новости заново?</b>\n\n"
            "Бот сбросит курсоры (<code>last_post_id = 0</code>) у всех активных источников, "
            "возьмёт до 5 последних актуальных постов с каждого и соберёт свежие черновики.",
            {
                "inline_keyboard": [
                    [
                        {"text": "✅ Да, пересобрать всё", "callback_data": "ag_reparse_go"},
                        {"text": "❌ Отмена", "callback_data": "ag_sources"},
                    ]
                ]
            },
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data == "ag_reparse_go":
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Сбрасываю курсоры…"})
        ok_rst, err_rst = await aggregator.sb_reset_all_cursors(session)
        if not ok_rst:
            await edit_message(session, chat_id, msg_id, f"⚠️ Не удалось сбросить курсоры:\n<code>{html.escape(err_rst)}</code>")
            return
        await edit_message(session, chat_id, msg_id, "⏳ Курсоры сброшены! Сканирую все источники и собираю свежие черновики…")
        await run_aggregator_and_notify(session, chat_id=chat_id, thread_id=thread_id, silent_if_empty=False)
        return
    elif user_id == ADMIN_ID and data == "adm_rem_toggle":
        global ADMIN_REMINDER_ENABLED
        ADMIN_REMINDER_ENABLED = not ADMIN_REMINDER_ENABLED
        rem_txt, rem_kb = await build_admin_daily_reminder_ui(session)
        await edit_message(session, chat_id, msg_id, rem_txt, rem_kb)
        await tg_request(
            session,
            "answerCallbackQuery",
            {
                "callback_query_id": cb_id,
                "text": "🔔 Напоминалка в 08:30 включена!" if ADMIN_REMINDER_ENABLED else "🔕 Напоминалка отключена",
            },
        )
        return
    elif user_id == ADMIN_ID and data == "ag_drafts":
        drafts = await aggregator.sb_list_pending_drafts(session, limit=25)
        pub_today = await sb_get_today_published_keys(session) if drafts else set()
        d_txt, d_kb = _build_pending_drafts_ui(drafts, published_today=pub_today, show_all=False)
        await edit_message(session, chat_id, msg_id, d_txt, d_kb)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data == "ag_drafts_all":
        drafts = await aggregator.sb_list_pending_drafts(session, limit=25)
        pub_today = await sb_get_today_published_keys(session) if drafts else set()
        d_txt, d_kb = _build_pending_drafts_ui(drafts, published_today=pub_today, show_all=True)
        await edit_message(session, chat_id, msg_id, d_txt, d_kb)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data == "dg_sent_list":
        recents = await sb_list_recent_digests(session, limit=12)
        r_txt, r_kb = _build_recent_digests_ui(recents)
        await edit_message(session, chat_id, msg_id, r_txt, r_kb)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data.startswith("dg_sent_view:"):
        d_id_s = data.split(":", 1)[1].strip()
        if not d_id_s.isdigit():
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Некорректный ID", "show_alert": True})
            return
        row = await sb_get_digest_by_id(session, int(d_id_s))
        if not row:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Выпуск не найден", "show_alert": True})
            return
        topic = row.get("topic") or "road"
        reg = row.get("region") or "all"
        t_prof = reg if (topic == "tech" and reg in ("road", "gravel")) else None
        pub_dt = _parse_iso_dt(row.get("created_at"))
        dt_str = pub_dt.strftime("%d.%m.%Y %H:%M МСК") if pub_dt else "неизвестно"
        meta_line = (
            f"• Профиль: <b>{html.escape(TECH_PROFILE_LABELS.get(t_prof, t_prof))}</b>"
            if t_prof
            else f"• Регион: <b>{html.escape(format_regions_label(reg))}</b>"
        )
        formatted = format_digest_text(topic, row.get("content") or "", published_at=pub_dt, tech_profile=t_prof)
        header = (
            f"📚 <b>Опубликованный выпуск #{row['id']}</b>\n"
            f"• Дата: <b>{html.escape(dt_str)}</b>\n"
            f"{meta_line}\n\n"
        )
        await edit_message(
            session,
            chat_id,
            msg_id,
            header + formatted,
            {
                "inline_keyboard": [
                    [{"text": "⬅️ К списку выпусков", "callback_data": "dg_sent_list"}],
                    [{"text": "🏠 В панель", "callback_data": "sys_status"}],
                ]
            },
            link_preview_options=build_digest_cover_preview(topic),
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data.startswith("ag_cmp_last:"):
        d_id_s = data.split(":", 1)[1].strip()
        if not d_id_s.isdigit():
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Некорректный ID", "show_alert": True})
            return
        draft = await aggregator.sb_get_draft(session, int(d_id_s))
        if not draft:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Черновик не найден", "show_alert": True})
            return
        topic = _canonical_digest_topic(draft.get("topic") or "road")
        reg = draft.get("region") or "all"
        lookup_reg = reg if (topic == "tech" and reg in ("road", "gravel")) else (None if reg == "all" else reg.split(",")[0].strip())
        latest = await sb_get_latest_digest(session, topic, region=lookup_reg)
        if not latest:
            await tg_request(
                session,
                "answerCallbackQuery",
                {"callback_query_id": cb_id, "text": "По этой рубрике ещё не было опубликованных выпусков.", "show_alert": True},
            )
            return
        pub_dt = _parse_iso_dt(latest.get("created_at"))
        dt_str = pub_dt.strftime("%d.%m.%Y %H:%M МСК") if pub_dt else "неизвестно"
        t_prof = (latest.get("region") if (topic == "tech" and latest.get("region") in ("road", "gravel")) else None)
        formatted = format_digest_text(topic, latest.get("content") or "", published_at=pub_dt, tech_profile=t_prof)
        header = (
            f"🔍 <b>Последний опубликованный выпуск #{latest['id']}</b> (уже в базе digests, для сравнения с черновиком #{d_id_s})\n"
            f"• Опубликован: <b>{html.escape(dt_str)}</b>\n\n"
        )
        await send_message(
            session,
            chat_id,
            header + formatted,
            message_thread_id=thread_id,
            link_preview_options=build_digest_cover_preview(topic),
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": f"Показан прошлый выпуск #{latest['id']}"})
        return
    elif user_id == ADMIN_ID and data.startswith("ag_open_draft:"):
        draft_id = int(data.split(":", 1)[1])
        draft = await aggregator.sb_get_draft(session, draft_id)
        if not draft:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Черновик не найден", "show_alert": True})
            return
        topic = draft["topic"]
        reg = draft.get("region") or "all"
        reg_label = format_regions_label(reg)
        formatted = format_digest_text(topic, draft.get("content") or "")
        draft_kind_lbl = "🔥 Срочный черновик (1–3 дня)" if topic == "deals_urgent" else "🤖 Черновик дайджеста"
        header = (
            f"<b>{draft_kind_lbl} #{draft_id}</b>\n"
            f"• Регион: <b>{html.escape(reg_label)}</b>\n\n"
        )
        kb = aggregator.draft_review_keyboard(draft_id)
        kb["inline_keyboard"].append([{"text": "⬅️ К списку черновиков", "callback_data": "ag_drafts"}])
        await edit_message(
            session,
            chat_id,
            msg_id,
            header + formatted,
            kb,
            link_preview_options=build_digest_cover_preview(topic),
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data == "ag_skip_all_ask":
        await edit_message(
            session,
            chat_id,
            msg_id,
            "⚠️ <b>Пропустить все ожидающие черновики?</b>\nОни будут отмечены как отклонённые и исчезнут из списка.",
            {
                "inline_keyboard": [
                    [
                        {"text": "✅ Да, очистить все", "callback_data": "ag_skip_all_go"},
                        {"text": "❌ Отмена", "callback_data": "ag_drafts"},
                    ]
                ]
            },
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data == "ag_skip_all_go":
        await aggregator.sb_reject_all_pending_drafts(session)
        d_txt, d_kb = _build_pending_drafts_ui([])
        await edit_message(session, chat_id, msg_id, "🗑 <b>Все ожидающие черновики очищены.</b>\n\n" + d_txt, d_kb)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Очищено!"})
        return
    elif user_id == ADMIN_ID and data == "ag_sources":
        srcs = await aggregator.sb_list_sources(session, active_only=False)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        topics_cheat = "• <code>auto</code> — 🤖 Авто-распределение (ИИ сам разложит по рубрикам)\n" + "\n".join(
            f"• <code>{k}</code> — {em} {html.escape(t)}" for k, em, t in DIGEST_TOPICS
        )
        regions_cheat = "• <code>all</code> — Все регионы\n" + "\n".join(
            f"• <code>{k}</code> — {html.escape(lbl)}" for k, lbl in DIGEST_REGIONS
        )
        cheatsheet = (
            "\n\n📌 <b>Памятка добавления:</b>\n"
            "<code>/add_source канал рубрика [регион]</code>\n"
            "<i>(можно @канал или ссылку https://t.me/канал без @)</i>\n\n"
            f"<b>Рубрики:</b>\n{topics_cheat}\n\n"
            f"<b>Регионы:</b>\n{regions_cheat}"
        )
        if not srcs:
            txt_s = "📡 <b>Источников пока нет.</b>" + cheatsheet
        else:
            lines = ["📡 <b>Каналы-источники:</b>\n"]
            for s in srcs:
                em, t_title = ("🤖", "Авто-распределение") if s["topic"] == "auto" else TOPIC_META.get(s["topic"], ("📰", s["topic"]))
                reg = s.get("region") or "all"
                reg_lbl = format_regions_label(reg)
                st = s.get("source_type") or "channel"
                kind_tag = (" [чат]" if st == "chat" else (" [RSS]" if st == "rss" else "")) + (" 💼" if (s.get("custom_prompt") or "").strip() else "")
                src_lbl = aggregator.format_source_label(s["channel_username"], st)
                lines.append(f"• <code>{html.escape(src_lbl)}</code>{kind_tag} — {em} {html.escape(t_title)} ({html.escape(reg_lbl)})")
            lines.append("\n<i>Удалить: /del_source @канал</i>")
            txt_s = "\n".join(lines) + cheatsheet
        src_kb_rows: List[List[Dict[str, Any]]] = [
            [
                {"text": "🔄 Собрать черновики", "callback_data": "ag_collect"},
                {"text": "🔁 Пересобрать всё", "callback_data": "ag_reparse_ask"},
            ],
            [{"text": "🌐 Подключить базу RSS (СМИ + GCN)", "callback_data": "ag_seed_rss"}],
            [
                {"text": "➕ Добавить канал", "callback_data": "ag_add_start"},
                *( [{"text": "🗑 Удалить источник", "callback_data": "ag_del_menu"}] if srcs else [] ),
            ],
        ]
        src_kb_rows.append([{"text": "⬅️ Назад в панель", "callback_data": "sys_status"}])
        await edit_message(
            session,
            chat_id,
            msg_id,
            txt_s,
            {"inline_keyboard": src_kb_rows},
        )
        return
    elif user_id == ADMIN_ID and data.startswith("ag_pub_sched:"):
        draft_id = int(data.split(":", 1)[1])
        draft = await aggregator.sb_get_draft(session, draft_id)
        if not draft:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Черновик не найден", "show_alert": True})
            return
        pub_topic = _canonical_digest_topic(draft["topic"])
        row, err = await sb_save_digest(session, pub_topic, draft["content"], region=draft.get("region") or "all")
        if not row:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": f"Ошибка: {err[:100]}", "show_alert": True})
            return
        await aggregator.sb_update_draft_status(session, draft_id, "approved")
        await sb_cleanup_old_digests(session)
        extra_inst_note = ""
        if pub_topic == "deals":
            now_h = datetime.datetime.now(MSK_TZ).hour
            if 9 <= now_h < 22:
                i_sent, i_blk = await deliver_digest_batch(session, "deals", row, max_hour=None, instant_only=True)
                extra_inst_note = f"\n⚡ Мгновенно доставлено (тумблер «Мгновенно»): <b>{i_sent}</b>"
            else:
                extra_inst_note = "\n🌙 Тихий час (22:00–09:00 МСК): подписчики с «⚡ Мгновенно» получат выпуск в 09:00."
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"✅ <b>Черновик #{draft_id} опубликован в расписание!</b>\n"
            f"Выпуск #<code>{row['id']}</code> доставится подписчикам в их выбранный час по МСК.{extra_inst_note}",
            {
                "inline_keyboard": [
                    [
                        {"text": "📝 К черновикам", "callback_data": "ag_drafts"},
                        {"text": "🏠 В панель", "callback_data": "sys_status"},
                    ]
                ]
            },
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Поставлено в расписание!"})
        return
    elif user_id == ADMIN_ID and data.startswith("ag_pub_now:"):
        draft_id = int(data.split(":", 1)[1])
        draft = await aggregator.sb_get_draft(session, draft_id)
        if not draft:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Черновик не найден", "show_alert": True})
            return
        pub_topic = _canonical_digest_topic(draft["topic"])
        row, err = await sb_save_digest(session, pub_topic, draft["content"], region=draft.get("region") or "all")
        if not row:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": f"Ошибка: {err[:100]}", "show_alert": True})
            return
        await aggregator.sb_update_draft_status(session, draft_id, "approved")
        await sb_cleanup_old_digests(session)
        await edit_message(session, chat_id, msg_id, f"⏳ Отправляю выпуск #{row['id']} подписчикам…")
        sent, blocked = await deliver_digest_batch(session, pub_topic, row, max_hour=None)
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"🚀 <b>Выпуск #{row['id']} отправлен!</b>\n• Доставлено: <b>{sent}</b>\n• Заблокировали бота: <b>{blocked}</b>",
            {
                "inline_keyboard": [
                    [
                        {"text": "📝 К черновикам", "callback_data": "ag_drafts"},
                        {"text": "🏠 В панель", "callback_data": "sys_status"},
                    ]
                ]
            },
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Отправлено!"})
        return
    elif user_id == ADMIN_ID and data == "ag_add_start":
        PENDING_INPUT[user_id] = {"mode": "add_source_ch"}
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Жду ссылку или @канал"})
        await send_message(
            session,
            chat_id,
            "➕ <b>Добавление канала (Шаг 1 из 3)</b>\n\n"
            "Отправь следующим сообщением <code>@username</code> или ссылку на открытый канал (например: <code>https://t.me/LifeRideLife</code>):",
            message_thread_id=thread_id,
        )
        return
    elif user_id == ADMIN_ID and data == "ag_add_cancel":
        PENDING_INPUT.pop(user_id, None)
        await edit_message(session, chat_id, msg_id, "❌ Добавление канала отменено.")
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data == "ag_add_overwrite":
        pending = PENDING_INPUT.get(user_id) or {}
        ch = pending.get("channel")
        if not ch:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Сессия истекла, начни заново.", "show_alert": True})
            return
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"📡 Канал: <code>@{html.escape(ch)}</code> (обновление)\n\n<b>Шаг 2 из 3 — Выбери новую рубрику:</b>",
            _build_add_source_topic_keyboard(),
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data.startswith("ag_add_top:"):
        topic_arg = data.split(":", 1)[1].strip().lower()
        pending = PENDING_INPUT.get(user_id) or {}
        ch = pending.get("channel")
        if not ch:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Сессия истекла, начни заново.", "show_alert": True})
            return
        if topic_arg in ("auto", "local_clubs", "deals"):
            PENDING_INPUT[user_id] = {"mode": "add_source_reg", "channel": ch, "topic": topic_arg, "regions": []}
            t_name = "🤖 Авто-распределение" if topic_arg == "auto" else TOPIC_META.get(topic_arg, ("📰", topic_arg))[1]
            await edit_message(
                session,
                chat_id,
                msg_id,
                f"📡 Канал: <code>@{html.escape(ch)}</code>\n• Рубрика: <b>{html.escape(t_name)}</b>\n\n"
                "<b>Шаг 3 из 3 — Выбери один или несколько регионов</b> (затем нажми «💾 Сохранить»):",
                _build_add_region_keyboard([]),
            )
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
            return
        PENDING_INPUT.pop(user_id, None)
        ok, res_msg = await aggregator.sb_add_source(session, ch, topic_arg, "all")
        t_name = TOPIC_META.get(topic_arg, ("📰", topic_arg))[1]
        if ok:
            await edit_message(
                session,
                chat_id,
                msg_id,
                f"✅ Источник <code>@{html.escape(res_msg)}</code> добавлен!\n"
                f"• Рубрика: <b>{html.escape(t_name)}</b>\n"
                f"• Регион: <b>Все регионы</b>",
                {
                    "inline_keyboard": [
                        [
                            {"text": "➕ Добавить ещё", "callback_data": "ag_add_start"},
                            {"text": "📡 К источникам", "callback_data": "ag_sources"},
                        ]
                    ]
                },
            )
        else:
            await edit_message(session, chat_id, msg_id, f"⚠️ Ошибка: <code>{html.escape(res_msg)}</code>")
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Добавлено!" if ok else "Ошибка"})
        return
    elif user_id == ADMIN_ID and data.startswith("ag_add_reg_tog:"):
        r_key = data.split(":", 1)[1].strip().lower()
        pending = PENDING_INPUT.get(user_id)
        if not pending or pending.get("mode") != "add_source_reg":
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Сессия истекла, начни заново.", "show_alert": True})
            return
        sel = list(pending.get("regions") or [])
        if r_key in sel:
            sel = [x for x in sel if x != r_key]
        elif r_key in REGION_LABELS:
            sel.append(r_key)
        pending["regions"] = sel
        ch = pending.get("channel") or ""
        topic_arg = pending.get("topic") or "auto"
        t_name = "🤖 Авто-распределение" if topic_arg == "auto" else TOPIC_META.get(topic_arg, ("📰", topic_arg))[1]
        sel_txt = format_regions_label(",".join(sel)) if sel else "не выбраны"
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"📡 Канал: <code>@{html.escape(ch)}</code>\n• Рубрика: <b>{html.escape(t_name)}</b>\n"
            f"• Выбрано: <b>{html.escape(sel_txt)}</b>\n\n"
            "<b>Шаг 3 из 3 — Отметь нужные регионы и нажми «💾 Сохранить»:</b>",
            _build_add_region_keyboard(sel),
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data == "ag_add_reg_save":
        pending = PENDING_INPUT.pop(user_id, None) or {}
        ch = pending.get("channel")
        topic_arg = pending.get("topic")
        sel = list(pending.get("regions") or [])
        if not ch or not topic_arg:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Сессия истекла, начни заново.", "show_alert": True})
            return
        region_arg = ",".join(sel) if sel else "all"
        ok, res_msg = await aggregator.sb_add_source(session, ch, topic_arg, region_arg)
        t_name = "🤖 Авто-распределение" if topic_arg == "auto" else TOPIC_META.get(topic_arg, ("📰", topic_arg))[1]
        r_name = format_regions_label(region_arg)
        if ok:
            await edit_message(
                session,
                chat_id,
                msg_id,
                f"✅ Источник <code>@{html.escape(res_msg)}</code> добавлен!\n"
                f"• Рубрика: <b>{html.escape(t_name)}</b>\n"
                f"• Регионы: <b>{html.escape(r_name)}</b>",
                {
                    "inline_keyboard": [
                        [
                            {"text": "➕ Добавить ещё", "callback_data": "ag_add_start"},
                            {"text": "📡 К источникам", "callback_data": "ag_sources"},
                        ]
                    ]
                },
            )
        else:
            await edit_message(session, chat_id, msg_id, f"⚠️ Ошибка: <code>{html.escape(res_msg)}</code>")
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Добавлено!" if ok else "Ошибка"})
        return
    elif user_id == ADMIN_ID and data.startswith("ag_add_reg:"):
        region_arg = data.split(":", 1)[1].strip().lower()
        pending = PENDING_INPUT.pop(user_id, None) or {}
        ch = pending.get("channel")
        topic_arg = pending.get("topic")
        if not ch or not topic_arg:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Сессия истекла, начни заново.", "show_alert": True})
            return
        ok, res_msg = await aggregator.sb_add_source(session, ch, topic_arg, region_arg)
        t_name = "🤖 Авто-распределение" if topic_arg == "auto" else TOPIC_META.get(topic_arg, ("📰", topic_arg))[1]
        r_name = format_regions_label(region_arg)
        if ok:
            await edit_message(
                session,
                chat_id,
                msg_id,
                f"✅ Источник <code>@{html.escape(res_msg)}</code> добавлен!\n"
                f"• Рубрика: <b>{html.escape(t_name)}</b>\n"
                f"• Регион: <b>{html.escape(r_name)}</b>",
                {
                    "inline_keyboard": [
                        [
                            {"text": "➕ Добавить ещё", "callback_data": "ag_add_start"},
                            {"text": "📡 К источникам", "callback_data": "ag_sources"},
                        ]
                    ]
                },
            )
        else:
            await edit_message(session, chat_id, msg_id, f"⚠️ Ошибка: <code>{html.escape(res_msg)}</code>")
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Добавлено!" if ok else "Ошибка"})
        return
    elif user_id == ADMIN_ID and data == "ag_del_menu":
        srcs = await aggregator.sb_list_sources(session, active_only=False)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        if not srcs:
            await edit_message(
                session,
                chat_id,
                msg_id,
                "🗑 <b>Список источников пуст — удалять нечего.</b>",
                {"inline_keyboard": [[{"text": "⬅️ Назад к источникам", "callback_data": "ag_sources"}]]},
            )
            return
        await edit_message(
            session,
            chat_id,
            msg_id,
            "🗑 <b>Выбери канал для удаления из списка источников:</b>",
            _build_del_sources_keyboard(srcs),
        )
        return
    elif user_id == ADMIN_ID and data == "ag_del_cancel":
        await edit_message(session, chat_id, msg_id, "❌ Меню удаления закрыто.")
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data == "ag_seed_rss":
        added, errs = await aggregator.sb_seed_default_rss(session)
        err_note = ("\n⚠️ Ошибки:\n" + "\n".join(f"• {html.escape(e[:120])}" for e in errs[:5])) if errs else ""
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"🌐 <b>Стартовая база RSS подключена!</b>\n"
            f"• Добавлено/обновлено фидов: <b>{added}</b>\n"
            f"• Источники: Cyclingnews, Cycling Weekly, Gravel Cyclist, BikeRadar, Bikerumor, GCN Tech\n\n"
            f"<i>Теперь можно нажать «🔄 Собрать черновики», чтобы проверить сбор!</i>{err_note}",
            {
                "inline_keyboard": [
                    [{"text": "🔄 Собрать черновики", "callback_data": "ag_collect"}],
                    [{"text": "📡 К источникам", "callback_data": "ag_sources"}],
                ]
            },
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": f"Подключено {added} RSS!"})
        return
    elif user_id == ADMIN_ID and data.startswith("ag_del_id:"):
        src_id_s = data.split(":", 1)[1].strip()
        if not src_id_s.isdigit():
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Некорректный ID", "show_alert": True})
            return
        ok, res_msg = await aggregator.sb_delete_source_by_id(session, int(src_id_s))
        if not ok:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": f"Ошибка: {res_msg[:100]}", "show_alert": True})
            return
        srcs_left = await aggregator.sb_list_sources(session, active_only=False)
        if not srcs_left:
            await edit_message(
                session,
                chat_id,
                msg_id,
                "🗑 Источник удалён. Больше источников в списке нет.",
                {"inline_keyboard": [[{"text": "⬅️ Назад в панель", "callback_data": "sys_status"}]]},
            )
        else:
            await edit_message(
                session,
                chat_id,
                msg_id,
                "🗑 Источник удалён.\n\n<b>Оставшиеся источники (нажми, чтобы удалить):</b>",
                _build_del_sources_keyboard(srcs_left),
            )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Удалено"})
        return
    elif user_id == ADMIN_ID and data.startswith("ag_del_ch:"):
        ch_target = data.split(":", 1)[1].strip().lower()
        ok, res_msg = await aggregator.sb_delete_source(session, ch_target)
        if not ok:
            await tg_request(
                session,
                "answerCallbackQuery",
                {"callback_query_id": cb_id, "text": f"Ошибка: {res_msg[:100]}", "show_alert": True},
            )
            return
        srcs_left = await aggregator.sb_list_sources(session, active_only=False)
        if not srcs_left:
            await edit_message(
                session,
                chat_id,
                msg_id,
                f"🗑 Источник <code>@{html.escape(res_msg)}</code> удалён. Больше каналов в списке нет.",
                {"inline_keyboard": [[{"text": "⬅️ Назад в панель", "callback_data": "sys_status"}]]},
            )
        else:
            await edit_message(
                session,
                chat_id,
                msg_id,
                f"🗑 Источник <code>@{html.escape(res_msg)}</code> удалён.\n\n"
                "<b>Оставшиеся каналы (нажми, чтобы удалить):</b>",
                _build_del_sources_keyboard(srcs_left),
            )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": f"@{res_msg} удалён"})
        return
    elif user_id == ADMIN_ID and data.startswith("ag_edit:"):
        draft_id = int(data.split(":", 1)[1])
        draft = await aggregator.sb_get_draft(session, draft_id)
        if not draft:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Черновик не найден", "show_alert": True})
            return
        PENDING_INPUT[user_id] = {
            "mode": "edit_draft",
            "draft_id": draft_id,
            "orig_chat_id": chat_id,
            "orig_msg_id": msg_id,
        }
        raw_body = (draft.get("content") or "").strip()
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Жду отредактированный текст"})
        await send_message(
            session,
            chat_id,
            f"✏️ <b>Редактирование черновика #{draft_id}</b>\n\n"
            f"Нажми на блок ниже, чтобы скопировать текст, внеси правки (можно добавить вводную или убрать лишнее) и отправь следующим сообщением:\n\n"
            f"<pre>{html.escape(raw_body[:3200])}</pre>",
            reply_markup={"inline_keyboard": [[{"text": "❌ Отмена редактирования", "callback_data": "ag_edit_cancel"}]]},
            message_thread_id=thread_id,
        )
        return
    elif user_id == ADMIN_ID and data == "ag_edit_cancel":
        PENDING_INPUT.pop(user_id, None)
        await edit_message(session, chat_id, msg_id, "❌ Редактирование черновика отменено.")
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data.startswith("ag_skip:"):
        draft_id = int(data.split(":", 1)[1])
        await aggregator.sb_update_draft_status(session, draft_id, "rejected")
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"🗑 <b>Черновик #{draft_id} пропущен.</b>",
            {
                "inline_keyboard": [
                    [
                        {"text": "↩️ Вернуть черновик", "callback_data": f"ag_unskip:{draft_id}"},
                        {"text": "📝 К черновикам", "callback_data": "ag_drafts"},
                    ],
                    [{"text": "🏠 В панель", "callback_data": "sys_status"}],
                ]
            },
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Пропущено"})
        return
    elif user_id == ADMIN_ID and data.startswith("ag_unskip:"):
        draft_id = int(data.split(":", 1)[1])
        await aggregator.sb_update_draft_status(session, draft_id, "pending")
        draft = await aggregator.sb_get_draft(session, draft_id)
        if not draft:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Черновик не найден", "show_alert": True})
            return
        topic = draft["topic"]
        reg = draft.get("region") or "all"
        t_prof = reg if (topic == "tech" and reg in ("road", "gravel")) else None
        meta_line = (
            f"• Профиль: <b>{html.escape(TECH_PROFILE_LABELS.get(t_prof, t_prof))}</b>"
            if t_prof
            else f"• Регион: <b>{html.escape(format_regions_label(reg))}</b>"
        )
        formatted = format_digest_text(topic, draft.get("content") or "", tech_profile=t_prof)
        header = (
            f"↩️ <b>Черновик дайджеста #{draft_id} возвращён</b>\n"
            f"{meta_line}\n\n"
        )
        kb = aggregator.draft_review_keyboard(draft_id)
        kb["inline_keyboard"].append([{"text": "⬅️ К списку черновиков", "callback_data": "ag_drafts"}])
        await edit_message(
            session,
            chat_id,
            msg_id,
            header + formatted,
            kb,
            link_preview_options=build_digest_cover_preview(topic),
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Возвращено в черновики!"})
        return
    elif user_id == ADMIN_ID and data == "dg_adm_start":
        PENDING_INPUT[user_id] = {"mode": "upload_digest"}
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Жду текст дайджеста"})
        await send_message(
            session,
            chat_id,
            "📰 <b>Загрузка велодайджеста</b>\n\nОтправь или перешли готовый текст дайджеста следующим сообщением:",
            message_thread_id=thread_id,
        )
        return
    elif user_id == ADMIN_ID and data == "dg_cancel":
        PENDING_DIGEST.pop(user_id, None)
        await edit_message(session, chat_id, msg_id, "❌ Загрузка дайджеста отменена.")
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data.startswith("dg_blend_tech:"):
        tech_prof = data.split(":", 1)[1].strip().lower()
        if tech_prof not in ("road", "gravel"):
            tech_prof = "road"
        raw_text = PENDING_DIGEST.pop(user_id, None)
        if not raw_text:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Текст не найден, отправь заново.", "show_alert": True})
            return
        prof_lbl = TECH_PROFILE_LABELS.get(tech_prof, tech_prof)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": f"Склеиваю под {prof_lbl}…"})
        await edit_message(session, chat_id, msg_id, f"⏳ Подтягиваю профильные лоты из @liferidelife ({html.escape(prof_lbl)}) и собираю черновик через Gemini…")
        draft, b_info = await aggregator.blend_tech_digest_with_liferidelife(session, raw_text, profile=tech_prof)
        if not draft:
            err_txt = b_info.get("error") or "Неизвестная ошибка"
            await edit_message(session, chat_id, msg_id, f"⚠️ Не удалось собрать склейку:\n<code>{html.escape(str(err_txt))}</code>")
            return
        d_id = int(draft["id"])
        lrl_cnt = int(b_info.get("lrl_posts") or 0)
        lrl_note = (
            f"• Просмотрено постов в @liferidelife: <b>{lrl_cnt}</b> (отбор строго под {html.escape(prof_lbl)})"
            if lrl_cnt > 0
            else "• Постов в @liferidelife не получено — добавлена мягкая экспертная подводка."
        )
        formatted = format_digest_text("tech", draft.get("content") or "", tech_profile=tech_prof)
        header = (
            f"🤖 <b>Черновик дайджеста #{d_id} • {html.escape(prof_lbl)}</b>\n"
            f"{lrl_note}\n\n"
        )
        await edit_message(
            session,
            chat_id,
            msg_id,
            header + formatted,
            aggregator.draft_review_keyboard(d_id),
            link_preview_options=build_digest_cover_preview("tech"),
        )
        return
    elif user_id == ADMIN_ID and data.startswith("dg_merge_draft:"):
        did_s = data.split(":", 1)[1].strip()
        if not did_s.isdigit():
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Некорректный ID черновика", "show_alert": True})
            return
        draft_id = int(did_s)
        raw_text = PENDING_DIGEST.pop(user_id, None)
        if not raw_text:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Текст не найден, отправь заново.", "show_alert": True})
            return
        draft = await aggregator.sb_get_draft(session, draft_id)
        if not draft:
            PENDING_DIGEST[user_id] = raw_text
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Черновик не найден", "show_alert": True})
            return
        topic = draft.get("topic") or "road"
        reg = draft.get("region") or "all"
        clean_manual = _clean_manual_digest_text(raw_text)
        old_text = (draft.get("content") or "").strip()
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": f"Объединяю с #{draft_id}…"})
        await edit_message(session, chat_id, msg_id, f"🧬 Объединяю твой текст с черновиком #{draft_id} через Gemini (убираю дубли и лишнее)…")
        merged_text, m_err = await aggregator.merge_drafts_with_gemini(session, topic, reg, old_text, clean_manual)
        if m_err or not merged_text:
            PENDING_DIGEST[user_id] = raw_text
            await edit_message(
                session,
                chat_id,
                msg_id,
                f"⚠️ Не удалось объединить через Gemini:\n<code>{html.escape(str(m_err or 'пустой ответ')[:220])}</code>\n\n"
                "Можешь сохранить свой текст отдельным выпуском или попробовать ещё раз:",
                {
                    "inline_keyboard": [
                        [{"text": f"🔁 Повторить склейку с #{draft_id}", "callback_data": f"dg_merge_draft:{draft_id}"}],
                        [{"text": "💾 Сохранить отдельно (как новый выпуск)", "callback_data": f"dg_save_raw:{topic}:{reg}"}],
                        [{"text": "❌ Отмена", "callback_data": "dg_cancel"}],
                    ]
                },
            )
            return
        ok_upd = await aggregator.sb_update_draft_content(session, draft_id, merged_text)
        if not ok_upd:
            PENDING_DIGEST[user_id] = raw_text
            await edit_message(session, chat_id, msg_id, f"⚠️ Не удалось обновить черновик #{draft_id} в Supabase.")
            return
        t_prof = reg if (topic == "tech" and reg in ("road", "gravel")) else None
        meta_line = (
            f"• Профиль: <b>{html.escape(TECH_PROFILE_LABELS.get(t_prof, t_prof))}</b>"
            if t_prof
            else f"• Регион: <b>{html.escape(format_regions_label(reg))}</b>"
        )
        formatted = format_digest_text(topic, merged_text, tech_profile=t_prof)
        header = (
            f"🧬 <b>Черновик дайджеста #{draft_id} (объединён с твоим текстом)</b>\n"
            f"{meta_line}\n\n"
        )
        await edit_message(
            session,
            chat_id,
            msg_id,
            header + formatted,
            aggregator.draft_review_keyboard(draft_id),
            link_preview_options=build_digest_cover_preview(topic),
        )
        return
    elif user_id == ADMIN_ID and (data.startswith("dg_save:") or data.startswith("dg_save_raw:")):
        is_raw = data.startswith("dg_save_raw:")
        rest = data.split(":", 1)[1]
        if ":" in rest:
            topic, save_region = rest.split(":", 1)
        else:
            topic, save_region = rest, "all"
        if not is_raw and topic == "tech":
            if not PENDING_DIGEST.get(user_id):
                await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Текст не найден, отправь заново.", "show_alert": True})
                return
            kb_tech = {
                "inline_keyboard": [
                    [{"text": "🛣️ Склеить под Шоссе (Пн) + @liferidelife", "callback_data": "dg_blend_tech:road"}],
                    [{"text": "🪨 Склеить под Гравел (Сб) + @liferidelife", "callback_data": "dg_blend_tech:gravel"}],
                    [
                        {"text": "💾 Как есть (Шоссе)", "callback_data": "dg_save_raw:tech:road"},
                        {"text": "💾 Как есть (Гравел)", "callback_data": "dg_save_raw:tech:gravel"},
                    ],
                    [{"text": "❌ Отмена", "callback_data": "dg_cancel"}],
                ]
            }
            await edit_message(
                session,
                chat_id,
                msg_id,
                "⚙️ <b>Железо и тесты — выбери профиль выпуска</b>\n\n"
                "• <b>🛣️ Шоссе (Пн)</b> — вплетёт 1–2 шоссейных байка/комплекта из @liferidelife и поставит выпуск на понедельник.\n"
                "• <b>🪨 Гравел (Сб)</b> — вплетёт 1–2 гравийника/олл-роуд из @liferidelife и поставит выпуск на субботу.",
                kb_tech,
            )
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
            return
        if not is_raw and PENDING_DIGEST.get(user_id):
            existing_draft = await aggregator.sb_find_pending_draft(session, topic, save_region)
            if existing_draft:
                ed_id = int(existing_draft["id"])
                ed_snip = html.escape((existing_draft.get("content") or "").strip()[:260])
                t_label = TOPIC_META.get(topic, ("📰", topic))[1]
                kb_merge = {
                    "inline_keyboard": [
                        [{"text": f"🧬 Объединить с черновиком #{ed_id}", "callback_data": f"dg_merge_draft:{ed_id}"}],
                        [{"text": "💾 Сохранить отдельно (как новый выпуск)", "callback_data": f"dg_save_raw:{topic}:{save_region}"}],
                        [{"text": "❌ Отмена", "callback_data": "dg_cancel"}],
                    ]
                }
                await edit_message(
                    session,
                    chat_id,
                    msg_id,
                    f"🧬 <b>В песочнице уже есть черновик #{ed_id}</b> ({html.escape(t_label)})\n\n"
                    f"<i>Начало черновика:</i>\n{ed_snip}…\n\n"
                    "Объединить твой текст с ним в один цельный выпуск (до 5 пунктов без дублей) или сохранить отдельно?",
                    kb_merge,
                )
                await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
                return
        raw_text = PENDING_DIGEST.pop(user_id, None)
        if not raw_text:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Текст не найден, отправь заново.", "show_alert": True})
            return
        clean_text = _clean_manual_digest_text(raw_text)
        row, err = await sb_save_digest(session, topic, clean_text, region=save_region)
        if not row:
            await edit_message(session, chat_id, msg_id, f"⚠️ Ошибка сохранения в Supabase:\n<code>{html.escape(err)}</code>")
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Ошибка"})
            return
        await sb_cleanup_old_digests(session)
        d_id = int(row["id"])
        t_label = TOPIC_META.get(topic, ("📰", topic))[1]
        kb = {
            "inline_keyboard": [
                [{"text": "⏰ Доставить по расписанию пользователей", "callback_data": "dg_mode_sched"}],
                [{"text": "🧪 Тест себе (Админу)", "callback_data": f"dg_send_test:{topic}:{d_id}"}],
                [{"text": "🚀 Отправить сейчас всем", "callback_data": f"dg_send_now_ask:{topic}:{d_id}"}],
            ]
        }
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"✅ Дайджест <b>{t_label}</b> (#<code>{d_id}</code>) сохранён в Supabase.\n\nВыбери способ доставки:",
            kb,
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Сохранено!"})
        return
    elif user_id == ADMIN_ID and data == "dg_mode_sched":
        await edit_message(
            session,
            chat_id,
            msg_id,
            "⏰ <b>Поставлено в очередь!</b>\nБот доставит выпуск каждому подписчику в выбранный им час по МСК.",
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data.startswith("dg_send_test:"):
        _, topic, d_id_s = data.split(":", 2)
        row = await sb_get_digest_by_id(session, int(d_id_s))
        if not row:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Выпуск не найден", "show_alert": True})
            return
        pub_dt = _parse_iso_dt(row.get("created_at"))
        ok, _ = await send_digest_to_user(session, ADMIN_ID, topic, row["content"], published_at=pub_dt)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Тест отправлен!" if ok else "Ошибка отправки"})
        return
    elif user_id == ADMIN_ID and data.startswith("dg_send_now_ask:"):
        _, topic, d_id_s = data.split(":", 2)
        d_id = int(d_id_s)
        users = await sb_get_pending_subscribers(session, topic, d_id, max_hour=None)
        t_label = TOPIC_META.get(topic, ("📰", topic))[1]
        kb = {
            "inline_keyboard": [
                [
                    {"text": f"✅ Да, отправить ({len(users)})", "callback_data": f"dg_send_now_go:{topic}:{d_id}"},
                    {"text": "⏰ Оставить по расписанию", "callback_data": "dg_mode_sched"},
                ]
            ]
        }
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"🚀 Подтверди мгновенную рассылку <b>{t_label}</b> (#<code>{d_id}</code>).\nПолучателей: <b>{len(users)}</b>",
            kb,
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data.startswith("dg_send_now_go:"):
        _, topic, d_id_s = data.split(":", 2)
        row = await sb_get_digest_by_id(session, int(d_id_s))
        if not row:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Выпуск не найден", "show_alert": True})
            return
        await edit_message(session, chat_id, msg_id, "⏳ Запускаю рассылку дайджеста…")
        sent, blocked = await deliver_digest_batch(session, topic, row, max_hour=None)
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"✅ <b>Рассылка завершена!</b>\n• Доставлено: <b>{sent}</b>\n• Заблокировали бота: <b>{blocked}</b>",
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Готово!"})
        return
    elif data.startswith("dg_quick:"):
        choice = data.split(":", 1)[1]
        await sb_ensure_subscriber(session, user)
        if choice == "road":
            await sb_update_subscriber(session, user_id, {"digest_enabled": True, "digest_topics": ["road"]})
            toast = "Выбрано: только Шоссе!"
        elif choice == "gravel":
            await sb_update_subscriber(session, user_id, {"digest_enabled": True, "digest_topics": ["gravel"]})
            toast = "Выбрано: только Гравел!"
        elif choice == "both":
            await sb_update_subscriber(session, user_id, {"digest_enabled": True, "digest_topics": ["road", "gravel"]})
            toast = "Выбрано: Шоссе + Гравел!"
        else:
            await sb_update_subscriber(session, user_id, {"digest_enabled": False})
            toast = "Дайджест отключён."
        sub = await sb_get_subscriber(session, user_id)
        t_ui, m_ui = get_digest_settings_ui(sub)
        await edit_message(session, chat_id, msg_id, t_ui, m_ui)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": toast})
        return
    elif user_id == ADMIN_ID and data == "dg_as_bc":
        raw_text = PENDING_DIGEST.pop(user_id, None)
        if not raw_text:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Текст не найден, отправь заново.", "show_alert": True})
            return
        PENDING_BROADCAST[user_id] = {"text": raw_text, "photo_file_id": None}
        users = await sb_get_all_active_subscribers(session)
        preview_snip = html.escape(raw_text[:600]) + ("…" if len(raw_text) > 600 else "")
        kb = {
            "inline_keyboard": [
                [{"text": "🧪 Тест себе (Админу)", "callback_data": "bc_test"}],
                [{"text": f"🚀 Отправить всем ({len(users)} чел.)", "callback_data": "bc_send_ask"}],
                [{"text": "❌ Отмена", "callback_data": "bc_cancel"}],
            ]
        }
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"📣 <b>Общая рассылка всем</b> ({len(raw_text)} симв.)\n\n{preview_snip}\n\n<i>Выбери действие:</i>",
            kb,
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data == "bc_start":
        PENDING_INPUT[user_id] = {"mode": "broadcast_general"}
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Жду текст или фото"})
        await send_message(
            session,
            chat_id,
            "📣 <b>Общая рассылка пользователям бота</b>\n\n"
            "Отправь <b>текст</b> или <b>картинку 16:9 с подписью</b> следующим сообщением "
            "(можно также сначала отправить картинку без подписи, а затем текст):",
            message_thread_id=thread_id,
        )
        return
    elif user_id == ADMIN_ID and data == "bc_cancel":
        PENDING_BROADCAST.pop(user_id, None)
        await edit_message(session, chat_id, msg_id, "❌ Общая рассылка отменена.")
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data == "bc_test":
        bc_item = PENDING_BROADCAST.get(user_id)
        raw_text = bc_item.get("text") if isinstance(bc_item, dict) else bc_item
        photo_fid = bc_item.get("photo_file_id") if isinstance(bc_item, dict) else None
        bc_ents = bc_item.get("entities") if isinstance(bc_item, dict) else None
        if not raw_text:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Текст не найден.", "show_alert": True})
            return
        ok, _ = await send_general_broadcast_to_user(
            session,
            ADMIN_ID,
            raw_text,
            photo_file_id=photo_fid,
            entities=bc_ents,
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Тест отправлен!" if ok else "Ошибка отправки"})
        return
    elif user_id == ADMIN_ID and data == "bc_send_ask":
        bc_item = PENDING_BROADCAST.get(user_id)
        raw_text = bc_item.get("text") if isinstance(bc_item, dict) else bc_item
        if not raw_text:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Текст не найден.", "show_alert": True})
            return
        users = await sb_get_all_active_subscribers(session)
        kb = {
            "inline_keyboard": [
                [
                    {"text": f"✅ Да, отправить ({len(users)})", "callback_data": "bc_send_go"},
                    {"text": "❌ Отмена", "callback_data": "bc_cancel"},
                ]
            ]
        }
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"🚀 Подтверди общую рассылку.\nПолучателей в базе: <b>{len(users)}</b>",
            kb,
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data == "bc_send_go":
        bc_item = PENDING_BROADCAST.pop(user_id, None)
        raw_text = bc_item.get("text") if isinstance(bc_item, dict) else bc_item
        photo_fid = bc_item.get("photo_file_id") if isinstance(bc_item, dict) else None
        bc_ents = bc_item.get("entities") if isinstance(bc_item, dict) else None
        if not raw_text:
            await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Текст не найден.", "show_alert": True})
            return
        await edit_message(session, chat_id, msg_id, "⏳ Запускаю общую рассылку…")
        sent, blocked = await broadcast_general_all(
            session,
            raw_text,
            photo_file_id=photo_fid,
            entities=bc_ents,
        )
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"✅ <b>Общая рассылка завершена!</b>\n• Доставлено: <b>{sent}</b>\n• Недоступны / заблокировали: <b>{blocked}</b>",
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Готово!"})
        return
    elif user_id == ADMIN_ID and data == "dg_ann_preview":
        users = await sb_get_all_active_subscribers(session)
        ann_text, _ = get_digest_announce_ui()
        kb = {
            "inline_keyboard": [
                [{"text": "🧪 Тест себе (Админу)", "callback_data": "dg_ann_test"}],
                [{"text": f"🚀 Отправить всем ({len(users)} чел.)", "callback_data": "dg_ann_ask"}],
                [{"text": "⬅️ Назад в панель", "callback_data": "sys_status"}],
            ]
        }
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"📣 <b>Предпросмотр анонса дайджеста</b>\n\n{ann_text}",
            kb,
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data == "dg_ann_test":
        ann_text, ann_kb = get_digest_announce_ui()
        res = await send_message(session, ADMIN_ID, ann_text, reply_markup=ann_kb)
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Тест отправлен!" if res.get("ok") else "Ошибка отправки"})
        return
    elif user_id == ADMIN_ID and data == "dg_ann_ask":
        users = await sb_get_all_active_subscribers(session)
        kb = {
            "inline_keyboard": [
                [
                    {"text": f"✅ Да, разослать ({len(users)})", "callback_data": "dg_ann_go"},
                    {"text": "❌ Отмена", "callback_data": "sys_status"},
                ]
            ]
        }
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"🚀 Подтверди рассылку анонса велодайджеста с кнопками выбора тем.\nПолучателей: <b>{len(users)}</b>",
            kb,
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return
    elif user_id == ADMIN_ID and data == "dg_ann_go":
        await edit_message(session, chat_id, msg_id, "⏳ Рассылаю анонс дайджеста…")
        sent, blocked = await broadcast_digest_announce_all(session)
        await edit_message(
            session,
            chat_id,
            msg_id,
            f"✅ <b>Анонс дайджеста разослан!</b>\n• Доставлено: <b>{sent}</b>\n• Недоступны / заблокировали: <b>{blocked}</b>",
        )
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Готово!"})
        return
    elif user_id == ADMIN_ID and data.startswith("ev_bc_"):
        handled = await handle_event_broadcast_callback(session, chat_id, msg_id, cb_id, user_id, data)
        if handled:
            return
    elif user_id == ADMIN_ID and data.startswith("qe_"):
        handled = await handle_quick_edits_callback(session, chat_id, msg_id, cb_id, user_id, data)
        if handled:
            return
    elif user_id == ADMIN_ID and data.startswith("xp_"):
        handled = await handle_xp_admin_callback(session, chat_id, msg_id, cb_id, user_id, data)
        if handled:
            return

    await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})


async def handle_inline_query(session: ClientSession, inline_query: dict):
    await tg_request(
        session,
        "answerInlineQuery",
        {
            "inline_query_id": inline_query["id"],
            "results": [],
            "cache_time": 10,
            "is_personal": True,
            "button": {"text": "🎛️ Открыть пульт управления", "start_parameter": "hub"},
        },
    )


# ==================== LONG POLLING & RENDER HTTP SERVER ====================
async def handle_group_update(session: ClientSession, message: dict, is_edited: bool = False):
    """Единая точка входа для сообщений и правок в группе: /ban -> антиспам/антифлуд -> чат-ассистент."""
    if not is_edited and "text" in message:
        if await moderation.handle_admin_ban_command(
            tg_request, send_message, session, message, ADMIN_ID, LEADS_TOPIC_ID
        ):
            return
    is_spam = await moderation.check_group_message(
        tg_request, send_message, session, message, ADMIN_ID, LEADS_TOPIC_ID
    )
    if is_spam:
        return
    if not is_edited and "text" in message:
        await handle_text(session, message)


async def polling_loop(app: web.Application):
    if not BOT_TOKEN:
        return
    offset = 0
    async with ClientSession() as session:
        await tg_request(session, "deleteWebhook", {"drop_pending_updates": False})
        await setup_bot_settings(session)
        while True:
            try:
                async with session.get(
                    f"{API_URL}/getUpdates",
                    params={
                        "offset": offset,
                        "timeout": 25,
                        "allowed_updates": json.dumps(["message", "edited_message", "inline_query", "callback_query"]),
                    },
                    timeout=35,
                ) as resp:
                    data = await resp.json()
                    if not data.get("ok"):
                        await asyncio.sleep(3)
                        continue
                    for update in data.get("result", []):
                        offset = update["update_id"] + 1
                        if "message" in update:
                            msg = update["message"]
                            msg_chat = msg.get("chat") or {}
                            is_group_chat = msg_chat.get("type") in ("group", "supergroup")
                            if is_group_chat and is_partner_chat(msg_chat):
                                if "text" in msg or "caption" in msg:
                                    asyncio.create_task(handle_partner_chat_message(session, msg))
                            elif "new_chat_members" in msg:
                                asyncio.create_task(
                                    moderation.handle_new_chat_members(tg_request, send_message, session, msg)
                                )
                            elif "left_chat_member" in msg:
                                asyncio.create_task(
                                    moderation.handle_left_chat_member(tg_request, session, msg)
                                )
                            elif is_group_chat:
                                asyncio.create_task(handle_group_update(session, msg, is_edited=False))
                            elif "write_access_allowed" in msg:
                                asyncio.create_task(handle_write_access(session, msg))
                            elif "document" in msg:
                                asyncio.create_task(handle_document(session, msg))
                            elif "photo" in msg:
                                asyncio.create_task(handle_photo(session, msg))
                            elif "text" in msg:
                                asyncio.create_task(handle_text(session, msg))
                        elif "edited_message" in update:
                            emsg = update["edited_message"]
                            echat = emsg.get("chat") or {}
                            if echat.get("type") in ("group", "supergroup") and not is_partner_chat(echat):
                                asyncio.create_task(handle_group_update(session, emsg, is_edited=True))
                        elif "inline_query" in update:
                            asyncio.create_task(handle_inline_query(session, update["inline_query"]))
                        elif "callback_query" in update:
                            asyncio.create_task(_safe_handle_callback_query(session, update["callback_query"]))
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(3)


CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, X-Telegram-Init-Data, Authorization",
}


def verify_telegram_webapp_init_data(
    init_data: str,
    bot_token: Optional[str] = None,
    max_age_sec: Optional[int] = 86400,
) -> Optional[Dict[str, Any]]:
    """
    Проверяет подпись Telegram.WebApp.initData по алгоритму HMAC-SHA256 (WebAppData).
    При успешной проверке возвращает {"telegram_id", "username", "first_name"}, иначе None.
    """
    if not isinstance(init_data, str) or not init_data.strip():
        return None

    token = (
        bot_token
        if bot_token is not None
        else (BOT_TOKEN or os.getenv("TELEGRAM_BOT_TOKEN", ""))
    ).strip()
    if not token:
        return None

    raw_pairs = urllib.parse.parse_qsl(init_data.strip(), keep_blank_values=True, strict_parsing=False)
    if not raw_pairs:
        return None

    pairs: Dict[str, str] = dict(raw_pairs)
    received_hash = (pairs.pop("hash", "") or "").strip().lower()
    if not received_hash or not pairs:
        return None

    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret_key = hmac.new(b"WebAppData", token.encode("utf-8"), hashlib.sha256).digest()
    expected_hash = hmac.new(
        secret_key,
        data_check_string.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected_hash, received_hash):
        return None

    if "auth_date" in pairs and pairs["auth_date"] != "":
        try:
            auth_date = int(pairs["auth_date"])
        except (TypeError, ValueError):
            return None
        if auth_date <= 0:
            return None
        if max_age_sec is not None and (time.time() - auth_date) > max_age_sec:
            return None

    raw_user = pairs.get("user")
    if not raw_user:
        return None
    try:
        user_data = json.loads(raw_user)
    except (TypeError, ValueError):
        return None
    if not isinstance(user_data, dict):
        return None

    raw_uid = user_data.get("id")
    if isinstance(raw_uid, bool) or raw_uid is None:
        return None
    try:
        telegram_id = int(raw_uid)
    except (TypeError, ValueError):
        return None
    if telegram_id <= 0:
        return None

    username = str(user_data.get("username") or "").strip().lstrip("@")
    first_name = str(user_data.get("first_name") or "").strip()
    return {
        "telegram_id": telegram_id,
        "username": username,
        "first_name": first_name,
    }


def extract_webapp_init_data(request: web.Request) -> str:
    """Извлекает строку Telegram.WebApp.initData из заголовков X-Telegram-Init-Data или Authorization."""
    init_data = (request.headers.get("X-Telegram-Init-Data") or "").strip()
    if init_data:
        return init_data
    auth_header = (request.headers.get("Authorization") or "").strip()
    if auth_header:
        lower = auth_header.lower()
        if lower.startswith("tma "):
            return auth_header[4:].strip()
        if lower.startswith("bearer "):
            return auth_header[7:].strip()
        return auth_header
    return ""


@web.middleware
async def api_cors_middleware(request: web.Request, handler):
    if request.path != "/api" and not request.path.startswith("/api/"):
        return await handler(request)

    if request.method == "OPTIONS":
        return web.Response(status=204, headers=CORS_HEADERS)

    try:
        response = await handler(request)
    except web.HTTPException as exc:
        for header_name, header_value in CORS_HEADERS.items():
            exc.headers[header_name] = header_value
        raise

    for header_name, header_value in CORS_HEADERS.items():
        response.headers[header_name] = header_value
    return response


async def api_options_handler(request: web.Request):
    return web.Response(status=204, headers=CORS_HEADERS)


async def api_health(request: web.Request):
    return web.json_response(
        {"status": "ok", "service": "abhazband-app"},
        status=200,
        headers=CORS_HEADERS,
    )


async def api_overrides_get(request: web.Request):
    """Публичный (read-only) эндпоинт GET /api/overrides: возвращает актуальные {events, tracks} из кэша / Supabase."""
    async with ClientSession() as session:
        ov_data = await get_overrides_cached(session)
    return web.json_response(
        {
            "ok": True,
            "events": ov_data.get("events") or {},
            "tracks": ov_data.get("tracks") or {},
        },
        status=200,
        headers=CORS_HEADERS,
    )


async def api_cabinet_get(request: web.Request):
    """Защищённый эндпоинт GET /api/cabinet: профиль и слоты участника (base_location только для confirmed/active)."""
    init_data = extract_webapp_init_data(request)
    auth_user = verify_telegram_webapp_init_data(init_data)
    if not auth_user:
        return web.json_response(
            {"ok": False, "error": "Unauthorized: invalid Telegram WebApp initData"},
            status=401,
            headers=CORS_HEADERS,
        )

    telegram_id = int(auth_user["telegram_id"])
    async with ClientSession() as session:
        sub = await sb_get_subscriber(session, telegram_id)
        raw_slots = await supabase_list_user_slots_all(session, telegram_id, limit=25)
        ov_data = await get_overrides_cached(session)
        gam_row = await sb_get_user_gamification(session, telegram_id)

    serialized_slots = [_serialize_cabinet_slot(s, event_overrides=ov_data.get("events")) for s in raw_slots]
    has_confirmed = any(_is_slot_confirmed(s) for s in raw_slots)
    weekend_slot = next((s for s in serialized_slots if s["slot_id"] == "weekend_ny_2027"), None)
    gamification = build_gamification_payload(gam_row, telegram_id=telegram_id)

    payload: Dict[str, Any] = {
        "ok": True,
        "profile": {
            "telegram_id": telegram_id,
            "username": str((sub or {}).get("username") or auth_user.get("username") or "").strip().lstrip("@"),
            "first_name": str((sub or {}).get("first_name") or auth_user.get("first_name") or "").strip(),
            "region": str((sub or {}).get("region") or "sochi_abhazia"),
            "club_discount_pct": int((sub or {}).get("club_discount_pct") or 0),
            "bonus_balance": int((sub or {}).get("bonus_balance") or 0),
        },
        "gamification": gamification,
        "slots": serialized_slots,
        "weekend_ny_2027": weekend_slot,
    }
    if has_confirmed:
        payload["base_location"] = get_base_location_info()

    return web.json_response(payload, status=200, headers=CORS_HEADERS)


async def api_rides_register_post(request: web.Request):
    """Защищённый эндпоинт POST /api/rides/register: запись на выезд в 1 клик (идемпотентно, статус pending)."""
    init_data = extract_webapp_init_data(request)
    auth_user = verify_telegram_webapp_init_data(init_data)
    if not auth_user:
        return web.json_response(
            {"ok": False, "error": "Unauthorized: invalid Telegram WebApp initData"},
            status=401,
            headers=CORS_HEADERS,
        )

    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Invalid JSON"}, status=400, headers=CORS_HEADERS)

    if not isinstance(body, dict):
        return web.json_response({"ok": False, "error": "Invalid payload"}, status=400, headers=CORS_HEADERS)

    ride_id = str(body.get("ride_id") or "").strip()
    if not ride_id or not re.fullmatch(r"[A-Za-z0-9_-]{2,64}", ride_id):
        return web.json_response({"ok": False, "error": "Invalid or missing ride_id"}, status=400, headers=CORS_HEADERS)

    group_code = _normalize_ride_group(body.get("group"))
    if not group_code:
        return web.json_response(
            {"ok": False, "error": "Invalid group: expected 'shosse' or 'gravel'"},
            status=400,
            headers=CORS_HEADERS,
        )

    async with ClientSession() as session:
        ok, result = await register_user_ride_slot(
            session=session,
            telegram_id=int(auth_user["telegram_id"]),
            username=str(auth_user.get("username") or ""),
            first_name=str(auth_user.get("first_name") or ""),
            ride_id=ride_id,
            group_code=group_code,
            source_label="Mini App",
        )

    if not ok:
        return web.json_response(
            {"ok": False, "error": result.get("error") or "Registration failed"},
            status=500,
            headers=CORS_HEADERS,
        )

    return web.json_response({"ok": True, **result}, status=200, headers=CORS_HEADERS)


async def api_slot_group_post(request: web.Request):
    """Защищённый эндпоинт POST /api/slots/group: смена выбранной группы (shosse / gravel) в слоте пользователя."""
    init_data = extract_webapp_init_data(request)
    auth_user = verify_telegram_webapp_init_data(init_data)
    if not auth_user:
        return web.json_response(
            {"ok": False, "error": "Unauthorized: invalid Telegram WebApp initData"},
            status=401,
            headers=CORS_HEADERS,
        )

    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Invalid JSON"}, status=400, headers=CORS_HEADERS)

    if not isinstance(body, dict):
        return web.json_response({"ok": False, "error": "Invalid payload"}, status=400, headers=CORS_HEADERS)

    slot_id = str(body.get("slot_id") or body.get("ride_id") or "").strip()
    if not slot_id or not re.fullmatch(r"[A-Za-z0-9_-]{2,64}", slot_id):
        return web.json_response({"ok": False, "error": "Invalid or missing slot_id"}, status=400, headers=CORS_HEADERS)

    group_code = _normalize_ride_group(body.get("group"))
    if not group_code:
        return web.json_response(
            {"ok": False, "error": "Invalid group: expected 'shosse' or 'gravel'"},
            status=400,
            headers=CORS_HEADERS,
        )

    async with ClientSession() as session:
        ok, updated_slot, err = await supabase_update_slot_group(
            session=session,
            telegram_id=int(auth_user["telegram_id"]),
            slot_id=slot_id,
            group_code=group_code,
        )

    if not ok:
        status_code = 404 if "не найден" in err.lower() else 500
        return web.json_response(
            {"ok": False, "error": err or "Group update failed"},
            status=status_code,
            headers=CORS_HEADERS,
        )

    return web.json_response(
        {
            "ok": True,
            "slot": _serialize_cabinet_slot(updated_slot or {}),
        },
        status=200,
        headers=CORS_HEADERS,
    )


async def api_kit_order_options(request: web.Request):
    return web.Response(status=204, headers=CORS_HEADERS)


async def api_kit_order_post(request: web.Request):
    """API-мост для одноэкранной формы заказа велоформы из Mini App."""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Invalid JSON"}, status=400, headers=CORS_HEADERS)

    raw_uid = body.get("user_id")
    if not raw_uid or not str(raw_uid).isdigit():
        return web.json_response({"ok": False, "error": "Missing user_id"}, status=400, headers=CORS_HEADERS)

    user_id = int(raw_uid)
    username = str(body.get("username") or "").strip().lstrip("@")
    first_name = str(body.get("first_name") or "").strip()
    raw_items = body.get("items") or []
    raw_meas = body.get("measurements") or {}

    selected = [k for k in raw_items if isinstance(k, str) and k in kit_order.KIT_ITEMS_BY_KEY]
    if not selected:
        return web.json_response({"ok": False, "error": "Не выбрано ни одной позиции."}, status=400, headers=CORS_HEADERS)

    meas_clean: Dict[str, str] = {}
    if isinstance(raw_meas, dict):
        for k, v in raw_meas.items():
            ks = str(k).strip()
            if ks in kit_order.MEASUREMENTS and v is not None and str(v).strip():
                meas_clean[ks] = str(v).strip()

    async with ClientSession() as session:
        sub = await sb_ensure_subscriber(
            session,
            {"id": user_id, "username": username, "first_name": first_name},
        )
        disc_pct = int((sub or {}).get("club_discount_pct") or 0)
        subtotal, pct, final_total = kit_order.calc_kit_totals(selected, disc_pct)
        tpl_text = kit_order.format_order_template(selected, meas_clean, pct)

        if meas_clean:
            old_m = kit_order.parse_saved_measurements((sub or {}).get("body_measurements"))
            old_m.update(meas_clean)
            await sb_update_subscriber(session, user_id, {"body_measurements": old_m})

        saved_order = await sb_save_kit_order(
            session=session,
            user_id=user_id,
            username=username,
            items=selected,
            measurements=meas_clean,
            subtotal=subtotal,
            discount_pct=pct,
            final_total=final_total,
            formatted_text=tpl_text,
        )
        ord_id = saved_order.get("id") if isinstance(saved_order, dict) else None
        ord_badge = f" #{ord_id}" if ord_id else ""

        uname_disp = f"@{username}" if username else html.escape(first_name or f"ID {user_id}")
        bal_k = await aggregator.sb_get_bonus_balance(session, user_id)
        admin_rows: List[List[Dict[str, Any]]] = [
            [{"text": "👤 Карточка райдера / скидка / бонусы", "callback_data": f"adm_usr_lead:{user_id}"}],
        ]
        if username:
            admin_rows.append([{"text": f"💬 Написать @{username}", "url": f"https://t.me/{username}"}])

        await send_message(
            session,
            ADMIN_ID,
            f"👕 <b>Новая заявка на велоформу из Mini App{ord_badge}!</b>\n"
            f"• Райдер: {uname_disp} (ID: <code>{user_id}</code>)\n"
            f"• 💰 Бонусный баланс: <b>{_fmt_rub(bal_k)} ₽</b>\n\n"
            f"<pre>{html.escape(tpl_text)}</pre>",
            reply_markup={"inline_keyboard": admin_rows},
            message_thread_id=LEADS_TOPIC_ID,
        )

        try:
            await send_message(
                session,
                user_id,
                f"✅ <b>Заявка на велоформу{ord_badge} принята из Mini App!</b>\n\n"
                f"<pre>{html.escape(tpl_text)}</pre>\n\n"
                "Замеры сохранены в твоём Личном кабинете. Организатор (@Piti4) скоро свяжется для подтверждения дизайна и деталей.",
                reply_markup={
                    "inline_keyboard": [
                        [{"text": "💬 Написать организатору (@Piti4)", "url": "https://t.me/Piti4"}],
                        [
                            {"text": "👤 Личный кабинет", "callback_data": "pf_home"},
                            {"text": "🏠 Меню", "callback_data": "nav_overview"},
                        ],
                    ]
                },
            )
        except Exception as exc:
            logging.warning(f"api_kit_order user notify error ({user_id}): {exc}")

    return web.json_response(
        {
            "ok": True,
            "order_id": ord_id,
            "subtotal": subtotal,
            "discount_pct": pct,
            "final_total": final_total,
            "formatted_text": tpl_text,
        },
        headers=CORS_HEADERS,
    )


async def healthcheck(request: web.Request):
    return web.Response(text="OK", status=200)


async def on_startup(app: web.Application):
    app["data_task"] = asyncio.create_task(data_sync_loop())
    app["digest_task"] = asyncio.create_task(digest_scheduler_loop())
    app["aggregator_task"] = asyncio.create_task(aggregator_scheduler_loop())
    app["reminder_task"] = asyncio.create_task(admin_reminder_loop())
    app["user_reminders_task"] = asyncio.create_task(user_reminders_loop())
    app["polling_task"] = asyncio.create_task(polling_loop(app))


async def on_cleanup(app: web.Application):
    for task_name in ["data_task", "digest_task", "aggregator_task", "reminder_task", "user_reminders_task", "polling_task"]:
        task = app.get(task_name)
        if task:
            task.cancel()
            await task


def create_web_app(include_lifecycle: bool = True) -> web.Application:
    app = web.Application(middlewares=[api_cors_middleware])
    app.router.add_get("/", healthcheck)
    app.router.add_get("/health", healthcheck)
    app.router.add_get("/api/health", api_health)
    app.router.add_options("/api/health", api_options_handler)
    app.router.add_get("/api/overrides", api_overrides_get)
    app.router.add_get("/api/cabinet", api_cabinet_get)
    app.router.add_post("/api/rides/register", api_rides_register_post)
    app.router.add_post("/api/slots/group", api_slot_group_post)
    app.router.add_options("/api/kit-order", api_kit_order_options)
    app.router.add_post("/api/kit-order", api_kit_order_post)
    app.router.add_options("/api/{tail:.*}", api_options_handler)
    if include_lifecycle:
        app.on_startup.append(on_startup)
        app.on_cleanup.append(on_cleanup)
    return app


def main():
    app = create_web_app(include_lifecycle=True)
    web.run_app(app, host="0.0.0.0", port=PORT)


if __name__ == "__main__":
    main()