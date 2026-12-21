import datetime
import html
import json
import logging
import os
import re
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple
from aiohttp import ClientSession

SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_SERVICE_KEY = os.getenv("SUPABASE_SERVICE_KEY", "").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3-flash-preview").strip()
GEMINI_FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-2.5-flash").strip()

MSK_TZ = datetime.timezone(datetime.timedelta(hours=3))
_RU_MONTHS_GEN = [
    "", "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
]

VALID_CTA_TYPES = {"shops", "suggest", "buddies", "weather", "profile", "hub"}

CHANGELOG_SYSTEM_PROMPT = """Ты — редактор велоклуба Abhaz Band (шоссе и гравел, Абхазия).
Напиши живой, короткий и полезный пост «Что нового в Abhaz Band Hub» для райдеров на основе сырого списка изменений от создателя клуба.

Правила стиля:
- Пиши на «ты», дружелюбно и по делу, без канцелярита и штампов вроде «мы рады сообщить» или «уважаемые пользователи».
- Говори не языком кода, а языком пользы: что теперь можно сделать быстрее и удобнее.
- Структура: цепляющий короткий заголовок (без HTML-тегов в поле title) → 1 вводное предложение → 2–4 пункта с эмодзи (жирный акцент + 1 строка сути) → короткий призыв попробовать.
- Объём поля text: 450–900 символов. Используй ТОЛЬКО простые HTML-теги Telegram: <b>, <i>, <code>. Не используй Markdown (** или #).
- Не повторяй обновления, которые уже публиковались ранее (если они переданы в контексте), только если пользователь явно не просит переписать текущий выпуск.
- Верни СТРОГО валидный JSON без лишнего текста:
{
  "title": "Короткий заголовок выпуска (до 60 символов)",
  "text": "Готовый текст поста с тегами <b> и <i>",
  "cta_type": "shops | suggest | buddies | weather | profile | hub"
}"""


def _sb_url() -> str:
    return os.getenv("SUPABASE_URL", SUPABASE_URL).strip().rstrip("/")


def _sb_key() -> str:
    return os.getenv("SUPABASE_SERVICE_KEY", SUPABASE_SERVICE_KEY).strip()


def _sb_headers(prefer: str = "return=representation") -> Dict[str, str]:
    key = _sb_key()
    return {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "Prefer": prefer,
    }


def _format_msk_date(iso_ts: Any) -> str:
    if not iso_ts or not isinstance(iso_ts, str):
        return ""
    try:
        dt = datetime.datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        dt_msk = dt.astimezone(MSK_TZ)
        return f"{dt_msk.day} {_RU_MONTHS_GEN[dt_msk.month]} {dt_msk.year}"
    except Exception:
        return ""


def _strip_html(s: str) -> str:
    return re.sub(r"<[^>]+>", "", s or "").strip()


def _extract_json_block(raw: str) -> Optional[dict]:
    txt = (raw or "").strip()
    if not txt:
        return None
    if txt.startswith("```"):
        txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt, flags=re.IGNORECASE).strip()
    try:
        parsed = json.loads(txt)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        m = re.search(r"\{[\s\S]*\}", txt)
        if m:
            try:
                parsed = json.loads(m.group(0))
                return parsed if isinstance(parsed, dict) else None
            except Exception:
                return None
    return None


# ==================== SUPABASE CRUD (bot_changelog) ====================
async def sb_create_changelog(
    session: ClientSession,
    raw_notes: str,
    formatted_text: str,
    cta_type: str = "hub",
    title: str = "",
    status: str = "draft",
) -> Tuple[Optional[dict], str]:
    base = _sb_url()
    if not base or not _sb_key():
        return None, "Не заданы SUPABASE_URL или SUPABASE_SERVICE_KEY."
    eff_cta = cta_type if cta_type in VALID_CTA_TYPES else "hub"
    clean_title = (title or "").strip()[:120]
    if not clean_title:
        first_line = _strip_html((formatted_text or raw_notes).splitlines()[0] if (formatted_text or raw_notes) else "")
        clean_title = (first_line or "Обновление Abhaz Band Hub")[:80]
    payload = {
        "title": clean_title,
        "raw_notes": (raw_notes or "").strip()[:2000],
        "formatted_text": (formatted_text or "").strip()[:3800],
        "cta_type": eff_cta,
        "status": status if status in ("draft", "published") else "draft",
    }
    try:
        async with session.post(f"{base}/rest/v1/bot_changelog", headers=_sb_headers(), json=payload, timeout=15) as resp:
            if resp.status in (200, 201):
                data = await resp.json()
                return (data[0] if isinstance(data, list) and data else None), "OK"
            txt = await resp.text()
            return None, f"Supabase {resp.status}: {txt[:200]}"
    except Exception as exc:
        return None, str(exc)


async def sb_get_changelog(session: ClientSession, entry_id: int) -> Optional[dict]:
    base = _sb_url()
    if not base or not _sb_key():
        return None
    url = f"{base}/rest/v1/bot_changelog?id=eq.{int(entry_id)}&limit=1"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data[0] if isinstance(data, list) and data else None
    except Exception as exc:
        logging.warning(f"sb_get_changelog error: {exc}")
    return None


async def sb_list_changelogs(
    session: ClientSession,
    status: Optional[str] = None,
    limit: int = 20,
) -> List[dict]:
    base = _sb_url()
    if not base or not _sb_key():
        return []
    url = f"{base}/rest/v1/bot_changelog?order=id.desc&limit={int(limit)}"
    if status in ("draft", "published"):
        url += f"&status=eq.{status}"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data if isinstance(data, list) else []
    except Exception as exc:
        logging.warning(f"sb_list_changelogs error: {exc}")
    return []


async def sb_update_changelog(
    session: ClientSession,
    entry_id: int,
    fields: Dict[str, Any],
) -> Tuple[Optional[dict], str]:
    base = _sb_url()
    if not base or not _sb_key():
        return None, "Не заданы SUPABASE_URL или SUPABASE_SERVICE_KEY."
    clean: Dict[str, Any] = {}
    if "title" in fields:
        clean["title"] = str(fields["title"] or "").strip()[:120]
    if "raw_notes" in fields:
        clean["raw_notes"] = str(fields["raw_notes"] or "").strip()[:2000]
    if "formatted_text" in fields:
        clean["formatted_text"] = str(fields["formatted_text"] or "").strip()[:3800]
    if "cta_type" in fields:
        c = str(fields["cta_type"] or "hub").strip().lower()
        clean["cta_type"] = c if c in VALID_CTA_TYPES else "hub"
    if "status" in fields and fields["status"] in ("draft", "published"):
        clean["status"] = fields["status"]
        if fields["status"] == "published":
            clean["published_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    if "sent_count" in fields:
        clean["sent_count"] = int(fields["sent_count"] or 0)
    if not clean:
        return await sb_get_changelog(session, entry_id), "OK"
    url = f"{base}/rest/v1/bot_changelog?id=eq.{int(entry_id)}"
    try:
        async with session.patch(url, headers=_sb_headers(), json=clean, timeout=15) as resp:
            if resp.status in (200, 204):
                data = await resp.json() if resp.status == 200 else None
                row = data[0] if isinstance(data, list) and data else await sb_get_changelog(session, entry_id)
                return row, "OK"
            txt = await resp.text()
            return None, f"Supabase {resp.status}: {txt[:200]}"
    except Exception as exc:
        return None, str(exc)


async def sb_delete_changelog(session: ClientSession, entry_id: int) -> bool:
    base = _sb_url()
    if not base or not _sb_key():
        return False
    url = f"{base}/rest/v1/bot_changelog?id=eq.{int(entry_id)}"
    try:
        async with session.delete(url, headers=_sb_headers("return=minimal"), timeout=15) as resp:
            return resp.status in (200, 204)
    except Exception as exc:
        logging.warning(f"sb_delete_changelog error: {exc}")
    return False


# ==================== GEMINI ГЕНЕРАТОР АНОНСА ====================
def _fallback_format_changelog(raw_notes: str) -> Tuple[str, str, str]:
    lines = [ln.strip(" •-*") for ln in (raw_notes or "").splitlines() if ln.strip()]
    if not lines:
        return "Обновление Abhaz Band Hub", "<b>✨ Что нового в Abhaz Band Hub</b>\n\nОбновили помощника — загляни проверить!", "hub"
    body_lines = [f"• {html.escape(ln)}" for ln in lines[:6]]
    text = (
        "<b>✨ Что нового в Abhaz Band Hub</b>\n\n"
        "Мы немного прокачали помощника, чтобы пользоваться им стало ещё удобнее:\n\n"
        + "\n".join(body_lines)
        + "\n\nЗагляни попробовать 👇"
    )
    low = (raw_notes or "").lower()
    cta = "hub"
    if "предлож" in low or "+100" in low or "добав" in low and "точк" in low:
        cta = "suggest"
    elif "карт" in low or "сервис" in low or "точк" in low or "магазин" in low:
        cta = "shops"
    elif "попутчик" in low or "компаньон" in low:
        cta = "buddies"
    elif "погод" in low:
        cta = "weather"
    return "Обновление Abhaz Band Hub", text, cta


async def generate_changelog_post(
    session: ClientSession,
    raw_notes: str,
    previous_titles: Optional[List[str]] = None,
    user_instruction: str = "",
    current_text: str = "",
) -> Tuple[str, str, str, str]:
    """Возвращает (title, formatted_html, cta_type, note_or_err)."""
    api_key = os.getenv("GEMINI_API_KEY", GEMINI_API_KEY).strip()
    if not api_key:
        t, txt, cta = _fallback_format_changelog(raw_notes)
        return t, txt, cta, "no_gemini_key"

    prev_block = ""
    if previous_titles:
        prev_block = "Уже публиковались ранее (не дублируй без необходимости):\n" + "\n".join(f"- {p}" for p in previous_titles[:8]) + "\n\n"

    if user_instruction and current_text:
        user_prompt = (
            f"{prev_block}"
            f"Исходный список изменений:\n{raw_notes}\n\n"
            f"Текущий вариант поста:\n{current_text}\n\n"
            f"Пожелание редактора (перепиши с учётом этого):\n{user_instruction}"
        )
    else:
        user_prompt = f"{prev_block}Сырой список изменений:\n{raw_notes}"

    models_to_try = [
        os.getenv("GEMINI_MODEL", GEMINI_MODEL).strip() or "gemini-3-flash-preview",
        os.getenv("GEMINI_FALLBACK_MODEL", GEMINI_FALLBACK_MODEL).strip() or "gemini-2.5-flash",
    ]
    seen_m = set()
    last_err = ""
    for model in models_to_try:
        if not model or model in seen_m:
            continue
        seen_m.add(model)
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={urllib.parse.quote(api_key)}"
        payload = {
            "system_instruction": {"parts": [{"text": CHANGELOG_SYSTEM_PROMPT}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"temperature": 0.6, "maxOutputTokens": 900},
        }
        try:
            async with session.post(url, json=payload, timeout=25) as resp:
                if resp.status != 200:
                    last_err = f"Gemini {resp.status}"
                    continue
                data = await resp.json()
                cands = data.get("candidates") or []
                parts = (((cands[0] or {}).get("content") or {}).get("parts") or []) if cands else []
                raw_out = "".join(p.get("text") or "" for p in parts).strip()
                parsed = _extract_json_block(raw_out)
                if parsed and parsed.get("text"):
                    cta = str(parsed.get("cta_type") or "hub").strip().lower()
                    if cta not in VALID_CTA_TYPES:
                        cta = "hub"
                    title = _strip_html(str(parsed.get("title") or "Что нового в Abhaz Band Hub"))[:100]
                    text = str(parsed.get("text")).strip()[:3600]
                    return title, text, cta, "OK"
                last_err = "bad_json"
        except Exception as exc:
            last_err = str(exc)

    t, txt, cta = _fallback_format_changelog(raw_notes)
    return t, txt, cta, f"fallback:{last_err}"


# ==================== КНОПКИ И ЭКРАНЫ ====================
def build_cta_row(cta_type: str, miniapp_url: str, bot_username: str = "AbhazBand_bot") -> List[Dict[str, Any]]:
    clean_app = (miniapp_url or "").strip().rstrip("/")
    c = (cta_type or "hub").strip().lower()
    if c == "shops":
        return [{"text": "🗺 Открыть карту точек", "web_app": {"url": f"{clean_app}/?tab=shops"}}]
    if c == "suggest":
        return [{"text": "➕ Предложить точку (+100 ₽)", "callback_data": "sh_sug_start"}]
    if c == "buddies":
        return [{"text": "🤝 Найти компаньона", "callback_data": "bd_board_me"}]
    if c == "weather":
        return [{"text": "🌤 Вело-погода", "callback_data": "ai_q:weather"}]
    if c == "profile":
        return [{"text": "👤 Личный кабинет", "callback_data": "pf_home"}]
    return [{"text": "🚀 Открыть Abhaz Band Hub", "web_app": {"url": f"{clean_app}/"}}]


def build_post_keyboard(cta_type: str, miniapp_url: str, bot_username: str = "AbhazBand_bot") -> Dict[str, Any]:
    return {
        "inline_keyboard": [
            build_cta_row(cta_type, miniapp_url, bot_username),
            [
                {"text": "✨ Все обновления", "callback_data": "cl_usr_list"},
                {"text": "🏠 Меню", "callback_data": "nav_overview"},
            ],
        ]
    }


def build_admin_changelog_home_ui(entries: List[dict]) -> Tuple[str, Dict[str, Any]]:
    kb_rows: List[List[Dict[str, Any]]] = [
        [{"text": "➕ Создать пост об обновлениях", "callback_data": "cl_new"}],
    ]
    if not entries:
        text = (
            "🆕 <b>Обновления бота («✨ Что нового»)</b>\n\n"
            "Пока выпусков нет. Нажми кнопку ниже, кинь 2–4 пункта своими словами — "
            "бот сам соберёт живой анонс, даст предпросмотр и опубликует в рассылку и историю."
        )
    else:
        text = (
            f"🆕 <b>Обновления бота ({len(entries)})</b>\n\n"
            "<i>📝 черновик • ✅ опубликовано в «✨ Что нового»</i>\n"
            "Выбери выпуск:"
        )
        for e in entries[:12]:
            eid = int(e["id"])
            ico = "✅" if e.get("status") == "published" else "📝"
            t = str(e.get("title") or f"Выпуск #{eid}")[:38]
            kb_rows.append([{"text": f"{ico} #{eid} • {t}", "callback_data": f"cl_view:{eid}"}])
    kb_rows.append([{"text": "⬅️ Назад в панель", "callback_data": "sys_status"}])
    return text, {"inline_keyboard": kb_rows}


def build_admin_changelog_card_ui(
    entry: dict,
    active_users_count: int = 0,
    miniapp_url: str = "",
) -> Tuple[str, Dict[str, Any]]:
    eid = int(entry["id"])
    st = entry.get("status") or "draft"
    st_lbl = "✅ Опубликовано" if st == "published" else "📝 Черновик"
    cta = entry.get("cta_type") or "hub"
    sent_cnt = int(entry.get("sent_count") or 0)
    dt_lbl = _format_msk_date(entry.get("published_at") or entry.get("created_at"))
    meta_extra = f" • Разослано: <b>{sent_cnt}</b>" if sent_cnt else ""
    header = (
        f"🆕 <b>Выпуск #{eid}</b> • {st_lbl}{meta_extra}\n"
        f"📅 <i>{html.escape(dt_lbl)}</i> • Кнопка: <code>{html.escape(cta)}</code>\n\n"
    )
    body = entry.get("formatted_text") or html.escape(entry.get("raw_notes") or "")
    kb_rows: List[List[Dict[str, Any]]] = [
        [
            {"text": "🧪 Тест себе", "callback_data": f"cl_test:{eid}"},
            {"text": "✏️ Переписать", "callback_data": f"cl_rewrite:{eid}"},
        ],
        [
            {"text": "📋 Для канала (скопировать)", "callback_data": f"cl_copy:{eid}"},
        ],
    ]
    if st != "published":
        kb_rows.append([{"text": f"📣 Разослать всем ({active_users_count} чел.)", "callback_data": f"cl_pub_ask:{eid}"}])
        kb_rows.append([{"text": "✅ Только в «✨ Что нового» (без рассылки)", "callback_data": f"cl_mark_pub:{eid}"}])
    else:
        kb_rows.append([{"text": f"📣 Повторить рассылку ({active_users_count} чел.)", "callback_data": f"cl_pub_ask:{eid}"}])
    kb_rows.append([
        {"text": "🗑 Удалить", "callback_data": f"cl_del:{eid}"},
        {"text": "⬅️ К списку", "callback_data": "cl_home"},
    ])
    return (header + body)[:4000], {"inline_keyboard": kb_rows}


def build_user_changelog_ui(
    entries: List[dict],
    miniapp_url: str = "",
    bot_username: str = "AbhazBand_bot",
) -> Tuple[str, Dict[str, Any]]:
    kb_rows: List[List[Dict[str, Any]]] = []
    if not entries:
        text = (
            "✨ <b>Что нового в Abhaz Band Hub</b>\n\n"
            "Мы регулярно обновляем помощника: добавляем новые функции, улучшаем карту точек, дайджест и погоду.\n"
            "Скоро здесь появится история свежих релизов!"
        )
    else:
        latest = entries[0]
        dt_l = _format_msk_date(latest.get("published_at") or latest.get("created_at"))
        text = (
            f"✨ <b>Что нового в Abhaz Band Hub</b>\n"
            f"📅 <i>Последнее обновление: {html.escape(dt_l)}</i>\n\n"
            f"{latest.get('formatted_text') or ''}"
        )[:4000]
        kb_rows.append(build_cta_row(latest.get("cta_type") or "hub", miniapp_url, bot_username))
        if len(entries) > 1:
            text += "\n\n<i>Предыдущие выпуски:</i>"
            for e in entries[1:6]:
                eid = int(e["id"])
                dt_e = _format_msk_date(e.get("published_at") or e.get("created_at"))
                title = str(e.get("title") or f"Выпуск #{eid}")[:32]
                kb_rows.append([{"text": f"📌 {title} ({dt_e})", "callback_data": f"cl_usr_view:{eid}"}])
    kb_rows.append([
        {"text": "👤 В кабинет", "callback_data": "pf_home"},
        {"text": "🏠 Меню", "callback_data": "nav_overview"},
    ])
    return text, {"inline_keyboard": kb_rows}


def build_user_changelog_detail_ui(
    entry: dict,
    miniapp_url: str = "",
    bot_username: str = "AbhazBand_bot",
) -> Tuple[str, Dict[str, Any]]:
    dt_l = _format_msk_date(entry.get("published_at") or entry.get("created_at"))
    text = (
        f"✨ <b>{html.escape(str(entry.get('title') or 'Обновление Abhaz Band Hub'))}</b>\n"
        f"📅 <i>{html.escape(dt_l)}</i>\n\n"
        f"{entry.get('formatted_text') or ''}"
    )[:4000]
    kb_rows = [
        build_cta_row(entry.get("cta_type") or "hub", miniapp_url, bot_username),
        [
            {"text": "⬅️ Все обновления", "callback_data": "cl_usr_list"},
            {"text": "🏠 Меню", "callback_data": "nav_overview"},
        ],
    ]
    return text, {"inline_keyboard": kb_rows}
