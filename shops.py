import html
import logging
import os
import re
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple
from aiohttp import ClientSession

SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_SERVICE_KEY = os.getenv("SUPABASE_SERVICE_KEY", "").strip()

SHOP_CATEGORIES: List[Tuple[str, str, str]] = [
    ("service", "🔧", "Велосервис и ТО"),
    ("friendly", "☕", "Френдли-точки"),
    ("clubs", "🚴", "Велоклубы"),
    ("bikes", "🚲", "Прокат"),
    ("parts", "⚙️", "Комплектующие"),
    ("gear", "👕", "Экип"),
    ("nutrition", "⚡", "Питание"),
    ("wheels", "🛞", "Колёса"),  # скрыто в меню, объединено с «Комплектующие» (легко вернуть при масштабировании)
]
SHOP_MENU_CATEGORIES: List[Tuple[str, str, str]] = [
    ("service", "🔧", "Велосервис и ТО"),
    ("friendly", "☕", "Френдли-точки"),
    ("clubs", "🚴", "Велоклубы"),
    ("bikes", "🚲", "Прокат"),
    ("parts", "⚙️", "Комплектующие"),
    ("gear", "👕", "Экип"),
    ("nutrition", "⚡", "Питание"),
]
SHOP_CAT_META: Dict[str, Tuple[str, str]] = {k: (em, title) for k, em, title in SHOP_CATEGORIES}
VALID_SHOP_CATS = set(SHOP_CAT_META.keys())

SHOP_CATEGORIES_CHEATSHEET = (
    "<b>Шпаргалка категорий для карты:</b>\n"
    "• <code>service</code> — 🔧 Велосервис и ТО\n"
    "• <code>friendly</code> — ☕ Френдли-точки / кафе / бар\n"
    "• <code>clubs</code> — 🚴 Велоклубы\n"
    "• <code>bikes</code> — 🚲 Прокат\n"
    "• <code>parts</code> — ⚙️ Комплектующие (включая колёса)\n"
    "• <code>gear</code> — 👕 Экип\n"
    "• <code>nutrition</code> — ⚡ Питание\n"
    "• <code>wheels</code> — 🛞 Колёса (скрыто, идёт в «Комплектующие»)\n"
    "<b>Регионы:</b> <code>sochi_abhazia</code>, <code>msk</code>, <code>spb</code>, <code>krasnodar</code>, <code>other</code>, <code>all</code>"
)

SHOP_DIALOG_PROMPTS: Dict[str, Dict[str, str]] = {
    "wheels": {
        "dative": "колёсам",
        "question": (
            "Какие именно колёса ищешь — под шоссе или гравел? "
            "Высокий аэропрофиль (50–60 мм) или лёгкие горные? "
            "Можешь сразу указать примерный бюджет — подскажу, на что смотреть и где лучше взять."
        ),
        "history_user": "Ищу колёса, помоги подобрать",
    },
    "parts": {
        "dative": "комплектующим",
        "question": (
            "Что именно присматриваешь — электронику (Di2 / AXS / WheelTop), "
            "трансмиссию и расходники, покрышки или апгрейд кокпита? "
            "Напиши своими словами — сориентирую по вариантам и наличию."
        ),
        "history_user": "Ищу велокомплектующие, помоги подобрать",
    },
    "gear": {
        "dative": "экипу",
        "question": (
            "Что именно ищешь — шлем, велотуфли, очки или одежду? "
            "Напиши под какую погоду или задачу — подскажу, где померить в наличии или выгодно заказать."
        ),
        "history_user": "Ищу велоэкипировку, помоги подобрать",
    },
    "nutrition": {
        "dative": "питанию",
        "question": (
            "Под какую задачу берёшь — гели на гонку, изотоник на тренировки или набор на целый кемп? "
            "Напиши сюда или сразу нажми кнопку расчёта ниже."
        ),
        "history_user": "Ищу спортивное питание и гели, помоги подобрать",
    },
    "bikes": {
        "dative": "прокату",
        "question": (
            "Какой велосипед нужен в прокат — шоссе, гравел или МТБ? "
            "Напиши свой рост и даты — подскажу проверенные точки проката."
        ),
        "history_user": "Ищу прокат велосипеда",
    },
    "service": {
        "dative": "велосервису",
        "question": (
            "Какая задача по сервису — полное ТО, настройка трансмиссии, правка колёс или сборка? "
            "Напиши — подскажу, куда лучше обратиться."
        ),
        "history_user": "Ищу велосервис, подскажи куда обратиться",
    },
    "friendly": {
        "dative": "френдли-точкам",
        "question": (
            "Ищешь кофейню для кофе-стопа, вело-френдли кафе или место для отдыха после заезда? "
            "Напиши район — подскажу проверенные дружеские места!"
        ),
        "history_user": "Ищу вело-френдли кафе или кофейню",
    },
    "clubs": {
        "dative": "велоклубам",
        "question": (
            "Ищешь шоссейный, гравийный или МТБ велоклуб в своём регионе? "
            "Напиши город — подскажу, с кем катнуть!"
        ),
        "history_user": "Ищу велоклуб в своём городе",
    },
}

SHOP_REGIONS: Dict[str, str] = {
    "sochi_abhazia": "🌴 Абхазия / Сочи",
    "msk": "🏙 Москва и ЦФО",
    "spb": "⚓ СПб и Северо-Запад",
    "krasnodar": "☀️ Краснодар и Юг",
    "other": "🌍 Другой город",
    "all": "🇷🇺 Вся Россия",
}

CAT_ALIASES: Dict[str, str] = {
    "wheels": "wheels", "колеса": "wheels", "колёса": "wheels", "покрышки": "wheels",
    "parts": "parts", "запчасти": "parts", "трансмиссия": "parts", "комплектующие": "parts",
    "gear": "gear", "экип": "gear", "экипировка": "gear", "одежда": "gear", "шлемы": "gear",
    "bikes": "bikes", "прокат": "bikes", "аренда": "bikes", "велосипеды": "bikes", "велы": "bikes", "рамы": "bikes",
    "nutrition": "nutrition", "питание": "nutrition", "гели": "nutrition",
    "service": "service", "сервис": "service", "то": "service", "мастерская": "service",
    "friendly": "friendly", "кафе": "friendly", "кофе": "friendly", "френдли": "friendly", "дружеские": "friendly", "точки": "friendly",
    "clubs": "clubs", "клубы": "clubs", "велоклуб": "clubs", "велоклубы": "clubs", "клуб": "clubs",
}


def _sb_headers() -> Dict[str, str]:
    key = os.getenv("SUPABASE_SERVICE_KEY", SUPABASE_SERVICE_KEY).strip()
    return {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "Prefer": "return=representation",
    }


def _sb_url() -> str:
    return os.getenv("SUPABASE_URL", SUPABASE_URL).strip().rstrip("/")


def _clean_cat_list(raw: Any) -> List[str]:
    if isinstance(raw, list):
        out = []
        for x in raw:
            k = CAT_ALIASES.get(str(x or "").strip().lower())
            if k and k not in out:
                out.append(k)
        return out
    if isinstance(raw, str):
        parts = re.split(r"[,;/\s]+", raw.strip().lower())
        out = []
        for p in parts:
            k = CAT_ALIASES.get(p.strip())
            if k and k not in out:
                out.append(k)
        return out
    return []


def _clean_tags_list(raw: Any) -> List[str]:
    if isinstance(raw, list):
        out = []
        for x in raw:
            t = str(x or "").strip()[:50]
            if t and t != "-" and t not in out:
                out.append(t)
        return out[:4]
    if isinstance(raw, str):
        cleaned = raw.strip()
        if not cleaned or cleaned == "-":
            return []
        parts = re.split(r"[,;\n]+", cleaned)
        out = []
        for p in parts:
            t = p.strip()[:50]
            if t and t != "-" and t not in out:
                out.append(t)
        return out[:4]
    return []


def parse_coords_text(raw: str) -> Tuple[Optional[float], Optional[float], str]:
    """Парсит координаты вида '43.5855, 39.7231' или '43.5855 39.7231' (либо '-' для очистки)."""
    cleaned = (raw or "").strip()
    if not cleaned or cleaned.lower() in ("-", "clear", "удалить", "очистить", "нет"):
        return None, None, "CLEAR"
    nums = re.findall(r"-?\d+(?:[.,]\d+)?", cleaned)
    if len(nums) < 2:
        return None, None, "Не удалось распознать два числа (широта, долгота). Пример: 43.5855, 39.7231"
    try:
        lat = float(nums[0].replace(",", "."))
        lon = float(nums[1].replace(",", "."))
    except ValueError:
        return None, None, "Некорректный формат чисел. Пример: 43.5855, 39.7231"
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None, None, "Координаты вне допустимого диапазона (широта -90..90, долгота -180..180)."
    return round(lat, 6), round(lon, 6), "OK"


# ==================== SUPABASE CRUD ====================
async def sb_list_shops(
    session: ClientSession,
    active_only: bool = True,
    limit: int = 100,
) -> List[dict]:
    base = _sb_url()
    if not base or not os.getenv("SUPABASE_SERVICE_KEY", SUPABASE_SERVICE_KEY).strip():
        return []
    url = f"{base}/rest/v1/shops?order=is_partner.desc,id.desc&limit={int(limit)}"
    if active_only:
        url += "&is_active=eq.true"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data if isinstance(data, list) else []
    except Exception as exc:
        logging.warning(f"sb_list_shops error: {exc}")
    return []


async def sb_get_shop(session: ClientSession, shop_id: int) -> Optional[dict]:
    base = _sb_url()
    if not base or not os.getenv("SUPABASE_SERVICE_KEY", SUPABASE_SERVICE_KEY).strip():
        return None
    url = f"{base}/rest/v1/shops?id=eq.{int(shop_id)}&limit=1"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data[0] if isinstance(data, list) and data else None
    except Exception as exc:
        logging.warning(f"sb_get_shop error: {exc}")
    return None


async def sb_add_shop(session: ClientSession, payload: Dict[str, Any]) -> Tuple[Optional[dict], str]:
    base = _sb_url()
    if not base or not os.getenv("SUPABASE_SERVICE_KEY", SUPABASE_SERVICE_KEY).strip():
        return None, "Не заданы SUPABASE_URL или SUPABASE_SERVICE_KEY."
    url = f"{base}/rest/v1/shops"
    clean_payload = {
        "name": str(payload.get("name") or "").strip()[:120],
        "region": str(payload.get("region") or "all").strip().lower()[:40],
        "city": str(payload.get("city") or "").strip()[:80],
        "ships_rf": bool(payload.get("ships_rf", True)),
        "in_stock_categories": _clean_cat_list(payload.get("in_stock_categories")),
        "on_order_categories": _clean_cat_list(payload.get("on_order_categories")),
        "is_partner": bool(payload.get("is_partner", False)),
        "tags": _clean_tags_list(payload.get("tags")),
        "discount": str(payload.get("discount") or "").strip()[:120],
        "promo_code": str(payload.get("promo_code") or "").strip()[:80],
        "url": str(payload.get("url") or "").strip()[:260],
        "notes": str(payload.get("notes") or "").strip()[:500],
        "is_active": bool(payload.get("is_active", True)),
    }
    if payload.get("lat") is not None and payload.get("lon") is not None:
        clean_payload["lat"] = float(payload["lat"])
        clean_payload["lon"] = float(payload["lon"])
    if not clean_payload["name"]:
        return None, "Не указано название магазина."
    if not clean_payload["in_stock_categories"] and not clean_payload["on_order_categories"]:
        return None, "Укажи хотя бы одну категорию в «В наличии» или «Под заказ»."
    try:
        async with session.post(url, headers=_sb_headers(), json=clean_payload, timeout=15) as resp:
            if resp.status in (200, 201):
                data = await resp.json()
                return (data[0] if isinstance(data, list) and data else None), "OK"
            txt = await resp.text()
            return None, f"Supabase {resp.status}: {txt[:200]}"
    except Exception as exc:
        return None, str(exc)


async def sb_toggle_shop_partner(session: ClientSession, shop_id: int, is_partner: bool) -> bool:
    base = _sb_url()
    if not base or not os.getenv("SUPABASE_SERVICE_KEY", SUPABASE_SERVICE_KEY).strip():
        return False
    url = f"{base}/rest/v1/shops?id=eq.{int(shop_id)}"
    try:
        async with session.patch(url, headers=_sb_headers(), json={"is_partner": bool(is_partner)}, timeout=15) as resp:
            return resp.status in (200, 204)
    except Exception as exc:
        logging.warning(f"sb_toggle_shop_partner error: {exc}")
    return False


async def sb_update_shop_discount(session: ClientSession, shop_id: int, discount: str) -> Tuple[bool, str]:
    base = _sb_url()
    if not base or not os.getenv("SUPABASE_SERVICE_KEY", SUPABASE_SERVICE_KEY).strip():
        return False, "Не заданы SUPABASE_URL или SUPABASE_SERVICE_KEY."
    clean_d = str(discount or "").strip()[:120]
    url = f"{base}/rest/v1/shops?id=eq.{int(shop_id)}"
    try:
        async with session.patch(url, headers=_sb_headers(), json={"discount": clean_d}, timeout=15) as resp:
            if resp.status in (200, 204):
                return True, "OK"
            txt = await resp.text()
            return False, f"Supabase {resp.status}: {txt[:200]}"
    except Exception as exc:
        logging.warning(f"sb_update_shop_discount error: {exc}")
        return False, str(exc)


async def sb_update_shop_coords(
    session: ClientSession,
    shop_id: int,
    lat: Optional[float],
    lon: Optional[float],
) -> Tuple[bool, str]:
    base = _sb_url()
    if not base or not os.getenv("SUPABASE_SERVICE_KEY", SUPABASE_SERVICE_KEY).strip():
        return False, "Не заданы SUPABASE_URL или SUPABASE_SERVICE_KEY."
    url = f"{base}/rest/v1/shops?id=eq.{int(shop_id)}"
    body = {"lat": lat, "lon": lon}
    try:
        async with session.patch(url, headers=_sb_headers(), json=body, timeout=15) as resp:
            if resp.status in (200, 204):
                return True, "OK"
            txt = await resp.text()
            return False, f"Supabase {resp.status}: {txt[:200]}"
    except Exception as exc:
        logging.warning(f"sb_update_shop_coords error: {exc}")
        return False, str(exc)


async def sb_delete_shop(session: ClientSession, shop_id: int) -> bool:
    base = _sb_url()
    if not base or not os.getenv("SUPABASE_SERVICE_KEY", SUPABASE_SERVICE_KEY).strip():
        return False
    url = f"{base}/rest/v1/shops?id=eq.{int(shop_id)}"
    try:
        async with session.delete(url, headers=_sb_headers(), timeout=15) as resp:
            return resp.status in (200, 204)
    except Exception as exc:
        logging.warning(f"sb_delete_shop error: {exc}")
    return False


async def sb_update_shop(session: ClientSession, shop_id: int, payload: Dict[str, Any]) -> Tuple[Optional[dict], str]:
    base = _sb_url()
    if not base or not os.getenv("SUPABASE_SERVICE_KEY", SUPABASE_SERVICE_KEY).strip():
        return None, "Не заданы SUPABASE_URL или SUPABASE_SERVICE_KEY."
    url = f"{base}/rest/v1/shops?id=eq.{int(shop_id)}"
    clean_payload: Dict[str, Any] = {
        "name": str(payload.get("name") or "").strip()[:120],
        "region": str(payload.get("region") or "all").strip().lower()[:40],
        "city": str(payload.get("city") or "").strip()[:80],
        "ships_rf": bool(payload.get("ships_rf", True)),
        "in_stock_categories": _clean_cat_list(payload.get("in_stock_categories")),
        "on_order_categories": _clean_cat_list(payload.get("on_order_categories")),
        "is_partner": bool(payload.get("is_partner", False)),
        "tags": _clean_tags_list(payload.get("tags")),
        "discount": str(payload.get("discount") or "").strip()[:120],
        "promo_code": str(payload.get("promo_code") or "").strip()[:80],
        "url": str(payload.get("url") or "").strip()[:260],
        "notes": str(payload.get("notes") or "").strip()[:500],
    }
    if "lat" in payload and "lon" in payload:
        clean_payload["lat"] = payload["lat"]
        clean_payload["lon"] = payload["lon"]
    if not clean_payload["name"]:
        return None, "Не указано название."
    if not clean_payload["in_stock_categories"] and not clean_payload["on_order_categories"]:
        return None, "Укажи хотя бы одну категорию в «В наличии» или «Под заказ»."
    try:
        async with session.patch(url, headers=_sb_headers(), json=clean_payload, timeout=15) as resp:
            if resp.status in (200, 204):
                data = await resp.json() if resp.status == 200 else None
                row = data[0] if isinstance(data, list) and data else await sb_get_shop(session, shop_id)
                return row, "OK"
            txt = await resp.text()
            return None, f"Supabase {resp.status}: {txt[:200]}"
    except Exception as exc:
        return None, str(exc)


async def sb_update_shop_fields(
    session: ClientSession,
    shop_id: int,
    fields: Dict[str, Any],
) -> Tuple[Optional[dict], str]:
    """Точечно обновляет отдельные поля карточки магазина/точки в Supabase."""
    base = _sb_url()
    if not base or not os.getenv("SUPABASE_SERVICE_KEY", SUPABASE_SERVICE_KEY).strip():
        return None, "Не заданы SUPABASE_URL или SUPABASE_SERVICE_KEY."
    url = f"{base}/rest/v1/shops?id=eq.{int(shop_id)}"
    try:
        async with session.patch(url, headers=_sb_headers(), json=fields, timeout=15) as resp:
            if resp.status in (200, 204):
                data = await resp.json() if resp.status == 200 else None
                row = data[0] if isinstance(data, list) and data else await sb_get_shop(session, shop_id)
                return row, "OK"
            txt = await resp.text()
            return None, f"Supabase {resp.status}: {txt[:200]}"
    except Exception as exc:
        logging.warning(f"sb_update_shop_fields error: {exc}")
        return None, str(exc)


# ==================== 4-СТУПЕНЧАТАЯ СОРТИРОВКА ====================
def _is_physical_shop(s: dict) -> bool:
    """Магазин с физической точкой (указан конкретный регион != 'all' или город)."""
    s_reg = (s.get("region") or "all").strip().lower()
    city = (s.get("city") or "").strip()
    return s_reg != "all" or bool(city)


def filter_and_rank_shops(
    shops_list: List[dict],
    category: str,
    user_region: str,
    mode: str = "all",
) -> Dict[str, List[dict]]:
    """
    Раскладывает магазины по 4 приоритетным ступеням:
      1) in_stock_local  — 🟢 В наличии в твоём регионе
      2) in_stock_rf     — 📦 В наличии с доставкой по РФ
      3) on_order_local  — ⏳ Под заказ в твоём регионе
      4) on_order_rf     — 🌍 Под заказ с доставкой по РФ
    Внутри каждой ступени партнёры Abhaz Band всегда идут первыми.
    """
    eff_reg = (user_region or "sochi_abhazia").strip().lower()
    tiers: Dict[str, List[dict]] = {
        "in_stock_local": [],
        "in_stock_rf": [],
        "on_order_local": [],
        "on_order_rf": [],
    }

    for s in shops_list or []:
        if not s.get("is_active", True):
            continue
        in_cats = set(_clean_cat_list(s.get("in_stock_categories")))
        ord_cats = set(_clean_cat_list(s.get("on_order_categories")))
        s_reg = (s.get("region") or "all").strip().lower()
        # Для магазинов с физической точкой (region != 'all' / указан город) обрубаем доставку в другие регионы
        ships_rf = False if _is_physical_shop(s) else bool(s.get("ships_rf", False))
        is_local = (s_reg == eff_reg)

        match_cats = {"parts", "wheels"} if category == "parts" else {category}
        has_stock = bool(match_cats & in_cats)
        has_order = bool(match_cats & ord_cats)

        placed_in_stock = False
        if mode in ("all", "in_stock") and has_stock:
            if is_local:
                tiers["in_stock_local"].append(s)
                placed_in_stock = True
            elif ships_rf or s_reg == "all":
                tiers["in_stock_rf"].append(s)
                placed_in_stock = True

        if mode in ("all", "on_order") and has_order and not placed_in_stock:
            if is_local:
                tiers["on_order_local"].append(s)
            elif ships_rf or s_reg == "all":
                tiers["on_order_rf"].append(s)

    for k in tiers:
        tiers[k].sort(key=lambda x: (not bool(x.get("is_partner")), str(x.get("name") or "").lower()))

    return tiers


# ==================== КОНТЕКСТ ДЛЯ ИИ-КОНСЬЕРЖА ====================
def format_shops_context(shops_list: List[dict], user_region: Optional[str] = None) -> str:
    if not shops_list:
        return "База магазинов и сервисов пока пуста."
    eff_reg = (user_region or "").strip().lower()
    lines: List[str] = []
    for s in shops_list[:40]:
        if not s.get("is_active", True):
            continue
        reg = (s.get("region") or "all").strip().lower()
        city = (s.get("city") or "").strip()
        is_phys = _is_physical_shop(s)
        # Физические точки показываем строго в их регионе
        if eff_reg and is_phys and reg != eff_reg:
            continue
        loc = f"{reg}/{city}" if city else reg
        rf_tag = "только локально (физическая точка)" if is_phys else ("доставка по РФ" if s.get("ships_rf") else "только локально")
        p_tag = " [ПАРТНЁР ABHAZ BAND]" if s.get("is_partner") else ""
        in_c = ", ".join(_clean_cat_list(s.get("in_stock_categories"))) or "нет"
        ord_c = ", ".join(_clean_cat_list(s.get("on_order_categories"))) or "нет"
        tags_list = _clean_tags_list(s.get("tags"))
        tags_part = f" | градации/фишки: {', '.join(tags_list)}" if tags_list else ""
        disc_val = str(s.get("discount") or "").strip()
        disc_part = f" | скидка клуба Abhaz Band: {disc_val}" if disc_val else ""
        promo = f" | промокод: {s['promo_code']}" if s.get("promo_code") else ""
        url = f" | ссылка: {s['url']}" if s.get("url") else ""
        notes = f" | заметка: {s['notes']}" if s.get("notes") else ""
        lines.append(
            f"- {s.get('name')}{p_tag} [{loc}, {rf_tag}] | в наличии: {in_c} | под заказ: {ord_c}{tags_part}{disc_part}{promo}{notes}{url}"
        )
    return "\n".join(lines) if lines else "База магазинов и сервисов пока пуста."


# ==================== ПОЛЬЗОВАТЕЛЬСКИЙ UI ====================
def build_shops_menu_ui(user_region: str, miniapp_url: str = "") -> Tuple[str, Dict[str, Any]]:
    reg_lbl = SHOP_REGIONS.get(user_region, SHOP_REGIONS["sochi_abhazia"])
    text = (
        f"🎯 <b>Найти своё — {html.escape(reg_lbl)}</b>\n\n"
        "Здесь собраны проверенные <b>велосервисы, дружеские френдли-места, велоклубы, прокат, питание и магазины</b> в твоём регионе "
        "(плюс проверенные варианты с доставкой по РФ).\n\n"
        "<i>Выбери направление — покажу все точки сразу, на карте или помогу с выбором в диалоге:</i>"
    )
    rows: List[List[Dict[str, Any]]] = []
    buf: List[Dict[str, Any]] = []
    for k, em, title in SHOP_MENU_CATEGORIES:
        buf.append({"text": f"{em} {title}", "callback_data": f"sh_ask:{k}"})
        if len(buf) == 2:
            rows.append(buf)
            buf = []
    if buf:
        rows.append(buf)
    clean_app = (miniapp_url or "").strip().rstrip("/")
    if clean_app:
        rows.append([
            {
                "text": "🗺 Показать все точки на карте",
                "web_app": {"url": f"{clean_app}/?tab=shops&region={urllib.parse.quote(user_region or 'sochi_abhazia')}"},
            }
        ])
    rows.append([{"text": "➕ Предложить точку / клуб (+100 ₽)", "callback_data": "sh_sug_start"}])
    rows.append([
        {"text": f"📍 {reg_lbl}", "callback_data": "dg_reg_menu"},
        {"text": "🏠 Меню", "callback_data": "nav_overview"},
    ])
    return text, {"inline_keyboard": rows}


def build_shop_narrow_prompt_ui(
    shops_list: List[dict],
    category: str,
    user_region: str,
) -> Tuple[str, Dict[str, Any], Tuple[str, str]]:
    """
    Экран-собеседник перед выдачей списка: предлагает показать все варианты по категории сразу
    или сузить поиск, ответив прямо в чат. Возвращает (text, markup, (hist_user, hist_bot)).
    """
    em, cat_title = SHOP_CAT_META.get(category, ("🎯", category))
    reg_lbl = SHOP_REGIONS.get(user_region, SHOP_REGIONS["sochi_abhazia"])
    dlg = SHOP_DIALOG_PROMPTS.get(category) or {
        "dative": cat_title.lower(),
        "question": "Напиши своими словами, что именно ищешь и в каком бюджете — подскажу лучшие варианты.",
        "history_user": f"Ищу {cat_title.lower()}, помоги подобрать",
    }

    tiers = filter_and_rank_shops(shops_list, category, user_region, mode="all")
    cnt_stock = len(tiers["in_stock_local"]) + len(tiers["in_stock_rf"])
    cnt_order = len(tiers["on_order_local"]) + len(tiers["on_order_rf"])

    if category == "service":
        total_srv = cnt_stock + cnt_order
        if total_srv:
            summary_line = f"В твоём регионе найдено проверенных мастерских: <b>{total_srv}</b>.\n\n"
        else:
            summary_line = "По велосервисам в твоём регионе база ещё наполняется, но я помогу сориентироваться.\n\n"
    elif cnt_stock or cnt_order:
        parts_cnt: List[str] = []
        if cnt_stock:
            parts_cnt.append(f"🟢 в наличии: <b>{cnt_stock}</b>")
        if cnt_order:
            parts_cnt.append(f"🌍 под заказ: <b>{cnt_order}</b>")
        summary_line = f"По {dlg['dative']} в базе есть варианты ({' • '.join(parts_cnt)}).\n\n"
    else:
        summary_line = f"По {dlg['dative']} в твоём регионе база ещё наполняется, но я помогу сориентироваться.\n\n"

    text = (
        f"{em} <b>{html.escape(cat_title)} — {html.escape(reg_lbl)}</b>\n\n"
        f"{summary_line}"
        "<b>Показать все варианты сразу или сузим поиск?</b>\n\n"
        f"💬 <i>{html.escape(dlg['question'])}</i>"
    )

    kb_rows: List[List[Dict[str, Any]]] = [
        [{"text": f"📋 Показать все по {dlg['dative']} сразу", "callback_data": f"sh_cat:{category}:all"}],
    ]
    if category == "nutrition":
        kb_rows.append([{"text": "⚡ Рассчитать питание на заезд", "callback_data": "nt_start"}])
    if category in ("wheels", "parts", "bikes"):
        kb_rows.append([{"text": "🚲 Подобрать в Life Ride Life", "url": "https://t.me/liferidelife_bot/app"}])
    kb_rows.append([
        {"text": "⬅️ Другая категория", "callback_data": "sh_menu"},
        {"text": "🏠 Меню", "callback_data": "nav_overview"},
    ])

    hist_pair = (
        f"{dlg['history_user']} (регион: {reg_lbl})",
        f"По {dlg['dative']} в регионе {reg_lbl}: {dlg['question']}",
    )
    return text, {"inline_keyboard": kb_rows}, hist_pair


def build_yandex_maps_url(s: dict) -> Optional[str]:
    """Строит умную ссылку на Яндекс Карты для физической точки (по координатам или по Город + Название)."""
    if not _is_physical_shop(s):
        return None
    lat = s.get("lat")
    lon = s.get("lon")
    try:
        if lat is not None and lon is not None and str(lat).strip() != "" and str(lon).strip() != "":
            lat_f = float(lat)
            lon_f = float(lon)
            return f"https://yandex.ru/maps/?pt={lon_f},{lat_f}&z=16&l=map"
    except (TypeError, ValueError):
        pass
    city = (s.get("city") or "").strip()
    name = (s.get("name") or "").strip()
    query = f"{city} {name}".strip() if city else name
    if not query:
        return None
    return "https://yandex.ru/maps/?text=" + urllib.parse.quote(query)


def _format_shop_compact_line(s: dict) -> str:
    """Компактная строка точки для общего списка (без простыни и обрезки телефона)."""
    name = html.escape(str(s.get("name") or ""))
    city = (s.get("city") or "").strip()
    city_part = f" ({html.escape(city)})" if city else ""
    partner_badge = " ⭐️ <b>Партнёр</b>" if s.get("is_partner") else ""
    tags_list = _clean_tags_list(s.get("tags"))
    tags_part = (
        "\n  " + " • ".join(f"<code>{html.escape(t)}</code>" for t in tags_list[:2])
        if tags_list
        else ""
    )
    discount = str(s.get("discount") or "").strip()
    disc_part = f"\n  🎁 Скидка клуба Abhaz Band: <b>{html.escape(discount)}</b>" if discount else ""
    return f"• <b>{name}</b>{city_part}{partner_badge}{tags_part}{disc_part}"


def build_shops_results_ui(
    shops_list: List[dict],
    category: str,
    user_region: str,
    mode: str = "all",
    miniapp_url: str = "",
) -> Tuple[str, Dict[str, Any]]:
    em, cat_title = SHOP_CAT_META.get(category, ("🎯", category))
    reg_lbl = SHOP_REGIONS.get(user_region, SHOP_REGIONS["sochi_abhazia"])
    dlg = SHOP_DIALOG_PROMPTS.get(category) or {"dative": cat_title.lower()}
    tiers = filter_and_rank_shops(shops_list, category, user_region, mode=mode)

    mode_lbl = {
        "all": "Сначала в наличии",
        "in_stock": "Только в наличии",
        "on_order": "Под заказ",
    }.get(mode, "Сначала в наличии")

    if category == "service":
        lines = [
            f"{em} <b>{html.escape(cat_title)} — {html.escape(reg_lbl)}</b>\n",
        ]
        tier_headers = [
            ("in_stock_local", "🔧 <b>Проверенные мастерские в твоём регионе:</b>"),
            ("on_order_local", "🔧 <b>По записи в твоём регионе:</b>"),
            ("in_stock_rf", "📦 <b>Сервисы с отправкой по РФ:</b>"),
            ("on_order_rf", "🌍 <b>Под заказ / удалённо:</b>"),
        ]
    else:
        lines = [
            f"{em} <b>{html.escape(cat_title)} — {html.escape(reg_lbl)}</b>",
            f"<i>Фильтр: {mode_lbl}</i>\n",
        ]
        tier_headers = [
            ("in_stock_local", f"🟢 <b>В наличии в твоём регионе (по {dlg['dative']}):</b>"),
            ("in_stock_rf", f"📦 <b>В наличии с доставкой по РФ (по {dlg['dative']}):</b>"),
            ("on_order_local", f"⏳ <b>Под заказ в твоём регионе (по {dlg['dative']}):</b>"),
            ("on_order_rf", f"🌍 <b>Под заказ с доставкой по РФ (по {dlg['dative']}):</b>"),
        ]

    shown_shops: List[dict] = []
    for t_key, t_hdr in tier_headers:
        items = tiers.get(t_key) or []
        if not items:
            continue
        lines.append(t_hdr)
        for s in items[:6]:
            shown_shops.append(s)
            lines.append(_format_shop_compact_line(s))
            lines.append("")

    if not shown_shops:
        lines.append(
            f"Пока по {dlg['dative']} с этим фильтром в базе нет проверенных точек.\n"
            "Если знаешь хороший магазин или мастерскую в своём городе — напиши название прямо сюда в чат, добавим в каталог!"
        )
    else:
        if category == "service":
            lines.append(
                "👆 <i>Нажми на мастерскую ниже, чтобы открыть адрес, телефон и маршрут в Яндекс Картах, "
                "или напиши в чат свой район и задачу — подскажу!</i>"
            )
        else:
            lines.append(
                f"👆 <i>Нажми на точку ниже, чтобы открыть подробности, контакты и карту, "
                f"или напиши в чат для точного подбора по {dlg['dative']}.</i>"
            )

    kb_rows: List[List[Dict[str, Any]]] = []
    # Кнопки открытия полной карточки для каждой показанной точки
    for s in shown_shops[:8]:
        sid = int(s.get("id") or 0)
        if not sid:
            continue
        star = "⭐️ " if s.get("is_partner") else ("🔧 " if category == "service" else "📍 ")
        s_name = str(s.get("name") or "")[:24]
        s_city = (s.get("city") or "").strip()
        btn_lbl = f"{star}{s_name} ({s_city[:14]})" if s_city else f"{star}{s_name}"
        kb_rows.append([{"text": btn_lbl, "callback_data": f"sh_view:{sid}:{category}:{mode}"}])

    if category != "service":
        kb_rows.extend([
            [
                {"text": f"{'✅ ' if mode == 'all' else ''}Все (сначала наличие)", "callback_data": f"sh_cat:{category}:all"},
            ],
            [
                {"text": f"{'✅ ' if mode == 'in_stock' else ''}🟢 Только наличие", "callback_data": f"sh_cat:{category}:in_stock"},
                {"text": f"{'✅ ' if mode == 'on_order' else ''}⏳ Под заказ", "callback_data": f"sh_cat:{category}:on_order"},
            ],
        ])
    if category == "nutrition":
        kb_rows.append([{"text": "⚡ Рассчитать питание на заезд", "callback_data": "nt_start"}])
    clean_app = (miniapp_url or "").strip().rstrip("/")
    if clean_app and shown_shops:
        kb_rows.append([
            {
                "text": "🗺 Показать на карте",
                "web_app": {
                    "url": f"{clean_app}/?tab=shops&cat={urllib.parse.quote(category)}&region={urllib.parse.quote(user_region or 'sochi_abhazia')}"
                },
            }
        ])
    if category in ("bikes", "parts", "wheels"):
        kb_rows.append([{"text": "🚲 Подобрать в Life Ride Life", "url": "https://t.me/liferidelife_bot/app"}])
    kb_rows.append([
        {"text": "⬅️ Все категории", "callback_data": "sh_menu"},
        {"text": "🏠 Меню", "callback_data": "nav_overview"},
    ])
    return "\n".join(lines)[:4000], {"inline_keyboard": kb_rows}


def build_shop_share_url(s: dict, bot_username: str = "AbhazBand_bot") -> str:
    """Формирует удобную кнопку-ссылку «Поделиться местом» с диплинком в бота."""
    sid = int(s.get("id") or 0)
    name = str(s.get("name") or "Точка Abhaz Band").strip()
    city = str(s.get("city") or "").strip()
    title_str = f"{name} ({city})" if city else name
    disc = str(s.get("discount") or "").strip()
    disc_part = f" • Скидка клуба Abhaz Band: {disc}" if disc else ""
    deep_link = f"https://t.me/{bot_username.lstrip('@')}?startapp=shop_{sid}" if sid else f"https://t.me/{bot_username.lstrip('@')}"
    share_text = f"📍 {title_str}{disc_part}\nСмотри контакты и маршрут на вело-карте Abhaz Band Hub:"
    return "https://t.me/share/url?" + urllib.parse.urlencode(
        {"url": deep_link, "text": share_text},
        quote_via=urllib.parse.quote,
    )


def build_shop_detail_ui(
    s: dict,
    back_category: str = "service",
    back_mode: str = "all",
    bot_username: str = "AbhazBand_bot",
    miniapp_url: str = "",
) -> Tuple[str, Dict[str, Any]]:
    """Полная карточка магазина или мастерской без обрезки текста + умная кнопка Яндекс Карт."""
    name = html.escape(str(s.get("name") or ""))
    city = (s.get("city") or "").strip()
    reg_lbl = SHOP_REGIONS.get((s.get("region") or "all").strip().lower(), str(s.get("region") or ""))
    loc_line = f"{html.escape(city)} ({html.escape(reg_lbl)})" if city else html.escape(reg_lbl)
    partner_badge = " ⭐️ <b>Партнёр Abhaz Band</b>" if s.get("is_partner") else ""

    lines = [
        f"📍 <b>{name}</b>{partner_badge}",
        f"🗺 {loc_line}",
    ]

    tags_list = _clean_tags_list(s.get("tags"))
    if tags_list:
        lines.append("🏷 " + " • ".join(f"<code>{html.escape(t)}</code>" for t in tags_list))

    discount = str(s.get("discount") or "").strip()
    promo = (s.get("promo_code") or "").strip()
    if discount and promo:
        lines.append(f"\n🎁 <b>Скидка клуба Abhaz Band:</b> {html.escape(discount)} (промокод: <code>{html.escape(promo)}</code>)")
    elif discount:
        lines.append(f"\n🎁 <b>Скидка клуба Abhaz Band:</b> {html.escape(discount)}")
    elif promo:
        lines.append(f"\n🎁 <b>Промокод для клуба Abhaz Band:</b> <code>{html.escape(promo)}</code>")

    notes = (s.get("notes") or "").strip()
    if notes:
        lines.append(f"\n📝 {html.escape(notes)}")

    url = (s.get("url") or "").strip()
    if url:
        lines.append(f"\n🔗 {html.escape(url)}")

    kb_rows: List[List[Dict[str, Any]]] = []
    ymaps_url = build_yandex_maps_url(s)
    if ymaps_url:
        kb_rows.append([{"text": "🗺 Открыть в Яндекс Картах", "url": ymaps_url}])
    if url and url.startswith(("https://", "http://")):
        url_btn_lbl = "💬 Открыть в Telegram" if "t.me/" in url.lower() else "🌐 Перейти на сайт"
        kb_rows.append([{"text": url_btn_lbl, "url": url}])
    kb_rows.append([{"text": "📤 Поделиться местом", "url": build_shop_share_url(s, bot_username=bot_username)}])
    clean_app = (miniapp_url or "").strip().rstrip("/")
    if clean_app:
        s_reg = (s.get("region") or "sochi_abhazia").strip().lower()
        kb_rows.append([
            {
                "text": "🗺 Показать на карте",
                "web_app": {"url": f"{clean_app}/?tab=shops&region={urllib.parse.quote(s_reg)}"},
            }
        ])

    kb_rows.append([
        {"text": "⬅️ К списку", "callback_data": f"sh_cat:{back_category}:{back_mode}"},
        {"text": "🎯 Категории", "callback_data": "sh_menu"},
    ])
    kb_rows.append([{"text": "🏠 Меню", "callback_data": "nav_overview"}])
    return "\n".join(lines)[:4000], {"inline_keyboard": kb_rows}


# ==================== АДМИН-UI И ПАРСЕР ДОБАВЛЕНИЯ ====================
ADMIN_SHOP_TEMPLATE = (
    "Название: FREE-RIDE. Велосалон\n"
    "Регион: msk\n"
    "Город: Москва\n"
    "Доставка по РФ: да\n"
    "В наличии: bikes, wheels, parts, service\n"
    "Под заказ: bikes, wheels\n"
    "Фишки: 💎 Премиум, 🏬 Шоурум / Примерка\n"
    "Партнёр: да\n"
    "Скидка: 5%\n"
    "Промокод: -\n"
    "Ссылка: https://t.me/velosalon_free_ride\n"
    "Координаты: 55.7866, 37.7248\n"
    "Заметка: Брендовые велосипеды, топовые компоненты и сервис на ул. Ткацкой, д.5, с.2 (@Free_Ride_store)"
)


def parse_admin_shop_text(raw_text: str) -> Tuple[Optional[Dict[str, Any]], str]:
    """Парсит структурированный текст добавления магазина от админа."""
    fields: Dict[str, str] = {}
    for ln in (raw_text or "").splitlines():
        if ":" not in ln:
            continue
        k, v = ln.split(":", 1)
        fields[k.strip().lower()] = v.strip()

    name = fields.get("название") or fields.get("name") or ""
    if not name:
        return None, "Не найдена строка «Название: ...»."

    reg_raw = (fields.get("регион") or fields.get("region") or "all").strip().lower()
    if reg_raw not in SHOP_REGIONS:
        reg_raw = "all"

    city = fields.get("город") or fields.get("city") or ""
    if city == "-":
        city = ""

    rf_raw = (fields.get("доставка по рф") or fields.get("доставка") or fields.get("ships_rf") or "да").strip().lower()
    ships_rf = rf_raw not in ("нет", "no", "false", "0", "-")

    part_raw = (fields.get("партнёр") or fields.get("партнер") or fields.get("partner") or "нет").strip().lower()
    is_partner = part_raw in ("да", "yes", "true", "1", "+")

    in_stock = _clean_cat_list(fields.get("в наличии") or fields.get("in_stock") or "")
    on_order = _clean_cat_list(fields.get("под заказ") or fields.get("on_order") or "")
    if not in_stock and not on_order:
        return None, "Укажи хотя бы одну категорию в «В наличии» или «Под заказ» (wheels, parts, gear, bikes, nutrition, service)."

    tags = _clean_tags_list(
        fields.get("фишки") or fields.get("градации") or fields.get("теги") or fields.get("tags") or ""
    )

    discount = fields.get("скидка") or fields.get("discount") or ""
    if discount == "-":
        discount = ""

    promo = fields.get("промокод") or fields.get("promo") or ""
    if promo == "-":
        promo = ""

    url = fields.get("ссылка") or fields.get("url") or ""
    if url == "-":
        url = ""

    notes = fields.get("заметка") or fields.get("notes") or ""
    if notes == "-":
        notes = ""

    raw_coords = fields.get("координаты") or fields.get("coords") or fields.get("гео") or ""
    lat_val, lon_val = None, None
    if raw_coords and raw_coords != "-":
        c_lat, c_lon, c_st = parse_coords_text(raw_coords)
        if c_st == "OK":
            lat_val, lon_val = c_lat, c_lon

    return {
        "name": name,
        "region": reg_raw,
        "city": city,
        "ships_rf": ships_rf,
        "in_stock_categories": in_stock,
        "on_order_categories": on_order,
        "is_partner": is_partner,
        "tags": tags,
        "discount": discount,
        "promo_code": promo,
        "url": url,
        "notes": notes,
        "lat": lat_val,
        "lon": lon_val,
    }, "OK"


def build_suggest_share_url(bot_username: str = "AbhazBand_bot") -> str:
    """Готовая кнопка-ссылка «Поделиться призывом добавить точку (+100 ₽)» для пересылки в чаты и друзьям."""
    deep_link = f"https://t.me/{bot_username.lstrip('@')}?start=suggest"
    share_text = (
        "Помоги Abhaz Band собрать самого полезного вело-помощника! 🚴‍♂️🗺\n\n"
        "Закинь на карту проверенную веломастерскую, френдли-кофейню, прокат или свой велоклуб — "
        "за каждую одобренную точку бот сразу начислит +100 ₽ на бонусный счёт:"
    )
    return "https://t.me/share/url?" + urllib.parse.urlencode(
        {"url": deep_link, "text": share_text},
        quote_via=urllib.parse.quote,
    )


def build_admin_shops_ui(shops_list: List[dict], bot_username: str = "AbhazBand_bot") -> Tuple[str, Dict[str, Any]]:
    kb_rows: List[List[Dict[str, Any]]] = [
        [{"text": "➕ Добавить магазин", "callback_data": "adm_sh_add"}],
        [{"text": "📤 Поделиться призывом (+100 ₽)", "url": build_suggest_share_url(bot_username)}],
    ]
    if not shops_list:
        text = (
            "🛒 <b>Магазины и партнёры (база пуста)</b>\n\n"
            "Добавь первые проверенные магазины — помощник сразу начнёт рекомендовать их райдерам "
            "с приоритетом «сначала в наличии, потом под заказ»."
        )
    else:
        text = f"🛒 <b>Магазины и партнёры ({len(shops_list)})</b>\n\n{SHOP_CATEGORIES_CHEATSHEET}\n\nНажми на точку, чтобы открыть карточку, быстро сменить регион/форматы или удалить:"
        for s in shops_list[:15]:
            sid = int(s["id"])
            star = "⭐️ " if s.get("is_partner") else ""
            city = (s.get("city") or s.get("region") or "").strip()
            kb_rows.append([{"text": f"{star}{str(s.get('name') or '')[:26]} ({city[:14]})", "callback_data": f"adm_sh_view:{sid}"}])

    kb_rows.append([{"text": "⬅️ Назад в панель", "callback_data": "sys_status"}])
    return text, {"inline_keyboard": kb_rows}


def build_admin_shop_card_ui(s: dict) -> Tuple[str, Dict[str, Any]]:
    sid = int(s["id"])
    reg_lbl = SHOP_REGIONS.get(s.get("region") or "all", s.get("region") or "all")
    in_c = ", ".join(_clean_cat_list(s.get("in_stock_categories"))) or "—"
    ord_c = ", ".join(_clean_cat_list(s.get("on_order_categories"))) or "—"
    is_p = bool(s.get("is_partner"))
    coords_str = f"{s['lat']}, {s['lon']}" if (s.get("lat") is not None and s.get("lon") is not None) else "—"
    text = (
        f"🛒 <b>Магазин #{sid}: {html.escape(str(s.get('name') or ''))}</b>\n\n"
        f"• Регион: <b>{html.escape(reg_lbl)}</b> ({html.escape(str(s.get('city') or '—'))})\n"
        f"• Доставка по РФ: <b>{'✅ Да' if s.get('ships_rf') else '❌ Нет'}</b>\n"
        f"• 🟢 В наличии: <code>{html.escape(in_c)}</code>\n"
        f"• ⏳ Под заказ: <code>{html.escape(ord_c)}</code>\n"
        f"• 🏷 Фишки / градации: <i>{html.escape(', '.join(_clean_tags_list(s.get('tags'))) or '—')}</i>\n"
        f"• ⭐️ Партнёр клуба: <b>{'Да' if is_p else 'Нет'}</b>\n"
        f"• 🎁 Скидка клуба Abhaz Band: <b>{html.escape(str(s.get('discount') or '—'))}</b>\n"
        f"• 🏷 Промокод: <code>{html.escape(str(s.get('promo_code') or '—'))}</code>\n"
        f"• 📍 Координаты: <code>{coords_str}</code>\n"
        f"• 🔗 Ссылка: {html.escape(str(s.get('url') or '—'))}\n"
        f"• 📝 Заметка: <i>{html.escape(str(s.get('notes') or '—'))}</i>"
    )
    markup = {
        "inline_keyboard": [
            [
                {"text": "✏️ Редактировать карточку", "callback_data": f"adm_sh_edit:{sid}"},
            ],
            [
                {"text": "📍 Регион", "callback_data": f"adm_sh_reg:{sid}"},
                {"text": "🏷 Форматы / Категории", "callback_data": f"adm_sh_cats:{sid}"},
            ],
            [
                {"text": "📍 Задать координаты", "callback_data": f"adm_sh_geo:{sid}"},
                {"text": "🎁 Скидка клуба", "callback_data": f"adm_sh_disc:{sid}"},
            ],
            [{"text": "⭐️ Убрать статус партнёра" if is_p else "⭐️ Сделать партнёром", "callback_data": f"adm_sh_part:{sid}:{0 if is_p else 1}"}],
            [{"text": "🗑 Удалить магазин", "callback_data": f"adm_sh_del:{sid}"}],
            [{"text": "⬅️ К списку магазинов", "callback_data": "adm_sh_list"}],
        ]
    }
    return text, markup


def build_admin_shop_region_ui(s: dict) -> Tuple[str, Dict[str, Any]]:
    """Фиксированное inline-меню выбора региона для карточки точки."""
    sid = int(s["id"])
    cur_reg = (s.get("region") or "all").strip().lower()
    rows: List[List[Dict[str, Any]]] = []
    for r_key, r_lbl in SHOP_REGIONS.items():
        mark = "✅ " if r_key == cur_reg else ""
        rows.append([{"text": f"{mark}{r_lbl}", "callback_data": f"adm_sh_reg_set:{sid}:{r_key}"}])
    rows.append([{"text": "⬅️ Назад к карточке", "callback_data": f"adm_sh_view:{sid}"}])
    text = (
        f"📍 <b>Выбор региона для «{html.escape(str(s.get('name') or ''))}»</b>\n\n"
        f"Текущий: <b>{html.escape(SHOP_REGIONS.get(cur_reg, cur_reg))}</b>"
    )
    return text, {"inline_keyboard": rows}


def build_admin_shop_cats_ui(s: dict) -> Tuple[str, Dict[str, Any]]:
    """Фиксированное inline-меню мультивыбора форматов/категорий точки."""
    sid = int(s["id"])
    cur_cats = set(_clean_cat_list(s.get("in_stock_categories")))
    rows: List[List[Dict[str, Any]]] = []
    buf: List[Dict[str, Any]] = []
    for c_key, c_em, c_title in SHOP_CATEGORIES:
        mark = "✅" if c_key in cur_cats else "⬜"
        buf.append({"text": f"{mark} {c_em} {c_title}", "callback_data": f"adm_sh_cat_tog:{sid}:{c_key}"})
        if len(buf) == 2:
            rows.append(buf)
            buf = []
    if buf:
        rows.append(buf)
    rows.append([{"text": "💾 Готово (к карточке)", "callback_data": f"adm_sh_view:{sid}"}])
    active_lbl = ", ".join(f"{SHOP_CAT_META[k][0]} {SHOP_CAT_META[k][1]}" for k in cur_cats if k in SHOP_CAT_META) or "не выбраны"
    text = (
        f"🏷 <b>Форматы / категории для «{html.escape(str(s.get('name') or ''))}»</b>\n\n"
        f"Выбрано: <b>{html.escape(active_lbl)}</b>\n\n"
        "<i>Нажимай на кнопки, чтобы включить или выключить нужный формат (например, для бара с велоклубом отметь сразу «Френдли-точки» и «Велоклубы»). Изменения сохраняются мгновенно.</i>"
    )
    return text, {"inline_keyboard": rows}


# ==================== ПРЕДЛОЖЕНИЕ ТОЧКИ / КЛУБА ОТ ПОЛЬЗОВАТЕЛЕЙ ====================
SUGGEST_TYPES: Dict[str, Dict[str, Any]] = {
    "service": {"label": "🔧 Мастерская / Велосервис", "cats": ["service"], "tag": "🔧 Веломастерская"},
    "shop": {"label": "🛒 Веломагазин", "cats": ["parts", "wheels", "gear"], "tag": "🛒 Веломагазин"},
    "friendly": {"label": "☕ Френдли-точка / Вело-кафе", "cats": ["friendly"], "tag": "☕ Вело-френдли"},
    "clubs": {"label": "🚴 Велоклуб / Канал", "cats": ["clubs"], "tag": "🚴 Велоклуб"},
}


async def sb_set_shop_active(session: ClientSession, shop_id: int, is_active: bool) -> bool:
    base = _sb_url()
    if not base or not os.getenv("SUPABASE_SERVICE_KEY", SUPABASE_SERVICE_KEY).strip():
        return False
    url = f"{base}/rest/v1/shops?id=eq.{int(shop_id)}"
    try:
        async with session.patch(url, headers=_sb_headers(), json={"is_active": bool(is_active)}, timeout=15) as resp:
            return resp.status in (200, 204)
    except Exception as exc:
        logging.warning(f"sb_set_shop_active error: {exc}")
        return False


def extract_coords_and_url_from_text(raw_text: str) -> Tuple[Optional[float], Optional[float], str, str]:
    txt = (raw_text or "").strip()
    lat: Optional[float] = None
    lon: Optional[float] = None
    url = ""

    m_coord = re.search(r"(-?\d{1,2}\.\d{3,8})\s*[,;\s]\s*(-?\d{1,3}\.\d{3,8})", txt)
    if m_coord:
        la, lo = float(m_coord.group(1)), float(m_coord.group(2))
        if -90 <= la <= 90 and -180 <= lo <= 180:
            lat, lon = round(la, 6), round(lo, 6)

    m_url = re.search(r"https?://[^\s<>)\]]+", txt, flags=re.IGNORECASE)
    if m_url:
        url = m_url.group(0).rstrip(".,;:")
        if lat is None and "yandex" in url.lower():
            unq = urllib.parse.unquote(url)
            m_ym = re.search(r"(?:ll|pt)=(-?\d{1,3}\.\d{3,8}),(-?\d{1,2}\.\d{3,8})", unq)
            if m_ym:
                lo, la = float(m_ym.group(1)), float(m_ym.group(2))
                if -90 <= la <= 90 and -180 <= lo <= 180:
                    lat, lon = round(la, 6), round(lo, 6)
    else:
        m_tg = re.search(r"@([a-zA-Z0-9_]{4,64})", txt)
        if m_tg:
            url = f"https://t.me/{m_tg.group(1)}"

    return lat, lon, url, txt


def build_suggest_type_ui() -> Tuple[str, Dict[str, Any]]:
    text = (
        "➕ <b>Предложить точку, магазин или велоклуб</b>\n\n"
        "Помоги собрать лучшую вело-карту для своих! "
        "За каждую одобренную точку мы автоматически начисляем <b>+100 ₽</b> на твой бонусный счёт в Кабинете.\n\n"
        "<b>Шаг 1 из 2 — Что ты хочешь добавить?</b>"
    )
    rows = [
        [{"text": "🔧 Мастерская / Велосервис", "callback_data": "sh_sug_type:service"}],
        [{"text": "🛒 Веломагазин", "callback_data": "sh_sug_type:shop"}],
        [{"text": "☕ Френдли-точка / Вело-кафе", "callback_data": "sh_sug_type:friendly"}],
        [{"text": "🚴 Велоклуб / Канал", "callback_data": "sh_sug_type:clubs"}],
        [{"text": "⬅️ Назад", "callback_data": "sh_menu"}],
    ]
    return text, {"inline_keyboard": rows}


def build_suggest_input_ui(sug_type: str) -> Tuple[str, Dict[str, Any]]:
    meta = SUGGEST_TYPES.get(sug_type, SUGGEST_TYPES["friendly"])
    extra_hint = (
        "• Ссылка или <code>@username</code> канала/чата клуба\n"
        if sug_type == "clubs"
        else "• Координаты с Яндекс Карт (например: <code>43.5855, 39.7231</code>) или ссылка на точку — с ними точка сразу встанет на карту!\n"
    )
    text = (
        f"➕ <b>{html.escape(meta['label'])}</b>\n\n"
        "<b>Шаг 2 из 2 — Напиши информацию одним сообщением:</b>\n"
        "• Название и город\n"
        "• Адрес и чем место полезно велосипедистам\n"
        f"{extra_hint}\n"
        "<i>Пример:\nКофейня Brioche, Гагра — отличный кофе и десерты после выезда, велопарковка у входа. 43.2785, 40.2654</i>"
    )
    return text, {"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": "sh_sug_cancel"}]]}


def parse_user_suggestion(raw_text: str, sug_type: str, default_region: str = "sochi_abhazia") -> Dict[str, Any]:
    meta = SUGGEST_TYPES.get(sug_type, SUGGEST_TYPES["friendly"])
    lat, lon, url, clean_txt = extract_coords_and_url_from_text(raw_text)
    lines = [ln.strip() for ln in clean_txt.splitlines() if ln.strip()]
    first_line = lines[0] if lines else clean_txt[:80]
    name_part = re.split(r"\s+[—\-–]\s+", first_line, maxsplit=1)[0].strip()
    city = ""
    if "," in name_part:
        p0, p1 = name_part.split(",", 1)
        name = p0.strip()[:100]
        city = p1.strip()[:60]
    else:
        name = name_part[:100] or "Новая точка"

    return {
        "name": name,
        "region": default_region if default_region in SHOP_REGIONS else "sochi_abhazia",
        "city": city,
        "ships_rf": False,
        "in_stock_categories": list(meta["cats"]),
        "on_order_categories": [],
        "is_partner": False,
        "tags": [meta["tag"]],
        "discount": "",
        "promo_code": "",
        "url": url,
        "notes": clean_txt[:480],
        "lat": lat,
        "lon": lon,
        "is_active": False,
    }


def format_shop_as_edit_template(s: dict) -> str:
    """Формирует готовый шаблон текущей карточки для быстрого редактирования админом."""
    in_c = ", ".join(_clean_cat_list(s.get("in_stock_categories"))) or "-"
    ord_c = ", ".join(_clean_cat_list(s.get("on_order_categories"))) or "-"
    tags_s = ", ".join(_clean_tags_list(s.get("tags"))) or "-"
    coords_s = f"{s['lat']}, {s['lon']}" if (s.get("lat") is not None and s.get("lon") is not None) else "-"
    return (
        f"Название: {s.get('name') or ''}\n"
        f"Регион: {s.get('region') or 'all'}\n"
        f"Город: {s.get('city') or '-'}\n"
        f"Доставка по РФ: {'да' if s.get('ships_rf') else 'нет'}\n"
        f"В наличии: {in_c}\n"
        f"Под заказ: {ord_c}\n"
        f"Фишки: {tags_s}\n"
        f"Партнёр: {'да' if s.get('is_partner') else 'нет'}\n"
        f"Скидка: {s.get('discount') or '-'}\n"
        f"Промокод: {s.get('promo_code') or '-'}\n"
        f"Ссылка: {s.get('url') or '-'}\n"
        f"Координаты: {coords_s}\n"
        f"Заметка: {s.get('notes') or '-'}"
    )


async def _fetch_coords_from_yandex_url(session: ClientSession, url: str) -> Tuple[Optional[float], Optional[float]]:
    """Пробует вытащить координаты из ссылки Яндекс Карт (/org/..., /-/...) через редирект и HTML."""
    if not url or "yandex" not in url.lower():
        return None, None
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
        "Accept-Language": "ru-RU,ru;q=0.9",
    }
    try:
        async with session.get(url, headers=headers, allow_redirects=True, timeout=8) as resp:
            final_url = urllib.parse.unquote(str(resp.url))
            m_u = re.search(r"(?:ll|pt)=(-?\d{1,3}\.\d{3,8}),(-?\d{1,2}\.\d{3,8})", final_url)
            if m_u:
                lo, la = float(m_u.group(1)), float(m_u.group(2))
                if -90 <= la <= 90 and -180 <= lo <= 180:
                    return round(la, 6), round(lo, 6)
            if resp.status == 200:
                body = (await resp.text(errors="ignore"))[:250000]
                # В JSON внутри страницы Яндекс Карт координаты часто идут как "coordinates":[lon,lat]
                m_json = re.search(r'"coordinates"\s*:\s*\[\s*(-?\d{1,3}\.\d{3,8})\s*,\s*(-?\d{1,2}\.\d{3,8})\s*\]', body)
                if m_json:
                    lo, la = float(m_json.group(1)), float(m_json.group(2))
                    if 35 <= la <= 75 and 19 <= lo <= 180:
                        return round(la, 6), round(lo, 6)
                m_ll = re.search(r'(?:ll|pt)=(-?\d{1,3}\.\d{3,8})(?:,|%2C)(-?\d{1,2}\.\d{3,8})', body)
                if m_ll:
                    lo, la = float(m_ll.group(1)), float(m_ll.group(2))
                    if 35 <= la <= 75 and 19 <= lo <= 180:
                        return round(la, 6), round(lo, 6)
    except Exception as exc:
        logging.debug(f"_fetch_coords_from_yandex_url error: {exc}")
    return None, None


async def _geocode_nominatim(session: ClientSession, query: str) -> Tuple[Optional[float], Optional[float], str]:
    """Бесплатный геокодер OpenStreetMap Nominatim: возвращает (lat, lon, display_address)."""
    q = (query or "").strip()
    if len(q) < 4:
        return None, None, ""
    url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(
        {"q": q, "format": "json", "limit": 1, "accept-language": "ru", "addressdetails": 1}
    )
    headers = {"User-Agent": "AbhazBandHubBot/1.0 (https://t.me/AbhazBand_bot)"}
    try:
        async with session.get(url, headers=headers, timeout=8) as resp:
            if resp.status != 200:
                return None, None, ""
            arr = await resp.json()
            if isinstance(arr, list) and arr:
                item = arr[0]
                la = round(float(item["lat"]), 6)
                lo = round(float(item["lon"]), 6)
                addr = item.get("address") or {}
                road = addr.get("road") or addr.get("pedestrian") or ""
                house = addr.get("house_number") or ""
                city = addr.get("city") or addr.get("town") or addr.get("village") or ""
                nice_addr = ", ".join(p for p in (city, f"{road} {house}".strip()) if p)
                return la, lo, nice_addr
    except Exception as exc:
        logging.debug(f"_geocode_nominatim error: {exc}")
    return None, None, ""


async def enrich_user_suggestion(
    session: ClientSession,
    raw_text: str,
    sug_type: str,
    default_region: str = "sochi_abhazia",
) -> Dict[str, Any]:
    """
    Умный разбор заявки пользователя:
    1) Вытаскивает координаты из текста или ссылки Яндекс Карт (включая /org/...).
    2) Если координат нет — геокодирует адрес/название через OpenStreetMap Nominatim.
    3) Убирает дублирующуюся ссылку на Яндекс Карты из текста заметки и определяет город.
    """
    payload = parse_user_suggestion(raw_text, sug_type, default_region=default_region)
    url = payload.get("url") or ""

    # 1. Пробуем достать город из строк текста (например "Москва, Чистопрудный бул., 21")
    lines = [ln.strip() for ln in (raw_text or "").splitlines() if ln.strip()]
    addr_candidate = ""
    city_keywords = (
        ("Москва", "москв"), ("Санкт-Петербург", "петербург"), ("Санкт-Петербург", "питер"),
        ("Сочи", "сочи"), ("Адлер", "адлер"), ("Сириус", "сириус"), ("Красная Поляна", "полян"),
        ("Гагра", "гагр"), ("Пицунда", "пицунд"), ("Сухум", "сухум"), ("Краснодар", "краснодар"),
        ("Геленджик", "геленджик"), ("Новороссийск", "новоросс"), ("Тула", "тула"), ("Казань", "казан"),
    )
    if not payload.get("city"):
        low_all = (raw_text or "").lower()
        for c_title, c_stem in city_keywords:
            if c_stem in low_all:
                payload["city"] = c_title
                break

    for ln in lines:
        if any(k in ln.lower() for k in ("ул.", "улица", "пр.", "просп", "бул.", "бульвар", "пер.", "наб.", "шоссе", "д.")):
            addr_candidate = ln
            break

    # 2. Если координат ещё нет — пробуем распарсить страницу Яндекс Карт
    if payload.get("lat") is None and url and "yandex" in url.lower():
        la, lo = await _fetch_coords_from_yandex_url(session, url)
        if la is not None and lo is not None:
            payload["lat"], payload["lon"] = la, lo

    # 3. Если всё ещё нет координат — геокодируем через Nominatim (сначала адрес, потом название + город)
    if payload.get("lat") is None:
        queries_to_try = []
        if addr_candidate:
            queries_to_try.append(addr_candidate)
        if payload.get("name") and payload.get("city"):
            queries_to_try.append(f"{payload['city']} {payload['name']}")
        elif payload.get("name"):
            queries_to_try.append(payload["name"])
        for q in queries_to_try:
            la, lo, nice_addr = await _geocode_nominatim(session, q)
            if la is not None and lo is not None:
                payload["lat"], payload["lon"] = la, lo
                if nice_addr and nice_addr.lower() not in (payload.get("notes") or "").lower():
                    payload["notes"] = f"{nice_addr}\n{payload.get('notes') or ''}".strip()[:480]
                break

    # 4. Чистим дублирующуюся ссылку Яндекс Карт из notes (она уже в поле url и кнопке маршрута)
    clean_notes = re.sub(r"https?://yandex\.ru/maps[^\s]*", "", payload.get("notes") or "", flags=re.IGNORECASE)
    # Убираем дублирующиеся пустые строки и повторы строк
    dedup_lines: List[str] = []
    seen_ln = set()
    for ln in clean_notes.splitlines():
        s_ln = ln.strip()
        if not s_ln:
            continue
        k_ln = s_ln.lower()
        if k_ln in seen_ln:
            continue
        seen_ln.add(k_ln)
        dedup_lines.append(s_ln)
    payload["notes"] = "\n".join(dedup_lines)[:480]
    return payload


def build_suggest_cats_ui(selected_cats: List[str], edit_mode: bool = False) -> Tuple[str, Dict[str, Any]]:
    """Шаг 1 из 4: мультивыбор форматов/категорий точки от пользователя."""
    cur = set(_clean_cat_list(selected_cats))
    rows: List[List[Dict[str, Any]]] = []
    buf: List[Dict[str, Any]] = []
    for c_key, c_em, c_title in SHOP_MENU_CATEGORIES:
        mark = "✅" if c_key in cur else "⬜"
        buf.append({"text": f"{mark} {c_em} {c_title}", "callback_data": f"sh_sug_cat:{c_key}"})
        if len(buf) == 2:
            rows.append(buf)
            buf = []
    if buf:
        rows.append(buf)
    next_cb = "sh_sug_preview_back" if edit_mode else "sh_sug_cats_next"
    next_lbl = "💾 Готово (к предпросмотру)" if edit_mode else "Далее → Выбрать регион"
    rows.append([{"text": next_lbl, "callback_data": next_cb}])
    rows.append([{"text": "❌ Отмена", "callback_data": "sh_sug_cancel"}])

    active_lbl = ", ".join(f"{SHOP_CAT_META[k][0]} {SHOP_CAT_META[k][1]}" for k in cur if k in SHOP_CAT_META) or "пока ничего не выбрано"
    text = (
        "➕ <b>Предложить точку, магазин или велоклуб</b>\n\n"
        "Помоги собрать самую полезную вело-карту! "
        "За каждую одобренную точку начислим <b>+100 ₽</b> на твой бонусный счёт.\n\n"
        "<b>Шаг 1 из 4 — Выбери формат (можно несколько):</b>\n"
        f"<i>Выбрано: {html.escape(active_lbl)}</i>"
    )
    return text, {"inline_keyboard": rows}


def build_suggest_region_ui(current_region: str = "", edit_mode: bool = False) -> Tuple[str, Dict[str, Any]]:
    """Шаг 2 из 4: выбор региона из фиксированного меню."""
    rows: List[List[Dict[str, Any]]] = []
    for r_key, r_lbl in SHOP_REGIONS.items():
        mark = "✅ " if r_key == current_region else ""
        rows.append([{"text": f"{mark}{r_lbl}", "callback_data": f"sh_sug_reg:{r_key}"}])
    back_cb = "sh_sug_preview_back" if edit_mode else "sh_sug_cats_back"
    rows.append([
        {"text": "⬅️ Назад", "callback_data": back_cb},
        {"text": "❌ Отмена", "callback_data": "sh_sug_cancel"},
    ])
    text = (
        "📍 <b>Шаг 2 из 4 — В каком регионе находится точка?</b>\n\n"
        "Если ты сам из другого города, смело выбирай именно тот регион, где находится место — так оно сразу попадёт в нужный раздел на карте:"
    )
    return text, {"inline_keyboard": rows}


def build_suggest_input_multi_ui(selected_cats: List[str], region: str) -> Tuple[str, Dict[str, Any]]:
    """Шаг 3 из 4: ввод описания, адреса/ссылки и координат одним сообщением."""
    cats = _clean_cat_list(selected_cats)
    cats_lbl = ", ".join(f"{SHOP_CAT_META[k][0]} {SHOP_CAT_META[k][1]}" for k in cats if k in SHOP_CAT_META) or "Точка"
    reg_lbl = SHOP_REGIONS.get(region, region or "—")
    has_clubs = "clubs" in cats
    extra_hint = (
        "• Ссылка или <code>@username</code> канала/чата клуба\n"
        if has_clubs
        else "• Ссылка с Яндекс Карт или координаты (например: <code>43.5855, 39.7231</code>) — с ними точка сразу встанет на карту!\n"
    )
    text = (
        "➕ <b>Шаг 3 из 4 — Напиши информацию о точке одним сообщением</b>\n\n"
        f"• Форматы: <b>{html.escape(cats_lbl)}</b>\n"
        f"• Регион: <b>{html.escape(reg_lbl)}</b>\n\n"
        "Укажи:\n"
        "• Название и город\n"
        "• Адрес и чем место полезно велосипедистам\n"
        f"{extra_hint}\n"
        "<i>Пример:\nКофейня Brioche, Гагра — отличный кофе и десерты после выезда, велопарковка у входа. 43.2785, 40.2654</i>"
    )
    return text, {
        "inline_keyboard": [
            [
                {"text": "⬅️ Сменить регион", "callback_data": "sh_sug_reg_back"},
                {"text": "❌ Отмена", "callback_data": "sh_sug_cancel"},
            ]
        ]
    }


def build_suggest_preview_ui(payload: Dict[str, Any], bonus_amount: int = 100) -> Tuple[str, Dict[str, Any]]:
    """Шаг 4 из 4: предпросмотр карточки пользователем перед отправкой на модерацию."""
    cats = _clean_cat_list(payload.get("in_stock_categories"))
    cats_lbl = ", ".join(f"{SHOP_CAT_META[k][0]} {SHOP_CAT_META[k][1]}" for k in cats if k in SHOP_CAT_META) or "—"
    reg_key = (payload.get("region") or "sochi_abhazia").strip().lower()
    reg_lbl = SHOP_REGIONS.get(reg_key, reg_key)
    coords_str = (
        f"<code>{payload['lat']}, {payload['lon']}</code> ✅"
        if payload.get("lat") is not None and payload.get("lon") is not None
        else "<i>не указаны (админ сможет уточнить)</i>"
    )
    url_str = html.escape(str(payload.get("url") or "—"))
    notes_str = html.escape(str(payload.get("notes") or "—")[:450])
    text = (
        "👀 <b>Шаг 4 из 4 — Проверь карточку перед отправкой</b>\n\n"
        f"• Название: <b>{html.escape(str(payload.get('name') or 'Новая точка'))}</b>\n"
        f"• Регион: <b>{html.escape(reg_lbl)}</b>\n"
        f"• Город: <b>{html.escape(str(payload.get('city') or '—'))}</b>\n"
        f"• Форматы: <b>{html.escape(cats_lbl)}</b>\n"
        f"• Координаты: {coords_str}\n"
        f"• Ссылка: {url_str}\n"
        f"• Описание:\n<i>{notes_str}</i>"
    )
    markup = {
        "inline_keyboard": [
            [{"text": f"✅ Отправить на модерацию (+{bonus_amount} ₽)", "callback_data": "sh_sug_confirm"}],
            [
                {"text": "🏷 Форматы", "callback_data": "sh_sug_edit_cats"},
                {"text": "📍 Регион", "callback_data": "sh_sug_edit_reg"},
            ],
            [
                {"text": "✏️ Переписать текст", "callback_data": "sh_sug_edit_text"},
                {"text": "❌ Отмена", "callback_data": "sh_sug_cancel"},
            ],
        ]
    }
    return text, markup
