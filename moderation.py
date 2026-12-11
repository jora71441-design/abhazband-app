import asyncio
import html
import logging
import random
import re
import time
from typing import Any, Callable, Dict, List, Optional, Set, Tuple
from aiohttp import ClientSession

CAPTCHA_TIMEOUT_SEC = 50   # 50 секунд на прохождение капчи
WELCOME_DELETE_SEC = 180   # 3 минуты до автоудаления приветствия

CORRECT_EMOJI = "🚲"
DECOY_EMOJIS = ["🍕", "🚗", "🎸", "🚀", "🌵", "⚽", "🍔", "🛸", "🕶️", "🎲"]

# Активные капчи: (chat_id, user_id) -> {"msg_id": int, "task": asyncio.Task, "mention": str}
PENDING_CAPTCHAS: Dict[Tuple[int, int], Dict[str, Any]] = {}

# Последнее приветствие в чате: chat_id -> {"msg_id": int, "task": asyncio.Task}
LAST_WELCOME_MSG: Dict[int, Dict[str, Any]] = {}

WELCOME_TEXT_TEMPLATE = (
    "Добро пожаловать в чат ❤️Abhaz🤍Band💚, {mention}!\n"
    "Теперь ты часть большой велобанды 🤗\n\n"
    "Вся информация про события, заезды, кемпы и велодайджест живёт в нашем помощнике: @AbhazBand_ai.\n"
    "Любые вопросы о подборе, покупке и умном поиске: @liferidelife_ai\n"
    "Задавай любые вопросы — мы всегда поможем!"
)

# ==================== АНТИСПАМ И АНТИФЛУД (ГРУППЫ + КОММЕНТАРИИ КАНАЛА) ====================
SERVICE_USER_IDS: Set[int] = {777000, 1087968824}

# Кэш админов чата: chat_id -> (ts_monotonic, set_of_admin_ids)
_ADMIN_CACHE: Dict[int, Tuple[float, Set[int]]] = {}
_ADMIN_CACHE_TTL_SEC = 600.0

# История последних сообщений обычных юзеров для антифлуда и ретро-чистки:
# (chat_id, user_id) -> list[(ts, msg_id, norm_text, media_group_id)]
_RECENT_MSGS: Dict[Tuple[int, int], List[Tuple[float, int, str, Optional[str]]]] = {}
_RECENT_WINDOW_SEC = 120.0
_DUP_WINDOW_SEC = 60.0
_DUP_THRESHOLD = 3         # 3 одинаковых сообщения за 60 сек -> мгновенный бан + чистка
_FLOOD_WINDOW_SEC = 10.0
_FLOOD_THRESHOLD = 6       # 6 сообщений за 10 сек -> антифлуд

# Таблица подмены латиницы и цифр на кириллицу (борьба с обходом спам-фильтров)
_HOMOGLYPH_MAP = str.maketrans({
    "a": "а", "e": "е", "o": "о", "p": "р", "c": "с",
    "x": "х", "y": "у", "k": "к", "m": "м", "t": "т",
    "h": "н", "b": "в", "ё": "е", "0": "о", "3": "з",
    "6": "б", "4": "ч",
})

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\ufeff\u2060\u00ad\u0300-\u036f]")

# Сильные одиночные спам-сигнатуры (срабатывают сразу, без второго фактора)
_SOLO_SPAM_PATTERNS: Tuple[re.Pattern, ...] = tuple(
    re.compile(p, flags=re.IGNORECASE)
    for p in (
        r"без\s+депозит",
        r"без\s+вложен",
        r"подработк\w*\s+\d+",
        r"заработ\w*\s+от\s+\d+",
        r"доход\w*\s+от\s+\d+",
        r"выплат\w*\s+(?:сразу|ежедневн|каждый\s+день)",
        r"оплат\w*\s+(?:сразу|ежедневн|каждый\s+день)\s+от\s+\d+",
        r"набира\w*\s+команд\w*\s+(?:для|на)\s+(?:заработ|удален|работ)",
        r"ищу\s+(?:партнер|сотрудник|людей)\w*\s+(?:для|на)\s+(?:заработ|удален|подработ)",
        r"(?:подробност|информаци|детал)\w*\s+в\s+(?:описании\s+)?профил",
        r"переход\w*\s+(?:по\s+ссылке\s+)?в\s+профил",
        r"ссылк\w*\s+в\s+(?:шапке|описании\s+)?профил",
        r"\b(?:казино|слоты|фриспин|букмекер|договорн\w*\s+матч)\w*",
        r"\b(?:закладк|мефедрон|гашиш|амфетамин|шишки\s+в\s+наличии)\w*",
        r"\b(?:интим|эскорт|порно|слив\s+18|18\+\s+канал)\w*",
        r"\b(?:обнал|дроповод|крипто\s*арбитраж|р2р\s*связк)\w*",
    )
)

# Двухфакторный фильтр: Категория A (оффер/работа/крипта) + Категория B (выплата/срочность/призыв в ЛС)
_SPAM_OFFER_PATTERNS: Tuple[re.Pattern, ...] = tuple(
    re.compile(p, flags=re.IGNORECASE)
    for p in (
        r"\bподработк\w*",
        r"\bзаработ\w*",
        r"\bдоход\w*",
        r"\bудаленн\w*",
        r"\bудаленк\w*",
        r"\bваканси\w*",
        r"\bтребуются\s+(?:люд|парн|девуш|сотрудник|менеджер|оператор)",
        r"\bищу\s+(?:люд|парн|девуш|сотрудник|помощник)",
        r"\bкрипт\w*",
        r"\bарбитраж\w*",
        r"\bтрейдинг\w*",
        r"\bинвестиц\w*",
        r"\bтемк\w*",
        r"\bпрофит\w*",
        r"\bпассивн\w*\s+доход",
        r"\bлегк\w*\s+деньг",
        r"\bбыстр\w*\s+деньг",
        r"\bменеджер\w*\s+(?:в\s+телеграм|маркетплейс|вб|wв|озон)",
    )
)

_SPAM_HOOK_PATTERNS: Tuple[re.Pattern, ...] = tuple(
    re.compile(p, flags=re.IGNORECASE)
    for p in (
        r"\bв\s+сутк",
        r"\bв\s+день\b",
        r"\bв\s+час\b",
        r"\bв\s+недел",
        r"\bежедневн\w*",
        r"\bбез\s+опыт",
        r"\bпиш(?:и|ите)\s+(?:в\s+)?(?:лс|личк|директ|тг|\+)",
        r"\bв\s+лс\b",
        r"\bв\s+личк",
        r"\bставь\s*\+",
        r"\bот\s+\d+[\s.,]*\d*\s*(?:тыс|т\.?р|к\b|руб|₽|\$|usdт)",
        r"\d+[\s.,]*\d*\s*(?:тыс|т\.?р|к\b|руб|₽|\$|usdт)\s*(?:в\s+сутк|в\s+день|в\s+час|за\s+смен)",
        r"\b(?:18|21)\s*\+",
        r"\bс\s+телефон",
        r"\b(?:2|3)\s*часа\s+в\s+день",
        r"\bпару\s+часов",
        r"\bгарантирован",
    )
)


def _normalize_spam_text(raw: str) -> str:
    if not raw:
        return ""
    s = _ZERO_WIDTH_RE.sub("", raw).lower().translate(_HOMOGLYPH_MAP)
    s = re.sub(r"[^a-zа-я0-9+₽$]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _has_external_link(message: dict, raw_text: str) -> bool:
    low = (raw_text or "").lower()
    if any(tok in low for tok in ("http://", "https://", "t.me/", "telegram.me/", "wa.me/")):
        return True
    for ent in (message.get("entities") or []) + (message.get("caption_entities") or []):
        if ent.get("type") in ("url", "text_link"):
            return True
    return False


def detect_spam_reason(raw_text: str, message: Optional[dict] = None) -> Optional[str]:
    """Проверяет текст/подпись на спам (с защитой от подмены букв латиницей). Возвращает причину или None."""
    norm = _normalize_spam_text(raw_text)
    if len(norm) < 6:
        return None

    for pat in _SOLO_SPAM_PATTERNS:
        if pat.search(norm):
            return "спам-сигнатура (заработок/оффер)"

    has_offer = any(p.search(norm) for p in _SPAM_OFFER_PATTERNS)
    has_hook = any(p.search(norm) for p in _SPAM_HOOK_PATTERNS)
    if has_offer and has_hook:
        return "спам-связка (оффер + призыв/выплата)"

    if _has_external_link(message or {}, raw_text) and (has_offer or has_hook):
        return "спам со ссылкой"

    return None


async def _is_chat_admin(
    tg_request: Callable,
    session: ClientSession,
    chat_id: int,
    user_id: int,
    owner_id: int,
) -> bool:
    if user_id == owner_id or user_id in SERVICE_USER_IDS:
        return True
    now = time.monotonic()
    cached = _ADMIN_CACHE.get(chat_id)
    if cached and (now - cached[0]) < _ADMIN_CACHE_TTL_SEC:
        return user_id in cached[1]
    try:
        res = await tg_request(session, "getChatAdministrators", {"chat_id": chat_id})
        if res.get("ok") and isinstance(res.get("result"), list):
            adm_ids = {
                int(item["user"]["id"])
                for item in res["result"]
                if isinstance(item, dict) and isinstance(item.get("user"), dict) and item["user"].get("id")
            }
            adm_ids.add(owner_id)
            _ADMIN_CACHE[chat_id] = (now, adm_ids)
            return user_id in adm_ids
    except Exception as exc:
        logging.warning(f"getChatAdministrators({chat_id}) error: {exc}")
    return False


async def _purge_and_ban_spammer(
    tg_request: Callable,
    send_message: Callable,
    session: ClientSession,
    chat: dict,
    user: dict,
    sender_chat: Optional[dict],
    msg_ids: List[int],
    reason: str,
    snippet: str,
    admin_id: int,
    leads_topic_id: Optional[int] = None,
) -> None:
    chat_id = int(chat["id"])
    uid = int(user.get("id") or 0)
    chat_title = html.escape(str(chat.get("title") or chat_id))

    # 1. Удаляем все собранные сообщения спамера
    for mid in sorted(set(msg_ids)):
        if mid:
            try:
                await tg_request(session, "deleteMessage", {"chat_id": chat_id, "message_id": mid})
            except Exception:
                pass

    # 2. Баним пользователя (с revoke_messages=True) или спам-канал
    if sender_chat and sender_chat.get("id") and int(sender_chat["id"]) != chat_id:
        try:
            await tg_request(
                session,
                "banChatSenderChat",
                {"chat_id": chat_id, "sender_chat_id": int(sender_chat["id"])},
            )
        except Exception as exc:
            logging.warning(f"banChatSenderChat error: {exc}")
    elif uid:
        try:
            await tg_request(
                session,
                "banChatMember",
                {"chat_id": chat_id, "user_id": uid, "revoke_messages": True},
            )
        except Exception as exc:
            logging.warning(f"banChatMember({chat_id}, {uid}) error: {exc}")

    # 3. Короткий отчёт владельцу с кнопкой быстрого разбана
    who = _user_mention(user) if uid else html.escape(str((sender_chat or {}).get("title") or "Канал"))
    safe_snip = html.escape((snippet or "").strip()[:220])
    kb = (
        {"inline_keyboard": [[{"text": "↩️ Разбанить (если ошибка)", "callback_data": f"mod_unban:{chat_id}:{uid}"}]]}
        if uid and not sender_chat
        else None
    )
    try:
        await send_message(
            session,
            admin_id,
            f"🛡 <b>Антиспам сработал в «{chat_title}»</b>\n"
            f"• Кто: {who} (<code>{uid}</code>)\n"
            f"• Причина: <b>{html.escape(reason)}</b>\n"
            f"• Удалено сообщений: <b>{len(set(msg_ids))}</b> + бан\n"
            f"• Текст: <i>{safe_snip}</i>",
            reply_markup=kb,
            message_thread_id=leads_topic_id,
        )
    except Exception as exc:
        logging.warning(f"Spam report send error: {exc}")


async def check_group_message(
    tg_request: Callable,
    send_message: Callable,
    session: ClientSession,
    message: dict,
    admin_id: int,
    leads_topic_id: Optional[int] = None,
) -> bool:
    """
    Проверяет любое групповое сообщение (включая комментарии под постами канала, фото с подписью и правки)
    на спам, массовые дубли и флуд. Возвращает True, если сообщение удалено как спам/флуд.
    """
    chat = message.get("chat") or {}
    if chat.get("type") not in ("group", "supergroup"):
        return False

    # Авто-пересылки постов из привязанного канала не трогаем
    if message.get("is_automatic_forward"):
        return False

    chat_id = int(chat["id"])
    msg_id = int(message.get("message_id") or 0)
    user = message.get("from") or {}
    uid = int(user.get("id") or 0)
    sender_chat = message.get("sender_chat")

    if user.get("is_bot"):
        return False

    # Сообщение от имени самой группы (анонимный админ) не трогаем
    if sender_chat and int(sender_chat.get("id") or 0) == chat_id:
        return False

    # Белый список админов и владельца
    if uid and await _is_chat_admin(tg_request, session, chat_id, uid, admin_id):
        return False

    raw_text = (message.get("text") or message.get("caption") or "").strip()
    norm_text = _normalize_spam_text(raw_text)
    now = time.monotonic()
    media_gid = message.get("media_group_id")

    # Ведём историю сообщений пользователя в этом чате
    key = (chat_id, uid or int((sender_chat or {}).get("id") or 0))
    hist = [item for item in _RECENT_MSGS.get(key, []) if (now - item[0]) <= _RECENT_WINDOW_SEC]
    hist.append((now, msg_id, norm_text, str(media_gid) if media_gid else None))
    _RECENT_MSGS[key] = hist[-15:]

    # 1. Мгновенная проверка текста/подписи на спам-сигнатуры
    spam_reason = detect_spam_reason(raw_text, message=message)
    if spam_reason:
        all_mids = [m[1] for m in hist]
        _RECENT_MSGS.pop(key, None)
        await _purge_and_ban_spammer(
            tg_request,
            send_message,
            session,
            chat,
            user,
            sender_chat,
            all_mids,
            spam_reason,
            raw_text,
            admin_id,
            leads_topic_id=leads_topic_id,
        )
        return True

    # 2. Антидубль (3 одинаковых сообщения за 60 сек — даже если формулировка новая)
    if len(norm_text) >= 12:
        dup_hits = [m for m in hist if (now - m[0]) <= _DUP_WINDOW_SEC and m[2] == norm_text]
        if len(dup_hits) >= _DUP_THRESHOLD:
            all_mids = [m[1] for m in hist]
            _RECENT_MSGS.pop(key, None)
            await _purge_and_ban_spammer(
                tg_request,
                send_message,
                session,
                chat,
                user,
                sender_chat,
                all_mids,
                f"массовые дубли ({len(dup_hits)}× за 60 сек)",
                raw_text,
                admin_id,
                leads_topic_id=leads_topic_id,
            )
            return True

    # 3. Антифлуд (6+ отдельных сообщений за 10 сек, не считая фото-альбомы)
    recent_burst = [m for m in hist if (now - m[0]) <= _FLOOD_WINDOW_SEC]
    uniq_burst = []
    seen_mg = set()
    for m in recent_burst:
        if m[3]:
            if m[3] in seen_mg:
                continue
            seen_mg.add(m[3])
        uniq_burst.append(m)

    if len(uniq_burst) >= _FLOOD_THRESHOLD:
        all_mids = [m[1] for m in recent_burst]
        _RECENT_MSGS.pop(key, None)
        await _purge_and_ban_spammer(
            tg_request,
            send_message,
            session,
            chat,
            user,
            sender_chat,
            all_mids,
            f"флуд ({len(uniq_burst)} сообщений за 10 сек)",
            raw_text or "[медиа-флуд]",
            admin_id,
            leads_topic_id=leads_topic_id,
        )
        return True

    return False


async def handle_admin_ban_command(
    tg_request: Callable,
    send_message: Callable,
    session: ClientSession,
    message: dict,
    admin_id: int,
    leads_topic_id: Optional[int] = None,
) -> bool:
    """Обработка команд /ban и /spam в ответ на сообщение в группе (только для админов)."""
    chat = message.get("chat") or {}
    if chat.get("type") not in ("group", "supergroup"):
        return False
    text = (message.get("text") or "").strip().lower()
    if not (text.startswith("/ban") or text.startswith("/spam")):
        return False

    chat_id = int(chat["id"])
    caller = message.get("from") or {}
    caller_id = int(caller.get("id") or 0)
    if not await _is_chat_admin(tg_request, session, chat_id, caller_id, admin_id):
        return False

    cmd_msg_id = int(message.get("message_id") or 0)
    if cmd_msg_id:
        try:
            await tg_request(session, "deleteMessage", {"chat_id": chat_id, "message_id": cmd_msg_id})
        except Exception:
            pass

    reply = message.get("reply_to_message")
    if not isinstance(reply, dict):
        return True

    target_user = reply.get("from") or {}
    target_uid = int(target_user.get("id") or 0)
    target_sender_chat = reply.get("sender_chat")
    target_mid = int(reply.get("message_id") or 0)

    if target_uid and await _is_chat_admin(tg_request, session, chat_id, target_uid, admin_id):
        return True

    snippet = (reply.get("text") or reply.get("caption") or "[медиа]").strip()
    key = (chat_id, target_uid or int((target_sender_chat or {}).get("id") or 0))
    extra_mids = [m[1] for m in _RECENT_MSGS.pop(key, [])]
    all_mids = [target_mid] + extra_mids

    await _purge_and_ban_spammer(
        tg_request,
        send_message,
        session,
        chat,
        target_user,
        target_sender_chat,
        all_mids,
        "ручной бан админом (/ban)",
        snippet,
        admin_id,
        leads_topic_id=leads_topic_id,
    )
    return True


async def handle_unban_callback(
    tg_request: Callable,
    edit_message: Callable,
    session: ClientSession,
    callback_query: dict,
    admin_id: int,
) -> bool:
    """Кнопка «↩️ Разбанить» в отчёте антиспама для владельца."""
    data = callback_query.get("data", "")
    if not data.startswith("mod_unban:"):
        return False

    cb_id = callback_query["id"]
    clicker_id = int((callback_query.get("from") or {}).get("id") or 0)
    if clicker_id != admin_id:
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "Только для админа", "show_alert": True})
        return True

    parts = data.split(":")
    try:
        target_chat_id = int(parts[1])
        target_uid = int(parts[2])
    except (IndexError, ValueError):
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return True

    res = await tg_request(
        session,
        "unbanChatMember",
        {"chat_id": target_chat_id, "user_id": target_uid, "only_if_banned": True},
    )
    msg = callback_query.get("message") or {}
    if res.get("ok"):
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "✅ Пользователь разбанен"})
        if msg:
            await edit_message(
                session,
                msg["chat"]["id"],
                msg["message_id"],
                f"↩️ <b>Пользователь <code>{target_uid}</code> разбанен</b> в чате <code>{target_chat_id}</code>.",
            )
    else:
        err = str(res.get("description") or "ошибка")[:120]
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id, "text": f"Не удалось: {err}", "show_alert": True})
    return True


def _user_mention(user: dict) -> str:
    if user.get("username"):
        return f"@{html.escape(user['username'])}"
    uid = user.get("id", 0)
    name = html.escape(user.get("first_name") or "Райдер")
    return f'<a href="tg://user?id={uid}">{name}</a>'


async def _restrict_user(
    tg_request: Callable,
    session: ClientSession,
    chat_id: int,
    user_id: int,
    can_send: bool,
) -> dict:
    permissions = {
        "can_send_messages": can_send,
        "can_send_audios": can_send,
        "can_send_documents": can_send,
        "can_send_photos": can_send,
        "can_send_videos": can_send,
        "can_send_video_notes": can_send,
        "can_send_voice_notes": can_send,
        "can_send_polls": can_send,
        "can_send_other_messages": can_send,
        "can_add_web_page_previews": can_send,
    }
    return await tg_request(
        session,
        "restrictChatMember",
        {
            "chat_id": chat_id,
            "user_id": user_id,
            "permissions": permissions,
        },
    )


async def _kick_user_soft(
    tg_request: Callable,
    session: ClientSession,
    chat_id: int,
    user_id: int,
    msg_id: int,
    reason: str,
):
    """Удаляет сообщение капчи и мягко кикает пользователя (ban + unban)."""
    try:
        await tg_request(session, "deleteMessage", {"chat_id": chat_id, "message_id": msg_id})
        await tg_request(session, "banChatMember", {"chat_id": chat_id, "user_id": user_id})
        await tg_request(session, "unbanChatMember", {"chat_id": chat_id, "user_id": user_id, "only_if_banned": True})
        logging.info(f"🛡 Антиспам: пользователь {user_id} кикнут ({reason}) из чата {chat_id}")
    except Exception as exc:
        logging.warning(f"Ошибка кика ({chat_id}, {user_id}): {exc}")


async def _captcha_timeout_worker(
    tg_request: Callable,
    session: ClientSession,
    chat_id: int,
    user_id: int,
    msg_id: int,
):
    try:
        await asyncio.sleep(CAPTCHA_TIMEOUT_SEC)
        key = (chat_id, user_id)
        if key not in PENDING_CAPTCHAS:
            return
        PENDING_CAPTCHAS.pop(key, None)
        await _kick_user_soft(tg_request, session, chat_id, user_id, msg_id, "таймаут капчи")
    except asyncio.CancelledError:
        pass
    except Exception as exc:
        logging.warning(f"Ошибка таймаута капчи ({chat_id}, {user_id}): {exc}")


async def _welcome_cleanup_worker(
    tg_request: Callable,
    session: ClientSession,
    chat_id: int,
    msg_id: int,
):
    try:
        await asyncio.sleep(WELCOME_DELETE_SEC)
        cur = LAST_WELCOME_MSG.get(chat_id)
        if cur and cur.get("msg_id") == msg_id:
            LAST_WELCOME_MSG.pop(chat_id, None)
        await tg_request(session, "deleteMessage", {"chat_id": chat_id, "message_id": msg_id})
    except asyncio.CancelledError:
        pass
    except Exception as exc:
        logging.debug(f"Не удалось удалить приветствие ({chat_id}, {msg_id}): {exc}")


async def _schedule_welcome_cleanup(
    tg_request: Callable,
    session: ClientSession,
    chat_id: int,
    msg_id: int,
):
    """Удаляет предыдущее приветствие (если ещё висит) и ставит таймер на 3 мин для текущего."""
    prev = LAST_WELCOME_MSG.pop(chat_id, None)
    if prev:
        if prev.get("task"):
            prev["task"].cancel()
        prev_id = prev.get("msg_id")
        if prev_id and prev_id != msg_id:
            try:
                await tg_request(session, "deleteMessage", {"chat_id": chat_id, "message_id": prev_id})
            except Exception:
                pass
    task = asyncio.create_task(_welcome_cleanup_worker(tg_request, session, chat_id, msg_id))
    LAST_WELCOME_MSG[chat_id] = {"msg_id": msg_id, "task": task}


def _build_emoji_captcha_keyboard(uid: int) -> dict:
    decoys = random.sample(DECOY_EMOJIS, 3)
    options = [(CORRECT_EMOJI, f"cap_ok:{uid}:1")] + [
        (em, f"cap_ok:{uid}:0:{idx}") for idx, em in enumerate(decoys)
    ]
    random.shuffle(options)
    return {
        "inline_keyboard": [
            [{"text": em, "callback_data": cb} for em, cb in options]
        ]
    }


async def handle_new_chat_members(
    tg_request: Callable,
    send_message: Callable,
    session: ClientSession,
    message: dict,
):
    """Обработка входа новых участников в группу: чистка сервисного сообщения + эмодзи-капча."""
    chat = message.get("chat", {})
    if chat.get("type") not in ("group", "supergroup"):
        return

    chat_id = chat["id"]
    msg_id = message.get("message_id")
    members = message.get("new_chat_members") or []

    # Удаляем системное сообщение «вступил в группу»
    if msg_id:
        try:
            await tg_request(session, "deleteMessage", {"chat_id": chat_id, "message_id": msg_id})
        except Exception:
            pass

    for member in members:
        if member.get("is_bot"):
            continue
        uid = member.get("id")
        if not uid:
            continue

        mention = _user_mention(member)
        await _restrict_user(tg_request, session, chat_id, uid, can_send=False)

        kb = _build_emoji_captcha_keyboard(uid)
        res = await send_message(
            session,
            chat_id,
            f"👋 Привет, {mention}!\n"
            f"<b>Нажми на велосипед, чтобы войти</b> в чат ❤️Abhaz🤍Band💚 "
            f"(у тебя есть <b>{CAPTCHA_TIMEOUT_SEC} секунд</b>).",
            reply_markup=kb,
        )
        cap_msg_id = res.get("result", {}).get("message_id") if res.get("ok") else None
        if cap_msg_id:
            key = (chat_id, uid)
            old = PENDING_CAPTCHAS.pop(key, None)
            if old and old.get("task"):
                old["task"].cancel()
            task = asyncio.create_task(
                _captcha_timeout_worker(tg_request, session, chat_id, uid, cap_msg_id)
            )
            PENDING_CAPTCHAS[key] = {
                "msg_id": cap_msg_id,
                "task": task,
                "mention": mention,
            }


async def handle_left_chat_member(
    tg_request: Callable,
    session: ClientSession,
    message: dict,
):
    """Удаляет системное сообщение «покинул группу»."""
    chat = message.get("chat", {})
    if chat.get("type") not in ("group", "supergroup"):
        return
    msg_id = message.get("message_id")
    if msg_id:
        try:
            await tg_request(session, "deleteMessage", {"chat_id": chat["id"], "message_id": msg_id})
        except Exception:
            pass


async def handle_captcha_callback(
    tg_request: Callable,
    edit_message: Callable,
    session: ClientSession,
    callback_query: dict,
    miniapp_url: str,
) -> bool:
    """Обработка нажатия кнопки эмодзи-капчи. Возвращает True, если callback обработан."""
    data = callback_query.get("data", "")
    if not data.startswith("cap_ok:"):
        return False

    cb_id = callback_query["id"]
    clicker = callback_query.get("from", {})
    clicker_id = clicker.get("id")
    msg = callback_query.get("message", {})
    if not msg:
        return True

    chat_id = msg["chat"]["id"]
    msg_id = msg["message_id"]

    parts = data.split(":")
    try:
        target_uid = int(parts[1])
    except (IndexError, ValueError):
        await tg_request(session, "answerCallbackQuery", {"callback_query_id": cb_id})
        return True

    if clicker_id != target_uid:
        await tg_request(
            session,
            "answerCallbackQuery",
            {
                "callback_query_id": cb_id,
                "text": "Эта кнопка только для нового участника чата 😉",
                "show_alert": True,
            },
        )
        return True

    is_correct = len(parts) < 3 or parts[2] == "1"

    key = (chat_id, target_uid)
    entry = PENDING_CAPTCHAS.pop(key, None)
    if entry and entry.get("task"):
        entry["task"].cancel()

    if not is_correct:
        await tg_request(
            session,
            "answerCallbackQuery",
            {
                "callback_query_id": cb_id,
                "text": "❌ Неверный выбор! Попробуй зайти в чат ещё раз.",
                "show_alert": True,
            },
        )
        await _kick_user_soft(tg_request, session, chat_id, target_uid, msg_id, "неверная кнопка капчи")
        return True

    # Снимаем ограничения
    await _restrict_user(tg_request, session, chat_id, target_uid, can_send=True)

    mention = entry["mention"] if entry and entry.get("mention") else _user_mention(clicker)
    welcome_text = WELCOME_TEXT_TEMPLATE.format(mention=mention)
    welcome_kb = {
        "inline_keyboard": [
            [{"text": "🚀 Открыть Abhaz Band Hub", "url": "https://t.me/AbhazBand_ai"}]
        ]
    }
    await edit_message(session, chat_id, msg_id, welcome_text, reply_markup=welcome_kb)
    await _schedule_welcome_cleanup(tg_request, session, chat_id, msg_id)
    await tg_request(
        session,
        "answerCallbackQuery",
        {"callback_query_id": cb_id, "text": "✅ Добро пожаловать в Abhaz Band!"},
    )
    return True
