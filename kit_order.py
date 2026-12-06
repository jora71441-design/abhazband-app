import html
import json
import re
import time
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

KIT_ITEMS: List[Dict[str, Any]] = [
    {"key": "jersey", "emoji": "👕", "label": "Джерси (Premium)", "price": 8500, "cat": "top", "tpl": "👕 Джерси: (Premium)"},
    {"key": "longsleeve", "emoji": "🧥", "label": "Лонгслив (Rain)", "price": 9000, "cat": "top", "tpl": "🧥 Лонгслив: Rain"},
    {"key": "bibs", "emoji": "🩳", "label": "Бибы (AbhazBand)", "price": 8500, "cat": "bibs", "tpl": "🩳 Бибы: AbhazBand"},
    {"key": "cap", "emoji": "🧢", "label": "Велокепка", "price": 2500, "cat": "cap", "tpl": "🧢 Кепка"},
    {"key": "hoodie", "emoji": "🧥", "label": "Клубная худи", "price": 5500, "cat": "top", "tpl": "🧥 Худи: AbhazBand"},
    {"key": "vest_summer", "emoji": "🦺", "label": "Жилетка (летняя)", "price": 7000, "cat": "top", "tpl": "🦺 Жилетка: Летняя"},
    {"key": "vest_warm", "emoji": "🦺", "label": "Жилетка (утеплённая)", "price": 7500, "cat": "top", "tpl": "🦺 Жилетка: Утеплённая"},
]
KIT_ITEMS_BY_KEY: Dict[str, Dict[str, Any]] = {it["key"]: it for it in KIT_ITEMS}

# key -> (шаблонное название, короткое название, пример, min_cm, max_cm)
MEASUREMENTS: Dict[str, Tuple[str, str, int, int, int]] = {
    "head": ("Обхват головы", "Голова", 58, 48, 68),
    "1": ("1. Рост (1)", "Рост (1)", 178, 120, 225),
    "2": ("2. Обхват груди (2)", "Грудь (2)", 96, 65, 165),
    "3": ("3. Обхват талии (3)", "Талия (3)", 80, 50, 155),
    "4": ("4. Обхват бёдер (4)", "Бёдра (4)", 96, 65, 165),
    "5": ("5. Обхват бедра (5)", "Бедро (5)", 56, 35, 95),
    "6": ("6. Обхват бедра 1 (6)", "Бедро 1 (6)", 42, 25, 80),
    "7": ("7. Длина шорт (7)", "Длина шорт (7)", 45, 25, 75),
    "8": ("8. Обхват руки (8)", "Рука (8)", 32, 18, 65),
    "9": ("9. Длина рукава (9)", "Рукав (9)", 35, 15, 90),
}

CLUB_DISCOUNT_LABELS: Dict[int, str] = {
    0: "Базовый (0%)",
    10: "🏅 Участник клуба (−10%)",
    15: "🏆 Амбассадор / VIP (−15%)",
}

# Активные сессии заполнения анкеты по user_id
KIT_ORDER_STATE: Dict[int, Dict[str, Any]] = {}
KIT_STATE_TTL_SEC = 1800.0  # 30 минут


def get_kit_share_url(bot_username: str = "AbhazBand_bot") -> str:
    """Генерирует ссылку для пересылки анкеты заказа велоформы в 1 клик."""
    uname = (bot_username or "AbhazBand_bot").strip().lstrip("@")
    deep_link = f"https://t.me/{uname}?start=kit"
    share_text = (
        "Привет! Вот быстрая анкета для заказа клубной велоформы Abhaz Band — "
        "выбираешь позиции, вводишь замеры по схеме одним сообщением (или в мини-аппе), "
        "и готовая заявка сразу прилетит организатору:"
    )
    return "https://t.me/share/url?" + urllib.parse.urlencode(
        {"url": deep_link, "text": share_text},
        quote_via=urllib.parse.quote,
    )


def fmt_rub(val: Any) -> str:
    try:
        return f"{int(val or 0):,}".replace(",", " ")
    except (TypeError, ValueError):
        return "0"


def format_club_level(discount_pct: Any) -> str:
    try:
        pct = int(discount_pct or 0)
    except (TypeError, ValueError):
        pct = 0
    if pct in CLUB_DISCOUNT_LABELS:
        return CLUB_DISCOUNT_LABELS[pct]
    if pct > 0:
        return f"🏅 Клубная скидка (−{pct}%)"
    return CLUB_DISCOUNT_LABELS[0]


def parse_saved_measurements(raw_val: Any) -> Dict[str, str]:
    """Безопасно читает сохранённые замеры из subscribers.body_measurements (JSONB)."""
    data = raw_val
    if isinstance(raw_val, str):
        try:
            data = json.loads(raw_val)
        except Exception:
            data = {}
    if not isinstance(data, dict):
        return {}
    out: Dict[str, str] = {}
    for k, v in data.items():
        ks = str(k).strip()
        if ks in MEASUREMENTS and v is not None and str(v).strip():
            out[ks] = str(v).strip()
    return out


def get_required_steps(selected_keys: List[str]) -> List[str]:
    has_top = any(KIT_ITEMS_BY_KEY.get(k, {}).get("cat") == "top" for k in selected_keys)
    has_bibs = any(KIT_ITEMS_BY_KEY.get(k, {}).get("cat") == "bibs" for k in selected_keys)
    has_cap = any(KIT_ITEMS_BY_KEY.get(k, {}).get("cat") == "cap" for k in selected_keys)

    steps: List[str] = []
    if has_cap:
        steps.append("head")
    body_nums = set()
    if has_top:
        body_nums.update([1, 2, 3, 8, 9])
    if has_bibs:
        body_nums.update([1, 3, 4, 5, 6, 7])
    steps.extend(str(n) for n in sorted(body_nums))
    return steps


def calc_kit_totals(selected_keys: List[str], discount_pct: int = 0) -> Tuple[int, int, int]:
    subtotal = sum(int(KIT_ITEMS_BY_KEY[k]["price"]) for k in selected_keys if k in KIT_ITEMS_BY_KEY)
    pct = max(0, min(50, int(discount_pct or 0)))
    final_total = int(round(subtotal * (100 - pct) / 100.0))
    return subtotal, pct, final_total


def _validate_cm_number(val: float, step_key: str) -> Tuple[Optional[str], Optional[str]]:
    meta = MEASUREMENTS.get(step_key)
    if not meta:
        return None, "Неизвестный параметр."
    label, _, _, min_v, max_v = meta
    if val < min_v or val > max_v:
        return None, f"«{label}»: ожидается от {min_v} до {max_v} см (введено {val:g})."
    val_str = str(int(val)) if val.is_integer() else f"{val:.1f}".rstrip("0").rstrip(".")
    return val_str, None


def parse_bulk_measurements(
    raw_text: str,
    target_steps: List[str],
) -> Tuple[Optional[Dict[str, str]], Optional[str]]:
    """
    Парсит все замеры из ОДНОГО сообщения пользователя.
    Поддерживает 2 формата:
    1) Заполненный шаблон или пары «ключ - значение» (например: `1. Рост (1) - 178 см`, `Голова: 58`, `8 - 32`).
    2) Простой список чисел в нужном порядке через пробел, запятую или с новой строки (`178 96 80 32 35`).
    """
    txt = (raw_text or "").strip()
    if not txt:
        return None, "Сообщение пустое. Отправь цифры замеров одним сообщением."

    # Попытка 1: построчный разбор шаблона / пар «метка — значение»
    lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
    keyed_found: Dict[str, str] = {}
    keyed_errors: List[str] = []

    if len(lines) >= 1 and any(re.search(r"[-—:=]|см|голов|рост|груд|тали|б[её]др|шорт|рук", ln, re.I) for ln in lines):
        for ln in lines:
            low = ln.lower()
            matched_key: Optional[str] = None
            val_part = ln

            if "голов" in low or "кепк" in low or low.startswith("head"):
                matched_key = "head"
            else:
                # Ищем явный номер точки в скобках `(1)`..`(9)` или в начале строки `1.` / `1 -` / `1:`
                m_paren = re.search(r"\(([1-9])\)", ln)
                m_lead = re.match(r"^([1-9])\s*(?:[.)\-—:=]|\s+)", ln)
                if m_paren:
                    matched_key = m_paren.group(1)
                    val_part = ln[m_paren.end():]
                elif m_lead:
                    matched_key = m_lead.group(1)
                    val_part = ln[m_lead.end():]
                else:
                    # Фоллбэк по названию части тела
                    if "рост" in low:
                        matched_key = "1"
                    elif "груд" in low:
                        matched_key = "2"
                    elif "тали" in low:
                        matched_key = "3"
                    elif "бёдер" in low or "бедер" in low:
                        matched_key = "4"
                    elif "бедра 1" in low or "бедро 1" in low or "колен" in low:
                        matched_key = "6"
                    elif "бедр" in low:
                        matched_key = "5"
                    elif "шорт" in low:
                        matched_key = "7"
                    elif "рукав" in low:
                        matched_key = "9"
                    elif "рук" in low:
                        matched_key = "8"

            if not matched_key or matched_key not in target_steps:
                continue

            # Извлекаем последнее число в правой части строки (чтобы не схватить цифру "1" из "бедра 1")
            nums = re.findall(r"\d+(?:[.,]\d+)?", val_part.replace(",", "."))
            if not nums:
                continue
            try:
                num_val = float(nums[-1])
            except ValueError:
                continue
            val_str, err = _validate_cm_number(num_val, matched_key)
            if err:
                keyed_errors.append(err)
            elif val_str:
                keyed_found[matched_key] = val_str

        if keyed_errors:
            return None, "Проверь цифры:\n• " + "\n• ".join(keyed_errors)

        if keyed_found:
            missing = [s for s in target_steps if s not in keyed_found]
            if not missing:
                return keyed_found, None
            miss_labels = ", ".join(MEASUREMENTS[s][1] for s in missing)
            return None, f"Не хватило замеров: <b>{html.escape(miss_labels)}</b>.\nОтправь все нужные значения одним сообщением."

    # Попытка 2: простой список чисел в заданном порядке (через пробел / запятую / перенос строки)
    raw_nums = re.findall(r"\d+(?:[.,]\d+)?", txt.replace(",", "."))
    if len(raw_nums) != len(target_steps):
        need_n = len(target_steps)
        example = " ".join(str(MEASUREMENTS[s][2]) for s in target_steps)
        return (
            None,
            f"Нужно ровно <b>{need_n}</b> чисел в указанном порядке (получено: {len(raw_nums)}).\n"
            f"Пример одним сообщением: <code>{example}</code>",
        )

    parsed: Dict[str, str] = {}
    errors: List[str] = []
    for sk, num_s in zip(target_steps, raw_nums):
        try:
            num_val = float(num_s)
        except ValueError:
            errors.append(f"«{MEASUREMENTS[sk][0]}»: не удалось прочитать число.")
            continue
        val_str, err = _validate_cm_number(num_val, sk)
        if err:
            errors.append(err)
        elif val_str:
            parsed[sk] = val_str

    if errors:
        return None, "Проверь порядок и значения:\n• " + "\n• ".join(errors)

    return parsed, None


def get_kit_selection_ui(
    selected_keys: List[str],
    discount_pct: int = 0,
    existing_measurements: Optional[Dict[str, str]] = None,
    miniapp_url: str = "",
    bot_username: str = "AbhazBand_bot",
) -> Tuple[str, Dict[str, Any]]:
    subtotal, pct, final_total = calc_kit_totals(selected_keys, discount_pct)
    steps = get_required_steps(selected_keys)
    meas = existing_measurements or {}
    missing_steps = [s for s in steps if s not in meas]
    has_any_meas = any(s in meas for s in steps)

    lines = [
        "👕 <b>Заказ клубной велоформы Abhaz Band</b>\n",
        "Выбери нужные позиции (можно отметить сразу несколько):",
    ]
    if pct > 0:
        lines.append(f"🏅 Твой статус: <b>{html.escape(format_club_level(pct))}</b> — скидка применится автоматически!")
    else:
        lines.append("<i>💡 Участникам клуба Abhaz Band действует скидка −10% на всю экипировку.</i>")

    lines.append(
        "<i>✨ Заполнить можно прямо здесь в боте (одним сообщением), а скоро и в мини-аппе — там форма на одном экране будет ещё красивее и понятнее.</i>\n"
    )

    if selected_keys:
        picked_lines = [
            f"• {KIT_ITEMS_BY_KEY[k]['emoji']} {KIT_ITEMS_BY_KEY[k]['label']} — {fmt_rub(KIT_ITEMS_BY_KEY[k]['price'])} ₽"
            for k in selected_keys
            if k in KIT_ITEMS_BY_KEY
        ]
        lines.append("<b>Выбрано:</b>")
        lines.extend(picked_lines)
        if pct > 0:
            lines.append(f"\n💰 <b>Итого со скидкой {pct}%:</b> <b>{fmt_rub(final_total)} ₽</b> <s>{fmt_rub(subtotal)} ₽</s>")
        else:
            lines.append(f"\n💰 <b>Итого:</b> <b>{fmt_rub(subtotal)} ₽</b>")

        if not missing_steps and steps:
            lines.append("📏 <b>Замеры уже заполнены ✅</b> — можно сразу вернуться к заявке или обновить их.")
        elif has_any_meas and missing_steps:
            lines.append(f"📏 Часть замеров уже сохранена • осталось дозаполнить: <b>{len(missing_steps)}</b>")
        else:
            lines.append(f"📏 Потребуется замеров: <b>{len(steps)}</b> (ввод одним сообщением)")
    else:
        lines.append("<i>Нажми на нужные позиции ниже, чтобы собрать заказ:</i>")

    rows: List[List[Dict[str, Any]]] = []
    for it in KIT_ITEMS:
        k = it["key"]
        mark = "✅ " if k in selected_keys else "⬜ "
        rows.append([
            {
                "text": f"{mark}{it['emoji']} {it['label']} — {fmt_rub(it['price'])} ₽",
                "callback_data": f"kit_tog:{k}",
            }
        ])

    if selected_keys:
        if not missing_steps and steps:
            rows.append([{"text": "✅ Перейти к заявке (замеры готовы) →", "callback_data": "kit_to_confirm"}])
            rows.append([{"text": "📏 Обновить замеры", "callback_data": "kit_go_meas_all"}])
        elif has_any_meas and missing_steps:
            rows.append([{"text": f"📏 Дозаполнить недостающие ({len(missing_steps)} шт.) →", "callback_data": "kit_go_meas_missing"}])
            rows.append([{"text": "🔄 Ввести все замеры заново", "callback_data": "kit_go_meas_all"}])
        else:
            rows.append([{"text": "📏 Перейти к замерам →", "callback_data": "kit_go_meas_all"}])

    if miniapp_url:
        rows.append([{"text": "✨ Заполнить красиво в мини-аппе", "web_app": {"url": f"{miniapp_url.rstrip('/')}/?tab=shop"}}])
    rows.append([{"text": "📤 Поделиться анкетой", "url": get_kit_share_url(bot_username)}])

    rows.append([
        {"text": "👤 В кабинет", "callback_data": "pf_home"},
        {"text": "🏠 Меню", "callback_data": "nav_overview"},
    ])
    return "\n".join(lines), {"inline_keyboard": rows}


def get_bulk_measurements_ui(
    target_steps: List[str],
    is_partial: bool = False,
) -> Tuple[str, Dict[str, Any]]:
    """Единый экран ввода всех нужных замеров одним сообщением."""
    example_nums = " ".join(str(MEASUREMENTS[s][2]) for s in target_steps)
    list_lines = [
        f"• <b>{html.escape(MEASUREMENTS[s][0])}</b> — см"
        for s in target_steps
    ]
    tpl_lines = [
        f"{MEASUREMENTS[s][0]} - "
        for s in target_steps
    ]
    title = (
        f"📏 <b>Дозаполни недостающие замеры ({len(target_steps)} шт.) одним сообщением</b>"
        if is_partial
        else f"📏 <b>Отправь замеры ({len(target_steps)} шт.) одним сообщением</b>"
    )
    text = (
        f"{title}\n\n"
        + "\n".join(list_lines)
        + "\n\n"
        f"<b>Способ 1 (быстрее всего):</b> просто напиши <b>{len(target_steps)} чисел через пробел</b> в этом порядке.\n"
        f"Пример: <code>{example_nums}</code>\n\n"
        "<b>Способ 2:</b> нажми на шаблон ниже, чтобы скопировать, впиши цифры и отправь:\n"
        f"<pre>{html.escape(chr(10).join(tpl_lines))}</pre>"
    )
    markup = {
        "inline_keyboard": [
            [
                {"text": "⬅️ К выбору экипа", "callback_data": "kit_start"},
                {"text": "❌ Отмена", "callback_data": "kit_cancel"},
            ]
        ]
    }
    return text, markup


def format_order_template(
    selected_keys: List[str],
    measurements: Dict[str, str],
    discount_pct: int = 0,
) -> str:
    """Формирует чистую готовую заявку строго по шаблону."""
    lines: List[str] = []
    for it in KIT_ITEMS:
        k = it["key"]
        if k not in selected_keys:
            continue
        if k == "cap":
            head_v = measurements.get("head", "")
            lines.append(f"🧢 Кепка (обхват головы): {head_v} см")
        else:
            lines.append(it["tpl"])

    required_set = set(get_required_steps(selected_keys))
    for num in range(1, 10):
        sk = str(num)
        if sk in required_set and sk in measurements:
            label = MEASUREMENTS[sk][0]
            lines.append(f"{label} - {measurements[sk]} см")

    subtotal, pct, final_total = calc_kit_totals(selected_keys, discount_pct)
    if pct > 0:
        lines.append(f"💰 Расчёт: {fmt_rub(final_total)} ₽ (клубная скидка {pct}%, без скидки {fmt_rub(subtotal)} ₽)")
    else:
        lines.append(f"💰 Расчёт: {fmt_rub(subtotal)} ₽")
    return "\n".join(lines)


def get_order_confirm_ui(state: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    tpl = format_order_template(
        state.get("selected") or [],
        state.get("measurements") or {},
        int(state.get("discount_pct") or 0),
    )
    text = (
        "✅ <b>Проверь свою заявку на велоформу</b>\n\n"
        f"<pre>{html.escape(tpl)}</pre>\n\n"
        "<i>Замеры автоматически сохранятся в твоём профиле (бот + мини-апп), чтобы не вводить их повторно.</i>\n"
        "Если всё верно — нажми <b>«🚀 Отправить заявку»</b>:"
    )
    markup = {
        "inline_keyboard": [
            [{"text": "🚀 Отправить заявку", "callback_data": "kit_submit"}],
            [
                {"text": "👕 Изменить состав", "callback_data": "kit_start"},
                {"text": "📏 Изменить замеры", "callback_data": "kit_go_meas_all"},
            ],
            [
                {"text": "👤 В кабинет", "callback_data": "pf_home"},
                {"text": "🏠 В меню", "callback_data": "nav_overview"},
            ],
        ]
    }
    return text, markup
