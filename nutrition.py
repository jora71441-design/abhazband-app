import datetime
import html
import logging
import math
import os
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple
from aiohttp import ClientSession

SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_SERVICE_KEY = os.getenv("SUPABASE_SERVICE_KEY", "").strip()

# Форматы заездов и кэмпов (ориентиры AIS: 30-60 г/ч до 2.5 ч, до 90 г/ч дольше 2.5-3 ч)
RIDE_FORMATS: Dict[str, Dict[str, Any]] = {
    "short": {
        "label": "🚴 Заезд 1–2,5 ч",
        "hours": 2.0,
        "days": 1,
        "target_g_h": 50,
        "reserve_servings": 1,
        "desc": "1–2,5 ч • цель ~50 г угл./ч",
    },
    "med": {
        "label": "🏔 Объём / гонка 2,5–4 ч",
        "hours": 3.5,
        "days": 1,
        "target_g_h": 70,
        "reserve_servings": 1,
        "desc": "2,5–4 ч • цель ~70 г угл./ч",
    },
    "long": {
        "label": "🔥 Марафон / горы 4+ ч",
        "hours": 5.0,
        "days": 1,
        "target_g_h": 85,
        "reserve_servings": 2,
        "desc": "4+ ч • цель ~85 г угл./ч",
    },
    "camp3": {
        "label": "🏕 Кэмп 3 дня",
        "hours": 9.0,
        "days": 3,
        "target_g_h": 65,
        "reserve_servings": 2,
        "desc": "3 дня (~3 ч/день) • цель ~65 г угл./ч",
    },
    "camp5": {
        "label": "🏕 Кэмп 5 дней",
        "hours": 15.0,
        "days": 5,
        "target_g_h": 65,
        "reserve_servings": 3,
        "desc": "5 дней (~3 ч/день) • цель ~65 г угл./ч",
    },
    "camp7": {
        "label": "🏕 Кэмп 7–10 дней",
        "hours": 24.0,
        "days": 8,
        "target_g_h": 65,
        "reserve_servings": 4,
        "desc": "7–10 дней (~3 ч/день) • цель ~65 г угл./ч",
    },
}

EXTRA_CARBS_OPTIONS: List[Tuple[int, str]] = [
    (0, "💧 Только вода (0 г/ч)"),
    (25, "🥤 Изотоник во фляге (~25 г/ч)"),
    (45, "🍫 Изотоник + батончик (~45 г/ч)"),
]

DEFAULT_PARTNERS: List[dict] = [
    {
        "partner_code": "abhaz_gel",
        "title": "Abhaz Gel (Abhaz Band)",
        "seller_telegram_id": None,
        "pickup_regions": ["sochi_abhazia"],
        "ships_nationwide": True,
        "priority_weight": 1,
        "shop_url": "",
        "is_active": True,
    },
    {
        "partner_code": "ugli",
        "title": "УГЛИ (ugli.me)",
        "seller_telegram_id": None,
        "pickup_regions": ["sochi_abhazia"],
        "ships_nationwide": True,
        "priority_weight": 2,
        "shop_url": "https://ugli.me/shop",
        "is_active": True,
    },
]

DEFAULT_PRODUCTS: List[dict] = [
    {
        "code": "abhaz_gel_500",
        "partner_code": "abhaz_gel",
        "title": "Abhaz Gel (500 мл)",
        "sku": "ABHAZ-500",
        "format_label": "500 мл × 1 шт.",
        "carbs_g": 300.0,
        "serving_carbs_g": 60.0,
        "servings_per_unit": 5.0,
        "kcal": 1200,
        "caffeine_mg": 0,
        "has_electrolytes": True,
        "texture": "flask",
        "pack_qty": 1,
        "price_rub": 800,
        "is_club_brand": True,
        "is_active": True,
    },
    {
        "code": "ugli_classic_63",
        "partner_code": "ugli",
        "title": "УГЛИ «Классический» 63 мл",
        "sku": "K63-6",
        "format_label": "63 мл × 6 шт.",
        "carbs_g": 25.0,
        "serving_carbs_g": 25.0,
        "servings_per_unit": 1.0,
        "kcal": 101,
        "caffeine_mg": 0,
        "has_electrolytes": False,
        "texture": "liquid",
        "pack_qty": 6,
        "price_rub": 825,
        "is_club_brand": False,
        "is_active": True,
    },
    {
        "code": "ugli_power_63",
        "partner_code": "ugli",
        "title": "УГЛИ «Мощный» 63 мл",
        "sku": "M63-6",
        "format_label": "63 мл × 6 шт.",
        "carbs_g": 38.0,
        "serving_carbs_g": 38.0,
        "servings_per_unit": 1.0,
        "kcal": 151,
        "caffeine_mg": 0,
        "has_electrolytes": True,
        "texture": "dense",
        "pack_qty": 6,
        "price_rub": 975,
        "is_club_brand": False,
        "is_active": True,
    },
    {
        "code": "ugli_ultra_63",
        "partner_code": "ugli",
        "title": "УГЛИ «Ультра» 63 мл",
        "sku": "U63-6",
        "format_label": "63 мл × 6 шт.",
        "carbs_g": 50.0,
        "serving_carbs_g": 50.0,
        "servings_per_unit": 1.0,
        "kcal": 202,
        "caffeine_mg": 0,
        "has_electrolytes": True,
        "texture": "dense",
        "pack_qty": 6,
        "price_rub": 1095,
        "is_club_brand": False,
        "is_active": True,
    },
    {
        "code": "ugli_caff_116",
        "partner_code": "ugli",
        "title": "УГЛИ «Кофеиновый» 116 мл",
        "sku": "KF116-4",
        "format_label": "116 мл × 4 шт.",
        "carbs_g": 46.0,
        "serving_carbs_g": 23.0,
        "servings_per_unit": 2.0,
        "kcal": 186,
        "caffeine_mg": 300,
        "has_electrolytes": False,
        "texture": "caffeine",
        "pack_qty": 4,
        "price_rub": 1400,
        "is_club_brand": False,
        "is_active": True,
    },
    {
        "code": "ugli_caff_58",
        "partner_code": "ugli",
        "title": "УГЛИ «Кофеиновый» 58 мл",
        "sku": "KF58-6",
        "format_label": "58 мл × 6 шт.",
        "carbs_g": 23.0,
        "serving_carbs_g": 23.0,
        "servings_per_unit": 1.0,
        "kcal": 93,
        "caffeine_mg": 150,
        "has_electrolytes": False,
        "texture": "caffeine",
        "pack_qty": 6,
        "price_rub": 1215,
        "is_club_brand": False,
        "is_active": True,
    },
]

# Состояние активной сессии калькулятора по user_id
CALC_STATE: Dict[int, Dict[str, Any]] = {}


def _sb_headers() -> Dict[str, str]:
    key = os.getenv("SUPABASE_SERVICE_KEY", SUPABASE_SERVICE_KEY).strip()
    return {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates,return=representation",
    }


def _sb_url() -> str:
    return os.getenv("SUPABASE_URL", SUPABASE_URL).strip().rstrip("/")


# ==================== SUPABASE: PARTNERS, PRODUCTS, LEADS ====================
async def sb_get_partners(session: ClientSession) -> List[dict]:
    base = _sb_url()
    if not base or not os.getenv("SUPABASE_SERVICE_KEY", SUPABASE_SERVICE_KEY).strip():
        return list(DEFAULT_PARTNERS)
    url = f"{base}/rest/v1/partners?is_active=eq.true&order=priority_weight.asc,partner_code.asc"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                if isinstance(data, list) and data:
                    return data
    except Exception as exc:
        logging.warning(f"sb_get_partners fallback to defaults: {exc}")
    return list(DEFAULT_PARTNERS)


async def sb_get_products(session: ClientSession) -> List[dict]:
    base = _sb_url()
    if not base or not os.getenv("SUPABASE_SERVICE_KEY", SUPABASE_SERVICE_KEY).strip():
        return list(DEFAULT_PRODUCTS)
    url = f"{base}/rest/v1/nutrition_products?is_active=eq.true&order=is_club_brand.desc,price_rub.asc"
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                if isinstance(data, list) and data:
                    return data
    except Exception as exc:
        logging.warning(f"sb_get_products fallback to defaults: {exc}")
    return list(DEFAULT_PRODUCTS)


async def sb_set_partner_tg(
    session: ClientSession,
    partner_code: str,
    seller_tg_id: Optional[int],
) -> Tuple[bool, str]:
    base = _sb_url()
    if not base or not os.getenv("SUPABASE_SERVICE_KEY", SUPABASE_SERVICE_KEY).strip():
        return False, "Не заданы SUPABASE_URL или SUPABASE_SERVICE_KEY."
    code = partner_code.strip().lower()
    url = f"{base}/rest/v1/partners?partner_code=eq.{urllib.parse.quote(code)}"
    try:
        async with session.patch(
            url,
            headers=_sb_headers(),
            json={"seller_telegram_id": seller_tg_id},
            timeout=15,
        ) as resp:
            if resp.status in (200, 204):
                data = await resp.json() if resp.status == 200 else []
                if resp.status == 200 and not data:
                    return False, f"Партнёр {code} не найден в таблице partners."
                return True, code
            txt = await resp.text()
            return False, f"Supabase {resp.status}: {txt[:200]}"
    except Exception as exc:
        return False, str(exc)


async def sb_save_lead(
    session: ClientSession,
    partner_code: str,
    user_id: int,
    username: str,
    region: str,
    delivery_mode: str,
    summary_text: str,
    est_sum_rub: int,
    sent_to_tg_id: int,
) -> Optional[dict]:
    base = _sb_url()
    if not base or not os.getenv("SUPABASE_SERVICE_KEY", SUPABASE_SERVICE_KEY).strip():
        return None
    url = f"{base}/rest/v1/partner_leads"
    payload = {
        "partner_code": partner_code,
        "user_id": int(user_id),
        "username": username or "",
        "region": region or "sochi_abhazia",
        "delivery_mode": delivery_mode,
        "summary_text": summary_text[:2000],
        "est_sum_rub": int(est_sum_rub),
        "sent_to_tg_id": int(sent_to_tg_id),
    }
    try:
        async with session.post(url, headers=_sb_headers(), json=payload, timeout=15) as resp:
            if resp.status in (200, 201):
                data = await resp.json()
                return data[0] if isinstance(data, list) and data else None
    except Exception as exc:
        logging.warning(f"sb_save_lead error: {exc}")
    return None


async def sb_get_leads_stats(session: ClientSession) -> Tuple[List[dict], List[dict]]:
    """Возвращает (список партнёров, список лидов за последние 30 дней)."""
    partners = await sb_get_partners(session)
    base = _sb_url()
    if not base or not os.getenv("SUPABASE_SERVICE_KEY", SUPABASE_SERVICE_KEY).strip():
        return partners, []
    since = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=30)).isoformat()
    url = (
        f"{base}/rest/v1/partner_leads"
        f"?created_at=gte.{urllib.parse.quote(since)}&order=created_at.desc&limit=500"
    )
    try:
        async with session.get(url, headers=_sb_headers(), timeout=15) as resp:
            if resp.status == 200:
                data = await resp.json()
                return partners, data if isinstance(data, list) else []
    except Exception as exc:
        logging.warning(f"sb_get_leads_stats error: {exc}")
    return partners, []


# ==================== ЛОГИКА ПОДБОРА И РАСЧЁТА ====================
def filter_relevant_products(
    partners: List[dict],
    products: List[dict],
    region: str,
    delivery_mode: str,
) -> Tuple[List[dict], bool]:
    """
    Возвращает (список базовых продуктов с полем _partner, fallback_to_delivery).
    Исключает чисто кофеиновые позиции из базового выбора (они добавляются бустом).
    """
    partner_map = {p["partner_code"]: p for p in partners}
    base_products = [p for p in products if p.get("texture") != "caffeine" and p.get("partner_code") in partner_map]

    def _matches(prod: dict, mode: str) -> bool:
        partner = partner_map[prod["partner_code"]]
        if mode == "local":
            pickups = partner.get("pickup_regions") or []
            return region in pickups
        return bool(partner.get("ships_nationwide", True))

    matched = [p for p in base_products if _matches(p, delivery_mode)]
    fallback = False
    if not matched and delivery_mode == "local":
        matched = [p for p in base_products if _matches(p, "delivery")]
        fallback = True

    def _sort_key(prod: dict) -> Tuple[int, int, int]:
        partner = partner_map[prod["partner_code"]]
        pw = int(partner.get("priority_weight", 10))
        club_rank = 0 if prod.get("is_club_brand") else 1
        return (pw, club_rank, int(prod.get("price_rub", 9999)))

    matched.sort(key=_sort_key)
    enriched = []
    for p in matched:
        item = dict(p)
        item["_partner"] = partner_map[p["partner_code"]]
        enriched.append(item)
    return enriched, fallback


def _short_product_name(title: str) -> str:
    s = (title or "").replace("«", "").replace("»", "")
    s = s.replace("Классический", "Классика")
    s = s.replace("63 мл", "").replace("58 мл", "").replace("116 мл", "")
    s = s.replace("(500 мл)", "500мл")
    return " ".join(s.split()).strip()


def calculate_plan(
    fmt_key: str,
    extra_g_h: int,
    product: dict,
    caffeine_product: Optional[dict] = None,
) -> Dict[str, Any]:
    fmt = RIDE_FORMATS.get(fmt_key, RIDE_FORMATS["med"])
    hours = float(fmt["hours"])
    days = int(fmt["days"])
    target_g_h = int(fmt["target_g_h"])
    reserve_servings = int(fmt["reserve_servings"])

    need_g_h = max(15, target_g_h - int(extra_g_h))
    carbs_per_unit = float(product.get("carbs_g") or 25.0)
    serving_carbs_g = float(product.get("serving_carbs_g") or carbs_per_unit)
    servings_per_unit = float(product.get("servings_per_unit") or 1.0)
    pack_qty = max(1, int(product.get("pack_qty") or 1))
    price_rub = int(product.get("price_rub") or 0)
    unit_price = int(round(price_rub / pack_qty))
    pack_carbs_total = int(round(carbs_per_unit * pack_qty))
    texture = product.get("texture") or "liquid"

    total_carbs_needed = int(round(need_g_h * hours))

    if texture == "flask" or servings_per_unit > 1.5:
        effective_carbs = int(round(total_carbs_needed * 1.1))
        units_for_ride = max(1, math.ceil(total_carbs_needed / carbs_per_unit))
        units_needed = max(1, math.ceil(effective_carbs / carbs_per_unit))
        packs_needed = max(1, math.ceil(units_needed / pack_qty))
        leftover_units = max(0, packs_needed * pack_qty - units_needed)
        ml_per_hour = int(round((need_g_h / carbs_per_unit) * 500))
        per_hour_line = f"~{ml_per_hour} мл/ч (~{need_g_h} г угл./ч)"
        need_line = f"{units_needed} шт. ({int(round(units_needed * carbs_per_unit))} г угл.)"
        qty_line = f"<b>{packs_needed} шт.</b> ({product.get('format_label', '')})"
        actual_g_h = need_g_h
        surplus_g_h = 0
    else:
        units_for_ride = max(1, math.ceil(total_carbs_needed / serving_carbs_g))
        units_needed = units_for_ride + reserve_servings
        packs_needed = max(1, math.ceil(units_needed / pack_qty))
        total_in_packs = packs_needed * pack_qty
        leftover_units = max(0, total_in_packs - units_needed)
        gels_per_hour = need_g_h / serving_carbs_g
        interval_min = max(15, int(round(60.0 / gels_per_hour)))
        per_hour_line = f"1 гель каждые ~{interval_min} мин (~{gels_per_hour:.1f} шт./ч)"
        need_line = f"{units_for_ride} шт. + {reserve_servings} в запас = <b>{units_needed} шт.</b>"
        leftover_note = f", {leftover_units} шт. останется про запас" if leftover_units > 0 else ""
        qty_line = (
            f"<b>{packs_needed} пач.</b> ({total_in_packs} шт. = {total_in_packs * int(serving_carbs_g)} г угл.{leftover_note})"
        )
        actual_g_h = need_g_h
        surplus_g_h = 0

    est_sum = packs_needed * price_rub
    caff_sum = 0
    if caffeine_product:
        caff_sum = int(caffeine_product.get("price_rub") or 0)
        est_sum += caff_sum

    return {
        "fmt": fmt,
        "hours": hours,
        "days": days,
        "target_g_h": target_g_h,
        "extra_g_h": int(extra_g_h),
        "need_g_h": need_g_h,
        "actual_g_h": actual_g_h,
        "surplus_g_h": surplus_g_h,
        "total_carbs_needed": total_carbs_needed,
        "units_for_ride": units_for_ride,
        "units_needed": units_needed,
        "packs_needed": packs_needed,
        "pack_qty": pack_qty,
        "unit_price": unit_price,
        "pack_carbs_total": pack_carbs_total,
        "leftover_units": leftover_units,
        "per_hour_line": per_hour_line,
        "need_line": need_line,
        "qty_line": qty_line,
        "est_sum": est_sum,
        "caff_sum": caff_sum,
    }


def resolve_lead_recipient(
    partner: dict,
    region: str,
    delivery_mode: str,
    admin_id: int,
) -> Tuple[int, bool]:
    """
    Определяет telegram_id получателя заявки и флаг is_admin_route.
    Правило: локальная выдача в sochi_abhazia и клубный Abhaz Gel всегда улетают админу.
    Остальные — напрямую seller_telegram_id партнёра (с фоллбэком на админа, если не привязан).
    """
    p_code = partner.get("partner_code", "")
    if p_code == "abhaz_gel":
        return admin_id, True
    if delivery_mode == "local" and region == "sochi_abhazia":
        return admin_id, True
    seller_id = partner.get("seller_telegram_id")
    if seller_id:
        try:
            sid = int(seller_id)
            if sid > 0:
                return sid, (sid == admin_id)
        except (TypeError, ValueError):
            pass
    return admin_id, True


# ==================== UI ГЕНЕРАТОРЫ ====================
def get_step1_format_ui() -> Tuple[str, Dict[str, Any]]:
    text = (
        "⚡ <b>Калькулятор питания на заезд или кэмп</b>\n\n"
        "Считаем по стандарту <b>AIS</b> (граммы углеводов в час с учётом напитка и еды) "
        "и подбираем готовый набор под твой регион.\n\n"
        "<b>Шаг 1 из 4 — Выбери формат нагрузки:</b>"
    )
    kb = {
        "inline_keyboard": [
            [{"text": RIDE_FORMATS["short"]["label"], "callback_data": "nt_fmt:short"}],
            [{"text": RIDE_FORMATS["med"]["label"], "callback_data": "nt_fmt:med"}],
            [{"text": RIDE_FORMATS["long"]["label"], "callback_data": "nt_fmt:long"}],
            [
                {"text": RIDE_FORMATS["camp3"]["label"], "callback_data": "nt_fmt:camp3"},
                {"text": RIDE_FORMATS["camp5"]["label"], "callback_data": "nt_fmt:camp5"},
            ],
            [{"text": RIDE_FORMATS["camp7"]["label"], "callback_data": "nt_fmt:camp7"}],
            [{"text": "⬅️ Назад к настройкам", "callback_data": "dg_menu"}],
        ]
    }
    return text, kb


def get_step2_extra_ui(fmt_key: str) -> Tuple[str, Dict[str, Any]]:
    fmt = RIDE_FORMATS.get(fmt_key, RIDE_FORMATS["med"])
    text = (
        f"⚡ <b>Калькулятор питания</b>\n"
        f"• Формат: <b>{html.escape(fmt['label'])}</b> ({html.escape(fmt['desc'])})\n\n"
        "<b>Шаг 2 из 4 — Что ещё планируешь пить/есть за час?</b>\n"
        "<i>Углеводы из фляги и кармана вычитаем из цели, чтобы не перебрать лишних гелей:</i>"
    )
    rows = [[{"text": lbl, "callback_data": f"nt_extra:{g}"}] for g, lbl in EXTRA_CARBS_OPTIONS]
    rows.append([{"text": "⬅️ Назад", "callback_data": "nt_start"}])
    return text, {"inline_keyboard": rows}


def get_step3_delivery_ui(fmt_key: str, extra_g_h: int, region_label: str) -> Tuple[str, Dict[str, Any]]:
    fmt = RIDE_FORMATS.get(fmt_key, RIDE_FORMATS["med"])
    need_g_h = max(15, int(fmt["target_g_h"]) - int(extra_g_h))
    text = (
        f"⚡ <b>Калькулятор питания</b>\n"
        f"• Формат: <b>{html.escape(fmt['label'])}</b>\n"
        f"• Закрыть гелями: <b>~{need_g_h} г угл./ч</b> (всего ~{int(round(need_g_h * fmt['hours']))} г)\n"
        f"• Твой регион: <b>{html.escape(region_label)}</b>\n\n"
        "<b>Шаг 3 из 4 — Как удобнее получить питание?</b>"
    )
    kb = {
        "inline_keyboard": [
            [{"text": "📍 Забрать на месте (в регионе / на старте)", "callback_data": "nt_mode:local"}],
            [{"text": "📦 Заказать доставку", "callback_data": "nt_mode:delivery"}],
            [{"text": "⬅️ Назад", "callback_data": f"nt_fmt:{fmt_key}"}],
        ]
    }
    return text, kb


def get_step4_products_ui(
    fmt_key: str,
    extra_g_h: int,
    delivery_mode: str,
    region_label: str,
    products: List[dict],
    fallback_to_delivery: bool,
) -> Tuple[str, Dict[str, Any]]:
    fmt = RIDE_FORMATS.get(fmt_key, RIDE_FORMATS["med"])
    need_g_h = max(15, int(fmt["target_g_h"]) - int(extra_g_h))
    total_carbs = int(round(need_g_h * float(fmt["hours"])))
    mode_lbl = "📍 На месте" if (delivery_mode == "local" and not fallback_to_delivery) else "📦 Доставка"
    fb_note = (
        "\n<i>ℹ️ В твоём регионе пока нет локальной точки выдачи — показываю варианты с быстрой доставкой.</i>\n"
        if fallback_to_delivery
        else ""
    )

    desc_lines: List[str] = []
    rows: List[List[Dict[str, Any]]] = []
    for p in products:
        em = "🖤" if p.get("is_club_brand") else ("💧" if p.get("texture") == "liquid" else "🔥")
        el_mark = " +соли" if p.get("has_electrolytes") else ""
        pack_qty = max(1, int(p.get("pack_qty") or 1))
        price_rub = int(p.get("price_rub") or 0)
        unit_price = int(round(price_rub / pack_qty))
        short_name = _short_product_name(p["title"])

        if p.get("texture") == "flask" or pack_qty == 1:
            carbs_tot = int(p["carbs_g"])
            desc_lines.append(
                f"• {em} <b>{html.escape(p['title'])}</b> — {carbs_tot} г угл.{el_mark} • <b>{price_rub} ₽</b>"
            )
            btn_text = f"{em} {short_name} ({carbs_tot}г) — {price_rub}₽"
        else:
            carbs_unit = int(p["serving_carbs_g"])
            carbs_pack = carbs_unit * pack_qty
            desc_lines.append(
                f"• {em} <b>{html.escape(p['title'])}</b> — {carbs_unit} г/шт{el_mark} • "
                f"<b>~{unit_price} ₽/шт</b> (пачка {pack_qty} шт. = {carbs_pack} г — {price_rub} ₽)"
            )
            btn_text = f"{em} {short_name} ({carbs_unit}г) — ~{unit_price}₽/шт"

        rows.append([{"text": btn_text, "callback_data": f"nt_prod:{p['code']}"}])

    catalog_block = "\n".join(desc_lines)
    text = (
        f"⚡ <b>Калькулятор питания</b>\n"
        f"• Нужно гелями: <b>~{need_g_h} г/ч</b> (всего <b>~{total_carbs} г</b> на заезд)\n"
        f"• Способ: <b>{mode_lbl}</b> ({html.escape(region_label)})\n"
        f"{fb_note}\n"
        f"{catalog_block}\n\n"
        "<b>Шаг 4 из 4 — Выбери базовый гель для расчёта набора:</b>"
    )
    rows.append([{"text": "⬅️ Назад", "callback_data": f"nt_extra:{extra_g_h}"}])
    return text, {"inline_keyboard": rows}


def get_result_ui(
    plan: Dict[str, Any],
    product: dict,
    partner: dict,
    region: str,
    region_label: str,
    delivery_mode: str,
    caffeine_product: Optional[dict] = None,
    has_caffeine_option: bool = False,
) -> Tuple[str, Dict[str, Any]]:
    fmt = plan["fmt"]
    mode_text = (
        "📍 Локальная выдача (Гагра / старт / кэмп)"
        if (delivery_mode == "local" and region == "sochi_abhazia")
        else ("📍 Самовывоз в регионе" if delivery_mode == "local" else "📦 Доставка по РФ")
    )

    extra_line = f"+ {plan['extra_g_h']} г/ч из напитка/еды" if plan["extra_g_h"] > 0 else "только вода"
    hours_str = f"{plan['hours']:g}".replace(".", ",")

    caff_block = ""
    if caffeine_product:
        caff_mg = int(caffeine_product.get("caffeine_mg") or 0)
        caff_warn = (
            " (дели на 2–3 приёма во 2-й половине дистанции — 300 мг кофеина в пауче!)"
            if caff_mg >= 250
            else " (на финальный час дистанции)"
        )
        caff_block = (
            f"\n• Буст: <b>1 пач. × {html.escape(caffeine_product['title'])}</b> "
            f"({html.escape(caffeine_product.get('format_label', ''))}) — <b>{caffeine_product['price_rub']} ₽</b>"
            f"\n<i>⚡ Кофеин{caff_warn}</i>"
        )

    local_single_note = ""
    if delivery_mode == "local" and region == "sochi_abhazia" and plan["pack_qty"] > 1:
        local_single_note = f"\n<i>ℹ️ На старте/в Гагре можно уточнить поштучную выдачу (~{plan['unit_price']} ₽/шт).</i>"

    water_tip = (
        "Запивай 2–3 глотками воды (концентрированный гель)."
        if product.get("texture") in ("dense", "flask")
        else "Легко пьётся даже на пульсе, но держи флягу под рукой."
    )

    text = (
        f"⚡ <b>Твой план питания • {html.escape(fmt['label'])}</b>\n\n"
        f"• Цель: <b>{plan['target_g_h']} г угл./ч</b> ({extra_line})\n"
        f"• Всего гелями за {hours_str} ч: <b>~{plan['total_carbs_needed']} г угл.</b>\n"
        f"• Схема приёма: <b>{plan['per_hour_line']}</b>\n"
        f"• Потребность: {plan['need_line']}\n\n"
        f"<b>К заказу ({html.escape(partner.get('title', ''))}):</b>\n"
        f"• База: <b>{html.escape(product['title'])}</b> — {plan['qty_line']} • "
        f"<b>{plan['packs_needed'] * int(product['price_rub'])} ₽</b>"
        f"{caff_block}{local_single_note}\n\n"
        f"💰 <b>Итого за набор: {plan['est_sum']} ₽</b>\n"
        f"🚚 <b>Получение ({html.escape(region_label)}):</b> {mode_text}\n\n"
        f"<i>💡 Первое питание на 30–40-й минуте. {water_tip} "
        f"Новый формат обязательно проверь на тренировке до старта.</i>"
    )

    rows: List[List[Dict[str, Any]]] = [
        [{"text": "📩 Заказать этот набор", "callback_data": "nt_order"}],
    ]
    if has_caffeine_option:
        caff_btn_text = "✅ Кофеиновый добавлен (убрать)" if caffeine_product else "⚡ + Кофеиновый на финиш"
        rows.append([{"text": caff_btn_text, "callback_data": "nt_caff_toggle"}])
    rows.append([
        {"text": "🔁 Другой гель", "callback_data": f"nt_mode:{delivery_mode}"},
        {"text": "🔄 Заново", "callback_data": "nt_start"},
    ])
    rows.append([{"text": "⬅️ В меню дайджеста", "callback_data": "dg_menu"}])
    return text, {"inline_keyboard": rows}


def build_admin_leads_report(partners: List[dict], leads: List[dict]) -> str:
    lines = ["📊 <b>Лиды партнёров по питанию (за 30 дней)</b>\n"]
    by_partner: Dict[str, Tuple[int, int]] = {}
    for ld in leads:
        pc = ld.get("partner_code") or "unknown"
        cnt, sm = by_partner.get(pc, (0, 0))
        by_partner[pc] = (cnt + 1, sm + int(ld.get("est_sum_rub") or 0))

    total_cnt = len(leads)
    total_sum = sum(int(ld.get("est_sum_rub") or 0) for ld in leads)
    lines.append(f"• Всего заявок: <b>{total_cnt}</b> на сумму <b>~{total_sum:,} ₽</b>\n".replace(",", " "))

    lines.append("<b>Подключённые партнёры:</b>")
    for p in partners:
        pc = p["partner_code"]
        cnt, sm = by_partner.get(pc, (0, 0))
        tg_id = p.get("seller_telegram_id")
        tg_str = f"TG <code>{tg_id}</code>" if tg_id else "⚠️ не привязан (идёт админу)"
        lines.append(
            f"• <b>{html.escape(p['title'])}</b> (<code>{html.escape(pc)}</code>): "
            f"<b>{cnt}</b> лидов (~{sm:,} ₽) • {tg_str}".replace(",", " ")
        )

    lines.append(
        "\n<i>Привязать продавца (он должен 1 раз нажать /start в боте):\n"
        "<code>/set_partner_tg ugli 123456789</code></i>"
    )
    return "\n".join(lines)
