import html
import re
import time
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

MEASUREMENTS: Dict[str, Tuple[str, str, int, int]] = {
    "head": ("Обхват головы", "Укажи обхват головы для велокепки в см (например: 58)", 48, 68),
    "1": ("1. Рост (1)", "Укажи свой рост в см — точка (1) на схеме (например: 180)", 120, 225),
    "2": ("2. Обхват груди (2)", "Укажи обхват груди в см — точка (2) на схеме (например: 98)", 65, 165),
    "3": ("3. Обхват талии (3)", "Укажи обхват талии в см — точка (3) на схеме (например: 82)", 50, 155),
    "4": ("4. Обхват бёдер (4)", "Укажи обхват бёдер в см — точка (4) на схеме (например: 96)", 65, 165),
    "5": ("5. Обхват бедра (5)", "Укажи обхват бедра (верхняя часть) в см — точка (5) на схеме (например: 56)", 35, 95),
    "6": ("6. Обхват бедра 1 (6)", "Укажи обхват бедра 1 (над коленом) в см — точка (6) на схеме (например: 42)", 25, 80),
    "7": ("7. Длина шорт (7)", "Укажи длину шорт в см — точка (7) на схеме (например: 45)", 25, 75),
    "8": ("8. Обхват руки (8)", "Укажи обхват руки в см — точка (8) на схеме (например: 32)", 18, 65),
    "9": ("9. Длина рукава (9)", "Укажи длину рукава в см — точка (9) на схеме (например: 35)", 15, 90),
}

CLUB_DISCOUNT_LABELS: Dict[int, str] = {
    0: "Базовый (0%)",
    10: "🏅 Участник клуба (−10%)",
    15: "🏆 Амбассадор / VIP (−15%)",
}

# Активные сессии заполнения анкеты по user_id
KIT_ORDER_STATE: Dict[int, Dict[str, Any]] = {}
KIT_STATE_TTL_SEC = 1800.0  # 30 минут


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


def parse_cm_value(raw_text: str, step_key: str) -> Tuple[Optional[str], Optional[str]]:
    """Парсит число в см и проверяет адекватный диапазон для конкретного замера."""
    meta = MEASUREMENTS.get(step_key)
    if not meta:
        return None, "Неизвестный параметр."
    label, _, min_v, max_v = meta
    cleaned = (raw_text or "").strip().replace(",", ".")
    m = re.search(r"(\d+(?:\.\d+)?)", cleaned)
    if not m:
        return None, f"Напиши просто число в сантиметрах (например: {int((min_v + max_v) / 2)})."
    try:
        val = float(m.group(1))
    except ValueError:
        return None, "Не смог распознать число. Попробуй ещё раз."
    if val < min_v or val > max_v:
        return None, f"Для поля «{label}» ожидается значение от {min_v} до {max_v} см. Проверь цифру и отправь ещё раз."
    val_str = str(int(val)) if val.is_integer() else f"{val:.1f}".rstrip("0").rstrip(".")
    return val_str, None


def get_kit_selection_ui(selected_keys: List[str], discount_pct: int = 0) -> Tuple[str, Dict[str, Any]]:
    subtotal, pct, final_total = calc_kit_totals(selected_keys, discount_pct)
    steps = get_required_steps(selected_keys)

    lines = [
        "👕 <b>Заказ клубной велоформы Abhaz Band</b>\n",
        "Выбери нужные позиции (можно отметить сразу несколько):",
    ]
    if pct > 0:
        lines.append(f"🏅 Твой статус: <b>{html.escape(format_club_level(pct))}</b> — скидка применится автоматически!\n")
    else:
        lines.append("<i>💡 Участникам клуба Abhaz Band действует скидка −10% на всю экипировку.</i>\n")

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
        lines.append(f"📏 Потребуется замеров: <b>{len(steps)}</b>")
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
        rows.append([{"text": "📏 Перейти к замерам →", "callback_data": "kit_go_meas"}])

    rows.append([
        {"text": "👤 В кабинет", "callback_data": "pf_home"},
        {"text": "🏠 Меню", "callback_data": "nav_overview"},
    ])
    return "\n".join(lines), {"inline_keyboard": rows}


def get_measurement_step_ui(state: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    steps: List[str] = state.get("steps") or []
    idx = int(state.get("step_idx") or 0)
    step_key = steps[idx]
    label, hint, _, _ = MEASUREMENTS[step_key]
    total = len(steps)

    text = (
        f"📏 <b>Шаг {idx + 1} из {total} — {html.escape(label)}</b>\n\n"
        f"{html.escape(hint)}\n\n"
        "<i>Ориентируйся на номера точек на схеме выше. Просто отправь число в чат:</i>"
    )
    nav_row: List[Dict[str, Any]] = []
    if idx > 0:
        nav_row.append({"text": "⬅️ Назад", "callback_data": "kit_prev"})
    nav_row.append({"text": "❌ Отмена", "callback_data": "kit_cancel"})
    return text, {"inline_keyboard": [nav_row]}


def format_order_template(
    selected_keys: List[str],
    measurements: Dict[str, str],
    discount_pct: int = 0,
) -> str:
    """Формирует чистую готовую заявку строго по шаблону Кирилла."""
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

    for num in range(1, 10):
        sk = str(num)
        if sk in measurements:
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
        "Если всё верно — нажми <b>«🚀 Отправить заявку»</b>, и она сразу улетит организатору (@Piti4):"
    )
    markup = {
        "inline_keyboard": [
            [{"text": "🚀 Отправить заявку", "callback_data": "kit_submit"}],
            [
                {"text": "✏️ Изменить замеры", "callback_data": "kit_restart_meas"},
                {"text": "👕 Изменить состав", "callback_data": "kit_start"},
            ],
            [{"text": "❌ Отмена", "callback_data": "kit_cancel"}],
        ]
    }
    return text, markup
