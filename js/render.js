// ==================== БРОНИРОВАНИЕ СЛОТА ЧЕРЕЗ БОТА (DEEP LINK) ====================
function bookSlotViaBot(slotId) {
  const safeId = encodeURIComponent(String(slotId || '').trim());
  const botUrl = `https://t.me/AbhazBand_bot?start=book_${safeId}`;
  const tg = window.Telegram && window.Telegram.WebApp;
  if (tg && tg.HapticFeedback) {
    try { tg.HapticFeedback.impactOccurred('medium'); } catch (e) {}
  }
  if (tg && typeof tg.openTelegramLink === 'function') {
    tg.openTelegramLink(botUrl);
    if (typeof tg.close === 'function') {
      setTimeout(() => tg.close(), 150);
    }
    return;
  }
  window.open(botUrl, '_blank');
}

// ==================== РЕНДЕР КЭМПОВ ====================
function renderCamps() {
  const container = document.getElementById('camps-list');
  if (!container) return;
  
  let html = camps.map(camp => `
    <div class="card" id="${camp.id}">
      <img src="${camp.image}" alt="${camp.title}">
      <div class="card-body">
        <span class="badge">${camp.dates}</span>
        <h3 class="card-title">${camp.title}</h3>
        <div class="meta-line">📍 ${camp.location}</div>
        ${camp.specs ? `<div class="meta-line">🚴 ${camp.specs}</div>` : ''}
        <div class="meta-line" style="color:#4cd964; font-weight:bold; margin-top:6px;">💰 ${camp.price}</div>
        <p style="font-size:13px; color:var(--hint-color); margin: 8px 0;">${camp.description}</p>
        <button class="btn" onclick="openCampModal('${camp.id}')">Подробнее</button>
      </div>
    </div>
  `).join('');

  html += `
    <!-- Контейнер всплывающего окна для кэмпов (Bottom Sheet) -->
    <div id="camp-sheet-overlay" class="bottom-sheet-overlay" onclick="closeCampModal(event)">
      <div class="bottom-sheet-modal" id="camp-sheet-modal" onclick="event.stopPropagation()"></div>
    </div>
  `;

  container.innerHTML = html;
}

// Открытие всплывающего окна с подробностями кэмпа
function openCampModal(campId) {
  const camp = camps.find(c => c.id === campId);
  if (!camp) return;

  const modal = document.getElementById('camp-sheet-modal');
  const overlay = document.getElementById('camp-sheet-overlay');
  if (!modal || !overlay) return;

  if (window.Telegram?.WebApp?.HapticFeedback) {
    window.Telegram.WebApp.HapticFeedback.impactOccurred('light');
  }

  // Нативная системная кнопка «Назад» в шапке Telegram
  if (window.Telegram?.WebApp?.BackButton) {
    window.Telegram.WebApp.BackButton.show();
    window.Telegram.WebApp.BackButton.onClick(closeCampModal);
  }

  // Генерация блока "Что включено", если он есть
  let includedHtml = '';
  if (camp.included && camp.included.length > 0) {
    includedHtml = `
      <div class="sheet-section-title" style="margin-top: 20px;">🎒 В стоимость входит:</div>
      <div style="margin-bottom: 24px;">
        ${camp.included.map(inc => `
          <div style="display: flex; align-items: flex-start; gap: 8px; margin-bottom: 8px; font-size: 13px; color: #cbd5e1; line-height: 1.4;">
            <span style="color: #38bdf8; font-weight: bold; flex-shrink: 0;">👉</span>
            <span>${inc}</span>
          </div>
        `).join('')}
      </div>
    `;
  }

  // Генерация блока метрик (с добавлением км и набора, если они есть)
  const metricsHtml = `
    <div class="sheet-metrics-grid" style="margin-bottom:16px;">
      <div class="sheet-metric-box">
        <span class="sheet-metric-label">💰 Стоимость участия</span>
        <span class="sheet-metric-val" style="color:#4cd964; font-size:12px;">${camp.price}</span>
      </div>
      ${camp.specs ? `
      <div class="sheet-metric-box">
        <span class="sheet-metric-label">🚴 Формат</span>
        <span class="sheet-metric-val">${camp.specs}</span>
      </div>
      ` : ''}
      ${camp.totalKm ? `
      <div class="sheet-metric-box">
        <span class="sheet-metric-label">🛣️ Общий пробег</span>
        <span class="sheet-metric-val">${camp.totalKm}</span>
      </div>
      ` : ''}
      ${camp.totalGain ? `
      <div class="sheet-metric-box">
        <span class="sheet-metric-label">⛰️ Общий набор</span>
        <span class="sheet-metric-val">${camp.totalGain}</span>
      </div>
      ` : ''}
    </div>
  `;

  modal.innerHTML = `
    <div class="bottom-sheet-handle"></div>
    
    <!-- Навигация -->
    <div class="sheet-top-nav">
      <button class="sheet-back-btn" onclick="closeCampModal()">
        <span>‹</span> Вернуться в расписание
      </button>
      <button class="sheet-close-btn" onclick="closeCampModal()" title="Закрыть">✕</button>
    </div>

    <!-- Обложка кэмпа (поддержка отдельной картинки imageSheet) -->
    <img src="${camp.imageSheet || camp.image}" alt="${camp.title}" style="width:100%; height:200px; object-fit:cover; border-radius:12px; margin-bottom:12px;">

    <!-- Бейдж и Даты -->
    <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 6px;">
      <span class="sheet-badge" style="background: rgba(56, 189, 248, 0.15); color: #38bdf8; border: 1px solid #38bdf8;">
        📅 ${camp.dates}
      </span>
    </div>

    <!-- Заголовок и локация -->
    <h3 class="sheet-title" style="margin-bottom:4px;">${camp.title}</h3>
    <div class="sheet-subtitle" style="margin-bottom:12px;">📍 ${camp.location}</div>

    ${metricsHtml}

    <!-- Описание кэмпа -->
    <div class="sheet-section-title">ℹ️ О кэмпе</div>
    <div style="font-size:13px; color:#cbd5e1; line-height:1.5; margin-bottom:24px;">
      ${camp.fullDesc || camp.description}
    </div>

    ${includedHtml}

  <!-- Кнопки действий -->
    <div style="display: flex; gap: 8px; position: sticky; bottom: 0; background: #0f172a; padding: 14px 12px 20px 12px; margin-top: 0; border-top: 1px solid rgba(56, 189, 248, 0.15); box-shadow: 0 -8px 16px rgba(15, 23, 42, 0.9); z-index: 10;">
      <button onclick="bookSlotViaBot('${camp.id}')" 
         class="btn" 
         style="flex: 2; padding: 12px 0; font-size: 13px; text-align: center;">
        ${camp.buttonText || '⛺ Занять слот в кэмп'}
      </button>
      <button onclick="shareCamp('${camp.title.replace(/'/g, "\\'")}', '${camp.dates.replace(/'/g, "\\'")}', '${camp.location.replace(/'/g, "\\'")}', '${camp.price.split('(')[0].trim().replace(/'/g, "\\'")}', '${camp.id}')" 
              class="btn btn-secondary" 
              style="flex: 1; padding: 12px 0; font-size: 13px; display: flex; align-items: center; justify-content: center; gap: 4px;">
        <span>✈️</span> Поделиться
      </button>
    </div>
   `;

  overlay.classList.add('active');
  document.body.style.overflow = 'hidden';
}

// Закрытие окна по клику на фон или кнопкам возврата
function closeCampModal(event) {
  if (event && event.target && event.target.closest('#camp-sheet-modal') && !event.target.closest('.sheet-back-btn') && !event.target.closest('.sheet-close-btn')) {
    return;
  }
  const overlay = document.getElementById('camp-sheet-overlay');
  if (overlay) {
    overlay.classList.remove('active');
    document.body.style.overflow = '';
  }

  if (window.Telegram?.WebApp?.BackButton) {
    window.Telegram.WebApp.BackButton.hide();
    window.Telegram.WebApp.BackButton.offClick(closeCampModal);
  }
}

// ==================== ИНТЕРАКТИВНЫЙ КАЛЕНДАРЬ ЗАЕЗДОВ ====================
const CALENDAR_MONTH_NAMES = [
  "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
  "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"
];

function renderRides() {
  const container = document.getElementById('rides-list');
  if (!container) return;

  const now = new Date();
  const todayYear = now.getFullYear();
  const todayMonth = now.getMonth();
  const todayDay = now.getDate();
  const todayKey = `${todayYear}-${String(todayMonth + 1).padStart(2, '0')}-${String(todayDay).padStart(2, '0')}`;

  // Не даём календарю открываться на прошедших месяцах
  if (calendarCurrentYear < todayYear || (calendarCurrentYear === todayYear && calendarCurrentMonth < todayMonth)) {
    calendarCurrentYear = todayYear;
    calendarCurrentMonth = todayMonth;
  }

  const year = calendarCurrentYear;
  const month = calendarCurrentMonth;
  const isAtMinMonth = (year === todayYear && month === todayMonth);

  // Расчет дней в месяце и первого дня недели (Пн = 0, Вс = 6)
  const daysInMonth = new Date(year, month + 1, 0).getDate();
  const firstDayWeekIndex = (new Date(year, month, 1).getDay() + 6) % 7;

  let daysHtml = '';

  // Пустые ячейки до 1-го числа
  for (let i = 0; i < firstDayWeekIndex; i++) {
    daysHtml += `<div class="calendar-day-cell empty"></div>`;
  }

  // Генерация ячеек дней
  for (let day = 1; day <= daysInMonth; day++) {
    const monthStr = String(month + 1).padStart(2, '0');
    const dayStr = String(day).padStart(2, '0');
    const dateKey = `${year}-${monthStr}-${dayStr}`;
    const isPast = dateKey < todayKey;
    const isToday = dateKey === todayKey;

    const EVENT_PRIORITY = { festival: 1, weekend: 2, social: 3, camp: 4 };
    // Автоматически скрываем прошедшие события (dateKey < todayKey)
    const dayRides = isPast
      ? []
      : rides
          .filter(r => r.dates && r.dates.includes(dateKey))
          .sort((a, b) => (EVENT_PRIORITY[a.type] || 99) - (EVENT_PRIORITY[b.type] || 99));
    const ride = dayRides[0];

    const todayInlineStyle = isToday
      ? 'border: 2px solid #ffffff; box-shadow: 0 0 10px rgba(56, 189, 248, 0.55); background: rgba(56, 189, 248, 0.18); color: #ffffff; font-weight: 800; position: relative;'
      : (isPast ? 'opacity: 0.4;' : '');

    if (ride) {
      const classMap = {
        festival: 'event-festival',
        weekend: 'event-weekend',
        social: 'event-social',
        camp: 'event-camp'
      };
      const eventClass = classMap[ride.type] || 'event-social';
      const hasCampOverlap = ride.type !== 'camp' && dayRides.some(r => r.type === 'camp');
      const overlapClass = hasCampOverlap ? ' has-camp-overlap' : '';
      const dotsHtml = dayRides.length > 1
        ? `<div class="calendar-day-dots">${dayRides.slice(0, 2).map(r => `<div class="calendar-day-dot dot-${r.type || 'social'}"></div>`).join('')}</div>`
        : `<div class="calendar-day-dot"></div>`;
      daysHtml += `
        <div class="calendar-day-cell ${eventClass}${overlapClass}" style="${todayInlineStyle}" onclick="openRideModal('${ride.id}')">
          <span>${day}</span>
          ${dotsHtml}
        </div>
      `;
    } else {
      daysHtml += `
        <div class="calendar-day-cell" style="${todayInlineStyle}">
          <span>${day}</span>
          ${isToday ? '<div style="width:4px;height:4px;border-radius:50%;background:#ffffff;margin-top:2px;"></div>' : ''}
        </div>
      `;
    }
  }

  container.innerHTML = `
    <!-- Инфо-плашка параметров -->
    <div style="background: linear-gradient(135deg, #1e293b 0%, #0f172a 100%); border: 1px solid #334155; border-radius: 12px; padding: 10px 12px; margin-bottom: 14px; display: flex; justify-content: space-around; text-align: center; font-size: 11px; color: #94a3b8; font-weight: 600;">
      <div>⚡ Темп: <span style="color:#fff;">27–30 км/ч</span></div>
      <div>🚗 <span style="color:#fff;">Техничка & багаж</span></div>
      <div>☕ <span style="color:#fff;">Кофе & фотосет</span></div>
    </div>

    <!-- Основной блок календаря -->
    <div class="calendar-card">
      <div class="calendar-nav-header">
        <button class="calendar-nav-btn" onclick="changeCalendarMonth(-1)" ${isAtMinMonth ? 'disabled style="opacity:0.35;cursor:default;"' : ''}>‹</button>
        <div class="calendar-month-title">${CALENDAR_MONTH_NAMES[month].toUpperCase()} ${year}</div>
        <button class="calendar-nav-btn" onclick="changeCalendarMonth(1)">›</button>
      </div>

      <!-- Дни недели -->
      <div class="calendar-weekdays-grid">
        <div class="calendar-weekday-item">ПН</div>
        <div class="calendar-weekday-item">ВТ</div>
        <div class="calendar-weekday-item">СР</div>
        <div class="calendar-weekday-item">ЧТ</div>
        <div class="calendar-weekday-item">ПТ</div>
        <div class="calendar-weekday-item" style="color: #38bdf8;">СБ</div>
        <div class="calendar-weekday-item" style="color: #ef4444;">ВС</div>
      </div>

      <!-- Сетка чисел -->
      <div class="calendar-days-grid">
        ${daysHtml}
      </div>

      <!-- Легенда -->
      <div class="calendar-legend-box">
        <div class="legend-item">
          <span class="legend-color-dot" style="background: #ffffff; border: 1px solid #38bdf8; box-shadow: 0 0 6px rgba(56, 189, 248, 0.8);"></span>
          <span>Сегодня (${todayDay} ${CALENDAR_MONTH_NAMES[todayMonth].slice(0, 3).toLowerCase()})</span>
        </div>
        <div class="legend-item">
          <span class="legend-color-dot" style="background: #10b981; box-shadow: 0 0 6px rgba(16, 185, 129, 0.8);"></span>
          <span>Фестивали</span>
        </div>
        <div class="legend-item">
          <span class="legend-color-dot" style="background: #ef4444; box-shadow: 0 0 6px rgba(239, 68, 68, 0.8);"></span>
          <span>Weekend / Dour Tour</span>
        </div>
        <div class="legend-item">
          <span class="legend-color-dot" style="background: #38bdf8; box-shadow: 0 0 6px rgba(56, 189, 248, 0.8);"></span>
          <span>Social Ride</span>
        </div>
        <div class="legend-item">
          <span class="legend-color-dot" style="background: #f59e0b; box-shadow: 0 0 6px rgba(245, 158, 11, 0.8);"></span>
          <span>Кемпы</span>
        </div>
      </div>
    </div>

    <!-- Карточка Band Pass для Сочи и Адлера -->
    <div style="background: linear-gradient(135deg, #1e293b 0%, #0f172a 100%); border: 1px solid #334155; border-radius: 14px; padding: 14px; margin-top: 14px; display: flex; justify-content: space-between; align-items: center; gap: 10px;">
      <div>
        <div style="display: flex; align-items: center; gap: 6px; margin-bottom: 3px;">
          <span style="font-size: 14px;">🎟️</span>
          <strong style="font-size: 12px; color: #fff; text-transform: uppercase; letter-spacing: 0.5px;">BAND PASS ДЛЯ СОЧИ И АДЛЕРА</strong>
        </div>
        <div style="font-size: 11px; color: #94a3b8; line-height: 1.3;">
          Абонементы на 2 Social Rides или 2 Weekends • 1 перенос при непогоде
        </div>
      </div>
      <a href="https://t.me/Piti4?text=${encodeURIComponent('Привет! Расскажи подробнее про условия и абонемент BAND PASS для Сочи/Адлера')}" target="_blank" class="btn" style="width: auto; padding: 8px 12px; font-size: 11px; font-weight: bold; white-space: nowrap; flex-shrink: 0; background: #ef4444; color: #fff; text-decoration: none;">
        Связь: @Piti4
      </a>
    </div>
  `;

  ensureRideSheetOverlay();
}

function ensureRideSheetOverlay() {
  let overlay = document.getElementById('ride-sheet-overlay');
  if (!overlay) {
    overlay = document.createElement('div');
    overlay.id = 'ride-sheet-overlay';
    overlay.className = 'bottom-sheet-overlay';
    overlay.setAttribute('onclick', 'closeRideModal(event)');
    overlay.innerHTML = '<div class="bottom-sheet-modal" id="ride-sheet-modal" onclick="event.stopPropagation()"></div>';
    document.body.appendChild(overlay);
  } else if (overlay.parentElement !== document.body) {
    document.body.appendChild(overlay);
  }
  const modal = document.getElementById('ride-sheet-modal');
  return { overlay, modal };
}

// Переключение месяца календаря
function changeCalendarMonth(delta) {
  const now = new Date();
  const minYear = now.getFullYear();
  const minMonth = now.getMonth();

  let nextMonth = calendarCurrentMonth + delta;
  let nextYear = calendarCurrentYear;
  if (nextMonth < 0) {
    nextMonth = 11;
    nextYear--;
  } else if (nextMonth > 11) {
    nextMonth = 0;
    nextYear++;
  }

  if (nextYear < minYear || (nextYear === minYear && nextMonth < minMonth)) {
    return;
  }

  calendarCurrentMonth = nextMonth;
  calendarCurrentYear = nextYear;
  if (window.Telegram?.WebApp?.HapticFeedback) {
    window.Telegram.WebApp.HapticFeedback.selectionChanged();
  }
  renderRides();
}

// Состояние выбора группы при записи в 1 клик
window.__rideRegSelectedGroup = window.__rideRegSelectedGroup || {};
window.__openRideModalId = null;

function _extractGroupFromSlotRecord(slot) {
  if (!slot) return '';
  const direct = String(slot.group || '').toLowerCase();
  if (direct === 'shosse' || direct === 'gravel') return direct;
  const note = String(slot.tariff_note || '').toLowerCase();
  if (note.includes('шоссе') || note.includes('shosse')) return 'shosse';
  if (note.includes('гравел') || note.includes('gravel')) return 'gravel';
  return '';
}

function _formatGroupLabelRu(groupCode) {
  if (groupCode === 'shosse') return 'Шоссе';
  if (groupCode === 'gravel') return 'Гравел';
  return '';
}

function getUserSlotStatusById(slotId) {
  if (!slotId) return null;
  const confirmed = (typeof userConfirmedSlots !== 'undefined' && Array.isArray(userConfirmedSlots))
    ? userConfirmedSlots.find(s => s.slot_id === slotId)
    : null;
  if (confirmed) return Object.assign({ status: 'confirmed' }, confirmed);

  const pending = (typeof userPendingSlots !== 'undefined' && Array.isArray(userPendingSlots))
    ? userPendingSlots.find(s => s.slot_id === slotId)
    : null;
  if (pending) return Object.assign({ status: 'pending' }, pending);

  return null;
}

function selectRideRegGroup(rideId, groupCode) {
  window.__rideRegSelectedGroup[rideId] = groupCode;
  if (window.Telegram?.WebApp?.HapticFeedback) {
    try { window.Telegram.WebApp.HapticFeedback.selectionChanged(); } catch (e) {}
  }
  refreshOpenRideModalRegistration();
}

function openSlotInCabinetFromModal(slotId) {
  closeRideModal();
  if (typeof _activateTabByKey === 'function') {
    _activateTabByKey('my-camp');
  } else if (typeof switchTab === 'function') {
    switchTab('my-camp-tab', null);
  }
  const campBtn = document.getElementById('cab-btn-camp');
  if (typeof switchCabinetSubTab === 'function') {
    switchCabinetSubTab('cab-camp', campBtn || null);
  }
  if (typeof selectActiveUserSlot === 'function') {
    selectActiveUserSlot(slotId);
  }
}

function buildRideRegistrationHtml(ride) {
  const safeTitle = ride.title.replace(/'/g, "\\'");
  const safeDate = ride.dateDisplay.replace(/'/g, "\\'");

  if (!ride.oneClickRegister) {
    return `
      <div style="display: flex; gap: 8px;">
        <button onclick="bookSlotViaBot('${ride.id}')" 
           class="btn" 
           style="flex: 2; padding: 12px 0; font-size: 13px; text-align: center;">
          🚴 Занять слот на этот выезд
        </button>
        <button onclick="shareRide('${safeTitle}', '${safeDate}', '${ride.id}')" 
                class="btn btn-secondary" 
                style="flex: 1; padding: 12px 0; font-size: 13px; display: flex; align-items: center; justify-content: center; gap: 4px;">
          <span>🔗</span> Поделиться
        </button>
      </div>
    `;
  }

  const slotRec = getUserSlotStatusById(ride.id);
  const status = slotRec ? String(slotRec.status || '').toLowerCase() : '';
  const grpCode = _extractGroupFromSlotRecord(slotRec);
  const grpLabel = _formatGroupLabelRu(grpCode);
  const selectedGroup = window.__rideRegSelectedGroup[ride.id] || grpCode || 'shosse';
  window.__rideRegSelectedGroup[ride.id] = selectedGroup;

  let statusBlockHtml = '';
  if (status === 'confirmed' || status === 'active') {
    statusBlockHtml = `
      <div class="ride-status-banner status-confirmed">
        <div style="font-weight: 800; margin-bottom: 4px;">✅ Слот активен</div>
        <div style="font-size: 12px; color: #d1fae5;">
          ${grpLabel ? `Выбранная группа: <b>${grpLabel}</b>. ` : ''}Точка базы в Гагре, GPX-треки и чек-лист подготовки открыты в твоём личном кабинете.
        </div>
      </div>
      <div style="display: flex; gap: 8px;">
        <button onclick="openSlotInCabinetFromModal('${ride.id}')" class="btn" style="flex: 2; padding: 12px 0; font-size: 13px; background: #10b981; color: #052e16; font-weight: 800;">
          🏕 Открыть в личном кабинете
        </button>
        <button onclick="shareRide('${safeTitle}', '${safeDate}', '${ride.id}')" class="btn btn-secondary" style="flex: 1; padding: 12px 0; font-size: 13px; display: flex; align-items: center; justify-content: center; gap: 4px;">
          <span>🔗</span> Поделиться
        </button>
      </div>
    `;
  } else if (status === 'pending') {
    statusBlockHtml = `
      <div class="ride-status-banner status-pending">
        <div style="font-weight: 800; margin-bottom: 4px;">⏳ Заявка отправлена, ждём подтверждения</div>
        <div style="font-size: 12px; color: #fef3c7;">
          ${grpLabel ? `Выбранная группа: <b>${grpLabel}</b>. ` : ''}Как только организатор активирует слот, помощник Abhaz Band пришлёт уведомление, а точка базы и чек-лист откроются в личном кабинете.
        </div>
      </div>
      <div style="display: flex; gap: 8px;">
        <a href="https://t.me/Piti4?text=${encodeURIComponent(`Привет! Оставил(а) заявку на ${ride.title} (${grpLabel || 'группа выбрана'})`)}" target="_blank" class="btn" style="flex: 2; padding: 12px 0; font-size: 13px; text-align: center; text-decoration: none;">
          💬 Написать @Piti4
        </a>
        <button onclick="shareRide('${safeTitle}', '${safeDate}', '${ride.id}')" class="btn btn-secondary" style="flex: 1; padding: 12px 0; font-size: 13px; display: flex; align-items: center; justify-content: center; gap: 4px;">
          <span>🔗</span> Поделиться
        </button>
      </div>
    `;
  } else {
    statusBlockHtml = `
      <div class="ride-reg-box">
        <div style="font-size: 12px; font-weight: 700; color: #f8fafc;">Выбери свою группу:</div>
        <div class="ride-group-picker">
          <button type="button" class="ride-group-btn ${selectedGroup === 'shosse' ? 'active' : ''}" onclick="selectRideRegGroup('${ride.id}', 'shosse')">
            🛣️ Шоссе
          </button>
          <button type="button" class="ride-group-btn ${selectedGroup === 'gravel' ? 'active' : ''}" onclick="selectRideRegGroup('${ride.id}', 'gravel')">
            🪨 Гравел
          </button>
        </div>
        <div id="ride-reg-feedback-${ride.id}" style="font-size: 12px; color: #f87171; margin-bottom: 6px; display: none;"></div>
        <div style="display: flex; gap: 8px;">
          <button id="ride-reg-submit-${ride.id}" onclick="submitOneClickRideRegistration('${ride.id}')" class="btn" style="flex: 2; padding: 12px 0; font-size: 13px; background: #ef4444; color: #fff; font-weight: 800;">
            ⚡ Записаться в 1 клик
          </button>
          <button onclick="shareRide('${safeTitle}', '${safeDate}', '${ride.id}')" class="btn btn-secondary" style="flex: 1; padding: 12px 0; font-size: 13px; display: flex; align-items: center; justify-content: center; gap: 4px;">
            <span>🔗</span> Поделиться
          </button>
        </div>
      </div>
    `;
  }

  return statusBlockHtml;
}

function refreshOpenRideModalRegistration() {
  const openId = window.__openRideModalId;
  if (!openId) return;
  const ride = rides.find(r => r.id === openId);
  if (!ride) return;
  const slotContainer = document.getElementById('ride-modal-reg-slot');
  if (slotContainer) {
    slotContainer.innerHTML = buildRideRegistrationHtml(ride);
  }
  const tracksContainer = document.getElementById('ride-modal-tracks-slot');
  if (tracksContainer && typeof buildRideDaysTracksHtml === 'function') {
    tracksContainer.innerHTML = buildRideDaysTracksHtml(ride);
  }
}

async function submitOneClickRideRegistration(rideId) {
  const ride = rides.find(r => r.id === rideId);
  if (!ride) return;
  const group = window.__rideRegSelectedGroup[rideId] || 'shosse';
  const btn = document.getElementById(`ride-reg-submit-${rideId}`);
  const feedback = document.getElementById(`ride-reg-feedback-${rideId}`);

  if (btn) {
    btn.disabled = true;
    btn.innerText = '⏳ Отправляем заявку...';
  }
  if (feedback) {
    feedback.style.display = 'none';
    feedback.innerText = '';
  }

  if (typeof registerRideOneClickWebApp === 'function') {
    const res = await registerRideOneClickWebApp({ rideId, group });
    if (res && res.ok) {
      const slotObj = res.slot || {
        slot_id: ride.id,
        slot_type: ride.type || 'weekend',
        slot_title: ride.title,
        status: res.status || 'pending',
        group,
        tariff_note: `Группа: ${_formatGroupLabelRu(group)}`
      };
      if (slotObj.status === 'confirmed' || slotObj.status === 'active') {
        userConfirmedSlots = [slotObj, ...userConfirmedSlots.filter(s => s.slot_id !== ride.id)];
        userPendingSlots = userPendingSlots.filter(s => s.slot_id !== ride.id);
      } else {
        userPendingSlots = [slotObj, ...userPendingSlots.filter(s => s.slot_id !== ride.id)];
      }
      if (window.Telegram?.WebApp?.HapticFeedback) {
        try { window.Telegram.WebApp.HapticFeedback.notificationOccurred('success'); } catch (e) {}
      }
      refreshOpenRideModalRegistration();
      if (typeof renderPendingSlotsInLockedCard === 'function') renderPendingSlotsInLockedCard();
      if (typeof checkCampAccessOnLoad === 'function') {
        checkCampAccessOnLoad();
      }
      return;
    }

    if (res && res.fallbackToBot) {
      bookSlotViaBot(`${ride.id}__${group}`);
      if (btn) {
        btn.disabled = false;
        btn.innerText = '⚡ Записаться в 1 клик';
      }
      return;
    }

    if (feedback) {
      feedback.innerText = (res && res.error) || 'Не удалось отправить заявку. Попробуй ещё раз.';
      feedback.style.display = 'block';
    }
    if (btn) {
      btn.disabled = false;
      btn.innerText = '⚡ Записаться в 1 клик';
    }
    return;
  }

  bookSlotViaBot(`${ride.id}__${group}`);
}

function getRideCoverSrc(ride) {
  if (!ride) return '';
  if (ride.coverImage) return ride.coverImage;
  if (ride.type === 'weekend') return 'img/weekend_cover.jpg';
  if (ride.type === 'social') return 'img/social_ride_cover.jpg';
  return '';
}

function buildRideDaysTracksHtml(ride) {
  if (!ride || !Array.isArray(ride.daysTracks) || ride.daysTracks.length === 0) return '';
  const slotRec = getUserSlotStatusById(ride.id);
  const st = slotRec ? String(slotRec.status || '').toLowerCase() : '';
  const isSlotActive = (st === 'confirmed' || st === 'active');
  const gpxBtnText = isSlotActive ? '🗺 Открыть GPX' : '🔒 Получить GPX';
  const gpxBtnCls = isSlotActive ? 'ride-gpx-btn unlocked' : 'ride-gpx-btn';

  return `
    <div class="sheet-section-title">🗺️ Маршруты и GPX-треки</div>
    <div style="margin-bottom: 14px; display: flex; flex-direction: column; gap: 8px;">
      ${ride.daysTracks.map(d => {
        const shMeta = TRACKS_REGISTRY[d.shosse];
        const grMeta = TRACKS_REGISTRY[d.gravel];
        return `
          <div style="background: #0f172a; border: 1px solid #334155; border-radius: 10px; padding: 9px 11px;">
            <div style="font-size: 12px; font-weight: 700; color: #f8fafc; margin-bottom: 6px;">${d.dayLabel}</div>
            <div class="ride-track-row">
              <span style="font-size: 11px; color: #cbd5e1;">🛣️ <span style="color:#38bdf8; font-weight:600;">${shMeta ? shMeta.label : d.shosse}</span></span>
              <button type="button" class="${gpxBtnCls}" onclick="handleRideGpxFunnelClick('${ride.id}', 'shosse')">${gpxBtnText}</button>
            </div>
            <div class="ride-track-row">
              <span style="font-size: 11px; color: #cbd5e1;">🪨 <span style="color:#f59e0b; font-weight:600;">${grMeta ? grMeta.label : d.gravel}</span></span>
              <button type="button" class="${gpxBtnCls}" onclick="handleRideGpxFunnelClick('${ride.id}', 'gravel')">${gpxBtnText}</button>
            </div>
          </div>
        `;
      }).join('')}
    </div>
  `;
}

function handleRideGpxFunnelClick(rideId, groupCode) {
  const slotRec = getUserSlotStatusById(rideId);
  const st = slotRec ? String(slotRec.status || '').toLowerCase() : '';
  const isSlotActive = (st === 'confirmed' || st === 'active');

  if (window.Telegram?.WebApp?.HapticFeedback) {
    try { window.Telegram.WebApp.HapticFeedback.impactOccurred('light'); } catch (e) {}
  }

  if (isSlotActive) {
    openSlotInCabinetFromModal(rideId);
    return;
  }

  if (groupCode === 'shosse' || groupCode === 'gravel') {
    window.__rideRegSelectedGroup[rideId] = groupCode;
    refreshOpenRideModalRegistration();
  }

  const hintBox = document.getElementById('ride-gpx-funnel-hint');
  if (hintBox) {
    hintBox.style.display = 'block';
    hintBox.innerText = '🔒 GPX-треки откроются в личном кабинете после активации слота.';
  }

  const regSlot = document.getElementById('ride-modal-reg-slot');
  if (regSlot && typeof regSlot.scrollIntoView === 'function') {
    regSlot.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }
}

// Открытие всплывающего окна с условиями заезда
function openRideModal(rideIdOrObj, options) {
  const silent = Boolean(options && options.silent);
  const resolvedId = (rideIdOrObj && typeof rideIdOrObj === 'object')
    ? String(rideIdOrObj.id || '').trim()
    : String(rideIdOrObj || '').trim();
  const ride = (rideIdOrObj && typeof rideIdOrObj === 'object' && rideIdOrObj.title)
    ? (rides.find(r => r.id === resolvedId) || rideIdOrObj)
    : rides.find(r => r.id === resolvedId);
  if (!ride) return;

  const { overlay, modal } = ensureRideSheetOverlay();
  if (!modal || !overlay) return;

  const prevScrollTop = (silent && overlay.classList.contains('active')) ? modal.scrollTop : 0;
  window.__openRideModalId = ride.id;

  if (!silent && window.Telegram?.WebApp?.HapticFeedback) {
    window.Telegram.WebApp.HapticFeedback.impactOccurred('light');
  }

  // Нативная системная кнопка «Назад» в шапке Telegram
  if (window.Telegram?.WebApp?.BackButton) {
    window.Telegram.WebApp.BackButton.show();
    if (typeof window.Telegram.WebApp.BackButton.offClick === 'function') {
      window.Telegram.WebApp.BackButton.offClick(closeRideModal);
    }
    window.Telegram.WebApp.BackButton.onClick(closeRideModal);
  }

  const coverSrc = getRideCoverSrc(ride);
  const coverHtml = coverSrc ? `
    <div class="sheet-cover-wrap">
      <img src="${coverSrc}" alt="${String(ride.title || '').replace(/"/g, '&quot;')}" class="sheet-cover-img" onerror="var w=this.closest('.sheet-cover-wrap');if(w)w.style.display='none';" />
    </div>
  ` : '';

  const priceHtml = ride.price ? `
    <div class="ride-price-banner">
      <div>
        <div class="ride-price-label">💰 Условия участия</div>
        <div style="font-size: 11px; color: #94a3b8; margin-top: 2px;">Формат «Один день — две истории» (Шоссе / Гравел)</div>
      </div>
      <div class="ride-price-val">${ride.price}</div>
    </div>
  ` : '';

  const daysTracksHtml = buildRideDaysTracksHtml(ride);

  const cabinetNoteHtml = ride.cabinetNote ? `
    <div class="ride-cabinet-note">
      🔒 <b>Личный кабинет участника:</b> ${ride.cabinetNote}
    </div>
  ` : '';

  const stats = ride.stats || {};
  const timingList = Array.isArray(ride.timing) ? ride.timing : [];
  const includedList = Array.isArray(ride.included) ? ride.included : [];

  modal.innerHTML = `
    <div class="bottom-sheet-handle"></div>
    
    <!-- Навигация: Кнопка «‹ В календарь» и Крестик -->
    <div class="sheet-top-nav">
      <button class="sheet-back-btn" onclick="closeRideModal()">
        <span>‹</span> Вернуться в календарь
      </button>
      <button class="sheet-close-btn" onclick="closeRideModal()" title="Закрыть">✕</button>
    </div>

    ${coverHtml}

    <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 6px;">
      <span class="sheet-badge" style="background: ${ride.badgeColor || '#38bdf8'}22; color: ${ride.badgeColor || '#38bdf8'}; border: 1px solid ${ride.badgeColor || '#38bdf8'};">
        ${ride.typeLabel || 'ЗАЕЗД'} • ${ride.durationLabel || ''}
      </span>
      <span style="font-size: 11px; color: #94a3b8; font-weight: bold;">📅 ${ride.dateDisplay || ''}</span>
    </div>

    <h3 class="sheet-title">${ride.title || ''}</h3>
    <div class="sheet-subtitle">${ride.subtitle || ''}</div>

    ${priceHtml}

    <!-- Метрики заезда -->
    <div class="sheet-metrics-grid">
      <div class="sheet-metric-box">
        <span class="sheet-metric-label">🛣️ Дистанция</span>
        <span class="sheet-metric-val">${stats.distance || '—'}</span>
      </div>
      <div class="sheet-metric-box">
        <span class="sheet-metric-label">⛰️ Набор высоты</span>
        <span class="sheet-metric-val">${stats.elevation || '—'}</span>
      </div>
      <div class="sheet-metric-box">
        <span class="sheet-metric-label">⚡ Темп / группы</span>
        <span class="sheet-metric-val">${stats.pace || '—'}</span>
      </div>
      <div class="sheet-metric-box">
        <span class="sheet-metric-label">🛤️ Покрытие</span>
        <span class="sheet-metric-val">${stats.surface || '—'}</span>
      </div>
    </div>

    <!-- Тайминг дня и логистика -->
    <div class="sheet-section-title">⏰ Программа и тайминги</div>
    <div style="margin-bottom: 14px;">
      ${timingList.map(item => `
        <div class="sheet-timing-item">
          <span class="sheet-time-tag">${item.time}</span>
          <span class="sheet-timing-desc">${item.text}</span>
        </div>
      `).join('')}
    </div>

    <div id="ride-modal-tracks-slot">${daysTracksHtml}</div>

    <!-- Что входит в слот -->
    <div class="sheet-section-title">🎒 Включено в стоимость</div>
    <div style="margin-bottom: 14px;">
      ${includedList.map(inc => `
        <div class="sheet-included-item">
          <span class="sheet-included-icon">✓</span>
          <span>${inc}</span>
        </div>
      `).join('')}
    </div>

    ${cabinetNoteHtml}

    <div id="ride-gpx-funnel-hint" class="ride-gpx-hint" style="display: none;"></div>

    <!-- Запись / Статус слота и Шеринг -->
    <div id="ride-modal-reg-slot">
      ${buildRideRegistrationHtml(ride)}
    </div>
  `;

  overlay.classList.add('active');
  document.body.style.overflow = 'hidden';
  if (prevScrollTop > 0) {
    modal.scrollTop = prevScrollTop;
  }
}

// Закрытие окна по клику на фон или кнопкам возврата
function closeRideModal(event) {
  if (event && event.target && event.target.closest('#ride-sheet-modal') && !event.target.closest('.sheet-back-btn') && !event.target.closest('.sheet-close-btn')) {
    return;
  }
  window.__openRideModalId = null;
  const overlay = document.getElementById('ride-sheet-overlay');
  if (overlay) {
    overlay.classList.remove('active');
    document.body.style.overflow = '';
  }

  // Прячем системную стрелку Telegram и отвязываем слушатель
  if (window.Telegram?.WebApp?.BackButton) {
    window.Telegram.WebApp.BackButton.hide();
    window.Telegram.WebApp.BackButton.offClick(closeRideModal);
  }
}

// ==================== РЕНДЕР МЕДИА КАНАЛОВ ====================
function renderMedia() {
  const container = document.getElementById('media-list');
  if (!container) return;
  container.innerHTML = mediaChannels.map(item => `
    <div class="card" style="margin-bottom: 14px;">
      <img src="${item.image}" alt="${item.name}">
      <div class="card-body">
        <span class="badge" style="background: #38bdf8; color: #0f172a;">${item.tag}</span>
        <h3 class="card-title">${item.name}</h3>
        <p style="font-size: 13px; color: var(--hint-color); margin: 0 0 12px 0;">${item.desc}</p>
        <a href="${item.link}" target="_blank" class="btn">За красотой 🚀</a>
      </div>
    </div>
  `).join('');
}

// ==================== РЕНДЕР КАТАЛОГА ВЕЛОУЮТ ====================
function renderVelouyutUI() {
  const container = document.getElementById('velouyut-products-list');
  if (!container) return;

  container.innerHTML = VELOUYUT_PRODUCTS_DATA.map(item => `
    <div class="card" style="margin-bottom: 14px; background: #1e293b; padding: 12px; border-radius: 12px; border: 1px solid #334155; overflow: hidden;">
      ${item.image ? `
        <img src="${item.image}" alt="${item.title}" style="width: 100%; height: 230px; object-fit: contain; border-radius: 8px; margin-bottom: 10px; background: #0f172a;" onerror="this.style.display='none'">
      ` : ''}

      <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 6px;">
        <span class="badge" style="background: #10b981; color: #fff; font-size: 10px;">ВЕЛОУЮТ</span>
        <span style="font-size: 11px; color: #94a3b8;">🎨 ${item.colors}</span>
      </div>

      <h4 style="margin: 4px 0 8px 0; color: #fff; font-size: 15px;">${item.title}</h4>

      <div style="display: flex; align-items: center; margin-bottom: 12px;">
        <span style="font-size: 16px; font-weight: bold; color: #38bdf8;">${item.price.toLocaleString()} ₽</span>
      </div>

      <div style="display: flex; gap: 8px;">
        <a href="https://t.me/Piti4?text=${encodeURIComponent('Привет! Хочу заказать из раздела Велоуют: ' + item.title)}" target="_blank" class="btn" style="flex: 2; padding: 9px 0; font-size: 13px; text-align: center;">Заказать 💬</a>
        <button onclick="shareProduct('${item.title.replace(/'/g, "\\'")}', ${item.price})" class="btn" style="flex: 1; padding: 9px 0; font-size: 13px; background: #334155; color: #38bdf8; border: 1px solid #475569; display: flex; align-items: center; justify-content: center; gap: 4px;">
          <span>🔗</span> Поделиться
        </button>
      </div>
    </div>
  `).join('');
}

// ==================== ЛОГИКА КАБИНЕТА «МОЙ КЭМП» (СЛОТЫ + СИНХРОНИЗИРОВАННАЯ БАЗА GPX 2027) ====================
let userConfirmedSlots = [];
let userPendingSlots = [];
let cabinetBaseLocation = null;
let activeUserSlot = null;
const activeLeafletMaps = {};
const gpxFileCache = {};

let fullscreenMapInstance = null;
let currentFullscreenTrack = null;

// Синхронизированная база треков Новогоднего кэмпа 2027 по актуальному списку файлов в Gpx/
const TRACKS_REGISTRY = {
  pitsunda_shosse: {
    label: 'Пицунда — Шоссе',
    gpxFile: 'Gpx/Pitsunda_shosse.gpx',
    status: 'ready',
    defaultKomoot: 'https://www.komoot.com/tour/1321206568?ref=aso&share_token=aWG49MO64K7t5GSiGNmAO1VJh65xzwAj6ZUwJvUiWkaopf7otl&t_s=referral&t_cid=route_share',
    coords: [[43.2785, 40.2654], [43.2250, 40.3120], [43.1610, 40.3400], [43.1530, 40.3480], [43.2250, 40.3120], [43.2785, 40.2654]],
    keywords: ['пицунд', 'амшын', 'реликтовый']
  },
  pitsunda_gravel: {
    label: 'Пицунда — Гравел',
    gpxFile: 'Gpx/Pitsunda_gravel.gpx',
    status: 'ready',
    defaultKomoot: 'https://www.komoot.com/tour/2920620509?ref=aso&share_token=aTotm7kS6lV8x1pozOTdf6P2gedqgBybX6Gpf6NE1f5rRHTT59&t_s=referral&t_cid=route_share',
    coords: [[43.2785, 40.2654], [43.2250, 40.3120], [43.1610, 40.3400], [43.1530, 40.3480], [43.2250, 40.3120], [43.2785, 40.2654]],
    keywords: ['пицунда гравел', 'гравел пицунд']
  },
  lychny_mussera_shosse: {
    label: 'Лыхны / Мюссера — Шоссе',
    gpxFile: 'Gpx/Lychny_Mussera_shosse.gpx',
    status: 'ready',
    defaultKomoot: 'https://www.komoot.com/tour/3229725192?ref=aso&share_token=a5dp3vGaOcX5tgL0cilnYV8zEH57L34BeFNf0MOvoFGjqvRzzX&t_s=referral&t_cid=route_share',
    coords: [[43.3935, 40.0085], [43.2785, 40.2654], [43.1680, 40.4710], [43.1765, 40.5560], [43.2785, 40.2654], [43.3935, 40.0085]],
    keywords: ['лыхн']
  },
  lychny_mussera_gravel: {
    label: 'Лыхны / Мюссера — Гравел',
    gpxFile: 'Gpx/Lychny_Mussera_gravel.gpx',
    status: 'ready',
    defaultKomoot: 'https://www.komoot.com/tour/2666494537?ref=aso&share_token=aVXqttvbkrJIxZkkeeT73LtG1Ly4BilW0gCo6c0BxgokxrRnlT&t_s=referral&t_cid=route_share',
    coords: [[43.3935, 40.0085], [43.2785, 40.2654], [43.1680, 40.4710], [43.1765, 40.5560], [43.2785, 40.2654], [43.3935, 40.0085]],
    keywords: ['лыхны гравел']
  },
  mussera_shosse: {
    label: 'Мюссера — Шоссе',
    gpxFile: 'Gpx/Mussera_shosse.gpx',
    status: 'ready',
    defaultKomoot: 'https://www.komoot.com/tour/3229725192?ref=aso&share_token=a5dp3vGaOcX5tgL0cilnYV8zEH57L34BeFNf0MOvoFGjqvRzzX&t_s=referral&t_cid=route_share',
    coords: [[43.3935, 40.0085], [43.2785, 40.2654], [43.1680, 40.4710], [43.3935, 40.0085]],
    keywords: ['мюссер', 'форел', 'псоу']
  },
  mussera_gravel: {
    label: 'Мюссера — Гравел',
    gpxFile: 'Gpx/Mussera_gravel.gpx',
    status: 'ready',
    defaultKomoot: 'https://www.komoot.com/tour/2666494537?ref=aso&share_token=aVXqttvbkrJIxZkkeeT73LtG1Ly4BilW0gCo6c0BxgokxrRnlT&t_s=referral&t_cid=route_share',
    coords: [[43.3935, 40.0085], [43.2785, 40.2654], [43.1680, 40.4710], [43.3935, 40.0085]],
    keywords: ['мюссера гравел', 'гравел мюссер']
  },
  khashupse_shosse: {
    label: 'Хашупсинский каньон — Шоссе',
    gpxFile: 'Gpx/khashupse_shosse.gpx',
    status: 'ready',
    defaultKomoot: 'https://www.komoot.com/tour/2007571282?ref=aso&share_token=aj8F9wH1K5myg1aMjSzHpuKfilaUzAmfAP5Wb2H5nj0dnHYLNG&t_s=referral&t_cid=route_share',
    coords: [[43.2785, 40.2654], [43.3680, 40.1650], [43.4020, 40.1280], [43.3680, 40.1650], [43.2785, 40.2654]],
    keywords: ['хашупс', 'цандрипш', 'каньон']
  },
  khashupse_gravel: {
    label: 'Хашупсинский каньон — Гравел',
    gpxFile: 'Gpx/khashupse_gravel.gpx',
    status: 'ready',
    defaultKomoot: 'https://www.komoot.com/tour/3405384462?ref=aso&share_token=av8P6Fv1yfh4SIUnZFQCoAl2qTlpK53bRqmML6l35Mz4Q0qQq6&t_s=referral&t_cid=route_share',
    coords: [[43.2785, 40.2654], [43.3680, 40.1650], [43.4020, 40.1280], [43.3680, 40.1650], [43.2785, 40.2654]],
    keywords: ['хашупс гравел', 'каньон гравел']
  },
  ritsa_shosse: {
    label: 'Рицинский заповедник — Шоссе',
    gpxFile: 'Gpx/ritsa_shosse.gpx',
    status: 'ready',
    defaultKomoot: 'https://www.komoot.com/tour/2163164931?ref=aso&share_token=am16MyeqIuonAwi1Zh2WT8TyeaoCEqAbKODb5gr9ftyqcG1M5u&t_s=referral&t_cid=route_share',
    coords: [[43.2785, 40.2654], [43.2350, 40.3520], [43.3560, 40.4250], [43.4740, 40.5330], [43.3560, 40.4250], [43.2785, 40.2654]],
    keywords: ['риц', 'заповедник', 'юпшар']
  },
  sukhum_teschin_yazyk: {
    label: 'На Сухум через Тёщин язык',
    gpxFile: 'Gpx/sukhum_teschin_yazyk.gpx',
    status: 'ready',
    defaultKomoot: 'https://www.komoot.com/tour/1547984937?ref=aso&share_token=azdhzg0HqYqn8zn5dJE8cDYbAbq41EddkEu82Xzbp1RCHL0bje&t_s=referral&t_cid=route_share',
    coords: [[43.2785, 40.2654], [43.1050, 40.6200], [43.0850, 40.8380], [43.0015, 41.0234]],
    keywords: ['тёщин', 'тещин', 'ачандар', 'афон']
  },
  sukhum_eshera: {
    label: 'На Сухум через Эшеру',
    gpxFile: 'Gpx/sukhum_eshera.gpx',
    status: 'ready',
    defaultKomoot: 'https://www.komoot.com/tour/2937858989?ref=aso&share_token=ayAUkQ0SCYWdcB3s4g4TLrTXBTYo1v47mSENkGy1h7pQWPnr2d&t_s=referral&t_cid=route_share',
    coords: [[43.2785, 40.2654], [43.1050, 40.6200], [43.0280, 40.9620], [43.0015, 41.0234]],
    keywords: ['эшер', 'нижне-эшер', 'сухум']
  },
  gal_city: {
    label: 'Дорога на Гал',
    gpxFile: 'Gpx/gal_city.gpx',
    status: 'ready',
    defaultKomoot: 'https://www.komoot.com/tour/2188906729?ref=aso&share_token=axKRfsfjKifyn6Q5M3Q6G83ptb0Fdga1qggsvNoXKpsaVxPQjC&t_s=referral&t_cid=route_share',
    coords: [[43.0015, 41.0234], [42.7120, 41.4680], [42.6270, 41.7380], [43.0015, 41.0234]],
    keywords: ['дорога на гал', 'г. гал', 'гал']
  },
  gal_ingur_ges_shosse: {
    label: 'Дорога к ИнгурГЭС — Шоссе',
    gpxFile: 'Gpx/Gal_ingur_ges_shosse.gpx',
    status: 'ready',
    defaultKomoot: 'https://www.komoot.com/tour/2212290644?ref=aso&share_token=ayB4F6gE56jhOjZ0oKxo5v4SbBecoxVl3f9q6RLZnPz5R2LGv3&t_s=referral&t_cid=route_share',
    coords: [[43.0015, 41.0234], [42.6270, 41.7380], [42.7590, 42.0320], [42.6270, 41.7380], [43.0015, 41.0234]],
    keywords: ['ингур', 'границ']
  },
  gal_ingur_ges_gravel: {
    label: 'Дорога к ИнгурГЭС — Гравел',
    gpxFile: 'Gpx/Gal_ingur_ges_gravel.gpx',
    status: 'ready',
    defaultKomoot: 'https://www.komoot.com/tour/3405405743?ref=aso&share_token=a9haR61gQ8Qjv6ftVyqGotZHCpXc52I88kWgMDhvUugXRLkkGJ&t_s=referral&t_cid=route_share',
    coords: [[43.0015, 41.0234], [42.6270, 41.7380], [42.7590, 42.0320], [42.6270, 41.7380], [43.0015, 41.0234]],
    keywords: ['ингур гравел', 'гравел ингур']
  }
};

function _formatRubSpaces(amount) {
  return String(Math.max(0, Math.round(Number(amount) || 0))).replace(/\B(?=(\d{3})+(?!\d))/g, ' ');
}

function applyRuntimeOverrides(overrides) {
  if (!overrides || typeof overrides !== 'object') return false;
  window.RUNTIME_OVERRIDES = overrides;

  let changedEvents = false;
  let changedTracks = false;

  const eventsOv = (overrides.events && typeof overrides.events === 'object') ? overrides.events : {};
  if (typeof rides !== 'undefined' && Array.isArray(rides)) {
    rides.forEach((ride) => {
      const ov = ride && ride.id ? eventsOv[ride.id] : null;
      if (!ov || typeof ov !== 'object') return;
      if (ov.price_amount !== null && ov.price_amount !== undefined && Number(ov.price_amount) > 0) {
        const numPrice = Math.round(Number(ov.price_amount));
        ride.priceAmount = numPrice;
        ride.prepayAmount = (ov.prepay_amount && Number(ov.prepay_amount) > 0)
          ? Math.round(Number(ov.prepay_amount))
          : Math.floor(numPrice / 2);
        changedEvents = true;
      }
      if (typeof ov.price_label === 'string' && ov.price_label.trim()) {
        ride.price = ov.price_label.trim();
        changedEvents = true;
      } else if (ov.price_amount !== null && ov.price_amount !== undefined && Number(ov.price_amount) > 0) {
        const cur = String(ride.price || '');
        const m = cur.match(/\d[\d\s\u00a0]*\s*₽(.*)$/);
        const suffix = m ? m[1] : '';
        ride.price = `${_formatRubSpaces(ov.price_amount)} ₽${suffix}`.trim();
        changedEvents = true;
      }
      if (typeof ov.cover_image === 'string' && ov.cover_image.trim()) {
        ride.coverImage = ov.cover_image.trim();
        changedEvents = true;
      }
    });
  }

  const tracksOv = (overrides.tracks && typeof overrides.tracks === 'object') ? overrides.tracks : {};
  Object.entries(tracksOv).forEach(([tid, ov]) => {
    if (!ov || typeof ov !== 'object' || !TRACKS_REGISTRY[tid]) return;
    if (typeof ov.komoot_url === 'string' && ov.komoot_url.trim()) {
      TRACKS_REGISTRY[tid].defaultKomoot = ov.komoot_url.trim();
      changedTracks = true;
    }
    if (typeof ov.gpx_path === 'string' && ov.gpx_path.trim()) {
      TRACKS_REGISTRY[tid].gpxFile = ov.gpx_path.trim();
      changedTracks = true;
    }
    if (typeof ov.title === 'string' && ov.title.trim()) {
      TRACKS_REGISTRY[tid].label = ov.title.trim();
      changedTracks = true;
    }
  });

  const openRideId = window.__openRideModalId;
  const existingOverlay = document.getElementById('ride-sheet-overlay');
  const wasRideModalOpen = Boolean(openRideId && existingOverlay && existingOverlay.classList.contains('active'));

  if (changedEvents && typeof renderRides === 'function') {
    try { renderRides(); } catch (e) { console.warn('applyRuntimeOverrides renderRides:', e); }
  }
  if ((changedEvents || changedTracks) && wasRideModalOpen && typeof openRideModal === 'function') {
    try { openRideModal(openRideId, { silent: true }); } catch (e) { console.warn('applyRuntimeOverrides openRideModal:', e); }
  }
  if ((changedEvents || changedTracks) && typeof activeUserSlot !== 'undefined' && activeUserSlot) {
    if (typeof renderSlotPaymentsSummary === 'function') {
      try { renderSlotPaymentsSummary(); } catch (e) {}
    }
    if (typeof renderTracksList === 'function') {
      try { renderTracksList(); } catch (e) {}
    }
  }
  return changedEvents || changedTracks;
}

// Состояние новогоднего кэмпа 2027
if (typeof campState === 'undefined' || !campState) {
  window.campState = {};
}
if (!campState.jan5Mode) campState.jan5Mode = 'khashupse'; // 'khashupse' | 'ritsa'
if (!campState.jan7Mode) campState.jan7Mode = 'teschin';   // 'teschin' | 'eshera'

function resolveTrackMeta(titleOrKey, variantHint) {
  const raw = (titleOrKey || '').trim();
  const norm = raw.toLowerCase();
  const hint = (variantHint || '').toLowerCase();

  if (TRACKS_REGISTRY[norm]) {
    const entry = TRACKS_REGISTRY[norm];
    return { key: norm, title: raw, ...entry };
  }

  if (norm.includes('пицунд') && (norm.includes('гравел') || hint.includes('гравел'))) {
    return { key: 'pitsunda_gravel', title: raw, ...TRACKS_REGISTRY.pitsunda_gravel };
  }
  if ((norm.includes('мюссер') || norm.includes('лыхн')) && (norm.includes('гравел') || hint.includes('гравел'))) {
    return { key: norm.includes('лыхн') ? 'lychny_mussera_gravel' : 'mussera_gravel', title: raw, ...(norm.includes('лыхн') ? TRACKS_REGISTRY.lychny_mussera_gravel : TRACKS_REGISTRY.mussera_gravel) };
  }
  if ((norm.includes('хашупс') || norm.includes('каньон')) && (norm.includes('гравел') || hint.includes('гравел'))) {
    return { key: 'khashupse_gravel', title: raw, ...TRACKS_REGISTRY.khashupse_gravel };
  }
  if (norm.includes('ингур') && (norm.includes('гравел') || hint.includes('гравел'))) {
    return { key: 'gal_ingur_ges_gravel', title: raw, ...TRACKS_REGISTRY.gal_ingur_ges_gravel };
  }

  for (const [key, entry] of Object.entries(TRACKS_REGISTRY)) {
    if (entry.keywords.some(kw => norm.includes(kw))) {
      return { key, title: raw, ...entry };
    }
  }

  return {
    key: 'pitsunda_shosse',
    title: raw || 'Маршрут Abhaz Band',
    ...TRACKS_REGISTRY.pitsunda_shosse
  };
}

function parseGpxCoordsFromXml(xmlText) {
  try {
    const parser = new DOMParser();
    const doc = parser.parseFromString(xmlText, 'application/xml');
    const trkpts = Array.from(doc.getElementsByTagName('trkpt'));
    const pts = trkpts.length > 0 ? trkpts : Array.from(doc.getElementsByTagName('rtept'));
    const coords = [];
    for (const pt of pts) {
      const lat = parseFloat(pt.getAttribute('lat'));
      const lon = parseFloat(pt.getAttribute('lon'));
      if (!Number.isNaN(lat) && !Number.isNaN(lon)) {
        coords.push([lat, lon]);
      }
    }
    return coords;
  } catch (e) {
    return null;
  }
}

async function loadTrackCoordsDynamic(meta) {
  const cacheKey = meta.gpxFile || meta.key;
  if (gpxFileCache[cacheKey]) {
    return gpxFileCache[cacheKey];
  }
  if (meta.gpxFile) {
    try {
      const resp = await fetch(`${meta.gpxFile}?v=${Date.now()}`, { cache: 'no-store' });
      if (resp.ok) {
        const txt = await resp.text();
        const parsed = parseGpxCoordsFromXml(txt);
        if (parsed && parsed.length >= 2) {
          const res = { coords: parsed, rawGpx: txt, source: 'gpx' };
          gpxFileCache[cacheKey] = res;
          return res;
        }
      }
    } catch (e) {
      // Файл в Gpx/ ещё не загружен или без расширения .gpx — используем опорную нитку маршрута
    }
  }
  const fallback = { coords: meta.coords || TRACKS_REGISTRY.pitsunda_shosse.coords, rawGpx: null, source: 'preset' };
  gpxFileCache[cacheKey] = fallback;
  return fallback;
}

function buildGpxXml(title, coords) {
  const pts = (coords || TRACKS_REGISTRY.pitsunda_shosse.coords)
    .map(c => `      <trkpt lat="${c[0]}" lon="${c[1]}"></trkpt>`)
    .join('\n');
  return `<?xml version="1.0" encoding="UTF-8"?>
<gpx version="1.1" creator="Abhaz Band Hub" xmlns="http://www.topografix.com/GPX/1/1">
  <trk>
    <name>${(title || 'Abhaz Band Route').replace(/[<>&]/g, '')}</name>
    <trkseg>
${pts}
    </trkseg>
  </trk>
</gpx>`;
}

function downloadDynamicGpx(filename, title, meta) {
  const tg = window.Telegram && window.Telegram.WebApp;
  if (tg && tg.HapticFeedback) {
    try { tg.HapticFeedback.impactOccurred('light'); } catch (e) {}
  }

  const rawFileName = (meta && meta.gpxFile)
    ? meta.gpxFile.split('/').pop()
    : ((filename || (meta && meta.key) || 'abhazband_route') + '.gpx');
  const safeFileName = rawFileName.endsWith('.gpx') ? rawFileName : (rawFileName + '.gpx');

  if (meta && meta.gpxFile) {
    const fileUrl = new URL(meta.gpxFile, window.location.href).href;

    // 1. Нативное скачивание в Telegram Mini App (Bot API 8.0+)
    if (tg && typeof tg.downloadFile === 'function') {
      try {
        tg.downloadFile({ url: fileUrl, file_name: safeFileName }, (accepted) => {
          if (accepted === false) return;
        });
        return;
      } catch (e) {
        console.warn('tg.downloadFile fallback:', e);
      }
    }

    // 2. Резервный вариант для старых клиентов Telegram — открыть прямую ссылку в системном браузере
    if (tg && typeof tg.openLink === 'function') {
      tg.openLink(fileUrl);
      return;
    }
  }

  // 3. Обычный браузер (вне Telegram)
  loadTrackCoordsDynamic(meta).then(trackData => {
    const xmlStr = trackData.rawGpx || buildGpxXml(title, trackData.coords);
    const blob = new Blob([xmlStr], { type: 'application/gpx+xml' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = safeFileName;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
}

function createOsmDarkTileLayer(map) {
  const layer = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 18
  });
  layer.on('tileload', (e) => {
    if (e.tile && e.tile.style) {
      e.tile.style.filter = 'invert(100%) hue-rotate(180deg) brightness(88%) contrast(108%)';
    }
  });
  layer.addTo(map);
  return layer;
}

function initTrackMap(mapId, meta, customBadgeId) {
  if (typeof L === 'undefined') return;
  const el = document.getElementById(mapId);
  if (!el) return;

  if (activeLeafletMaps[mapId]) {
    try { activeLeafletMaps[mapId].remove(); } catch (e) {}
  }

  const map = L.map(mapId, {
    zoomControl: false,
    attributionControl: false,
    dragging: true,
    scrollWheelZoom: false
  });
  createOsmDarkTileLayer(map);

  const initialPts = (meta.coords && meta.coords.length > 1) ? meta.coords : TRACKS_REGISTRY.pitsunda_shosse.coords;
  const poly = L.polyline(initialPts, { color: '#38bdf8', weight: 3.5, opacity: 0.95 }).addTo(map);
  const startMarker = L.circleMarker(initialPts[0], { radius: 5, color: '#10b981', fillColor: '#10b981', fillOpacity: 1 }).addTo(map);
  const endMarker = L.circleMarker(initialPts[initialPts.length - 1], { radius: 5, color: '#ef4444', fillColor: '#ef4444', fillOpacity: 1 }).addTo(map);

  const syncMapView = () => {
    if (!activeLeafletMaps[mapId]) return;
    if (el.offsetWidth > 0 && el.offsetHeight > 0) {
      map.invalidateSize({ animate: false });
      try {
        map.fitBounds(poly.getBounds(), { padding: [18, 18] });
      } catch (e) {}
    }
  };

  syncMapView();
  activeLeafletMaps[mapId] = map;

  // Автопересчёт размера карты при открытии вкладки «Мой кэмп» (убирает баг с 1 плиткой)
  if (typeof ResizeObserver !== 'undefined') {
    const ro = new ResizeObserver(() => {
      if (el.offsetWidth > 0 && el.offsetHeight > 0) {
        syncMapView();
      }
    });
    ro.observe(el);
    map.once('unload', () => ro.disconnect());
  }

  loadTrackCoordsDynamic(meta).then(trackData => {
    if (!activeLeafletMaps[mapId]) return;
    if (trackData.coords && trackData.coords.length >= 2) {
      poly.setLatLngs(trackData.coords);
      startMarker.setLatLng(trackData.coords[0]);
      endMarker.setLatLng(trackData.coords[trackData.coords.length - 1]);
      syncMapView();
    }
    if (customBadgeId) {
      const bEl = document.getElementById(customBadgeId);
      if (bEl) {
        bEl.innerText = trackData.source === 'gpx' ? 'GPX загружен' : (meta.status === 'check_ext' ? 'Проверить .gpx' : 'GPX в очереди');
      }
    }
  });
}

function openFullscreenMap(title, meta) {
  if (typeof L === 'undefined') return;
  currentFullscreenTrack = { title, meta };

  let modal = document.getElementById('gpx-fullscreen-modal');
  if (!modal) {
    modal = document.createElement('div');
    modal.id = 'gpx-fullscreen-modal';
    modal.style.cssText = 'position:fixed;inset:0;background:#0f172a;z-index:20000;display:flex;flex-direction:column;';
    modal.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;padding:12px 14px;background:#1e293b;border-bottom:1px solid #334155;">
        <div id="gpx-fs-title" style="font-size:14px;font-weight:700;color:#fff;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;padding-right:10px;"></div>
        <button onclick="closeFullscreenMap()" style="background:#0f172a;color:#38bdf8;border:1px solid #334155;border-radius:8px;padding:6px 12px;font-weight:700;font-size:12px;cursor:pointer;flex-shrink:0;">✕ Закрыть</button>
      </div>
      <div id="gpx-fs-canvas" style="flex:1;width:100%;"></div>
      <div id="gpx-fs-actions" style="padding:12px 14px;background:#1e293b;border-top:1px solid #334155;display:flex;gap:8px;"></div>
    `;
    document.body.appendChild(modal);
  }

  modal.style.display = 'flex';
  document.getElementById('gpx-fs-title').innerText = title || 'Карта маршрута';

  const actionsEl = document.getElementById('gpx-fs-actions');
  actionsEl.innerHTML = `
    <a href="${meta.defaultKomoot}" target="_blank" class="btn-track-komoot">🗺️ Открыть в Komoot</a>
    <button onclick="downloadDynamicGpx('${meta.key}', '${(title || '').replace(/'/g, "\\'")}', currentFullscreenTrack.meta)" class="btn-track-gpx">⬇️ Скачать GPX</button>
  `;

  setTimeout(() => {
    if (fullscreenMapInstance) {
      try { fullscreenMapInstance.remove(); } catch (e) {}
    }
    const fsMap = L.map('gpx-fs-canvas', { zoomControl: true, attributionControl: false });
    createOsmDarkTileLayer(fsMap);
    const pts = (meta.coords && meta.coords.length > 1) ? meta.coords : TRACKS_REGISTRY.pitsunda_shosse.coords;
    const poly = L.polyline(pts, { color: '#38bdf8', weight: 4, opacity: 0.95 }).addTo(fsMap);
    L.circleMarker(pts[0], { radius: 6, color: '#10b981', fillColor: '#10b981', fillOpacity: 1 }).addTo(fsMap);
    L.circleMarker(pts[pts.length - 1], { radius: 6, color: '#ef4444', fillColor: '#ef4444', fillOpacity: 1 }).addTo(fsMap);
    fsMap.fitBounds(poly.getBounds(), { padding: [24, 24] });
    fullscreenMapInstance = fsMap;

    loadTrackCoordsDynamic(meta).then(trackData => {
      if (fullscreenMapInstance && trackData.coords && trackData.coords.length >= 2) {
        poly.setLatLngs(trackData.coords);
        fullscreenMapInstance.fitBounds(poly.getBounds(), { padding: [24, 24] });
      }
    });
  }, 50);
}

function closeFullscreenMap() {
  const modal = document.getElementById('gpx-fullscreen-modal');
  if (modal) modal.style.display = 'none';
  if (fullscreenMapInstance) {
    try { fullscreenMapInstance.remove(); } catch (e) {}
    fullscreenMapInstance = null;
  }
}

function renderPendingSlotsInLockedCard() {
  const lockCard = document.getElementById('my-camp-locked');
  if (!lockCard) return;

  let pendingBox = document.getElementById('my-camp-pending-slots-box');
  if (!pendingBox) {
    pendingBox = document.createElement('div');
    pendingBox.id = 'my-camp-pending-slots-box';
    const header = lockCard.querySelector('.lock-header');
    if (header && header.parentNode) {
      header.insertAdjacentElement('afterend', pendingBox);
    } else {
      lockCard.prepend(pendingBox);
    }
  }

  if (!userPendingSlots || userPendingSlots.length === 0) {
    pendingBox.innerHTML = '';
    return;
  }

  pendingBox.innerHTML = userPendingSlots.map(s => {
    const grp = _formatGroupLabelRu(_extractGroupFromSlotRecord(s));
    const title = s.slot_title || s.slot_id || 'Выезд Abhaz Band';
    return `
      <div class="ride-status-banner status-pending" style="text-align:left; margin: 12px 0;">
        <div style="font-weight: 800; margin-bottom: 4px;">⏳ Заявка отправлена, ждём подтверждения</div>
        <div style="font-size: 12px; color: #fef3c7;">
          <b>${title}</b>${grp ? ` • группа: <b>${grp}</b>` : ''}<br>
          Как только организатор активирует слот, помощник Abhaz Band пришлёт уведомление — здесь откроются точка базы в Гагре, треки и чек-лист подготовки.
        </div>
      </div>
    `;
  }).join('');
}

function _mergeSlotsPreferConfirmed(primarySlots, fallbackSlots) {
  const byId = new Map();
  const add = (raw, isPrimary) => {
    if (!raw || !raw.slot_id) return;
    const norm = (typeof normalizeSlotRecord === 'function') ? normalizeSlotRecord(raw) : raw;
    if (!norm || !norm.slot_id) return;
    const prev = byId.get(norm.slot_id);
    if (!prev) {
      byId.set(norm.slot_id, norm);
      return;
    }
    const prevConf = prev.status === 'confirmed' || prev.status === 'active';
    const curConf = norm.status === 'confirmed' || norm.status === 'active';
    if (curConf && !prevConf) {
      byId.set(norm.slot_id, norm);
    } else if (isPrimary && curConf === prevConf) {
      byId.set(norm.slot_id, norm);
    }
  };
  (fallbackSlots || []).forEach(s => add(s, false));
  (primarySlots || []).forEach(s => add(s, true));
  return Array.from(byId.values());
}

async function checkCampAccessOnLoad() {
  try {
    const userId = (typeof tgUser !== 'undefined' && tgUser?.id)
      ? Number(tgUser.id)
      : Number(window.Telegram?.WebApp?.initDataUnsafe?.user?.id || 0);

    let apiSlots = [];
    let sbSlots = [];
    cabinetBaseLocation = null;

    // 1. Загружаем защищённый API помощника GET /api/cabinet и резервный Supabase user_slots параллельно,
    // чтобы подтверждённые слоты никогда не пропадали при холодном старте Render.
    const apiPromise = (typeof fetchCabinetFromApi === 'function')
      ? fetchCabinetFromApi().catch(() => null)
      : Promise.resolve(null);
    const sbPromise = userId
      ? (typeof fetchUserAllSlots === 'function'
          ? fetchUserAllSlots(userId).catch(() => [])
          : (typeof fetchUserConfirmedSlots === 'function' ? fetchUserConfirmedSlots(userId).catch(() => []) : Promise.resolve([])))
      : Promise.resolve([]);

    const [apiCabinet, sbRes] = await Promise.all([apiPromise, sbPromise]);
    if (apiCabinet && Array.isArray(apiCabinet.slots)) {
      apiSlots = apiCabinet.slots;
      if (apiCabinet.base_location) {
        cabinetBaseLocation = apiCabinet.base_location;
      }
    }
    if (Array.isArray(sbRes)) {
      sbSlots = sbRes;
    }

    const allSlots = _mergeSlotsPreferConfirmed(apiSlots, sbSlots);

    let confirmedSlots = allSlots.filter(s => {
      const st = String(s.status || 'confirmed').toLowerCase();
      return st === 'confirmed' || st === 'active';
    });
    const pendingSlots = allSlots.filter(s => String(s.status || '').toLowerCase() === 'pending');

    const isAdmin = typeof BROADCAST_ADMIN_ID !== 'undefined' && userId === Number(BROADCAST_ADMIN_ID);
    if (isAdmin && confirmedSlots.length === 0) {
      confirmedSlots = [
        { slot_id: 'camp_ny_2027', slot_type: 'camp', slot_title: 'Новогодний кемп Abhaz Band 2027', status: 'confirmed' },
        { slot_id: 'weekend_ny_2027', slot_type: 'weekend', slot_title: 'Abhaz Band Weekend: New Year 2027', status: 'confirmed', tariff_note: 'Группа: Шоссе', group: 'shosse' },
        { slot_id: 'social_dec_5', slot_type: 'social', slot_title: 'Псоу — Мюссера — Форелевое хозяйство', status: 'confirmed' }
      ];
    }

    userPendingSlots = pendingSlots;
    renderPendingSlotsInLockedCard();

    if (confirmedSlots.length > 0) {
      userConfirmedSlots = confirmedSlots;
      const existingAct = activeUserSlot && confirmedSlots.find(s => s.slot_id === activeUserSlot.slot_id);
      activeUserSlot = existingAct || confirmedSlots[0];
      showUnlockedCamp();
      refreshOpenRideModalRegistration();
      return;
    }

    const savedPin = localStorage.getItem('abhaz_camp_pin');
    if (savedPin === CAMP_SECRET_PIN) {
      userConfirmedSlots = [{ slot_id: 'camp_ny_2027', slot_type: 'camp', slot_title: 'Новогодний кемп Abhaz Band 2027', status: 'confirmed' }];
      activeUserSlot = userConfirmedSlots[0];
      showUnlockedCamp();
    }

    refreshOpenRideModalRegistration();
  } catch (e) {
    console.error('Ошибка проверки доступа в Мой кемп:', e);
  }
}

function unlockCamp() {
  const pinInput = document.getElementById('camp-pin-input');
  const errorMsg = document.getElementById('pin-error-msg');
  if (!pinInput) return;

  const val = pinInput.value.trim().toUpperCase();

  if (val === CAMP_SECRET_PIN) {
    localStorage.setItem('abhaz_camp_pin', CAMP_SECRET_PIN);
    if (errorMsg) errorMsg.style.display = 'none';
    userConfirmedSlots = [{ slot_id: 'camp_ny_2027', slot_type: 'camp', slot_title: 'Новогодний кемп Abhaz Band 2027', status: 'confirmed' }];
    activeUserSlot = userConfirmedSlots[0];
    showUnlockedCamp();
  } else {
    if (errorMsg) errorMsg.style.display = 'block';
    if (window.Telegram?.WebApp?.HapticFeedback) {
      window.Telegram.WebApp.HapticFeedback.notificationOccurred('error');
    }
  }
}

function selectActiveUserSlot(slotId) {
  const found = userConfirmedSlots.find(s => s.slot_id === slotId);
  if (!found) return;
  activeUserSlot = found;
  if (window.Telegram?.WebApp?.HapticFeedback) {
    window.Telegram.WebApp.HapticFeedback.selectionChanged();
  }
  renderSlotSwitcher();
  updateCampHeaderForSlot();
  if (typeof renderSlotPaymentsSummary === 'function') renderSlotPaymentsSummary();
  renderTracksList();
  renderChecklistUI();
}

function renderSlotSwitcher() {
  const box = document.getElementById('my-camp-slot-switcher');
  if (!box) return;
  if (userConfirmedSlots.length <= 1) {
    box.style.display = 'none';
    return;
  }
  box.style.display = 'flex';
  const iconMap = { camp: '🏕️', weekend: '🔴', social: '🟢', festival: '🏆' };
  box.innerHTML = userConfirmedSlots.map(s => {
    const isAct = activeUserSlot && activeUserSlot.slot_id === s.slot_id;
    const icon = iconMap[s.slot_type] || '🚴';
    const shortName = (s.slot_title || s.slot_id).slice(0, 22);
    return `<button class="slot-pill ${isAct ? 'active' : ''}" onclick="selectActiveUserSlot('${s.slot_id}')">${icon} ${shortName}</button>`;
  }).join('');
}

function updateCampHeaderForSlot() {
  const pill = document.getElementById('camp-status-pill');
  const titleEl = document.getElementById('camp-title-display');
  const datesEl = document.getElementById('camp-dates-display');
  if (!activeUserSlot) return;

  const sType = activeUserSlot.slot_type || 'camp';
  const matchedRide = (typeof rides !== 'undefined') ? rides.find(r => r.id === activeUserSlot.slot_id) : null;
  const matchedCamp = (typeof camps !== 'undefined') ? camps.find(c => c.id === activeUserSlot.slot_id) : null;

  if (sType === 'weekend') {
    const grpLbl = _formatGroupLabelRu(_extractGroupFromSlotRecord(activeUserSlot));
    if (pill) {
      pill.innerText = grpLbl ? `✅ Слот активен • ${grpLbl}` : '✅ Слот активен • Weekend Camp';
      pill.style.background = '#10b981';
      pill.style.color = '#052e16';
    }
    if (titleEl) titleEl.innerText = matchedRide ? matchedRide.title : (activeUserSlot.slot_title || 'Abhaz Band Weekend');
    if (datesEl) datesEl.innerText = matchedRide ? `📅 ${matchedRide.dateDisplay} | ${matchedRide.stats?.distance || ''}` : '📅 2 дня | Абхазия';
  } else if (sType === 'social' || sType === 'festival') {
    if (pill) { pill.innerText = sType === 'festival' ? '🏆 Фестиваль / Гонка' : '🟢 Social Ride (1 день)'; pill.style.background = '#10b981'; pill.style.color = '#052e16'; }
    if (titleEl) titleEl.innerText = matchedRide ? matchedRide.title : (activeUserSlot.slot_title || 'Abhaz Band Social Ride');
    if (datesEl) datesEl.innerText = matchedRide ? `📅 ${matchedRide.dateDisplay} | ${matchedRide.stats?.distance || ''}` : '📅 1 день | Абхазия';
  } else {
    const isRitsa = campState.jan5Mode === 'ritsa';
    const summaryText = isRitsa ? '🛣️ 615 км | ⛰️ +5 170 м' : '🛣️ 617 км | ⛰️ +4 900 м';
    if (pill) { pill.innerText = '🎄 Новогодний кемп 2027'; pill.style.background = '#38bdf8'; pill.style.color = '#0f172a'; }
    if (titleEl) titleEl.innerText = matchedCamp ? matchedCamp.title : (activeUserSlot.slot_title || 'Новогодний кемп Abhaz Band 2027');
    if (datesEl) datesEl.innerText = `📅 1 – 10 января 2027 | ${summaryText}`;
  }
}

function showUnlockedCamp() {
  const lockCard = document.getElementById('my-camp-locked');
  const unlockedDash = document.getElementById('my-camp-unlocked');

  if (lockCard) lockCard.style.display = 'none';
  if (unlockedDash) unlockedDash.style.display = 'block';

  renderSlotSwitcher();
  updateCampHeaderForSlot();
  if (typeof renderSlotPaymentsSummary === 'function') renderSlotPaymentsSummary();
  renderTracksList();
  renderChecklistUI();
  renderMemoUI();
}

function updateCampOption(key, val) {
  campState[key] = val;
  if (window.Telegram?.WebApp?.HapticFeedback) {
    window.Telegram.WebApp.HapticFeedback.selectionChanged();
  }
  updateCampHeaderForSlot();
  renderTracksList();
}

async function changeCabinetSlotGroup(slotId, targetGroup) {
  const cleanGroup = targetGroup === 'gravel' ? 'gravel' : 'shosse';
  const btn = document.getElementById('cab-switch-group-btn');
  const statusEl = document.getElementById('cab-switch-group-status');
  if (btn) btn.disabled = true;
  if (statusEl) {
    statusEl.style.display = 'block';
    statusEl.style.color = '#94a3b8';
    statusEl.innerText = 'Сохраняем выбранную группу...';
  }

  let updatedSlot = null;
  if (typeof updateSlotGroupWebApp === 'function') {
    const res = await updateSlotGroupWebApp({ slotId, group: cleanGroup });
    if (res && res.ok && res.slot) {
      updatedSlot = res.slot;
    } else if (res && !res.ok) {
      console.warn('changeCabinetSlotGroup API warning:', res.error);
    }
  }

  const grpLabel = _formatGroupLabelRu(cleanGroup);
  userConfirmedSlots = userConfirmedSlots.map(s => {
    if (s.slot_id !== slotId) return s;
    if (updatedSlot) return Object.assign({}, s, updatedSlot);
    const keepExempt = Boolean(s.payment_exempt);
    const nextNote = keepExempt ? `Группа: ${grpLabel} • Без оплаты` : `Группа: ${grpLabel}`;
    return Object.assign({}, s, { group: cleanGroup, group_label: grpLabel, tariff_note: nextNote });
  });
  if (activeUserSlot && activeUserSlot.slot_id === slotId) {
    activeUserSlot = userConfirmedSlots.find(s => s.slot_id === slotId) || activeUserSlot;
  }

  if (window.Telegram?.WebApp?.HapticFeedback) {
    try { window.Telegram.WebApp.HapticFeedback.notificationOccurred('success'); } catch (e) {}
  }

  updateCampHeaderForSlot();
  if (typeof renderSlotPaymentsSummary === 'function') renderSlotPaymentsSummary();
  renderTracksList();
  refreshOpenRideModalRegistration();
}

function buildWeekendChecklistHtml(storageKey) {
  const data = (typeof WEEKEND_NY_2027_CHECKLIST_DATA !== 'undefined') ? WEEKEND_NY_2027_CHECKLIST_DATA : [];
  const savedState = JSON.parse(localStorage.getItem(storageKey) || '{}');
  let total = 0;
  let checked = 0;

  const itemsHtml = data.map(cat => {
    const rows = cat.items.map(item => {
      total++;
      const isChecked = !!savedState[item.id];
      if (isChecked) checked++;
      return `
        <label class="check-item-label ${isChecked ? 'checked' : ''}">
          <input type="checkbox" onchange="toggleWeekendCheckItem('${item.id}', this.checked)" ${isChecked ? 'checked' : ''}>
          <span>${item.label}</span>
        </label>
      `;
    }).join('');
    return `<div class="checklist-cat-card"><div class="checklist-cat-title">${cat.category}</div>${rows}</div>`;
  }).join('');

  const pct = total > 0 ? Math.round((checked / total) * 100) : 0;
  return { html: itemsHtml, total, checked, pct };
}

function toggleWeekendCheckItem(id, isChecked) {
  const key = 'abhaz_weekend_ny_2027_checklist';
  const savedState = JSON.parse(localStorage.getItem(key) || '{}');
  savedState[id] = !!isChecked;
  localStorage.setItem(key, JSON.stringify(savedState));

  // Синхронизируем inline-чек-лист в дашборде и вкладку «Чек-лист»
  const inlineBox = document.getElementById('weekend-inline-checklist-wrap');
  if (inlineBox) {
    const res = buildWeekendChecklistHtml(key);
    inlineBox.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;font-size:12px;color:#cbd5e1;">
        <span>Прогресс сборов:</span>
        <strong style="color:#4cd964;">${res.checked} / ${res.total} (${res.pct}%)</strong>
      </div>
      ${res.html}
    `;
  }
  if (typeof renderChecklistUI === 'function') renderChecklistUI();
}

function renderRideSlotDashboard(container, slot) {
  const matchedRide = (typeof rides !== 'undefined') ? rides.find(r => r.id === slot.slot_id) : null;
  const title = matchedRide ? matchedRide.title : (slot.slot_title || 'Выезд Abhaz Band');

  // Специальный дашборд для подтверждённого слота «Abhaz Band Weekend: New Year 2027»
  if (slot.slot_id === 'weekend_ny_2027') {
    const activeGroup = _extractGroupFromSlotRecord(slot) || 'shosse';
    const otherGroup = activeGroup === 'gravel' ? 'shosse' : 'gravel';
    const otherGroupLabel = _formatGroupLabelRu(otherGroup);

    const baseLoc = slot.base_location || cabinetBaseLocation || {
      text: 'Клубная база Abhaz Band в Гагре (Абхазия) — точная точка заезда и контакты на месте: @Piti4.',
      url: 'https://yandex.ru/maps/?text=%D0%93%D0%B0%D0%B3%D1%80%D0%B0%2C%20%D0%90%D0%B1%D1%85%D0%B0%D0%B7%D0%B8%D1%8F'
    };

    const dayConfigs = [
      {
        dayId: 'day1',
        dayTitle: 'День 1 • 2 января (Сб) — Пицундский маршрут',
        timing: '09:00 — сбор на границе Псоу (со стороны Абхазии)',
        trackKey: activeGroup === 'gravel' ? 'pitsunda_gravel' : 'pitsunda_shosse'
      },
      {
        dayId: 'day2',
        dayTitle: 'День 2 • 3 января (Вс) — Мюссера + Этнопарк + Форелевое хозяйство',
        timing: '10:00 — старт с базы в Гагре. После финиша техничка сопровождает ребят обратно до границы Псоу.',
        trackKey: activeGroup === 'gravel' ? 'mussera_gravel' : 'mussera_shosse'
      }
    ];

    window.__weekendTrackMetas = {};
    const tracksCardsHtml = dayConfigs.map((cfg) => {
      const meta = resolveTrackMeta(cfg.trackKey, cfg.dayTitle);
      const mapId = `wn27-map-${cfg.dayId}-${activeGroup}`;
      const badgeId = `wn27-badge-${cfg.dayId}-${activeGroup}`;
      window.__weekendTrackMetas[mapId] = { meta, title: `${cfg.dayTitle} (${_formatGroupLabelRu(activeGroup)})`, gpxName: cfg.trackKey };
      return `
        <div class="card" style="background:#1e293b; padding:12px; border-radius:12px; margin-bottom:14px; border-left:4px solid ${activeGroup === 'gravel' ? '#f59e0b' : '#38bdf8'};">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
            <div style="font-size:11px; color:${activeGroup === 'gravel' ? '#f59e0b' : '#38bdf8'}; font-weight:bold;">🗺️ ${meta.label}</div>
            <div style="display:flex;gap:6px;align-items:center;">
              <span id="${badgeId}" style="font-size:9px;background:rgba(56,189,248,0.15);color:#38bdf8;padding:2px 6px;border-radius:4px;font-weight:700;">GPX</span>
              <button onclick="openFullscreenMap('${meta.label.replace(/'/g, "\\'")}', window.__weekendTrackMetas['${mapId}'].meta)" style="background:#0f172a;color:#fff;border:1px solid #475569;border-radius:6px;padding:2px 7px;font-size:10px;cursor:pointer;">⛶ На весь экран</button>
            </div>
          </div>
          <h4 style="margin:0 0 6px 0; color:#fff; font-size:14px;">${cfg.dayTitle}</h4>
          <p style="margin:0 0 10px 0; font-size:12px; color:#cbd5e1; line-height:1.45;">${cfg.timing}</p>
          <div id="${mapId}" class="track-map-box"></div>
          <div class="track-actions-row">
            <a href="${meta.defaultKomoot}" target="_blank" class="btn-track-komoot">🗺️ Открыть в Komoot</a>
            <button class="btn-track-gpx" id="dl-gpx-${mapId}">⬇️ Скачать GPX</button>
          </div>
        </div>
      `;
    }).join('');

    const checklistKey = 'abhaz_weekend_ny_2027_checklist';
    const checklistRes = buildWeekendChecklistHtml(checklistKey);

    container.innerHTML = `
      <div class="base-location-card">
        <div style="font-size:11px; color:#4cd964; font-weight:800; text-transform:uppercase; margin-bottom:4px;">📍 Точка базы в Гагре</div>
        <div style="font-size:13px; color:#f8fafc; line-height:1.45; margin-bottom:10px;">${baseLoc.text}</div>
        ${baseLoc.url ? `<a href="${baseLoc.url}" target="_blank" class="base-location-btn" style="box-sizing:border-box; width:100%; max-width:100%;">🗺️ Открыть точку базы на карте</a>` : ''}
      </div>

      ${tracksCardsHtml}

      <div style="text-align:center; margin: -4px 0 14px 0;">
        <button id="cab-switch-group-btn" type="button" class="cabinet-group-switch-btn" onclick="changeCabinetSlotGroup('${slot.slot_id}', '${otherGroup}')">
          Сменить группу на ${otherGroupLabel}
        </button>
        <div id="cab-switch-group-status" style="display:none; font-size:11px; margin-top:4px;"></div>
      </div>

      <div class="card" style="background:#1e293b; padding:12px; border-radius:12px; margin-bottom:14px; border:1px solid #334155;">
        <div class="sheet-section-title" style="margin-top:0;">🎒 Чек-лист «Взять с собой»</div>
        <div id="weekend-inline-checklist-wrap">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;font-size:12px;color:#cbd5e1;">
            <span>Прогресс сборов:</span>
            <strong style="color:#4cd964;">${checklistRes.checked} / ${checklistRes.total} (${checklistRes.pct}%)</strong>
          </div>
          ${checklistRes.html}
        </div>
      </div>
    `;

    setTimeout(() => {
      Object.entries(window.__weekendTrackMetas).forEach(([mapId, entry]) => {
        const badgeId = mapId.replace('wn27-map-', 'wn27-badge-');
        initTrackMap(mapId, entry.meta, badgeId);
        const dlBtn = document.getElementById('dl-gpx-' + mapId);
        if (dlBtn) {
          dlBtn.onclick = () => downloadDynamicGpx(entry.gpxName, entry.title, entry.meta);
        }
      });
    }, 60);
    return;
  }

  const meta = resolveTrackMeta(matchedRide?.trackKey || slot.slot_id || title, title);
  const mapId = 'slot-track-map-' + slot.slot_id.replace(/[^a-zA-Z0-9]/g, '_');
  const badgeId = 'slot-track-badge-' + slot.slot_id.replace(/[^a-zA-Z0-9]/g, '_');
  const komootUrl = matchedRide?.komootUrl || meta.defaultKomoot;

  const statsHtml = matchedRide?.stats ? `
    <div class="sheet-metrics-grid" style="margin-bottom:14px;">
      <div class="sheet-metric-box"><span class="sheet-metric-label">🛣️ Дистанция</span><span class="sheet-metric-val">${matchedRide.stats.distance}</span></div>
      <div class="sheet-metric-box"><span class="sheet-metric-label">⛰️ Набор высоты</span><span class="sheet-metric-val">${matchedRide.stats.elevation}</span></div>
      <div class="sheet-metric-box"><span class="sheet-metric-label">⚡ Темп</span><span class="sheet-metric-val">${matchedRide.stats.pace}</span></div>
      <div class="sheet-metric-box"><span class="sheet-metric-label">🛤️ Покрытие</span><span class="sheet-metric-val">${matchedRide.stats.surface}</span></div>
    </div>
  ` : '';

  const timingHtml = matchedRide?.timing ? `
    <div class="card" style="background:#1e293b; padding:12px; border-radius:12px; margin-bottom:14px; border:1px solid #334155;">
      <div class="sheet-section-title" style="margin-top:0;">⏰ Тайминг & Логистика</div>
      ${matchedRide.timing.map(t => `
        <div class="sheet-timing-item">
          <span class="sheet-time-tag">${t.time}</span>
          <span class="sheet-timing-desc">${t.text}</span>
        </div>
      `).join('')}
    </div>
  ` : '';

  container.innerHTML = `
    ${statsHtml}
    <div class="card" style="background:#1e293b; padding:12px; border-radius:12px; margin-bottom:14px; border-left:4px solid #38bdf8;">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
        <div style="font-size:11px; color:#38bdf8; font-weight:bold;">🗺️ ИНТЕРАКТИВНЫЙ ТРЕК МАРШРУТА</div>
        <div style="display:flex;gap:6px;align-items:center;">
          <span id="${badgeId}" style="font-size:9px;background:rgba(56,189,248,0.15);color:#38bdf8;padding:2px 6px;border-radius:4px;font-weight:700;">OSM</span>
          <button onclick="openFullscreenMap('${title.replace(/'/g, "\\'")}', window.__activeSlotMeta)" style="background:#0f172a;color:#fff;border:1px solid #475569;border-radius:6px;padding:2px 7px;font-size:10px;cursor:pointer;">⛶ На весь экран</button>
        </div>
      </div>
      <h4 style="margin:0 0 6px 0; color:#fff; font-size:14px;">${title}</h4>
      <div id="${mapId}" class="track-map-box"></div>
      <div class="track-actions-row">
        <a href="${komootUrl}" target="_blank" class="btn-track-komoot">🗺️ Открыть в Komoot</a>
        <button class="btn-track-gpx" id="dl-gpx-${mapId}">⬇️ Скачать GPX</button>
      </div>
    </div>
    ${timingHtml}
  `;

  window.__activeSlotMeta = meta;

  setTimeout(() => {
    initTrackMap(mapId, meta, badgeId);
    const dlBtn = document.getElementById('dl-gpx-' + mapId);
    if (dlBtn) {
      dlBtn.onclick = () => downloadDynamicGpx(slot.slot_id, title, meta);
    }
  }, 60);
}

function renderTracksList() {
  const container = document.getElementById('gpx-tracks-list');
  if (!container) return;

  if (activeUserSlot && activeUserSlot.slot_type !== 'camp') {
    renderRideSlotDashboard(container, activeUserSlot);
    return;
  }

  const isRitsa = campState.jan5Mode === 'ritsa';
  const isEshera = campState.jan7Mode === 'eshera';

  let html = `
    <div style="background: #0f172a; padding: 12px; border-radius: 12px; margin-bottom: 16px; border: 1px solid #334155;">
      <div style="font-size: 11px; color: #94a3b8; font-weight: bold; margin-bottom: 8px; text-transform: uppercase;">⚙️ Настройка маршрутной программы (1–10 января 2027)</div>
      
      <div style="margin-bottom: 10px;">
        <span style="font-size: 12px; color: #cbd5e1; display: block; margin-bottom: 4px;">🏔️ Вариант 5 января:</span>
        <div style="display: flex; gap: 6px;">
          <button onclick="updateCampOption('jan5Mode', 'khashupse')" class="sub-tab-btn ${!isRitsa ? 'active' : ''}" style="flex:1; padding:6px;">Хашупсинский каньон</button>
          <button onclick="updateCampOption('jan5Mode', 'ritsa')" class="sub-tab-btn ${isRitsa ? 'active' : ''}" style="flex:1; padding:6px;">Рицинский заповедник</button>
        </div>
      </div>

      <div>
        <span style="font-size: 12px; color: #cbd5e1; display: block; margin-bottom: 4px;">🔀 Вариант 7 января (Дорога на Сухум):</span>
        <div style="display: flex; gap: 6px;">
          <button onclick="updateCampOption('jan7Mode', 'teschin')" class="sub-tab-btn ${!isEshera ? 'active' : ''}" style="flex:1; padding:6px;">Через Тёщин язык</button>
          <button onclick="updateCampOption('jan7Mode', 'eshera')" class="sub-tab-btn ${isEshera ? 'active' : ''}" style="flex:1; padding:6px;">Через Эшеру</button>
        </div>
      </div>
    </div>
  `;

  const jan5Item = isRitsa
    ? {
        day: "5 ЯНВАРЯ",
        title: "Рицинский заповедник (шоссе)",
        trackKey: "ritsa_shosse",
        type: "Шоссе",
        desc: "Один из самых красивых маршрутов в мире. Пролегает через ущелье с множеством запоминающихся видов.<br>🕕 10:30 Выезд на маршрут | 🕕 15:30 Обед в классическом охотничьем балагане | 🕕 18:00 Возвращение с маршрута.",
        stats: "🛣️ 105 км &nbsp;|&nbsp; ⛰️ +1 370 м &nbsp;|&nbsp; Асфальт 100%",
        km: 105, gain: 1370,
        links: [{ label: "🗺️ Маршрут Komoot", url: TRACKS_REGISTRY.ritsa_shosse.defaultKomoot }]
      }
    : {
        day: "5 ЯНВАРЯ (ХАШУПСЕ ИЛИ РИЦА)",
        title: "По Гагре в Хашупсинский каньон",
        trackKey: "khashupse_shosse",
        gravelTrackKey: "khashupse_gravel",
        type: "Шоссе & Гравел",
        desc: "Поездка к Хашупсинскому каньону и прогулка по нему. Посещение города Цандрипш.<br>🕕 10:00 Выезд на маршрут | 🕕 15:00 Обед в Цандрипше | 🕕 18:00 Финиш.",
        stats: "🛣️ 107 км &nbsp;|&nbsp; ⛰️ +1 100 м &nbsp;|&nbsp; Асфальт 90%",
        km: 107, gain: 1100,
        links: [
          { label: "🗺️ Шоссе Komoot", url: TRACKS_REGISTRY.khashupse_shosse.defaultKomoot, variant: "шоссе" },
          { label: "🗺️ Гравел Komoot", url: TRACKS_REGISTRY.khashupse_gravel.defaultKomoot, variant: "гравел" }
        ]
      };

  const jan7Item = isEshera
    ? {
        day: "7 ЯНВАРЯ • ЧЕРЕЗ ЭШЕРУ",
        title: "Дорога на Сухум (через Эшеру)",
        trackKey: "sukhum_eshera",
        type: "Шоссе / Переезд",
        desc: "День переезда на восточную базу в Сухум. Заезд в Ачандару, Новый Афон и Нижне-Эшерскую дорогу.<br>🕕 09:00 Выезд на маршрут | 🕕 14:00 Обед | 🕕 18:00 Возвращение с маршрута.",
        stats: "🛣️ 110 км &nbsp;|&nbsp; ⛰️ +800 м &nbsp;|&nbsp; Асфальт 90%",
        km: 110, gain: 800,
        links: [{ label: "🗺️ Маршрут Komoot", url: TRACKS_REGISTRY.sukhum_eshera.defaultKomoot }]
      }
    : {
        day: "7 ЯНВАРЯ • ЧЕРЕЗ ТЁЩИН ЯЗЫК",
        title: "Дорога на Сухум (через Тёщин язык)",
        trackKey: "sukhum_teschin_yazyk",
        type: "Шоссе / Переезд",
        desc: "День переезда на восточную базу в Сухум. Заезд в Ачандару, Новый Афон и перевал Тёщин язык.<br>🕕 09:00 Выезд на маршрут | 🕕 14:00 Обед | 🕕 18:00 Возвращение с маршрута.",
        stats: "🛣️ 110 км &nbsp;|&nbsp; ⛰️ +800 м &nbsp;|&nbsp; Асфальт 90%",
        km: 110, gain: 800,
        links: [{ label: "🗺️ Маршрут Komoot", url: TRACKS_REGISTRY.sukhum_teschin_yazyk.defaultKomoot }]
      };

  const schedule = [
    {
      day: "1–2 ЯНВАРЯ",
      title: "День приезда",
      type: "Оргдень",
      desc: "Встреча катальцев. Совместная сборка велосипедов.<br>‼️ Для ребят, прибывших 1-го января, 2-го по желанию вкаточный маршрут.<br>🕕 <b>20:00</b> Вечерний ужин.",
      stats: "📍 База Abhaz Band",
      km: 0, gain: 0
    },
    {
      day: "3 ЯНВАРЯ",
      title: "Пицундский маршрут",
      trackKey: "pitsunda_shosse",
      gravelTrackKey: "pitsunda_gravel",
      type: "Шоссе & Гравел",
      desc: "Разминочная вкатка. Наслаждение красотами Пицунды, проезд через Реликтовый лес, Золотой берег, небольшие наборы.<br>🕕 11:00 Выезд на маршрут | 🕕 13:00 Кофе и перекус в ресторане Амшын | 🕕 16:00 Возвращение | 🕕 18:00 Ужин.",
      stats: "🛣️ 70 км &nbsp;|&nbsp; ⛰️ +290 м &nbsp;|&nbsp; Асфальт 100%",
      km: 70, gain: 290,
      links: [
        { label: "🗺️ Шоссе Komoot", url: TRACKS_REGISTRY.pitsunda_shosse.defaultKomoot, variant: "шоссе" },
        { label: "🗺️ Гравел Komoot", url: TRACKS_REGISTRY.pitsunda_gravel.defaultKomoot, variant: "гравел" }
      ]
    },
    {
      day: "4 ЯНВАРЯ",
      title: "Дорога на Лыхны/Мюссеру. Дополненный",
      trackKey: "lychny_mussera_shosse",
      gravelTrackKey: "lychny_mussera_gravel",
      type: "Шоссе & Гравел",
      desc: "Один из любимейших маршрутов в новом исполнении. Дороги с околонулевым трафиком и отличные виды!<br>🕕 10:00 Выезд на маршрут | 🕕 14:00 Обед | 🕕 18:00 Возвращение с маршрута.",
      stats: "🛣️ 105 км &nbsp;|&nbsp; ⛰️ ~1 250 м &nbsp;|&nbsp; Асфальт 85%, грунты 15%",
      km: 105, gain: 1250,
      links: [
        { label: "🗺️ Шоссе Komoot", url: TRACKS_REGISTRY.lychny_mussera_shosse.defaultKomoot, variant: "шоссе" },
        { label: "🗺️ Гравел Komoot", url: TRACKS_REGISTRY.lychny_mussera_gravel.defaultKomoot, variant: "гравел" }
      ]
    },
    jan5Item,
    {
      day: "6 ЯНВАРЯ",
      title: "Выходной. День отдыха",
      type: "Rest Day",
      desc: "Восстановление. Посещение термальных источников/бани, возможность самостоятельного планирования и отдыха, хайкинг.",
      stats: "♨️ День восстановления",
      km: 0, gain: 0
    },
    jan7Item,
    {
      day: "8 ЯНВАРЯ",
      title: "Дорога на Гал",
      trackKey: "gal_city",
      type: "Шоссе",
      desc: "Посещение и ночёвка в самом удалённом городе Абхазии — г. Гал.<br>🕕 11:00 Выезд на маршрут | 🕕 15:00 Обед в кафе г. Гал | 🕕 17:00 Финиш маршрута.",
      stats: "🛣️ 85 км &nbsp;|&nbsp; ⛰️ +320 м &nbsp;|&nbsp; Асфальт 100%",
      km: 85, gain: 320,
      links: [{ label: "🗺️ Маршрут Komoot", url: TRACKS_REGISTRY.gal_city.defaultKomoot }]
    },
    {
      day: "9 ЯНВАРЯ",
      title: "Дорога к ИнгурГЭС",
      trackKey: "gal_ingur_ges_shosse",
      gravelTrackKey: "gal_ingur_ges_gravel",
      type: "Шоссе & Гравел",
      desc: "Поездка на гидроэлектростанцию ИнгурГЭС и на границу с Грузией. Возвращение на базу в Сухум.<br>🕕 09:00 Выезд на маршрут | 🕕 15:00 Обед в кафе г. Гал | 🕕 18:00 Финиш маршрута.",
      stats: "🛣️ 140 км &nbsp;|&nbsp; ⛰️ +1 140 м &nbsp;|&nbsp; Асфальт 98%",
      km: 140, gain: 1140,
      links: [
        { label: "🗺️ Шоссе Komoot", url: TRACKS_REGISTRY.gal_ingur_ges_shosse.defaultKomoot, variant: "шоссе" },
        { label: "🗺️ Гравел Komoot", url: TRACKS_REGISTRY.gal_ingur_ges_gravel.defaultKomoot, variant: "гравел" }
      ]
    },
    {
      day: "10 ЯНВАРЯ",
      title: "День отъезда. Сборка и упаковка велов",
      type: "Финал",
      desc: "Утренняя заминка, сборка и упаковка велосипедов, трансфер и отъезд.",
      stats: "👋 До новых встреч!",
      km: 0, gain: 0
    }
  ];

  const totalKm = isRitsa ? 615 : 617;
  const totalGain = isRitsa ? 5170 : 4900;

  html += `
    <div style="background: linear-gradient(135deg, #1e293b 0%, #0f172a 100%); padding: 12px 14px; border-radius: 12px; margin-bottom: 16px; border: 1px dashed #38bdf8; display: flex; justify-content: space-between; align-items: center;">
      <div>
        <div style="font-size: 11px; color: #94a3b8;">Итого по программе (${isRitsa ? '5 января — Рица' : '5 января — Хашупсинский каньон'}):</div>
        <div style="font-size: 15px; font-weight: bold; color: #fff; margin-top: 2px;">
          🛣️ ${totalKm} км &nbsp;|&nbsp; ⛰️ +${totalGain.toLocaleString()} м
        </div>
      </div>
      <span style="font-size: 20px;">🎄</span>
    </div>
  `;

  const mapsToInit = [];
  window.__campDayMetas = {};

  html += schedule.map((item, idx) => {
    const mapId = `camp-day-map-${idx}`;
    const badgeId = `camp-day-badge-${idx}`;
    const hasRoute = item.km > 0;
    const meta = hasRoute ? resolveTrackMeta(item.trackKey || item.title, item.title) : null;
    const gravelMeta = (hasRoute && item.gravelTrackKey) ? resolveTrackMeta(item.gravelTrackKey, item.title + ' гравел') : null;
    if (hasRoute) {
      window.__campDayMetas[idx] = meta;
      mapsToInit.push({ mapId, badgeId, meta, gravelMeta, title: item.title });
    }

    return `
      <div class="card" style="border-left: 4px solid ${hasRoute ? '#38bdf8' : '#64748b'}; margin-bottom: 12px; background:#1e293b; padding:12px; border-radius:10px;">
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:4px;">
          <div style="font-size:10px; color:#38bdf8; font-weight:bold;">${item.day}</div>
          <div style="display:flex;gap:6px;align-items:center;">
            ${hasRoute ? `<span id="${badgeId}" style="font-size:9px;background:rgba(56,189,248,0.15);color:#38bdf8;padding:2px 6px;border-radius:4px;font-weight:700;">${meta.status === 'ready' ? 'GPX готов' : 'Проверить .gpx'}</span>` : ''}
            <span style="font-size:9px; background:rgba(255,255,255,0.1); color:#fff; padding:2px 6px; border-radius:4px; font-weight:bold;">${item.type}</span>
          </div>
        </div>
        <h4 style="margin:2px 0 6px 0; color:#fff; font-size:14px;">${item.title}</h4>
        <p style="font-size:11px; color:#94a3b8; margin:0 0 8px 0; line-height: 1.4;">${item.desc}</p>
        <div style="font-size:11px; color:#cbd5e1; margin-bottom:8px;">${item.stats}</div>
        ${hasRoute ? `
          <div style="display:flex;justify-content:flex-end;margin-bottom:4px;">
            <button onclick="openFullscreenMap('${item.title.replace(/'/g, "\\'")}', window.__campDayMetas[${idx}])" style="background:#0f172a;color:#38bdf8;border:1px solid #334155;border-radius:6px;padding:3px 8px;font-size:10px;font-weight:700;cursor:pointer;">⛶ На весь экран</button>
          </div>
          <div id="${mapId}" class="track-map-box"></div>
        ` : ''}
        ${item.links ? `
          <div class="track-actions-row">
            ${item.links.map(l => `
              <a href="${l.url}" target="_blank" class="btn-track-komoot">${l.label}</a>
            `).join('')}
            ${hasRoute ? (gravelMeta ? `
              <button class="btn-track-gpx" id="dl-gpx-road-${mapId}">⬇️ GPX Шоссе</button>
              <button class="btn-track-gpx" id="dl-gpx-gravel-${mapId}">⬇️ GPX Гравел</button>
            ` : `<button class="btn-track-gpx" id="dl-gpx-${mapId}">⬇️ Скачать GPX</button>`) : ''}
          </div>
        ` : ''}
      </div>
    `;
  }).join('');

  container.innerHTML = html;

  setTimeout(() => {
    mapsToInit.forEach(m => {
      initTrackMap(m.mapId, m.meta, m.badgeId);
      if (m.gravelMeta) {
        const btnRoad = document.getElementById('dl-gpx-road-' + m.mapId);
        if (btnRoad) btnRoad.onclick = () => downloadDynamicGpx(m.meta.key, m.title + ' (Шоссе)', m.meta);
        const btnGravel = document.getElementById('dl-gpx-gravel-' + m.mapId);
        if (btnGravel) btnGravel.onclick = () => downloadDynamicGpx(m.gravelMeta.key, m.title + ' (Гравел)', m.gravelMeta);
      } else {
        const btn = document.getElementById('dl-gpx-' + m.mapId);
        if (btn) btn.onclick = () => downloadDynamicGpx(m.meta.key, m.title, m.meta);
      }
    });
  }, 80);
}

// ==================== ЧЕК-ЛИСТ УЧАСТНИКА ====================
function _getActiveChecklistConfig() {
  if (
    activeUserSlot &&
    activeUserSlot.slot_id === 'weekend_ny_2027' &&
    typeof WEEKEND_NY_2027_CHECKLIST_DATA !== 'undefined'
  ) {
    return {
      storageKey: 'abhaz_weekend_ny_2027_checklist',
      data: WEEKEND_NY_2027_CHECKLIST_DATA,
      isWeekendNy: true
    };
  }
  return {
    storageKey: 'abhaz_checklist_state',
    data: CAMP_CHECKLIST_DATA,
    isWeekendNy: false
  };
}

function renderChecklistUI() {
  const container = document.getElementById('checklist-items');
  if (!container) return;

  const cfg = _getActiveChecklistConfig();
  const savedState = JSON.parse(localStorage.getItem(cfg.storageKey) || '{}');
  let html = '';
  let totalCount = 0;
  let checkedCount = 0;

  cfg.data.forEach(cat => {
    html += `<div class="checklist-cat-card"><div class="checklist-cat-title">${cat.category}</div>`;
    
    cat.items.forEach(item => {
      totalCount++;
      const isChecked = !!savedState[item.id];
      if (isChecked) checkedCount++;

      html += `
        <label class="check-item-label ${isChecked ? 'checked' : ''}">
          <input type="checkbox" onchange="toggleCheckItem('${item.id}', this.checked)" ${isChecked ? 'checked' : ''}>
          <span>${item.label}</span>
        </label>
      `;
    });

    html += `</div>`;
  });

  container.innerHTML = html;

  const pct = totalCount > 0 ? Math.round((checkedCount / totalCount) * 100) : 0;
  const pBar = document.getElementById('checklist-progress-bar');
  const pCount = document.getElementById('checklist-count');

  if (pBar) pBar.style.width = pct + '%';
  if (pCount) pCount.innerText = `${checkedCount} / ${totalCount}`;
}

function toggleCheckItem(id, isChecked) {
  const cfg = _getActiveChecklistConfig();
  const savedState = JSON.parse(localStorage.getItem(cfg.storageKey) || '{}');
  savedState[id] = !!isChecked;
  localStorage.setItem(cfg.storageKey, JSON.stringify(savedState));
  renderChecklistUI();

  if (cfg.isWeekendNy) {
    const inlineBox = document.getElementById('weekend-inline-checklist-wrap');
    if (inlineBox && typeof buildWeekendChecklistHtml === 'function') {
      const res = buildWeekendChecklistHtml(cfg.storageKey);
      inlineBox.innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;font-size:12px;color:#cbd5e1;">
          <span>Прогресс сборов:</span>
          <strong style="color:#4cd964;">${res.checked} / ${res.total} (${res.pct}%)</strong>
        </div>
        ${res.html}
      `;
    }
  }
}

// ==================== ПАМЯТКА УЧАСТНИКА ====================
function renderMemoUI() {
  const container = document.getElementById('camp-memo-content');
  if (!container) return;

  const mapLink = (query) => `https://yandex.ru/maps/?text=${encodeURIComponent('Гагра ' + query)}`;

  container.innerHTML = `
    <div style="background: linear-gradient(135deg, #1e293b 0%, #0f172a 100%); border-radius: 12px; padding: 14px; margin-bottom: 14px; border: 1px solid #38bdf8;">
      <p style="font-size: 13px; color: #f8fafc; margin: 0; line-height: 1.5;">
        <b>Друзья, памятка для удобства ориентирования в пространстве:</b> где поесть, что посмотреть, куда прогуляться!
      </p>
    </div>

    <div style="background: #1e293b; border-radius: 12px; padding: 14px; margin-bottom: 12px; border: 1px solid #334155;">
      <h4 style="margin: 0 0 10px 0; font-size: 15px; color: #38bdf8;">🍚 ЕДА</h4>
      <div style="font-size: 12px; color: #cbd5e1; line-height: 1.6; display: flex; flex-direction: column; gap: 10px;">
        <div>
          <div style="display: flex; justify-content: space-between; align-items: center;">
            <b style="color: #fff;">▪️ Столовая LASTORIA</b>
            <a href="${mapLink('Столовая LASTORIA')}" target="_blank" style="background: #0f172a; color: #38bdf8; padding: 3px 8px; border-radius: 6px; text-decoration: none; font-size: 10px; font-weight: bold; border: 1px solid #334155;">📍 На карте</a>
          </div>
          <div style="color: #94a3b8; font-size: 11px; margin-top: 2px;">Вкусная кухня, разнообразное меню. Невысокий ценник.</div>
        </div>
        <div>
          <div style="display: flex; justify-content: space-between; align-items: center;">
            <b style="color: #fff;">▪️ Ресторан "Кафе ПУШКИНЪ"</b>
            <a href="${mapLink('Кафе ПУШКИНЪ')}" target="_blank" style="background: #0f172a; color: #38bdf8; padding: 3px 8px; border-radius: 6px; text-decoration: none; font-size: 10px; font-weight: bold; border: 1px solid #334155;">📍 На карте</a>
          </div>
          <div style="color: #94a3b8; font-size: 11px; margin-top: 2px;">Отличная кухня. Большой выбор интересных блюд. <span style="color: #10b981; font-weight: bold;">Скидка 10% для велоклуба!</span></div>
        </div>
        <div>
          <div style="display: flex; justify-content: space-between; align-items: center;">
            <b style="color: #fff;">▪️ Ресторан МОККО</b>
            <a href="${mapLink('Ресторан МОККО')}" target="_blank" style="background: #0f172a; color: #38bdf8; padding: 3px 8px; border-radius: 6px; text-decoration: none; font-size: 10px; font-weight: bold; border: 1px solid #334155;">📍 На карте</a>
          </div>
          <div style="color: #94a3b8; font-size: 11px; margin-top: 2px;">Отличная кухня, большой выбор блюд, умеренный ценник, огромные порции. <span style="color: #ef4444;">Громкая музыка после 20:00!</span></div>
        </div>
        <div>
          <div style="display: flex; justify-content: space-between; align-items: center;">
            <b style="color: #fff;">▪️ Кафе MON CAFE</b>
            <a href="${mapLink('Mon Cafe')}" target="_blank" style="background: #0f172a; color: #38bdf8; padding: 3px 8px; border-radius: 6px; text-decoration: none; font-size: 10px; font-weight: bold; border: 1px solid #334155;">📍 На карте</a>
          </div>
          <div style="color: #94a3b8; font-size: 11px; margin-top: 2px;">Лучшие хинкали, небольшой выбор дополнительных блюд.</div>
        </div>
        <div>
          <div style="display: flex; justify-content: space-between; align-items: center;">
            <b style="color: #fff;">▪️ Ресторан ЧЕГЕМ</b>
            <a href="${mapLink('Ресторан Чегем')}" target="_blank" style="background: #0f172a; color: #38bdf8; padding: 3px 8px; border-radius: 6px; text-decoration: none; font-size: 10px; font-weight: bold; border: 1px solid #334155;">📍 На карте</a>
          </div>
          <div style="color: #94a3b8; font-size: 11px; margin-top: 2px;">Национальная турецкая кухня. Отличный мангал. Вкусная кухня. Большой выбор блюд.</div>
        </div>
        <div>
          <div style="display: flex; justify-content: space-between; align-items: center;">
            <b style="color: #fff;">▪️ Столовая ЕВРОПА</b>
            <a href="${mapLink('Столовая Европа')}" target="_blank" style="background: #0f172a; color: #38bdf8; padding: 3px 8px; border-radius: 6px; text-decoration: none; font-size: 10px; font-weight: bold; border: 1px solid #334155;">📍 На карте</a>
          </div>
          <div style="color: #94a3b8; font-size: 11px; margin-top: 2px;">Хорошая кухня, низкий чек. Оплата нал/безнал. Открыто с 9:00.</div>
        </div>
        <div>
          <div style="display: flex; justify-content: space-between; align-items: center;">
            <b style="color: #fff;">▪️ Кондитерская BRIOCHE</b>
            <a href="${mapLink('Кондитерская Brioche')}" target="_blank" style="background: #0f172a; color: #38bdf8; padding: 3px 8px; border-radius: 6px; text-decoration: none; font-size: 10px; font-weight: bold; border: 1px solid #334155;">📍 На карте</a>
          </div>
          <div style="color: #94a3b8; font-size: 11px; margin-top: 2px;">Большой выбор кондитерки, шикарные десерты, много разного кофе. Место любимо многими велосипедистами.</div>
        </div>
      </div>
    </div>

    <div style="background: #1e293b; border-radius: 12px; padding: 14px; margin-bottom: 12px; border: 1px solid #334155;">
      <h4 style="margin: 0 0 10px 0; font-size: 15px; color: #38bdf8;">📞 СВЯЗЬ</h4>
      <div style="font-size: 12px; color: #cbd5e1; line-height: 1.6; display: flex; flex-direction: column; gap: 10px;">
        <div>
          <div style="display: flex; justify-content: space-between; align-items: center;">
            <b style="color: #fff;">▪️ Офис AQUAFON</b>
            <a href="${mapLink('Аквафон')}" target="_blank" style="background: #0f172a; color: #38bdf8; padding: 3px 8px; border-radius: 6px; text-decoration: none; font-size: 10px; font-weight: bold; border: 1px solid #334155;">📍 На карте</a>
          </div>
          <div style="color: #94a3b8; font-size: 11px; margin-top: 2px;">Оптимальный оператор для западной Абхазии. Лимитированный трафик с безлимитной скоростью.</div>
        </div>
        <div>
          <div style="display: flex; justify-content: space-between; align-items: center;">
            <b style="color: #fff;">▪ Офис AMOBILE</b>
            <a href="${mapLink('A-Mobile')}" target="_blank" style="background: #0f172a; color: #38bdf8; padding: 3px 8px; border-radius: 6px; text-decoration: none; font-size: 10px; font-weight: bold; border: 1px solid #334155;">📍 На карте</a>
          </div>
          <div style="color: #94a3b8; font-size: 11px; margin-top: 2px;">Безлимитный трафик, лимитированная скорость. Оптимален для востока Абхазии.</div>
        </div>
        <div style="background: rgba(15, 23, 42, 0.6); padding: 8px 10px; border-radius: 8px; color: #cbd5e1; font-size: 11px;">
          💡 <i>У каждого оператора можно подключить временную симку на 3 месяца без паспорта или постоянную с паспортом.</i>
        </div>
      </div>
    </div>

    <div style="background: #1e293b; border-radius: 12px; padding: 14px; margin-bottom: 12px; border: 1px solid #334155;">
      <h4 style="margin: 0 0 10px 0; font-size: 15px; color: #38bdf8;">🚶 КУДА ПРОГУЛЯТЬСЯ</h4>
      <div style="font-size: 12px; color: #cbd5e1; line-height: 1.6; display: flex; flex-direction: column; gap: 10px;">
        <div>
          <div style="display: flex; justify-content: space-between; align-items: center;">
            <b style="color: #fff;">▪️ Пансионат МАЯК</b>
            <a href="${mapLink('Пансионат Маяк')}" target="_blank" style="background: #0f172a; color: #38bdf8; padding: 3px 8px; border-radius: 6px; text-decoration: none; font-size: 10px; font-weight: bold; border: 1px solid #334155;">📍 На карте</a>
          </div>
          <div style="color: #94a3b8; font-size: 11px; margin-top: 2px;">Заброшка. 5 корпусов бывшего пансионата находятся на возвышении с красивым видом на город. Отличная локация для фото.</div>
        </div>
        <div>
          <div style="display: flex; justify-content: space-between; align-items: center;">
            <b style="color: #fff;">▪️ Колесо ОБОЗРЕНИЯ</b>
            <a href="${mapLink('Колесо обозрения')}" target="_blank" style="background: #0f172a; color: #38bdf8; padding: 3px 8px; border-radius: 6px; text-decoration: none; font-size: 10px; font-weight: bold; border: 1px solid #334155;">📍 На карте</a>
          </div>
          <div style="color: #94a3b8; font-size: 11px; margin-top: 2px;">Рекомендуем прокатиться и встретить закат на нём.</div>
        </div>
        <div>
          <div style="display: flex; justify-content: space-between; align-items: center;">
            <b style="color: #fff;">▪ Дворец Принца Ольденбургского</b>
            <a href="${mapLink('Замок принца Ольденбургского')}" target="_blank" style="background: #0f172a; color: #38bdf8; padding: 3px 8px; border-radius: 6px; text-decoration: none; font-size: 10px; font-weight: bold; border: 1px solid #334155;">📍 На карте</a>
          </div>
          <div style="color: #94a3b8; font-size: 11px; margin-top: 2px;">Колоритный замок принца - основателя курорта Гагра. Вход ~150₽ (зависит от времени).</div>
        </div>
        <div>
          <div style="display: flex; justify-content: space-between; align-items: center;">
            <b style="color: #fff;">▪️ Царский ПРИМОРСКИЙ ПАРК</b>
            <a href="${mapLink('Приморский парк')}" target="_blank" style="background: #0f172a; color: #38bdf8; padding: 3px 8px; border-radius: 6px; text-decoration: none; font-size: 10px; font-weight: bold; border: 1px solid #334155;">📍 На карте</a>
          </div>
          <div style="color: #94a3b8; font-size: 11px; margin-top: 2px;">Парк с 110 видами тропических растений. Начинается от колоннады и заканчивается причалом.</div>
        </div>
      </div>
    </div>

    <div style="background: #1e293b; border-radius: 12px; padding: 14px; margin-bottom: 12px; border: 1px solid #334155;">
      <h4 style="margin: 0 0 10px 0; font-size: 15px; color: #38bdf8;">🏃‍♀️ ЗДОРОВЬЕ</h4>
      <div style="font-size: 12px; color: #cbd5e1; line-height: 1.6; display: flex; flex-direction: column; gap: 10px;">
        <div>
          <div style="display: flex; justify-content: space-between; align-items: center;">
            <b style="color: #fff;">▪ БАЛЬНЕОЛЕЧЕБНИЦА</b>
            <a href="${mapLink('Бальнеолечебница')}" target="_blank" style="background: #0f172a; color: #38bdf8; padding: 3px 8px; border-radius: 6px; text-decoration: none; font-size: 10px; font-weight: bold; border: 1px solid #334155;">📍 На карте</a>
          </div>
          <div style="color: #94a3b8; font-size: 11px; margin-top: 2px;">Массаж Шарко, сероводородные ванны, небольшой бассейн и хамам.</div>
        </div>
        <div>
          <div style="display: flex; justify-content: space-between; align-items: center;">
            <b style="color: #fff;">▪️ Массажный центр ДЫХАНИЕ ЖИЗНИ</b>
            <a href="${mapLink('Дыхание жизни')}" target="_blank" style="background: #0f172a; color: #38bdf8; padding: 3px 8px; border-radius: 6px; text-decoration: none; font-size: 10px; font-weight: bold; border: 1px solid #334155;">📍 На карте</a>
          </div>
          <div style="color: #94a3b8; font-size: 11px; margin-top: 2px;">Большой выбор услуг, включая спортивный массаж. <i>Запись через оргов.</i></div>
        </div>
      </div>
    </div>

    <div style="background: #1e293b; border-radius: 12px; padding: 14px; margin-bottom: 12px; border: 1px solid #334155;">
      <h4 style="margin: 0 0 10px 0; font-size: 15px; color: #38bdf8;">🛍 МАГАЗИНЫ</h4>
      <div style="font-size: 12px; color: #cbd5e1; line-height: 1.6; display: flex; flex-direction: column; gap: 10px;">
        <div>
          <div style="display: flex; justify-content: space-between; align-items: center;">
            <b style="color: #fff;">▪️ Супермаркет АССОРТИ</b>
            <a href="${mapLink('Супермаркет Ассорти')}" target="_blank" style="background: #0f172a; color: #38bdf8; padding: 3px 8px; border-radius: 6px; text-decoration: none; font-size: 10px; font-weight: bold; border: 1px solid #334155;">📍 На карте</a>
          </div>
          <div style="color: #94a3b8; font-size: 11px; margin-top: 2px;">Неплохой выбор продуктов и хозтоваров. Ценник выше среднего. До 22:00.</div>
        </div>
        <div>
          <div style="display: flex; justify-content: space-between; align-items: center;">
            <b style="color: #fff;">▪️ ОСТРОВ ВКУСА (Продукты & Рыба)</b>
            <a href="${mapLink('Остров вкуса')}" target="_blank" style="background: #0f172a; color: #38bdf8; padding: 3px 8px; border-radius: 6px; text-decoration: none; font-size: 10px; font-weight: bold; border: 1px solid #334155;">📍 На карте</a>
          </div>
          <div style="color: #94a3b8; font-size: 11px; margin-top: 2px;">Хороший выбор, низкие цены. Всё по продуктам рекомендуем брать здесь. Рядом рыбный магазин. До 21:00.</div>
        </div>
        <div>
          <div style="display: flex; justify-content: space-between; align-items: center;">
            <b style="color: #fff;">▪️ Супермаркет ТЦ ГАГРА</b>
            <a href="${mapLink('ТЦ Гагра')}" target="_blank" style="background: #0f172a; color: #38bdf8; padding: 3px 8px; border-radius: 6px; text-decoration: none; font-size: 10px; font-weight: bold; border: 1px solid #334155;">📍 На карте</a>
          </div>
          <div style="color: #94a3b8; font-size: 11px; margin-top: 2px;">Обширный выбор продуктов и хозтоваров. Ценник выше среднего. До 23:00.</div>
        </div>
        <div>
          <div style="display: flex; justify-content: space-between; align-items: center;">
            <b style="color: #fff;">▪️ Магазин ДАУР</b>
            <a href="${mapLink('Магазин Даур')}" target="_blank" style="background: #0f172a; color: #38bdf8; padding: 3px 8px; border-radius: 6px; text-decoration: none; font-size: 10px; font-weight: bold; border: 1px solid #334155;">📍 На карте</a>
          </div>
          <div style="color: #94a3b8; font-size: 11px; margin-top: 2px;">Ночной магазин продуктов. Работает до 2:00 ночи.</div>
        </div>
        <div>
          <div style="display: flex; justify-content: space-between; align-items: center;">
            <b style="color: #fff;">▪️ Центральный РЫНОК</b>
            <a href="${mapLink('Центральный рынок')}" target="_blank" style="background: #0f172a; color: #38bdf8; padding: 3px 8px; border-radius: 6px; text-decoration: none; font-size: 10px; font-weight: bold; border: 1px solid #334155;">📍 На карте</a>
          </div>
          <div style="color: #94a3b8; font-size: 11px; margin-top: 2px;">Локальные продукты и сувениры. С 6:00 до 16:00 работает сельскохозяйственный оптово-розничный рынок.</div>
        </div>
      </div>
    </div>

    <div style="background: #1e293b; border-radius: 12px; padding: 14px; margin-bottom: 12px; border: 1px solid #334155;">
      <h4 style="margin: 0 0 10px 0; font-size: 15px; color: #38bdf8;">🏦 БАНКОМАТЫ (ближайшие)</h4>
      <div style="font-size: 12px; color: #cbd5e1; line-height: 1.6; display: flex; flex-direction: column; gap: 10px;">
        <div>
          <div style="display: flex; justify-content: space-between; align-items: center;">
            <b style="color: #fff;">▪️ АМРА-БАНК</b>
            <a href="${mapLink('Амра банк банкомат')}" target="_blank" style="background: #0f172a; color: #38bdf8; padding: 3px 8px; border-radius: 6px; text-decoration: none; font-size: 10px; font-weight: bold; border: 1px solid #334155;">📍 На карте</a>
          </div>
          <div style="color: #94a3b8; font-size: 11px; margin-top: 2px;">Круглосуточно (24/7).</div>
        </div>
        <div>
          <div style="display: flex; justify-content: space-between; align-items: center;">
            <b style="color: #fff;">▪️ ТЦ ГАГРА</b>
            <a href="${mapLink('ТЦ Гагра банкомат')}" target="_blank" style="background: #0f172a; color: #38bdf8; padding: 3px 8px; border-radius: 6px; text-decoration: none; font-size: 10px; font-weight: bold; border: 1px solid #334155;">📍 На карте</a>
          </div>
          <div style="color: #94a3b8; font-size: 11px; margin-top: 2px;">Доступен с 7:00 до 22:00.</div>
        </div>
      </div>
    </div>
  `;
}


// ==================== ОДНОЭКРАННАЯ ФОРМА ЗАКАЗА ВЕЛОФОРМЫ (MINI APP <-> БОТ) ====================
const KIT_APP_ITEMS = [
  { key: 'jersey', emoji: '👕', label: 'Джерси (Premium)', price: 8500, cat: 'top', tpl: '👕 Джерси: (Premium)' },
  { key: 'longsleeve', emoji: '🧥', label: 'Лонгслив (Rain)', price: 9000, cat: 'top', tpl: '🧥 Лонгслив: Rain' },
  { key: 'bibs', emoji: '🩳', label: 'Бибы (AbhazBand)', price: 8500, cat: 'bibs', tpl: '🩳 Бибы: AbhazBand' },
  { key: 'cap', emoji: '🧢', label: 'Велокепка', price: 2500, cat: 'cap', tpl: '🧢 Кепка' },
  { key: 'hoodie', emoji: '🧥', label: 'Клубная худи', price: 5500, cat: 'top', tpl: '🧥 Худи: AbhazBand' },
  { key: 'vest_summer', emoji: '🦺', label: 'Жилетка (летняя)', price: 7000, cat: 'top', tpl: '🦺 Жилетка: Летняя' },
  { key: 'vest_warm', emoji: '🦺', label: 'Жилетка (утеплённая)', price: 7500, cat: 'top', tpl: '🦺 Жилетка: Утеплённая' }
];

const KIT_APP_MEAS = {
  head: { label: 'Обхват головы', short: 'Голова (см)', ph: '58', min: 48, max: 68 },
  '1': { label: '1. Рост (1)', short: '1. Рост', ph: '178', min: 120, max: 225 },
  '2': { label: '2. Обхват груди (2)', short: '2. Грудь', ph: '96', min: 65, max: 165 },
  '3': { label: '3. Обхват талии (3)', short: '3. Талия', ph: '80', min: 50, max: 155 },
  '4': { label: '4. Обхват бёдер (4)', short: '4. Бёдра', ph: '96', min: 65, max: 165 },
  '5': { label: '5. Обхват бедра (5)', short: '5. Бедро (верх)', ph: '56', min: 35, max: 95 },
  '6': { label: '6. Обхват бедра 1 (6)', short: '6. Бедро 1 (низ)', ph: '42', min: 25, max: 80 },
  '7': { label: '7. Длина шорт (7)', short: '7. Длина шорт', ph: '45', min: 25, max: 75 },
  '8': { label: '8. Обхват руки (8)', short: '8. Рука', ph: '32', min: 18, max: 65 },
  '9': { label: '9. Длина рукава (9)', short: '9. Длина рукава', ph: '35', min: 15, max: 90 }
};

const kitAppState = {
  initialized: false,
  selected: ['jersey'],
  measurements: {},
  discountPct: 0,
  bonusBalance: 0,
  guideOpen: true,
  submitting: false,
  lastSuccess: null,
  errorMsg: ''
};

function getKitRequiredSteps(selectedKeys) {
  const hasTop = selectedKeys.some(k => KIT_APP_ITEMS.find(i => i.key === k)?.cat === 'top');
  const hasBibs = selectedKeys.some(k => KIT_APP_ITEMS.find(i => i.key === k)?.cat === 'bibs');
  const hasCap = selectedKeys.some(k => KIT_APP_ITEMS.find(i => i.key === k)?.cat === 'cap');
  const steps = [];
  if (hasCap) steps.push('head');
  const nums = new Set();
  if (hasTop) [1, 2, 3, 8, 9].forEach(n => nums.add(n));
  if (hasBibs) [1, 3, 4, 5, 6, 7].forEach(n => nums.add(n));
  Array.from(nums).sort((a, b) => a - b).forEach(n => steps.push(String(n)));
  return steps;
}

function calcKitTotalsMiniApp() {
  const subtotal = kitAppState.selected.reduce((acc, k) => {
    const it = KIT_APP_ITEMS.find(i => i.key === k);
    return acc + (it ? it.price : 0);
  }, 0);
  const pct = Math.max(0, Math.min(50, Number(kitAppState.discountPct || 0)));
  const finalTotal = Math.round(subtotal * (100 - pct) / 100);
  return { subtotal, pct, finalTotal };
}

function formatKitTemplateMiniApp() {
  const lines = [];
  KIT_APP_ITEMS.forEach(it => {
    if (!kitAppState.selected.includes(it.key)) return;
    if (it.key === 'cap') {
      lines.push(`🧢 Кепка (обхват головы): ${kitAppState.measurements.head || ''} см`);
    } else {
      lines.push(it.tpl);
    }
  });
  const reqSet = new Set(getKitRequiredSteps(kitAppState.selected));
  for (let n = 1; n <= 9; n++) {
    const sk = String(n);
    if (reqSet.has(sk) && kitAppState.measurements[sk]) {
      lines.push(`${KIT_APP_MEAS[sk].label} - ${kitAppState.measurements[sk]} см`);
    }
  }
  const { subtotal, pct, finalTotal } = calcKitTotalsMiniApp();
  if (pct > 0) {
    lines.push(`💰 Расчёт: ${finalTotal.toLocaleString('ru-RU')} ₽ (клубная скидка ${pct}%, без скидки ${subtotal.toLocaleString('ru-RU')} ₽)`);
  } else {
    lines.push(`💰 Расчёт: ${subtotal.toLocaleString('ru-RU')} ₽`);
  }
  return lines.join('\n');
}

async function initKitOrderApp() {
  const box = document.getElementById('kit-order-app');
  if (!box) return;
  if (!kitAppState.initialized) {
    kitAppState.initialized = true;
    const uid = (typeof tgUser !== 'undefined' && tgUser?.id)
      ? Number(tgUser.id)
      : Number(window.Telegram?.WebApp?.initDataUnsafe?.user?.id || 0);
    if (uid && typeof fetchUserProfile === 'function') {
      const prof = await fetchUserProfile(uid);
      if (prof) {
        kitAppState.discountPct = Number(prof.club_discount_pct || 0);
        kitAppState.bonusBalance = Number(prof.bonus_balance || 0);
        if (prof.body_measurements && typeof prof.body_measurements === 'object') {
          kitAppState.measurements = Object.assign({}, prof.body_measurements);
        }
      }
    }
  }
  renderKitOrderApp();
}

function toggleKitAppItem(key) {
  const idx = kitAppState.selected.indexOf(key);
  if (idx >= 0) {
    kitAppState.selected.splice(idx, 1);
  } else {
    kitAppState.selected.push(key);
  }
  kitAppState.errorMsg = '';
  kitAppState.lastSuccess = null;
  if (window.Telegram?.WebApp?.HapticFeedback) {
    try { window.Telegram.WebApp.HapticFeedback.selectionChanged(); } catch (e) {}
  }
  renderKitOrderApp();
}

function updateKitMeasValue(key, val) {
  kitAppState.measurements[key] = String(val || '').replace(',', '.').trim();
  kitAppState.errorMsg = '';
}

function toggleKitGuide() {
  kitAppState.guideOpen = !kitAppState.guideOpen;
  renderKitOrderApp();
}

function openSizeGuideLightbox() {
  let lb = document.getElementById('kit-size-lightbox');
  if (!lb) {
    lb = document.createElement('div');
    lb.id = 'kit-size-lightbox';
    lb.style.cssText = 'position:fixed;inset:0;background:rgba(15,23,42,0.96);z-index:25000;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:16px;';
    lb.onclick = () => { lb.style.display = 'none'; };
    lb.innerHTML = `
      <div style="width:100%;max-width:460px;display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
        <span style="color:#fff;font-weight:700;font-size:14px;">📐 Схема замеров Abhaz Band</span>
        <button style="background:#1e293b;color:#38bdf8;border:1px solid #334155;border-radius:8px;padding:6px 12px;font-weight:700;font-size:12px;cursor:pointer;">✕ Закрыть</button>
      </div>
      <img src="./assets/size_guide.jpg" alt="Схема замеров" style="max-width:100%;max-height:82vh;border-radius:12px;object-fit:contain;border:1px solid #334155;">
    `;
    document.body.appendChild(lb);
  }
  lb.style.display = 'flex';
}

function shareKitFormFromMiniApp() {
  const deepLink = 'https://t.me/AbhazBand_bot?start=kit';
  const text = 'Привет! Вот быстрая анкета для заказа клубной велоформы Abhaz Band — выбираешь позиции, вводишь замеры по схеме, и заявка сразу прилетит организатору:';
  const shareUrl = `https://t.me/share/url?url=${encodeURIComponent(deepLink)}&text=${encodeURIComponent(text)}`;
  const tg = window.Telegram && window.Telegram.WebApp;
  if (tg && typeof tg.openTelegramLink === 'function') {
    tg.openTelegramLink(shareUrl);
    return;
  }
  window.open(shareUrl, '_blank');
}

async function submitKitOrderMiniApp() {
  if (kitAppState.submitting) return;
  if (kitAppState.selected.length === 0) {
    kitAppState.errorMsg = 'Выбери хотя бы одну позицию экипировки.';
    renderKitOrderApp();
    return;
  }

  const reqSteps = getKitRequiredSteps(kitAppState.selected);
  const cleanMeas = {};
  for (const sk of reqSteps) {
    const meta = KIT_APP_MEAS[sk];
    const raw = String(kitAppState.measurements[sk] || '').replace(',', '.').trim();
    const num = parseFloat(raw);
    if (!raw || Number.isNaN(num)) {
      kitAppState.errorMsg = `Заполни поле «${meta.label}».`;
      renderKitOrderApp();
      return;
    }
    if (num < meta.min || num > meta.max) {
      kitAppState.errorMsg = `Поле «${meta.label}»: ожидается от ${meta.min} до ${meta.max} см.`;
      renderKitOrderApp();
      return;
    }
    cleanMeas[sk] = Number.isInteger(num) ? String(num) : String(num);
  }

  kitAppState.submitting = true;
  kitAppState.errorMsg = '';
  renderKitOrderApp();

  const u = (typeof tgUser !== 'undefined' && tgUser)
    ? tgUser
    : (window.Telegram?.WebApp?.initDataUnsafe?.user || {});
  const { subtotal, pct, finalTotal } = calcKitTotalsMiniApp();
  const formattedText = formatKitTemplateMiniApp();

  try {
    const res = await submitKitOrderFromWebApp({
      userId: u.id ? Number(u.id) : null,
      username: u.username || '',
      firstName: u.first_name || '',
      items: [...kitAppState.selected],
      measurements: cleanMeas,
      subtotal,
      discountPct: pct,
      finalTotal,
      formattedText
    });
    kitAppState.submitting = false;
    kitAppState.lastSuccess = { orderId: res?.orderId || null, formattedText: res?.formattedText || formattedText };
    if (typeof refreshCabinetData === 'function') {
      refreshCabinetData();
    }
    if (window.Telegram?.WebApp?.HapticFeedback) {
      try { window.Telegram.WebApp.HapticFeedback.notificationOccurred('success'); } catch (e) {}
    }
    renderKitOrderApp();
  } catch (err) {
    kitAppState.submitting = false;
    kitAppState.errorMsg = 'Ошибка отправки заявки. Попробуй ещё раз.';
    renderKitOrderApp();
  }
}

function renderKitOrderApp() {
  const box = document.getElementById('kit-order-app');
  if (!box) return;

  const { subtotal, pct, finalTotal } = calcKitTotalsMiniApp();
  const reqSteps = getKitRequiredSteps(kitAppState.selected);
  const needBody = reqSteps.some(s => s !== 'head');
  const lvlText = pct === 15 ? '🏆 VIP (−15%)' : (pct === 10 ? '🏅 Участник клуба (−10%)' : (pct > 0 ? `🏅 Скидка −${pct}%` : 'Базовый (0%)'));

  if (kitAppState.lastSuccess) {
    const ordTag = kitAppState.lastSuccess.orderId ? ` #${kitAppState.lastSuccess.orderId}` : '';
    box.innerHTML = `
      <div style="background:linear-gradient(135deg,#1e293b 0%,#0f172a 100%);border:1px solid #10b981;border-radius:14px;padding:16px;margin-bottom:14px;">
        <div style="font-size:16px;font-weight:700;color:#10b981;margin-bottom:8px;">✅ Заявка${ordTag} отправлена!</div>
        <p style="font-size:12px;color:#cbd5e1;margin:0 0 10px 0;line-height:1.4;">
          Замеры сохранены в твоём Личном кабинете (синхронизировано с ботом). Организатор (@Piti4) скоро свяжется для подтверждения дизайна.
        </p>
        <pre style="background:#0f172a;border:1px solid #334155;border-radius:10px;padding:10px;font-size:11px;color:#e2e8f0;white-space:pre-wrap;margin:0 0 12px 0;">${kitAppState.lastSuccess.formattedText.replace(/</g, '&lt;')}</pre>
        <div style="display:flex;gap:8px;">
          <button onclick="kitAppState.lastSuccess=null;renderKitOrderApp();" class="btn" style="flex:1;padding:10px 0;font-size:12px;">👕 Новый заказ</button>
          <button onclick="shareKitFormFromMiniApp()" class="btn btn-secondary" style="flex:1;padding:10px 0;font-size:12px;">📤 Поделиться</button>
        </div>
      </div>
    `;
    return;
  }

  const itemsHtml = KIT_APP_ITEMS.map(it => {
    const active = kitAppState.selected.includes(it.key);
    return `
      <div onclick="toggleKitAppItem('${it.key}')" style="display:flex;justify-content:space-between;align-items:center;padding:10px 12px;border-radius:10px;margin-bottom:6px;cursor:pointer;background:${active ? 'rgba(56,189,248,0.14)' : '#0f172a'};border:1px solid ${active ? '#38bdf8' : '#334155'};">
        <div style="display:flex;align-items:center;gap:8px;">
          <span style="font-size:14px;">${active ? '✅' : '⬜'}</span>
          <span style="font-size:13px;color:#fff;font-weight:${active ? '700' : '500'};">${it.emoji} ${it.label}</span>
        </div>
        <span style="font-size:12px;color:${active ? '#38bdf8' : '#94a3b8'};font-weight:700;">${it.price.toLocaleString('ru-RU')} ₽</span>
      </div>
    `;
  }).join('');

  const measInputsHtml = reqSteps.map(sk => {
    const meta = KIT_APP_MEAS[sk];
    const val = kitAppState.measurements[sk] || '';
    return `
      <div style="background:#0f172a;border:1px solid #334155;border-radius:10px;padding:8px 10px;">
        <label style="display:block;font-size:11px;color:#94a3b8;margin-bottom:4px;">${meta.short}</label>
        <input type="number" inputmode="decimal" step="0.5" value="${val}" placeholder="${meta.ph}"
          oninput="updateKitMeasValue('${sk}', this.value)"
          style="width:100%;box-sizing:border-box;background:#1e293b;color:#fff;border:1px solid #475569;border-radius:7px;padding:7px 8px;font-size:14px;font-weight:700;outline:none;">
      </div>
    `;
  }).join('');

  box.innerHTML = `
    <div style="background:linear-gradient(135deg,#1e293b 0%,#0f172a 100%);border:1px solid #334155;border-radius:14px;padding:14px;margin-bottom:12px;">
      <div style="margin-bottom:8px;">
        <span class="badge" style="background:#38bdf8;color:#0f172a;font-size:10px;">ЗАКАЗ ЭКИПИРОВКИ</span>
        <h3 style="margin:4px 0 0 0;font-size:17px;color:#fff;">👕 Клубная форма Abhaz Band</h3>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;font-size:11px;color:#cbd5e1;">
        <span style="background:rgba(56,189,248,0.12);border:1px solid rgba(56,189,248,0.3);padding:3px 8px;border-radius:6px;">${lvlText}</span>
        ${kitAppState.bonusBalance > 0 ? `<span style="background:rgba(16,185,129,0.12);border:1px solid rgba(16,185,129,0.3);padding:3px 8px;border-radius:6px;color:#4cd964;">💰 Бонусы: ${kitAppState.bonusBalance.toLocaleString('ru-RU')} ₽</span>` : ''}
      </div>
    </div>

    <div style="background:#1e293b;border:1px solid #334155;border-radius:14px;padding:12px;margin-bottom:12px;">
      <div style="font-size:12px;font-weight:700;color:#94a3b8;text-transform:uppercase;margin-bottom:8px;">1. Выбери позиции</div>
      ${itemsHtml}
    </div>

    ${reqSteps.length > 0 ? `
      <div style="background:#1e293b;border:1px solid #334155;border-radius:14px;padding:12px;margin-bottom:12px;">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
          <div style="font-size:12px;font-weight:700;color:#94a3b8;text-transform:uppercase;">2. Замеры в см (${reqSteps.length} шт.)</div>
          ${needBody ? `<button onclick="toggleKitGuide()" style="background:transparent;color:#38bdf8;border:none;font-size:11px;font-weight:700;cursor:pointer;">${kitAppState.guideOpen ? 'Скрыть схему ▲' : 'Показать схему ▼'}</button>` : ''}
        </div>
        ${needBody && kitAppState.guideOpen ? `
          <div onclick="openSizeGuideLightbox()" style="margin-bottom:10px;cursor:pointer;position:relative;">
            <img src="./assets/size_guide.jpg" alt="Схема замеров" style="width:100%;border-radius:10px;border:1px solid #334155;display:block;">
            <span style="position:absolute;right:8px;bottom:8px;background:rgba(15,23,42,0.85);color:#38bdf8;font-size:10px;font-weight:700;padding:3px 7px;border-radius:6px;">🔍 Увеличить</span>
          </div>
        ` : ''}
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
          ${measInputsHtml}
        </div>
      </div>
    ` : ''}

    <div style="background:#1e293b;border:1px solid #38bdf8;border-radius:14px;padding:14px;margin-bottom:14px;">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
        <span style="font-size:13px;color:#cbd5e1;">Итого к оплате:</span>
        <div style="text-align:right;">
          ${pct > 0 ? `<span style="font-size:12px;color:#94a3b8;text-decoration:line-through;margin-right:6px;">${subtotal.toLocaleString('ru-RU')} ₽</span>` : ''}
          <span style="font-size:18px;font-weight:800;color:#4cd964;">${finalTotal.toLocaleString('ru-RU')} ₽</span>
        </div>
      </div>
      ${kitAppState.errorMsg ? `<div style="color:#ef4444;font-size:12px;margin-bottom:10px;font-weight:600;">⚠️ ${kitAppState.errorMsg}</div>` : ''}
      <button onclick="submitKitOrderMiniApp()" ${kitAppState.submitting ? 'disabled' : ''} class="btn" style="width:100%;padding:12px 0;font-size:14px;font-weight:700;">
        ${kitAppState.submitting ? '⏳ Отправляем заявку...' : '🚀 Отправить заявку на велоформу'}
      </button>
    </div>
  `;
}

document.addEventListener('DOMContentLoaded', () => {
  setTimeout(() => { initKitOrderApp(); }, 150);
});


// ==================== ЕДИНЫЙ ЛИЧНЫЙ КАБИНЕТ (СИНХРОНИЗАЦИЯ MINI APP <-> БОТ) ====================
const CABINET_REGIONS = [
  { key: 'sochi_abhazia', label: '🌴 Абхазия / Сочи' },
  { key: 'msk', label: '🏙 Москва и МО' },
  { key: 'spb', label: '⚓ Санкт-Петербург' },
  { key: 'krasnodar', label: '☀️ Краснодар / Юг' },
  { key: 'other', label: '🌍 Другой регион' }
];

const CABINET_PROFILES = [
  { key: 'road', label: '🛣️ Шоссе' },
  { key: 'gravel', label: '🪨 Гравел' },
  { key: 'mtb', label: '🚵 МТБ' }
];

const CABINET_DIGEST_TOPICS = [
  { key: 'road', label: '🛣️ Шоссе' },
  { key: 'gravel', label: '🪨 Гравел' },
  { key: 'local_clubs', label: '📍 Клубы региона' },
  { key: 'online', label: '💻 Станок и Онлайн' },
  { key: 'nutrition', label: '🥗 Питание' },
  { key: 'tech', label: '⚙️ Железо и тесты' },
  { key: 'photo', label: '📸 Фото' },
  { key: 'deals', label: '🏷️ Акции' }
];

const CABINET_DIGEST_HOURS = [8, 10, 12, 18, 21];

const KIT_STATUS_META = {
  new: { label: '🆕 Новый', color: '#38bdf8' },
  confirmed: { label: '✅ Подтверждён', color: '#4cd964' },
  in_production: { label: '🧵 В пошиве', color: '#f59e0b' },
  ready: { label: '📦 Готов', color: '#10b981' },
  cancelled: { label: '❌ Отменён', color: '#ef4444' }
};

const cabinetState = {
  loaded: false,
  isSubscriber: null,
  userId: 0,
  profile: null,
  bonusTxs: [],
  slotPayments: [],
  kitOrders: [],
  counts: { reminders: 0, buddies: 0 },
  activeSubTab: 'cab-camp',
  saveToast: ''
};

function _getCabinetUser() {
  if (typeof tgUser !== 'undefined' && tgUser && tgUser.id) return tgUser;
  return window.Telegram?.WebApp?.initDataUnsafe?.user || {};
}

function _parseJsonArraySafe(val, fallback) {
  if (Array.isArray(val)) return val;
  if (typeof val === 'string') {
    try {
      const p = JSON.parse(val);
      if (Array.isArray(p)) return p;
    } catch (e) {}
  }
  return fallback;
}

function _fmtDateShortRu(isoStr) {
  if (!isoStr) return '';
  try {
    const d = new Date(isoStr);
    const dd = String(d.getDate()).padStart(2, '0');
    const mm = String(d.getMonth() + 1).padStart(2, '0');
    return `${dd}.${mm}`;
  } catch (e) {
    return '';
  }
}

function _escHtmlCab(s) {
  return String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

async function initCabinetApp() {
  const headerEl = document.getElementById('cabinet-profile-header');
  if (!headerEl) return;
  await refreshCabinetData();
}

function _parseJsonObjSafe(raw, fallbackObj) {
  if (raw && typeof raw === 'object' && !Array.isArray(raw)) return raw;
  if (typeof raw === 'string') {
    try {
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) return parsed;
    } catch (e) {}
  }
  return fallbackObj || {};
}

function computeClientGamification(rawGam, fallbackXp) {
  const levels = (typeof CLUB_LEVELS !== 'undefined' && Array.isArray(CLUB_LEVELS) && CLUB_LEVELS.length)
    ? CLUB_LEVELS
    : [
        { level: 1, name: 'Гость', minXp: 0, cashbackPct: 0, color: '#cbd5e1', bg: 'rgba(148,163,184,0.16)', border: '#475569' },
        { level: 2, name: 'Свой в пачке', minXp: 300, cashbackPct: 3, color: '#38bdf8', bg: 'rgba(56,189,248,0.18)', border: 'rgba(56,189,248,0.45)' },
        { level: 3, name: 'Райдер Банды', minXp: 1500, cashbackPct: 5, color: '#4cd964', bg: 'rgba(16,185,129,0.18)', border: 'rgba(16,185,129,0.45)' },
        { level: 4, name: 'Горный Король', minXp: 4500, cashbackPct: 7, color: '#f59e0b', bg: 'rgba(245,158,11,0.18)', border: 'rgba(245,158,11,0.45)' },
        { level: 5, name: 'Легенда Abhaz Band', minXp: 10000, cashbackPct: 10, color: '#fbbf24', bg: 'rgba(251,191,36,0.22)', border: 'rgba(251,191,36,0.6)' }
      ];

  const src = (rawGam && typeof rawGam === 'object') ? rawGam : {};
  const totalXp = Math.max(0, Math.round(Number(src.total_xp ?? fallbackXp ?? 0) || 0));
  const branchProgress = _parseJsonObjSafe(src.branch_progress, {});
  const unlockedStages = _parseJsonObjSafe(src.unlocked_stages, {});
  const specialBadges = _parseJsonArraySafe(src.special_badges, []);

  let curLevel = levels[0];
  let nextLevel = levels[1] || null;
  for (let i = 0; i < levels.length; i++) {
    if (totalXp >= levels[i].minXp) {
      curLevel = levels[i];
      nextLevel = levels[i + 1] || null;
    } else {
      break;
    }
  }

  const xpToNext = nextLevel ? Math.max(0, nextLevel.minXp - totalXp) : 0;
  let progressPct = 100;
  if (nextLevel) {
    const span = Math.max(1, nextLevel.minXp - curLevel.minXp);
    progressPct = Math.max(0, Math.min(100, Math.round(((totalXp - curLevel.minXp) / span) * 100)));
  }

  return {
    total_xp: totalXp,
    current_level: curLevel,
    next_level: nextLevel,
    xp_to_next: xpToNext,
    progress_pct: progressPct,
    branch_progress: branchProgress,
    unlocked_stages: unlockedStages,
    special_badges: specialBadges
  };
}

window.__expandedAchBranches = window.__expandedAchBranches || {};

function toggleAchievementBranch(branchId) {
  window.__expandedAchBranches[branchId] = !window.__expandedAchBranches[branchId];
  renderCabinetAchievementsTab();
}

function openCabinetAchievementsTab() {
  const btn = document.getElementById('cab-btn-achievements');
  switchCabinetSubTab('cab-achievements', btn || null);
}

async function refreshCabinetData() {
  const u = _getCabinetUser();
  const uid = u && u.id ? Number(u.id) : 0;
  cabinetState.userId = uid;

  if (uid) {
    const [prof, bTxs, sPays, kOrds, cnts, sbGam, apiCab] = await Promise.all([
      typeof fetchUserProfile === 'function' ? fetchUserProfile(uid) : Promise.resolve(null),
      typeof fetchUserBonusTransactions === 'function' ? fetchUserBonusTransactions(uid, 15) : Promise.resolve([]),
      typeof fetchUserSlotPayments === 'function' ? fetchUserSlotPayments(uid, 15) : Promise.resolve([]),
      typeof fetchUserKitOrders === 'function' ? fetchUserKitOrders(uid, 15) : Promise.resolve([]),
      typeof fetchUserActivityCounts === 'function' ? fetchUserActivityCounts(uid) : Promise.resolve({ reminders: 0, buddies: 0 }),
      typeof fetchUserGamification === 'function' ? fetchUserGamification(uid) : Promise.resolve(null),
      typeof fetchCabinetFromApi === 'function' ? fetchCabinetFromApi().catch(() => null) : Promise.resolve(null)
    ]);
    cabinetState.isSubscriber = Boolean(prof);
    cabinetState.profile = prof || {
      user_id: uid,
      first_name: u.first_name || 'Райдер',
      username: u.username || '',
      region: 'sochi_abhazia',
      riding_profiles: ['road', 'gravel'],
      digest_enabled: true,
      digest_hour: 10,
      digest_topics: ['road', 'gravel', 'local_clubs', 'online', 'tech'],
      club_discount_pct: 0,
      bonus_balance: 0,
      body_measurements: {},
      club_xp: 0,
      achievements: []
    };
    const apiGam = (apiCab && apiCab.gamification && typeof apiCab.gamification === 'object') ? apiCab.gamification : null;
    const rawGam = (apiGam && Number(apiGam.total_xp || 0) >= Number(sbGam?.total_xp || 0)) ? apiGam : (sbGam || apiGam);
    cabinetState.gamification = computeClientGamification(rawGam, cabinetState.profile?.club_xp || 0);
    cabinetState.bonusTxs = bTxs || [];
    cabinetState.slotPayments = sPays || [];
    cabinetState.kitOrders = kOrds || [];
    cabinetState.counts = cnts || { reminders: 0, buddies: 0 };

    // Синхронизируем скидку и замеры с формой заказа экипа
    if (typeof kitAppState !== 'undefined' && cabinetState.profile) {
      kitAppState.discountPct = Number(cabinetState.profile.club_discount_pct || 0);
      kitAppState.bonusBalance = Number(cabinetState.profile.bonus_balance || 0);
      if (cabinetState.profile.body_measurements && typeof cabinetState.profile.body_measurements === 'object') {
        kitAppState.measurements = Object.assign({}, cabinetState.profile.body_measurements, kitAppState.measurements);
      }
    }
  } else {
    cabinetState.isSubscriber = false;
    cabinetState.profile = {
      first_name: 'Гость',
      region: 'sochi_abhazia',
      riding_profiles: ['road', 'gravel'],
      digest_enabled: true,
      digest_hour: 10,
      digest_topics: ['road', 'gravel'],
      club_discount_pct: 0,
      bonus_balance: 0,
      body_measurements: {},
      club_xp: 0,
      achievements: []
    };
    cabinetState.gamification = computeClientGamification(null, 0);
  }

  cabinetState.loaded = true;
  renderCabinetHeader();
  renderSlotPaymentsSummary();
  renderCabinetAchievementsTab();
  renderCabinetKitTab();
  if (typeof buddyAppState !== 'undefined' && !buddyAppState.region) {
    buddyAppState.region = cabinetState.profile?.region || 'sochi_abhazia';
  }
  if (cabinetState.activeSubTab === 'cab-buddies' && typeof loadAndRenderCabinetBuddies === 'function') {
    loadAndRenderCabinetBuddies();
  }
  renderCabinetSettingsTab();
}

function switchCabinetSubTab(subId, btnEl) {
  cabinetState.activeSubTab = subId;
  document.querySelectorAll('.cab-sub-content').forEach(el => {
    el.style.display = (el.id === subId) ? 'block' : 'none';
  });
  const bar = btnEl ? btnEl.parentElement : null;
  if (bar) {
    bar.querySelectorAll('.sub-tab-btn').forEach(b => b.classList.remove('active'));
    btnEl.classList.add('active');
  }
  if (window.Telegram?.WebApp?.HapticFeedback) {
    try { window.Telegram.WebApp.HapticFeedback.selectionChanged(); } catch (e) {}
  }
  if (subId === 'cab-achievements') renderCabinetAchievementsTab();
  if (subId === 'cab-kit') renderCabinetKitTab();
  if (subId === 'cab-shops') loadAndRenderCabinetShops();
  if (subId === 'cab-buddies') loadAndRenderCabinetBuddies();
  if (subId === 'cab-settings') renderCabinetSettingsTab();
}

function renderCabinetHeader() {
  const el = document.getElementById('cabinet-profile-header');
  if (!el) return;
  const p = cabinetState.profile || {};
  const u = _getCabinetUser();
  const displayName = (p.first_name || u.first_name || 'Райдер').trim();
  const bonusBal = Number(p.bonus_balance || 0);
  const regObj = CABINET_REGIONS.find(r => r.key === (p.region || 'sochi_abhazia')) || CABINET_REGIONS[0];
  const profs = _parseJsonArraySafe(p.riding_profiles, ['road', 'gravel']);
  const profShort = profs.map(k => (k === 'road' ? 'Шоссе' : k === 'gravel' ? 'Гравел' : 'МТБ')).join(' • ');

  const gam = cabinetState.gamification || computeClientGamification(null, p.club_xp || 0);
  const lvl = gam.current_level;
  const nxt = gam.next_level;
  const levelIcon = lvl.level >= 5 ? '👑' : (lvl.level >= 4 ? '⛰' : (lvl.level >= 3 ? '🔥' : (lvl.level >= 2 ? '⚡' : '🚴')));
  const statusBadge = {
    txt: `${levelIcon} ${lvl.name} • ${lvl.cashbackPct}%`,
    bg: lvl.bg || 'rgba(148,163,184,0.16)',
    col: lvl.color || '#cbd5e1',
    brd: lvl.border || '#475569'
  };

  const xpLineText = nxt
    ? `${_formatRubSpaces(gam.total_xp)} / ${_formatRubSpaces(nxt.minXp)} XP до уровня «${_escHtmlCab(nxt.name)}»`
    : `${_formatRubSpaces(gam.total_xp)} XP • Максимальный уровень 👑`;

  el.innerHTML = `
    <div style="background:linear-gradient(135deg,#1e293b 0%,#0f172a 100%);border:1px solid #334155;border-radius:16px;padding:14px;margin-bottom:12px;box-shadow:0 6px 18px rgba(0,0,0,0.22);">
      <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;margin-bottom:10px;">
        <div>
          <div style="font-size:11px;color:#94a3b8;font-weight:600;">ЛИЧНЫЙ КАБИНЕТ ABHAZ BAND</div>
          <h2 style="margin:2px 0 0 0;font-size:19px;color:#fff;">👤 ${_escHtmlCab(displayName)}</h2>
        </div>
        <span onclick="openCabinetAchievementsTab()" style="background:${statusBadge.bg};color:${statusBadge.col};border:1px solid ${statusBadge.brd};font-size:11px;font-weight:700;padding:4px 9px;border-radius:8px;white-space:nowrap;cursor:pointer;">${statusBadge.txt}</span>
      </div>

      <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
        <div onclick="openBonusHistoryModal()" style="background:#0f172a;border:1px solid #334155;border-radius:10px;padding:9px 11px;cursor:pointer;">
          <div style="font-size:10px;color:#94a3b8;margin-bottom:2px;">💰 Бонусный счёт ›</div>
          <div style="font-size:16px;font-weight:800;color:#4cd964;">${bonusBal.toLocaleString('ru-RU')} ₽</div>
          <div class="bonus-rule-note">Списание до 20% от чека</div>
        </div>
        <div onclick="switchCabinetSubTab('cab-settings', document.getElementById('cab-btn-settings'))" style="background:#0f172a;border:1px solid #334155;border-radius:10px;padding:9px 11px;cursor:pointer;">
          <div style="font-size:10px;color:#94a3b8;margin-bottom:2px;">${regObj.label}</div>
          <div style="font-size:12px;font-weight:700;color:#e2e8f0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">🚴 ${_escHtmlCab(profShort || 'Шоссе')}</div>
          <div class="bonus-rule-note">Кэшбэк уровня: ${lvl.cashbackPct}%</div>
        </div>
      </div>

      <div class="xp-progress-block" onclick="openCabinetAchievementsTab()">
        <div class="xp-progress-top">
          <span>⚡ Клубный опыт: <b style="color:#38bdf8;">${_formatRubSpaces(gam.total_xp)} XP</b></span>
          <span style="color:#fbbf24;font-weight:700;">🏆 Ачивки ›</span>
        </div>
        <div class="xp-progress-track">
          <div class="xp-progress-fill" style="width:${gam.progress_pct}%;"></div>
        </div>
        <div class="xp-progress-caption">
          <span>${xpLineText}</span>
          <span>XP не сгорает</span>
        </div>
      </div>

      ${cabinetState.isSubscriber === false ? `
        <div style="margin-top:10px;padding-top:10px;border-top:1px solid rgba(56,189,248,0.25);">
          <button onclick="openBotOnboardingFromMiniApp()" class="btn" style="width:100%;padding:9px 0;font-size:12px;background:linear-gradient(135deg,#0284c7 0%,#0ea5e9 100%);">
            🤖 Запустить помощника и забрать +1 000 ₽
          </button>
        </div>
      ` : ''}
    </div>
  `;
}

function renderCabinetAchievementsTab() {
  const container = document.getElementById('cab-achievements');
  if (!container) return;

  const branches = (typeof ACHIEVEMENT_BRANCHES !== 'undefined' && Array.isArray(ACHIEVEMENT_BRANCHES))
    ? ACHIEVEMENT_BRANCHES
    : [];
  const levels = (typeof CLUB_LEVELS !== 'undefined' && Array.isArray(CLUB_LEVELS))
    ? CLUB_LEVELS
    : [];
  const gam = cabinetState.gamification || computeClientGamification(null, cabinetState.profile?.club_xp || 0);
  const bp = gam.branch_progress || {};
  const us = gam.unlocked_stages || {};
  const specialBadges = Array.isArray(gam.special_badges) ? gam.special_badges : [];

  let totalUnlockedCount = 0;
  let totalStagesCount = 0;
  branches.forEach((b) => {
    totalStagesCount += (b.stages || []).length;
    const arr = Array.isArray(us[b.id]) ? us[b.id] : [];
    totalUnlockedCount += arr.length;
  });

  const levelsStripHtml = levels.map((lvl) => {
    const isCur = lvl.level === gam.current_level.level;
    const isPassed = lvl.level < gam.current_level.level;
    const cls = isCur ? 'current' : (isPassed ? 'passed' : '');
    return `<span class="ach-level-chip ${cls}">${lvl.name} • ${lvl.cashbackPct}%</span>`;
  }).join('');

  const branchesHtml = branches.map((b) => {
    const progressVal = Math.max(0, Number(bp[b.id] || 0));
    const unlockedSet = new Set((Array.isArray(us[b.id]) ? us[b.id] : []).map(Number));
    const stages = b.stages || [];

    // Находим последнюю открытую ступень и следующую неоткрытую
    let highestUnlocked = null;
    let nextStage = null;
    for (const st of stages) {
      if (unlockedSet.has(Number(st.stage))) {
        highestUnlocked = st;
      } else if (!nextStage) {
        nextStage = st;
      }
    }

    const starsHtml = stages.map((st) => {
      const on = unlockedSet.has(Number(st.stage));
      return `<span class="${on ? 'ach-star-on' : 'ach-star-off'}">${on ? '★' : '☆'}</span>`;
    }).join('');

    let barPct = 100;
    let metaLeft = 'Все 5 ступеней открыты 👑';
    if (nextStage) {
      const targetNum = Math.max(1, Number(nextStage.target || 1));
      barPct = Math.max(0, Math.min(100, Math.round((progressVal / targetNum) * 100)));
      if (b.unit === 'rub') {
        metaLeft = nextStage.stage === 1 && progressVal === 0
          ? '0 / 1-я покупка'
          : `${_formatRubSpaces(progressVal)} / ${_formatRubSpaces(targetNum)} ₽`;
      } else {
        metaLeft = `${_formatRubSpaces(progressVal)} / ${_formatRubSpaces(targetNum)}`;
      }
    }

    const isExpanded = Boolean(window.__expandedAchBranches && window.__expandedAchBranches[b.id]);
    const stagesListHtml = isExpanded ? `
      <div class="ach-stages-list">
        ${stages.map((st) => {
          const isOn = unlockedSet.has(Number(st.stage));
          return `
            <div class="ach-stage-row ${isOn ? 'unlocked' : 'locked'}">
              <div>
                <div style="font-weight:700;">${isOn ? '✅' : '🔒'} ${st.stage}. ${_escHtmlCab(st.title)}</div>
                <div style="font-size:11px;color:#94a3b8;margin-top:2px;">Условие: ${_escHtmlCab(st.conditionLabel || String(st.target))}</div>
              </div>
              <span class="ach-stage-xp">+${_formatRubSpaces(st.xpReward)} XP</span>
            </div>
          `;
        }).join('')}
      </div>
    ` : '';

    return `
      <div class="ach-branch-card ${isExpanded ? 'expanded' : ''}">
        <div class="ach-branch-head" onclick="toggleAchievementBranch('${b.id}')">
          <div class="ach-branch-top">
            <div>
              <div class="ach-branch-title"><span>${b.icon}</span><span>${_escHtmlCab(b.title)}</span></div>
              <div class="ach-branch-rank ${highestUnlocked ? '' : 'empty'}">
                ${highestUnlocked ? _escHtmlCab(highestUnlocked.title) : 'Ещё не открыто'}
              </div>
            </div>
            <div class="ach-stars" title="${unlockedSet.size} из ${stages.length}">${starsHtml}</div>
          </div>
          <div class="ach-branch-bar-track">
            <div class="ach-branch-bar-fill" style="width:${barPct}%;"></div>
          </div>
          <div class="ach-branch-meta">
            <span>${metaLeft}</span>
            <span>${isExpanded ? 'Скрыть ступени ▲' : 'Все 5 ступеней ▼'}</span>
          </div>
        </div>
        ${stagesListHtml}
      </div>
    `;
  }).join('');

  const specialHtml = specialBadges.length > 0 ? `
    <div class="ach-special-section">
      <div style="font-size:12px;font-weight:800;color:#fbbf24;margin-bottom:4px;">✨ Спец-ачивки Abhaz Band</div>
      <div>
        ${specialBadges.map((b) => {
          const lbl = typeof b === 'string' ? b : (b?.title || b?.name || 'Спец-ачивка');
          return `<span class="ach-special-pill">🏅 ${_escHtmlCab(lbl)}</span>`;
        }).join('')}
      </div>
    </div>
  ` : '';

  container.innerHTML = `
    <div class="ach-summary-card">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
        <div>
          <div style="font-size:11px;color:#94a3b8;font-weight:600;">КЛУБНЫЙ ПРОГРЕСС ABHAZ BAND</div>
          <div style="font-size:16px;font-weight:800;color:#fff;margin-top:2px;">🏆 ${_escHtmlCab(gam.current_level.name)} • ${gam.current_level.cashbackPct}%</div>
        </div>
        <div style="text-align:right;">
          <div style="font-size:14px;font-weight:800;color:#38bdf8;">${_formatRubSpaces(gam.total_xp)} XP</div>
          <div style="font-size:11px;color:#fbbf24;">Открыто: ${totalUnlockedCount} / ${totalStagesCount}</div>
        </div>
      </div>
      <div style="font-size:11px;color:#94a3b8;margin-top:6px;line-height:1.35;">
        Опыт растёт за кемпы, выезды, гонки, апгрейды, мерч и друзей — и никогда не сгорает. Нажми на любую ветку, чтобы увидеть все 5 ступеней.
      </div>
      <div class="ach-levels-strip">${levelsStripHtml}</div>
    </div>

    ${branchesHtml}
    ${specialHtml}
  `;
}

function renderSlotPaymentsSummary() {
  const box = document.getElementById('slot-payments-summary');
  if (!box) return;
  if (!activeUserSlot) {
    box.innerHTML = '';
    return;
  }
  const tariffRaw = (activeUserSlot.tariff_note || '').trim();
  const isExempt = Boolean(
    activeUserSlot.payment_exempt === true ||
    tariffRaw.toLowerCase().includes('без оплаты') ||
    tariffRaw.toLowerCase().includes('payment_exempt')
  );
  if (isExempt) {
    box.innerHTML = '';
    return;
  }

  const tot = Number(activeUserSlot.total_amount || 0);
  const paid = Number(activeUserSlot.paid_amount || 0);
  if (tot <= 0 && paid <= 0) {
    box.innerHTML = '';
    return;
  }

  const rem = tot > 0 ? Math.max(0, tot - paid) : 0;
  const pct = tot > 0 ? Math.min(100, Math.round((paid / tot) * 100)) : 100;
  const relatedPays = (cabinetState.slotPayments || []).filter(p =>
    (activeUserSlot.id && Number(p.user_slot_id) === Number(activeUserSlot.id)) ||
    (p.slot_id && p.slot_id === activeUserSlot.slot_id)
  );

  const historyHtml = relatedPays.length > 0 ? `
    <div style="margin-top:8px;padding-top:8px;border-top:1px solid #334155;font-size:11px;color:#94a3b8;">
      ${relatedPays.slice(0, 4).map(p => {
        const amt = Number(p.amount || 0);
        const sign = amt >= 0 ? `+${amt.toLocaleString('ru-RU')}` : `−${Math.abs(amt).toLocaleString('ru-RU')}`;
        return `<div style="display:flex;justify-content:space-between;margin-top:3px;"><span>${_fmtDateShortRu(p.created_at)} • ${_escHtmlCab(p.note || 'Оплата')}</span><b style="color:${amt >= 0 ? '#4cd964' : '#ef4444'};">${sign} ₽</b></div>`;
      }).join('')}
    </div>
  ` : '';

  box.innerHTML = `
    <div style="background:#1e293b;border:1px solid ${rem === 0 && tot > 0 ? '#10b981' : '#334155'};border-radius:12px;padding:12px;margin-bottom:14px;">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
        <span style="font-size:12px;font-weight:700;color:#fff;">💳 Оплата по слоту</span>
        ${tariffRaw ? `<span style="font-size:10px;color:#38bdf8;background:rgba(56,189,248,0.12);padding:2px 7px;border-radius:6px;">${_escHtmlCab(tariffRaw)}</span>` : ''}
      </div>
      ${tot > 0 ? `
        <div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:4px;font-size:12px;color:#cbd5e1;margin-bottom:6px;">
          ${rem === 0
            ? `<span>Статус: <b style="color:#4cd964;">Оплачено полностью ✅</b></span><span><b>${paid.toLocaleString('ru-RU')} ₽</b></span>`
            : `<span>Внесено: <b style="color:#4cd964;">${paid.toLocaleString('ru-RU')} ₽</b> из <b>${tot.toLocaleString('ru-RU')} ₽</b> • Остаток: <b style="color:#fbbf24;">${rem.toLocaleString('ru-RU')} ₽</b></span>`
          }
        </div>
        <div style="height:6px;background:#0f172a;border-radius:999px;overflow:hidden;">
          <div style="height:100%;width:${pct}%;background:${rem === 0 ? '#10b981' : '#38bdf8'};"></div>
        </div>
      ` : `
        <div style="font-size:12px;color:#cbd5e1;">Внесено: <b style="color:#4cd964;">${paid.toLocaleString('ru-RU')} ₽</b></div>
      `}
      ${historyHtml}
    </div>
  `;
}

function jumpToKitFormFromCabinet() {
  const shopNavBtn = document.querySelector(".tab-bar .tab-item[onclick*='shop-tab']");
  if (typeof switchTab === 'function') {
    switchTab('shop-tab', shopNavBtn || undefined);
  }
  const abhazBtn = document.querySelector("#shop-tab .sub-tab-btn");
  if (typeof switchShopSubTab === 'function') {
    switchShopSubTab('shop-abhazband', abhazBtn || undefined);
  }
  if (typeof initKitOrderApp === 'function') {
    initKitOrderApp();
  }
}

function renderCabinetKitTab() {
  const box = document.getElementById('cab-kit');
  if (!box) return;

  const p = cabinetState.profile || {};
  const savedMeas = (p.body_measurements && typeof p.body_measurements === 'object') ? p.body_measurements : {};
  const measKeys = ['head', '1', '2', '3', '4', '5', '6', '7', '8', '9'].filter(k => savedMeas[k]);

  const measHtml = measKeys.length > 0 ? `
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-bottom:12px;">
      ${measKeys.map(k => {
        const meta = KIT_APP_MEAS[k];
        return `
          <div style="background:#0f172a;border:1px solid #334155;border-radius:8px;padding:7px 9px;display:flex;justify-content:space-between;align-items:center;">
            <span style="font-size:11px;color:#94a3b8;">${meta ? meta.short : k}</span>
            <b style="font-size:12px;color:#fff;">${_escHtmlCab(savedMeas[k])} см</b>
          </div>
        `;
      }).join('')}
    </div>
  ` : `
    <p style="font-size:12px;color:#94a3b8;margin:0 0 12px 0;line-height:1.4;">
      Замеры пока не сохранены. Заполни их один раз при заказе формы — они автоматически подтянутся и в боте, и в мини-аппе.
    </p>
  `;

  const orders = cabinetState.kitOrders || [];
  const ordersHtml = orders.length > 0 ? orders.map(ord => {
    const stMeta = KIT_STATUS_META[ord.status] || { label: ord.status || 'Новый', color: '#38bdf8' };
    const itemKeys = _parseJsonArraySafe(ord.items, []);
    const itemNames = itemKeys.map(k => {
      const it = KIT_APP_ITEMS.find(x => x.key === k);
      return it ? `${it.emoji} ${it.label}` : k;
    }).join(', ');
    return `
      <div style="background:#0f172a;border:1px solid #334155;border-radius:10px;padding:10px 12px;margin-bottom:8px;">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
          <b style="font-size:13px;color:#fff;">Заказ #${ord.id} • ${_fmtDateShortRu(ord.created_at)}</b>
          <span style="font-size:10px;font-weight:700;color:${stMeta.color};">${stMeta.label}</span>
        </div>
        <div style="font-size:12px;color:#cbd5e1;margin-bottom:4px;">${_escHtmlCab(itemNames || 'Клубная форма')}</div>
        <div style="font-size:12px;color:#4cd964;font-weight:700;">
          💰 ${Number(ord.final_total || 0).toLocaleString('ru-RU')} ₽
          ${Number(ord.discount_pct || 0) > 0 ? `<span style="color:#94a3b8;font-weight:400;font-size:11px;"> (скидка −${ord.discount_pct}%)</span>` : ''}
        </div>
      </div>
    `;
  }).join('') : `
    <p style="font-size:12px;color:#94a3b8;margin:0;">Оформленных заказов велоформы пока нет.</p>
  `;

  box.innerHTML = `
    <div style="background:#1e293b;border:1px solid #334155;border-radius:14px;padding:14px;margin-bottom:12px;">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
        <h3 style="margin:0;font-size:15px;color:#fff;">📏 Мои замеры</h3>
        <span style="font-size:11px;color:#38bdf8;">${measKeys.length > 0 ? `${measKeys.length} точек` : 'Не заполнены'}</span>
      </div>
      ${measHtml}
      <button onclick="jumpToKitFormFromCabinet()" class="btn" style="width:100%;padding:10px 0;font-size:13px;">
        ${measKeys.length > 0 ? '👕 Заказать форму / Обновить замеры' : '👕 Заполнить замеры и заказать форму'}
      </button>
    </div>

    <div style="background:#1e293b;border:1px solid #334155;border-radius:14px;padding:14px;margin-bottom:14px;">
      <h3 style="margin:0 0 10px 0;font-size:15px;color:#fff;">📦 Мои заказы экипировки</h3>
      ${ordersHtml}
    </div>
  `;
}

function renderCabinetSettingsTab() {
  const box = document.getElementById('cab-settings');
  if (!box) return;

  const p = cabinetState.profile || {};
  const u = _getCabinetUser();
  const curName = (p.first_name || u.first_name || '').trim();
  const curReg = p.region || 'sochi_abhazia';
  const curProfs = _parseJsonArraySafe(p.riding_profiles, ['road', 'gravel']);
  const dgEnabled = (p.digest_enabled !== false);
  const dgHour = Number(p.digest_hour || 10);
  const dgTopics = _parseJsonArraySafe(p.digest_topics, ['road', 'gravel', 'local_clubs', 'online', 'tech']);

  const regBtns = CABINET_REGIONS.map(r => {
    const act = r.key === curReg;
    return `<button onclick="setCabinetRegion('${r.key}')" style="padding:8px 10px;border-radius:9px;font-size:12px;font-weight:${act ? '700' : '500'};cursor:pointer;text-align:left;background:${act ? 'rgba(56,189,248,0.16)' : '#0f172a'};color:${act ? '#38bdf8' : '#cbd5e1'};border:1px solid ${act ? '#38bdf8' : '#334155'};">${act ? '✅ ' : ''}${r.label}</button>`;
  }).join('');

  const profBtns = CABINET_PROFILES.map(pr => {
    const act = curProfs.includes(pr.key);
    return `<button onclick="toggleCabinetProfile('${pr.key}')" style="flex:1;padding:8px 6px;border-radius:9px;font-size:12px;font-weight:700;cursor:pointer;background:${act ? 'rgba(56,189,248,0.16)' : '#0f172a'};color:${act ? '#38bdf8' : '#94a3b8'};border:1px solid ${act ? '#38bdf8' : '#334155'};">${act ? '✅ ' : ''}${pr.label}</button>`;
  }).join('');

  const hourBtns = CABINET_DIGEST_HOURS.map(h => {
    const act = h === dgHour;
    return `<button onclick="setCabinetDigestHour(${h})" style="flex:1;padding:7px 4px;border-radius:8px;font-size:12px;font-weight:700;cursor:pointer;background:${act ? '#38bdf8' : '#0f172a'};color:${act ? '#0f172a' : '#cbd5e1'};border:1px solid ${act ? '#38bdf8' : '#334155'};">${String(h).padStart(2, '0')}:00</button>`;
  }).join('');

  const topicBtns = CABINET_DIGEST_TOPICS.map(t => {
    const act = dgTopics.includes(t.key);
    return `<button onclick="toggleCabinetDigestTopic('${t.key}')" style="padding:7px 9px;border-radius:8px;font-size:11px;font-weight:600;cursor:pointer;text-align:left;background:${act ? 'rgba(16,185,129,0.15)' : '#0f172a'};color:${act ? '#4cd964' : '#94a3b8'};border:1px solid ${act ? '#10b981' : '#334155'};">${act ? '✅ ' : '⬜ '}${t.label}</button>`;
  }).join('');

  box.innerHTML = `
    ${cabinetState.saveToast ? `<div style="background:rgba(16,185,129,0.16);border:1px solid #10b981;color:#4cd964;border-radius:10px;padding:8px 12px;font-size:12px;font-weight:700;margin-bottom:10px;">${_escHtmlCab(cabinetState.saveToast)}</div>` : ''}

    <div style="background:#1e293b;border:1px solid #334155;border-radius:14px;padding:14px;margin-bottom:12px;">
      <div style="font-size:12px;font-weight:700;color:#94a3b8;text-transform:uppercase;margin-bottom:8px;">👤 Имя и профиль</div>
      <div style="display:flex;gap:8px;margin-bottom:12px;">
        <input id="cab-name-input" type="text" maxlength="35" value="${_escHtmlCab(curName)}" placeholder="Твоё имя"
          style="flex:1;background:#0f172a;color:#fff;border:1px solid #475569;border-radius:9px;padding:8px 10px;font-size:13px;outline:none;">
        <button onclick="saveCabinetName()" class="btn" style="width:auto;padding:8px 14px;font-size:12px;">Сохранить</button>
      </div>

      <div style="font-size:11px;color:#94a3b8;margin-bottom:6px;">🚴 Дисциплины:</div>
      <div style="display:flex;gap:6px;margin-bottom:12px;">${profBtns}</div>

      <div style="font-size:11px;color:#94a3b8;margin-bottom:6px;">📍 Основной регион:</div>
      <div style="display:grid;grid-template-columns:1fr;gap:6px;">${regBtns}</div>
    </div>

    <div style="background:#1e293b;border:1px solid #334155;border-radius:14px;padding:14px;margin-bottom:12px;">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
        <span style="font-size:13px;font-weight:700;color:#fff;">📰 Персональный велодайджест</span>
        <label class="switch">
          <input type="checkbox" ${dgEnabled ? 'checked' : ''} onchange="toggleCabinetDigestEnabled(this.checked)">
          <span class="slider"></span>
        </label>
      </div>

      <div style="font-size:11px;color:#94a3b8;margin-bottom:6px;">⏰ Час доставки (МСК):</div>
      <div style="display:flex;gap:5px;margin-bottom:12px;">${hourBtns}</div>

      <div style="font-size:11px;color:#94a3b8;margin-bottom:6px;">📌 Рубрики:</div>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;">${topicBtns}</div>
    </div>

    <div style="background:#1e293b;border:1px solid #334155;border-radius:14px;padding:14px;margin-bottom:14px;">
      <div style="font-size:12px;font-weight:700;color:#94a3b8;text-transform:uppercase;margin-bottom:8px;">🤖 Инструменты в чате с ботом</div>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:10px;">
        <div style="background:#0f172a;border:1px solid #334155;border-radius:10px;padding:9px;text-align:center;">
          <div style="font-size:11px;color:#94a3b8;">🔔 Напоминания</div>
          <div style="font-size:16px;font-weight:800;color:#fff;margin-top:2px;">${cabinetState.counts.reminders}</div>
        </div>
        <div onclick="switchCabinetSubTab('cab-buddies', document.getElementById('cab-btn-buddies'))" style="background:#0f172a;border:1px solid #38bdf8;border-radius:10px;padding:9px;text-align:center;cursor:pointer;">
          <div style="font-size:11px;color:#38bdf8;font-weight:700;">🤝 Попутчики ›</div>
          <div style="font-size:16px;font-weight:800;color:#fff;margin-top:2px;">${cabinetState.counts.buddies}</div>
        </div>
      </div>
      <a href="https://t.me/AbhazBand_bot" target="_blank" class="btn btn-secondary" style="display:block;text-align:center;padding:10px 0;font-size:12px;text-decoration:none;">💬 Открыть чат с @AbhazBand_bot</a>
    </div>
  `;
}

function _showCabToast(msg) {
  cabinetState.saveToast = msg;
  renderCabinetSettingsTab();
  setTimeout(() => {
    cabinetState.saveToast = '';
    if (cabinetState.activeSubTab === 'cab-settings') renderCabinetSettingsTab();
  }, 2200);
}

async function _patchCabinetField(fields, toastMsg) {
  if (!cabinetState.profile) cabinetState.profile = {};
  Object.assign(cabinetState.profile, fields);
  renderCabinetHeader();
  renderCabinetSettingsTab();
  if (window.Telegram?.WebApp?.HapticFeedback) {
    try { window.Telegram.WebApp.HapticFeedback.impactOccurred('light'); } catch (e) {}
  }
  if (cabinetState.userId && typeof updateUserProfile === 'function') {
    const res = await updateUserProfile(cabinetState.userId, fields);
    if (res && res.ok && toastMsg) _showCabToast(toastMsg);
  }
}

async function saveCabinetName() {
  const inp = document.getElementById('cab-name-input');
  if (!inp) return;
  const val = inp.value.trim();
  if (val.length < 2) {
    _showCabToast('⚠️ Введи имя от 2 символов');
    return;
  }
  await _patchCabinetField({ first_name: val }, '✅ Имя синхронизировано с ботом');
}

async function setCabinetRegion(regKey) {
  await _patchCabinetField({ region: regKey }, '📍 Регион обновлён');
}

async function toggleCabinetProfile(profKey) {
  const cur = _parseJsonArraySafe(cabinetState.profile?.riding_profiles, ['road', 'gravel']).slice();
  const idx = cur.indexOf(profKey);
  if (idx >= 0) {
    if (cur.length <= 1) return;
    cur.splice(idx, 1);
  } else {
    cur.push(profKey);
  }
  await _patchCabinetField({ riding_profiles: cur }, '🚴 Профиль обновлён');
}

async function toggleCabinetDigestEnabled(isEnabled) {
  await _patchCabinetField({ digest_enabled: !!isEnabled }, isEnabled ? '🔔 Дайджест включён' : '🔕 Дайджест отключён');
}

async function setCabinetDigestHour(hour) {
  await _patchCabinetField({ digest_hour: Number(hour), digest_enabled: true }, `⏰ Доставка в ${String(hour).padStart(2, '0')}:00 МСК`);
}

async function toggleCabinetDigestTopic(topicKey) {
  const cur = _parseJsonArraySafe(cabinetState.profile?.digest_topics, ['road', 'gravel']).slice();
  const idx = cur.indexOf(topicKey);
  if (idx >= 0) {
    cur.splice(idx, 1);
  } else {
    cur.push(topicKey);
  }
  await _patchCabinetField({ digest_topics: cur }, '📰 Рубрики сохранены');
}

function openBonusHistoryModal() {
  const modal = document.getElementById('bonus-sheet-modal');
  const overlay = document.getElementById('bonus-sheet-overlay');
  if (!modal || !overlay) return;

  const bal = Number(cabinetState.profile?.bonus_balance || 0);
  const txs = cabinetState.bonusTxs || [];
  const txsHtml = txs.length > 0 ? txs.map(tx => {
    const amt = Number(tx.amount || 0);
    const sign = amt >= 0 ? `+${amt.toLocaleString('ru-RU')}` : `−${Math.abs(amt).toLocaleString('ru-RU')}`;
    return `
      <div style="display:flex;justify-content:space-between;align-items:center;padding:8px 10px;background:#0f172a;border:1px solid #334155;border-radius:9px;margin-bottom:6px;">
        <div style="padding-right:8px;">
          <div style="font-size:12px;color:#fff;">${_escHtmlCab(tx.note || 'Операция')}</div>
          <div style="font-size:10px;color:#94a3b8;">${_fmtDateShortRu(tx.created_at)}</div>
        </div>
        <b style="font-size:13px;color:${amt >= 0 ? '#4cd964' : '#ef4444'};white-space:nowrap;">${sign} ₽</b>
      </div>
    `;
  }).join('') : `<p style="font-size:12px;color:#94a3b8;">Операций по бонусному счёту пока нет.</p>`;

  modal.innerHTML = `
    <div class="bottom-sheet-handle"></div>
    <div class="sheet-top-nav">
      <button class="sheet-back-btn" onclick="closeBonusHistoryModal()"><span>‹</span> Назад в кабинет</button>
      <button class="sheet-close-btn" onclick="closeBonusHistoryModal()">✕</button>
    </div>
    <h3 class="sheet-title" style="margin-bottom:6px;">💰 Бонусный счёт</h3>
    <div style="font-size:24px;font-weight:800;color:#4cd964;margin-bottom:4px;">${bal.toLocaleString('ru-RU')} ₽</div>
    <div style="font-size:11px;color:#38bdf8;font-weight:700;margin-bottom:10px;">Списание до 20% от чека</div>
    <p style="font-size:12px;color:#cbd5e1;line-height:1.4;margin:0 0 14px 0;">
      1 бонус = 1 ₽. Бонусами можно оплатить до 20% стоимости кемпа Abhaz Band, выезда или подбора велосипеда в Life Ride Life. Клубный опыт (XP) считается отдельно и никогда не сгорает.
    </p>
    <div class="sheet-section-title">📜 История операций</div>
    <div style="margin-bottom:16px;">${txsHtml}</div>
  `;

  overlay.classList.add('active');
  document.body.style.overflow = 'hidden';
}

function closeBonusHistoryModal(event) {
  if (event && event.target && event.target.closest('#bonus-sheet-modal') && !event.target.closest('.sheet-back-btn') && !event.target.closest('.sheet-close-btn')) {
    return;
  }
  const overlay = document.getElementById('bonus-sheet-overlay');
  if (overlay) {
    overlay.classList.remove('active');
    document.body.style.overflow = '';
  }
}

document.addEventListener('DOMContentLoaded', () => {
  setTimeout(() => { initCabinetApp(); }, 180);
});


// ==================== МОИ ПОПУТЧИКИ В КАБИНЕТЕ (ДУБЛЬ АЛГОРИТМА БОТА) ====================
const BUDDY_DISC_LIST = [
  { key: 'road', emoji: '🛣️', label: 'Шоссе' },
  { key: 'gravel', emoji: '🪨', label: 'Гравел' },
  { key: 'mtb', emoji: '🚵', label: 'МТБ' },
  { key: 'all', emoji: '🚴', label: 'Любой' }
];

const buddyAppState = {
  region: '',
  list: [],
  myList: [],
  loading: false,
  formOpen: false,
  selectedDate: '',
  selectedDisc: 'road',
  details: '',
  submitting: false,
  joinedIds: {},
  statusBanner: '',
  errorMsg: '',
  lastMatches: []
};

function _getNext6BuddyDates() {
  const wdNames = ['Вс', 'Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб'];
  const out = [];
  const base = new Date();
  for (let i = 0; i < 6; i++) {
    const d = new Date(base.getFullYear(), base.getMonth(), base.getDate() + i);
    const iso = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
    const ddMm = `${String(d.getDate()).padStart(2, '0')}.${String(d.getMonth() + 1).padStart(2, '0')}`;
    const wd = wdNames[d.getDay()];
    const label = i === 0 ? `Сегодня (${ddMm})` : (i === 1 ? `Завтра (${ddMm})` : `${wd}, ${ddMm}`);
    out.push({ iso, label });
  }
  return out;
}

function _fmtBuddyDateLabelJs(isoStr) {
  const s = String(isoStr || '').slice(0, 10);
  const dates = _getNext6BuddyDates();
  const hit = dates.find(x => x.iso === s);
  if (hit) return hit.label;
  try {
    const [y, m, d] = s.split('-').map(Number);
    const dt = new Date(y, m - 1, d);
    const wdNames = ['Вс', 'Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб'];
    return `${wdNames[dt.getDay()]}, ${String(d).padStart(2, '0')}.${String(m).padStart(2, '0')}`;
  } catch (e) {
    return s;
  }
}

function _getUpcomingClubHintsForRegion(region) {
  if (region !== 'sochi_abhazia' || typeof rides === 'undefined' || !Array.isArray(rides)) return [];
  const now = new Date();
  const todayIso = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
  const endD = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 7);
  const endIso = `${endD.getFullYear()}-${String(endD.getMonth() + 1).padStart(2, '0')}-${String(endD.getDate()).padStart(2, '0')}`;

  const hints = [];
  const seen = new Set();
  for (const r of rides) {
    if (!r.dates || !Array.isArray(r.dates)) continue;
    const hitDate = r.dates.find(dk => dk >= todayIso && dk <= endIso);
    if (hitDate && !seen.has(r.title)) {
      seen.add(r.title);
      hints.push({ dateLabel: _fmtBuddyDateLabelJs(hitDate), title: r.title, id: r.id });
      if (hints.length >= 2) break;
    }
  }
  return hints;
}

async function loadAndRenderCabinetBuddies() {
  const box = document.getElementById('cab-buddies');
  if (!box) return;
  if (!buddyAppState.region) {
    buddyAppState.region = cabinetState.profile?.region || 'sochi_abhazia';
  }
  if (!buddyAppState.selectedDate) {
    buddyAppState.selectedDate = _getNext6BuddyDates()[0].iso;
  }

  buddyAppState.loading = true;
  renderCabinetBuddiesTab();

  const uid = cabinetState.userId || Number(_getCabinetUser()?.id || 0);
  const [regionList, myList] = await Promise.all([
    typeof fetchRideBuddies === 'function' ? fetchRideBuddies({ region: buddyAppState.region, limit: 20 }) : Promise.resolve([]),
    (uid && typeof fetchRideBuddies === 'function') ? fetchRideBuddies({ userId: uid, limit: 10 }) : Promise.resolve([])
  ]);

  buddyAppState.list = regionList || [];
  buddyAppState.myList = myList || [];
  buddyAppState.loading = false;
  cabinetState.counts.buddies = buddyAppState.myList.length;
  renderCabinetBuddiesTab();
}

function setBuddyRegionMiniApp(regKey) {
  buddyAppState.region = regKey;
  buddyAppState.statusBanner = '';
  buddyAppState.errorMsg = '';
  buddyAppState.lastMatches = [];
  loadAndRenderCabinetBuddies();
}

function toggleBuddyFormMiniApp() {
  buddyAppState.formOpen = !buddyAppState.formOpen;
  buddyAppState.errorMsg = '';
  renderCabinetBuddiesTab();
}

async function submitBuddyFormMiniApp() {
  if (buddyAppState.submitting) return;
  const u = _getCabinetUser();
  const uid = cabinetState.userId || Number(u?.id || 0);
  if (!uid) {
    buddyAppState.errorMsg = 'Открой приложение через Telegram, чтобы оставить заявку.';
    renderCabinetBuddiesTab();
    return;
  }
  const isAdmin = typeof BROADCAST_ADMIN_ID !== 'undefined' && uid === Number(BROADCAST_ADMIN_ID);
  if (!isAdmin && buddyAppState.myList.length >= 3) {
    buddyAppState.errorMsg = 'У тебя уже 3 активные заявки. Сними старую, чтобы добавить новую.';
    renderCabinetBuddiesTab();
    return;
  }

  const detEl = document.getElementById('cab-buddy-details');
  const detVal = detEl ? detEl.value.trim() : buddyAppState.details.trim();
  if (detVal.length < 4) {
    buddyAppState.errorMsg = 'Напиши маршрут/район, время старта и примерный темп.';
    renderCabinetBuddiesTab();
    return;
  }

  buddyAppState.submitting = true;
  buddyAppState.errorMsg = '';
  renderCabinetBuddiesTab();

  const displayName = (cabinetState.profile?.first_name || u.first_name || 'Райдер').trim();
  const res = await createRideBuddyWebApp({
    userId: uid,
    displayName,
    username: u.username || cabinetState.profile?.username || '',
    region: buddyAppState.region || 'sochi_abhazia',
    discipline: buddyAppState.selectedDisc || 'road',
    rideDate: buddyAppState.selectedDate || _getNext6BuddyDates()[0].iso,
    details: detVal
  });

  buddyAppState.submitting = false;
  if (!res || !res.ok) {
    buddyAppState.errorMsg = (res && res.error) || 'Не удалось опубликовать заявку.';
    renderCabinetBuddiesTab();
    return;
  }

  buddyAppState.details = '';
  buddyAppState.formOpen = false;
  buddyAppState.lastMatches = res.matches || [];
  buddyAppState.statusBanner = res.matches && res.matches.length > 0
    ? `✅ Заявка опубликована! Авто-матчинг нашёл попутчиков (${res.matches.length}) и отправил им уведомление.`
    : '✅ Заявка опубликована! Как только кто-то в этом регионе соберётся на ту же дату — бот пришлёт уведомление в личку.';

  if (window.Telegram?.WebApp?.HapticFeedback) {
    try { window.Telegram.WebApp.HapticFeedback.notificationOccurred('success'); } catch (e) {}
  }
  await loadAndRenderCabinetBuddies();
}

async function cancelBuddyMiniApp(buddyId) {
  const uid = cabinetState.userId || Number(_getCabinetUser()?.id || 0);
  const ok = await cancelRideBuddyWebApp(buddyId, uid);
  if (ok) {
    buddyAppState.statusBanner = '🗑 Заявка снята.';
    await loadAndRenderCabinetBuddies();
  }
}

async function joinBuddyMiniApp(buddyId) {
  const target = buddyAppState.list.find(b => Number(b.id) === Number(buddyId));
  if (!target) return;
  const u = _getCabinetUser();
  const uid = cabinetState.userId || Number(u?.id || 0);
  if (!uid) {
    buddyAppState.errorMsg = 'Открой приложение через Telegram, чтобы откликнуться.';
    renderCabinetBuddiesTab();
    return;
  }
  if (buddyAppState.joinedIds[buddyId]) return;

  const profs = _parseJsonArraySafe(cabinetState.profile?.riding_profiles, ['road', 'gravel']);
  const profStr = profs.map(k => (k === 'road' ? 'Шоссе' : k === 'gravel' ? 'Гравел' : 'МТБ')).join(', ');
  const res = await joinRideBuddyWebApp(target, {
    userId: uid,
    displayName: (cabinetState.profile?.first_name || u.first_name || 'Райдер').trim(),
    username: u.username || cabinetState.profile?.username || '',
    profileStr: profStr
  });

  if (!res || !res.ok) {
    buddyAppState.errorMsg = (res && res.error) || 'Не удалось отправить отклик.';
    renderCabinetBuddiesTab();
    return;
  }

  buddyAppState.joinedIds[buddyId] = true;
  buddyAppState.statusBanner = target.username
    ? `👋 Отклик отправлен! Можешь сразу написать автору: @${target.username}`
    : `👋 Отклик отправлен! Я передал автору твой контакт — он напишет тебе в личку.`;
  if (window.Telegram?.WebApp?.HapticFeedback) {
    try { window.Telegram.WebApp.HapticFeedback.notificationOccurred('success'); } catch (e) {}
  }
  renderCabinetBuddiesTab();
}

function renderCabinetBuddiesTab() {
  const box = document.getElementById('cab-buddies');
  if (!box) return;

  const curReg = buddyAppState.region || cabinetState.profile?.region || 'sochi_abhazia';
  const curUid = cabinetState.userId || Number(_getCabinetUser()?.id || 0);
  const dates6 = _getNext6BuddyDates();
  const clubHints = _getUpcomingClubHintsForRegion(curReg);

  const regPillsHtml = CABINET_REGIONS.map(r => {
    const act = r.key === curReg;
    const shortLbl = r.label.split(' ').slice(0, 2).join(' ');
    return `<button onclick="setBuddyRegionMiniApp('${r.key}')" style="padding:6px 10px;border-radius:999px;font-size:11px;font-weight:700;cursor:pointer;white-space:nowrap;background:${act ? '#38bdf8' : '#0f172a'};color:${act ? '#0f172a' : '#cbd5e1'};border:1px solid ${act ? '#38bdf8' : '#334155'};">${shortLbl}</button>`;
  }).join('');

  const hintsHtml = clubHints.length > 0 ? `
    <div style="background:rgba(56,189,248,0.08);border:1px solid rgba(56,189,248,0.3);border-radius:12px;padding:10px 12px;margin-bottom:12px;">
      <div style="font-size:11px;font-weight:700;color:#38bdf8;margin-bottom:4px;">🔥 Ближайшие выезды Abhaz Band (компания уже есть):</div>
      ${clubHints.map(h => `<div style="font-size:12px;color:#e2e8f0;margin-top:3px;">• <b>${_escHtmlCab(h.dateLabel)}</b> — ${_escHtmlCab(h.title)}</div>`).join('')}
    </div>
  ` : '';

  const formHtml = buddyAppState.formOpen ? `
    <div style="background:#1e293b;border:1px solid #38bdf8;border-radius:14px;padding:12px;margin-bottom:12px;">
      <div style="font-size:12px;font-weight:700;color:#fff;margin-bottom:8px;">➕ Новая заявка на совместный выезд</div>

      <div style="font-size:11px;color:#94a3b8;margin-bottom:5px;">1. День выезда:</div>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-bottom:10px;">
        ${dates6.map(d => {
          const act = d.iso === buddyAppState.selectedDate;
          return `<button onclick="buddyAppState.selectedDate='${d.iso}';renderCabinetBuddiesTab();" style="padding:7px 6px;border-radius:8px;font-size:11px;font-weight:700;cursor:pointer;background:${act ? 'rgba(56,189,248,0.2)' : '#0f172a'};color:${act ? '#38bdf8' : '#cbd5e1'};border:1px solid ${act ? '#38bdf8' : '#334155'};">${d.label}</button>`;
        }).join('')}
      </div>

      <div style="font-size:11px;color:#94a3b8;margin-bottom:5px;">2. Формат:</div>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-bottom:10px;">
        ${BUDDY_DISC_LIST.map(d => {
          const act = d.key === buddyAppState.selectedDisc;
          return `<button onclick="buddyAppState.selectedDisc='${d.key}';renderCabinetBuddiesTab();" style="padding:7px 6px;border-radius:8px;font-size:11px;font-weight:700;cursor:pointer;background:${act ? 'rgba(16,185,129,0.2)' : '#0f172a'};color:${act ? '#4cd964' : '#cbd5e1'};border:1px solid ${act ? '#10b981' : '#334155'};">${d.emoji} ${d.label}</button>`;
        }).join('')}
      </div>

      <div style="font-size:11px;color:#94a3b8;margin-bottom:5px;">3. Маршрут, старт и темп:</div>
      <textarea id="cab-buddy-details" rows="2" oninput="buddyAppState.details=this.value" placeholder="Старт в 09:00, 80 км, темп 28–30"
        style="width:100%;box-sizing:border-box;background:#0f172a;color:#fff;border:1px solid #475569;border-radius:9px;padding:8px 10px;font-size:13px;outline:none;margin-bottom:10px;resize:none;">${_escHtmlCab(buddyAppState.details)}</textarea>

      <div style="display:flex;gap:8px;">
        <button onclick="submitBuddyFormMiniApp()" ${buddyAppState.submitting ? 'disabled' : ''} class="btn" style="flex:2;padding:10px 0;font-size:12px;">
          ${buddyAppState.submitting ? '⏳ Публикуем...' : '🚀 Опубликовать'}
        </button>
        <button onclick="toggleBuddyFormMiniApp()" class="btn btn-secondary" style="flex:1;padding:10px 0;font-size:12px;">Отмена</button>
      </div>
    </div>
  ` : `
    <button onclick="toggleBuddyFormMiniApp()" class="btn" style="width:100%;padding:11px 0;font-size:13px;margin-bottom:12px;">
      ➕ Оставить заявку на совместный выезд
    </button>
  `;

  const listHtml = buddyAppState.loading
    ? `<div style="text-align:center;padding:20px;color:#94a3b8;font-size:12px;">⏳ Загружаем попутчиков...</div>`
    : (buddyAppState.list.length > 0 ? buddyAppState.list.map(b => {
        const isOwn = Number(b.user_id) === Number(curUid);
        const discObj = BUDDY_DISC_LIST.find(x => x.key === b.discipline) || BUDDY_DISC_LIST[0];
        const joined = !!buddyAppState.joinedIds[b.id];
        return `
          <div style="background:#0f172a;border:1px solid ${isOwn ? '#38bdf8' : '#334155'};border-radius:12px;padding:11px 12px;margin-bottom:8px;">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
              <span style="font-size:12px;font-weight:700;color:#fff;">${discObj.emoji} ${_escHtmlCab(_fmtBuddyDateLabelJs(b.ride_date))} • ${_escHtmlCab(b.display_name || 'Райдер')}</span>
              ${isOwn ? `<span style="font-size:10px;color:#38bdf8;font-weight:700;">твоя</span>` : ''}
            </div>
            <div style="font-size:12px;color:#cbd5e1;line-height:1.4;margin-bottom:9px;">${_escHtmlCab(b.details || '')}</div>
            ${isOwn ? `
              <button onclick="cancelBuddyMiniApp(${b.id})" style="width:100%;padding:7px 0;background:rgba(239,68,68,0.14);color:#ef4444;border:1px solid rgba(239,68,68,0.4);border-radius:8px;font-size:12px;font-weight:700;cursor:pointer;">🗑 Снять мою заявку</button>
            ` : (joined ? `
              <div style="display:flex;gap:8px;align-items:center;">
                <span style="font-size:11px;color:#4cd964;font-weight:700;flex:1;">✅ Отклик отправлен</span>
                ${b.username ? `<a href="https://t.me/${_escHtmlCab(b.username)}" target="_blank" class="btn" style="width:auto;padding:6px 12px;font-size:11px;text-decoration:none;">💬 Написать</a>` : ''}
              </div>
            ` : `
              <button onclick="joinBuddyMiniApp(${b.id})" class="btn" style="width:100%;padding:8px 0;font-size:12px;">👋 Поеду с ${_escHtmlCab((b.display_name || 'райдером').slice(0, 18))}</button>
            `)}
          </div>
        `;
      }).join('') : `
        <div style="background:#0f172a;border:1px dashed #334155;border-radius:12px;padding:16px;text-align:center;color:#94a3b8;font-size:12px;line-height:1.45;">
          В этом регионе пока нет активных заявок.<br>
          Оставь свою за 10 секунд — как только кто-то совпадёт по городу и дате, <b>бот автоматически пришлёт обоим уведомление!</b>
        </div>
      `);

  box.innerHTML = `
    <div style="display:flex;gap:6px;overflow-x:auto;padding-bottom:8px;margin-bottom:8px;">
      ${regPillsHtml}
    </div>

    ${buddyAppState.statusBanner ? `<div style="background:rgba(16,185,129,0.15);border:1px solid #10b981;color:#4cd964;border-radius:10px;padding:9px 12px;font-size:12px;margin-bottom:10px;line-height:1.4;">${_escHtmlCab(buddyAppState.statusBanner)}</div>` : ''}
    ${buddyAppState.errorMsg ? `<div style="background:rgba(239,68,68,0.14);border:1px solid #ef4444;color:#ef4444;border-radius:10px;padding:9px 12px;font-size:12px;margin-bottom:10px;">⚠️ ${_escHtmlCab(buddyAppState.errorMsg)}</div>` : ''}

    ${hintsHtml}
    ${formHtml}

    <div style="background:#1e293b;border:1px solid #334155;border-radius:14px;padding:12px;margin-bottom:14px;">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
        <span style="font-size:12px;font-weight:700;color:#94a3b8;text-transform:uppercase;">🚴 Ищут компанию (${buddyAppState.list.length})</span>
        <button onclick="loadAndRenderCabinetBuddies()" style="background:transparent;border:none;color:#38bdf8;font-size:11px;font-weight:700;cursor:pointer;">🔄 Обновить</button>
      </div>
      ${listHtml}
    </div>
  `;
}


// ==================== ИНТЕРАКТИВНАЯ КАРТА ТОЧЕК (МАГАЗИНЫ И ВЕЛОСЕРВИСЫ) ====================
const SHOPS_MAP_CATS = [
  { key: 'all', label: '🎯 Все' },
  { key: 'service', label: '🔧 Сервис' },
  { key: 'friendly', label: '☕ Френдли-точки' },
  { key: 'clubs', label: '🚴 Велоклубы' },
  { key: 'bikes', label: '🚲 Прокат' },
  { key: 'parts', label: '⚙️ Комплектующие' },
  { key: 'gear', label: '👕 Экип' },
  { key: 'nutrition', label: '⚡ Питание' }
];

const SHOPS_MAP_REGIONS = [
  { key: 'sochi_abhazia', label: '🌴 Абхазия / Сочи', center: [43.45, 39.95], zoom: 10 },
  { key: 'msk', label: '🏙 Москва', center: [55.7558, 37.6173], zoom: 11 },
  { key: 'spb', label: '⚓ СПб', center: [59.9343, 30.3351], zoom: 11 },
  { key: 'krasnodar', label: '☀️ Краснодар', center: [45.0355, 38.9753], zoom: 11 },
  { key: 'other', label: '🌍 Другой', center: [44.5, 39.5], zoom: 6 },
  { key: 'all', label: '🇷🇺 Все регионы', center: [50.0, 40.0], zoom: 5 }
];

const shopsMapState = {
  loaded: false,
  loading: false,
  allShops: [],
  region: '',
  category: 'all',
  expanded: false,
  userPos: null,
  geoLoading: false,
  geoError: '',
  mapInstance: null,
  markersLayer: null,
  userMarker: null
};

function _isPhysicalShopJs(s) {
  const reg = String(s?.region || 'all').trim().toLowerCase();
  const city = String(s?.city || '').trim();
  return reg !== 'all' || !!city;
}

function _hasValidCoords(s) {
  if (!s) return false;
  const lat = Number(s.lat);
  const lon = Number(s.lon);
  return s.lat !== null && s.lat !== '' && s.lon !== null && s.lon !== '' &&
    !Number.isNaN(lat) && !Number.isNaN(lon) &&
    lat >= -90 && lat <= 90 && lon >= -180 && lon <= 180;
}

function _calcDistanceKm(lat1, lon1, lat2, lon2) {
  const R = 6371;
  const dLat = (lat2 - lat1) * Math.PI / 180;
  const dLon = (lon2 - lon1) * Math.PI / 180;
  const a =
    Math.sin(dLat / 2) * Math.sin(dLat / 2) +
    Math.cos(lat1 * Math.PI / 180) * Math.cos(lat2 * Math.PI / 180) *
    Math.sin(dLon / 2) * Math.sin(dLon / 2);
  return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
}

function _fmtDistanceKm(km) {
  if (km == null || Number.isNaN(km)) return '';
  if (km < 1) return `${Math.round(km * 1000)} м`;
  if (km < 10) return `${km.toFixed(1)} км`;
  return `${Math.round(km)} км`;
}

function _buildYandexMapsUrlJs(s) {
  if (!_isPhysicalShopJs(s)) return null;
  if (_hasValidCoords(s)) {
    return `https://yandex.ru/maps/?pt=${Number(s.lon)},${Number(s.lat)}&z=16&l=map`;
  }
  const city = String(s.city || '').trim();
  const name = String(s.name || '').trim();
  const q = city ? `${city} ${name}` : name;
  return q ? `https://yandex.ru/maps/?text=${encodeURIComponent(q)}` : null;
}

function _shopMatchesCategory(s, cat) {
  if (!cat || cat === 'all') return true;
  const inC = _parseJsonArraySafe(s.in_stock_categories, []);
  const ordC = _parseJsonArraySafe(s.on_order_categories, []);
  if (cat === 'parts') {
    return inC.includes('parts') || ordC.includes('parts') || inC.includes('wheels') || ordC.includes('wheels');
  }
  return inC.includes(cat) || ordC.includes(cat);
}

function _getFilteredShopsForMap() {
  const reg = shopsMapState.region || 'sochi_abhazia';
  const cat = shopsMapState.category || 'all';
  const localPhys = [];
  const onlineRf = [];

  for (const s of shopsMapState.allShops || []) {
    if (s.is_active === false) continue;
    if (!_shopMatchesCategory(s, cat)) continue;

    if (_isPhysicalShopJs(s)) {
      const sReg = String(s.region || 'all').trim().toLowerCase();
      if (reg === 'all' || sReg === reg) {
        const copy = Object.assign({}, s);
        if (shopsMapState.userPos && _hasValidCoords(s)) {
          copy._distKm = _calcDistanceKm(
            shopsMapState.userPos.lat,
            shopsMapState.userPos.lon,
            Number(s.lat),
            Number(s.lon)
          );
        } else {
          copy._distKm = null;
        }
        localPhys.push(copy);
      }
    } else if (s.ships_rf || String(s.region || 'all') === 'all') {
      onlineRf.push(s);
    }
  }

  localPhys.sort((a, b) => {
    if (shopsMapState.userPos) {
      if (a._distKm != null && b._distKm != null) return a._distKm - b._distKm;
      if (a._distKm != null) return -1;
      if (b._distKm != null) return 1;
    }
    if (!!a.is_partner !== !!b.is_partner) return a.is_partner ? -1 : 1;
    return String(a.name || '').localeCompare(String(b.name || ''), 'ru');
  });

  onlineRf.sort((a, b) => {
    if (!!a.is_partner !== !!b.is_partner) return a.is_partner ? -1 : 1;
    return String(a.name || '').localeCompare(String(b.name || ''), 'ru');
  });

  return { localPhys, onlineRf };
}

async function loadAndRenderCabinetShops(opts = {}) {
  const box = document.getElementById('cab-shops');
  if (!box) return;

  if (opts && opts.category && SHOPS_MAP_CATS.some(c => c.key === opts.category)) {
    shopsMapState.category = opts.category;
  }
  if (opts && opts.region && SHOPS_MAP_REGIONS.some(r => r.key === opts.region)) {
    shopsMapState.region = opts.region;
  }
  if (!shopsMapState.region) {
    shopsMapState.region = cabinetState.profile?.region || 'sochi_abhazia';
  }

  if (!shopsMapState.loaded || opts.force) {
    shopsMapState.loading = true;
    renderCabinetShopsTab();
    const list = (typeof fetchActiveShops === 'function') ? await fetchActiveShops(150) : [];
    shopsMapState.allShops = list || [];
    shopsMapState.loaded = true;
    shopsMapState.loading = false;
  }

  if (opts && opts.openShopId) {
    const targetShop = (shopsMapState.allShops || []).find(x => Number(x.id) === Number(opts.openShopId));
    if (targetShop) {
      const tReg = String(targetShop.region || '').trim().toLowerCase();
      if (tReg && SHOPS_MAP_REGIONS.some(r => r.key === tReg)) {
        shopsMapState.region = tReg;
      }
      shopsMapState.category = 'all';
    }
  }

  renderCabinetShopsTab();
  if (opts && opts.openShopId) {
    setTimeout(() => openShopModal(Number(opts.openShopId)), 120);
  }
  if (opts && opts.autoGeo && !shopsMapState.userPos && !shopsMapState.geoLoading) {
    requestShopsUserLocation();
  }
}

function setShopsMapCategory(catKey) {
  shopsMapState.category = catKey;
  if (window.Telegram?.WebApp?.HapticFeedback) {
    try { window.Telegram.WebApp.HapticFeedback.selectionChanged(); } catch (e) {}
  }
  renderCabinetShopsTab();
}

function setShopsMapRegion(regKey) {
  shopsMapState.region = regKey;
  if (window.Telegram?.WebApp?.HapticFeedback) {
    try { window.Telegram.WebApp.HapticFeedback.selectionChanged(); } catch (e) {}
  }
  renderCabinetShopsTab();
}

function toggleShopsMapExpand() {
  shopsMapState.expanded = !shopsMapState.expanded;
  const el = document.getElementById('shops-leaflet-map');
  if (el) {
    el.classList.toggle('expanded', shopsMapState.expanded);
  }
  const btn = document.getElementById('shops-expand-btn');
  if (btn) {
    btn.innerText = shopsMapState.expanded ? '↙ Свернуть' : '⛶ Больше';
  }
  if (shopsMapState.mapInstance) {
    setTimeout(() => {
      try { shopsMapState.mapInstance.invalidateSize({ animate: false }); } catch (e) {}
    }, 260);
  }
}

function requestShopsUserLocation() {
  if (!navigator.geolocation) {
    shopsMapState.geoError = 'Геолокация не поддерживается на этом устройстве.';
    renderCabinetShopsTab();
    return;
  }
  shopsMapState.geoLoading = true;
  shopsMapState.geoError = '';
  renderCabinetShopsTab();

  navigator.geolocation.getCurrentPosition(
    (pos) => {
      shopsMapState.geoLoading = false;
      shopsMapState.userPos = {
        lat: pos.coords.latitude,
        lon: pos.coords.longitude
      };
      if (window.Telegram?.WebApp?.HapticFeedback) {
        try { window.Telegram.WebApp.HapticFeedback.notificationOccurred('success'); } catch (e) {}
      }
      renderCabinetShopsTab();
    },
    (err) => {
      shopsMapState.geoLoading = false;
      shopsMapState.geoError = err && err.code === 1
        ? 'Доступ к геолокации запрещён. Разреши геопозицию в настройках или выбери регион вручную.'
        : 'Не удалось определить геопозицию. Попробуй ещё раз.';
      renderCabinetShopsTab();
    },
    { enableHighAccuracy: false, timeout: 10000, maximumAge: 60000 }
  );
}

function _initOrUpdateShopsLeafletMap(localPhys) {
  if (typeof L === 'undefined') return;
  const el = document.getElementById('shops-leaflet-map');
  if (!el) return;

  if (shopsMapState.mapInstance) {
    try { shopsMapState.mapInstance.remove(); } catch (e) {}
    shopsMapState.mapInstance = null;
  }

  const regMeta = SHOPS_MAP_REGIONS.find(r => r.key === shopsMapState.region) || SHOPS_MAP_REGIONS[0];
  const map = L.map(el, {
    zoomControl: false,
    attributionControl: false,
    dragging: true,
    scrollWheelZoom: false
  }).setView(regMeta.center, regMeta.zoom);

  createOsmDarkTileLayer(map);

  const markersLayer = L.layerGroup().addTo(map);
  const boundsPts = [];

  if (shopsMapState.userPos) {
    const uPt = [shopsMapState.userPos.lat, shopsMapState.userPos.lon];
    L.circleMarker(uPt, {
      radius: 8,
      color: '#ffffff',
      weight: 2.5,
      fillColor: '#3b82f6',
      fillOpacity: 1
    }).bindTooltip('Я здесь', { direction: 'top' }).addTo(markersLayer);
    boundsPts.push(uPt);
  }

  const catIconMap = {
    service: '🔧',
    friendly: '☕',
    clubs: '🚴',
    wheels: '🛞',
    parts: '⚙️',
    gear: '👕',
    nutrition: '⚡',
    bikes: '🚲'
  };
  const activeCat = shopsMapState.category || 'all';

  for (const s of localPhys) {
    if (!_hasValidCoords(s)) continue;
    const pt = [Number(s.lat), Number(s.lon)];
    const inC = _parseJsonArraySafe(s.in_stock_categories, []);
    const ordC = _parseJsonArraySafe(s.on_order_categories, []);
    const allC = inC.concat(ordC);
    const primaryCat = allC.find(c => catIconMap[c]) || 'shop';
    const effCat = (activeCat !== 'all' && catIconMap[activeCat]) ? activeCat : primaryCat;
    const pinClass = s.is_partner
      ? 'shop-pin-partner'
      : (effCat === 'service' ? 'shop-pin-service' : 'shop-pin-shop');
    const pinEmoji = (s.is_partner && activeCat === 'all')
      ? '⭐'
      : (catIconMap[effCat] || '🛒');

    const icon = L.divIcon({
      className: '',
      html: `<div class="shop-pin-icon ${pinClass}">${pinEmoji}</div>`,
      iconSize: [30, 30],
      iconAnchor: [15, 15]
    });

    const marker = L.marker(pt, { icon }).addTo(markersLayer);
    marker.on('click', () => openShopModal(s.id));
    boundsPts.push(pt);
  }

  const syncBounds = () => {
    if (!shopsMapState.mapInstance) return;
    if (el.offsetWidth > 0 && el.offsetHeight > 0) {
      map.invalidateSize({ animate: false });
      if (boundsPts.length === 1) {
        map.setView(boundsPts[0], 14);
      } else if (boundsPts.length > 1) {
        try {
          map.fitBounds(L.latLngBounds(boundsPts), { padding: [26, 26], maxZoom: 14 });
        } catch (e) {}
      }
    }
  };

  shopsMapState.mapInstance = map;
  shopsMapState.markersLayer = markersLayer;
  syncBounds();

  if (typeof ResizeObserver !== 'undefined') {
    const ro = new ResizeObserver(() => {
      if (el.offsetWidth > 0 && el.offsetHeight > 0) syncBounds();
    });
    ro.observe(el);
    map.once('unload', () => ro.disconnect());
  }
}

function renderCabinetShopsTab() {
  const box = document.getElementById('cab-shops');
  if (!box) return;

  const { localPhys, onlineRf } = _getFilteredShopsForMap();
  const pinnedCount = localPhys.filter(_hasValidCoords).length;

  const regChips = SHOPS_MAP_REGIONS.map(r => {
    const act = r.key === (shopsMapState.region || 'sochi_abhazia');
    return `<button class="shops-chip ${act ? 'active' : ''}" onclick="setShopsMapRegion('${r.key}')">${r.label}</button>`;
  }).join('');

  const catChips = SHOPS_MAP_CATS.map(c => {
    const act = c.key === (shopsMapState.category || 'all');
    return `<button class="shops-chip ${act ? 'active-green' : ''}" onclick="setShopsMapCategory('${c.key}')">${c.label}</button>`;
  }).join('');

  const geoBtnText = shopsMapState.geoLoading
    ? '⏳ Определяем...'
    : (shopsMapState.userPos ? '📍 Обновить моё место' : '📍 Рядом со мной');

  const renderCard = (s, isOnline) => {
    const tags = _parseJsonArraySafe(s.tags, []).slice(0, 2);
    const distHtml = s._distKm != null
      ? `<span class="shop-dist-badge">📍 ${_fmtDistanceKm(s._distKm)}</span>`
      : (!isOnline && !_hasValidCoords(s) ? `<span style="font-size:10px;color:#64748b;">без пина</span>` : '');
    const cityStr = s.city ? ` (${_escHtmlCab(s.city)})` : '';
    const partnerBadge = s.is_partner ? `<span style="font-size:10px;color:#fbbf24;font-weight:700;margin-left:4px;">⭐️ Партнёр</span>` : '';
    const discHtml = s.discount
      ? `<div style="font-size:11px;color:#4cd964;font-weight:700;margin-top:4px;">🎁 Скидка клуба Abhaz Band: ${_escHtmlCab(s.discount)}</div>`
      : '';
    const tagsHtml = tags.length > 0
      ? `<div style="font-size:11px;color:#94a3b8;margin-top:4px;">${tags.map(t => _escHtmlCab(t)).join(' • ')}</div>`
      : '';

    return `
      <div class="shop-card-item ${s.is_partner ? 'partner' : ''}" onclick="openShopModal(${Number(s.id)})">
        <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
          <div style="font-size:13px;font-weight:700;color:#fff;line-height:1.3;">
            ${_escHtmlCab(s.name)}${cityStr}${partnerBadge}
          </div>
          ${distHtml}
        </div>
        ${tagsHtml}
        ${discHtml}
      </div>
    `;
  };

  const localListHtml = shopsMapState.loading
    ? `<div style="text-align:center;padding:20px;color:#94a3b8;font-size:12px;">⏳ Загружаем точки на карте...</div>`
    : (localPhys.length > 0
        ? localPhys.map(s => renderCard(s, false)).join('')
        : `<div style="background:#0f172a;border:1px dashed #334155;border-radius:12px;padding:16px;text-align:center;color:#94a3b8;font-size:12px;line-height:1.45;">
            По этому фильтру локальных точек пока нет.<br>Знаешь хороший сервис или магазин — напиши его название в чат помощнику!
          </div>`);

  const onlineBlockHtml = onlineRf.length > 0 ? `
    <div style="background:#1e293b;border:1px solid #334155;border-radius:14px;padding:12px;margin-bottom:14px;">
      <div style="font-size:12px;font-weight:700;color:#94a3b8;text-transform:uppercase;margin-bottom:8px;">🌍 Под заказ с доставкой по РФ (${onlineRf.length})</div>
      ${onlineRf.map(s => renderCard(s, true)).join('')}
    </div>
  ` : '';

  box.innerHTML = `
    <div class="shops-filter-row">${regChips}</div>
    <div class="shops-filter-row">${catChips}</div>

    <div class="shops-map-wrap">
      <div id="shops-leaflet-map" class="shops-map-canvas ${shopsMapState.expanded ? 'expanded' : ''}"></div>
      <div class="shops-map-controls">
        <button class="shops-geo-btn" onclick="requestShopsUserLocation()">${geoBtnText}</button>
        <button id="shops-expand-btn" class="shops-expand-btn" onclick="toggleShopsMapExpand()">${shopsMapState.expanded ? '↙ Свернуть' : '⛶ Больше'}</button>
        <button class="shops-expand-btn" onclick="loadAndRenderCabinetShops({ force: true })" title="Обновить">🔄</button>
      </div>
    </div>

    ${shopsMapState.geoError ? `<div style="background:rgba(239,68,68,0.14);border:1px solid #ef4444;color:#ef4444;border-radius:10px;padding:8px 11px;font-size:11px;margin-bottom:10px;">⚠️ ${_escHtmlCab(shopsMapState.geoError)}</div>` : ''}

    <div style="background:#1e293b;border:1px solid #334155;border-radius:14px;padding:12px;margin-bottom:12px;">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
        <span style="font-size:12px;font-weight:700;color:#94a3b8;text-transform:uppercase;">📍 Точки в регионе (${localPhys.length})</span>
        <span style="font-size:10px;color:#64748b;">На карте: ${pinnedCount}</span>
      </div>
      ${localListHtml}
    </div>

    ${onlineBlockHtml}

    <div style="background:linear-gradient(135deg,#1e293b 0%,#0f172a 100%);border:1px dashed #38bdf8;border-radius:14px;padding:12px;text-align:center;margin-bottom:14px;">
      <div style="font-size:12px;font-weight:700;color:#fff;margin-bottom:4px;">Знаешь крутую мастерскую, вело-кафе или клуб?</div>
      <div style="font-size:11px;color:#94a3b8;margin-bottom:10px;">Предложи точку на карту — за каждую одобренную начислим <b style="color:#4cd964;">+100 ₽</b> на бонусный счёт!</div>
      <button onclick="openSuggestShopViaBot()" class="btn" style="padding:9px 0;font-size:12px;">➕ Предложить точку / клуб (+100 ₽)</button>
    </div>
  `;

  setTimeout(() => _initOrUpdateShopsLeafletMap(localPhys), 40);
}

function openShopModal(shopId) {
  const s = (shopsMapState.allShops || []).find(x => Number(x.id) === Number(shopId));
  if (!s) return;

  const modal = document.getElementById('shop-sheet-modal');
  const overlay = document.getElementById('shop-sheet-overlay');
  if (!modal || !overlay) return;

  if (window.Telegram?.WebApp?.HapticFeedback) {
    try { window.Telegram.WebApp.HapticFeedback.impactOccurred('light'); } catch (e) {}
  }
  if (window.Telegram?.WebApp?.BackButton) {
    window.Telegram.WebApp.BackButton.show();
    window.Telegram.WebApp.BackButton.onClick(closeShopModal);
  }

  const regObj = SHOPS_MAP_REGIONS.find(r => r.key === (s.region || 'all'));
  const locText = s.city
    ? `${s.city}${regObj ? ` (${regObj.label})` : ''}`
    : (regObj ? regObj.label : 'Вся Россия');

  let distLine = '';
  if (shopsMapState.userPos && _hasValidCoords(s)) {
    const km = _calcDistanceKm(shopsMapState.userPos.lat, shopsMapState.userPos.lon, Number(s.lat), Number(s.lon));
    distLine = `<span class="shop-dist-badge" style="margin-left:6px;">📍 ${_fmtDistanceKm(km)} от тебя</span>`;
  }

  const tags = _parseJsonArraySafe(s.tags, []);
  const tagsHtml = tags.length > 0
    ? `<div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:12px;">${tags.map(t => `<span style="background:#0f172a;border:1px solid #334155;color:#cbd5e1;font-size:11px;padding:3px 8px;border-radius:6px;">${_escHtmlCab(t)}</span>`).join('')}</div>`
    : '';

  let benefitHtml = '';
  if (s.discount || s.promo_code) {
    const parts = [];
    if (s.discount) parts.push(`Скидка клуба Abhaz Band: <b>${_escHtmlCab(s.discount)}</b>`);
    if (s.promo_code) parts.push(`Промокод: <code>${_escHtmlCab(s.promo_code)}</code>`);
    benefitHtml = `
      <div style="background:rgba(16,185,129,0.14);border:1px solid rgba(16,185,129,0.45);border-radius:10px;padding:10px 12px;margin-bottom:12px;font-size:12px;color:#4cd964;line-height:1.4;">
        🎁 ${parts.join(' • ')}
      </div>
    `;
  }

  const ymapsUrl = _buildYandexMapsUrlJs(s);
  const cleanUrl = String(s.url || '').trim();
  const hasUrl = cleanUrl.startsWith('https://') || cleanUrl.startsWith('http://');
  const urlBtnLbl = cleanUrl.toLowerCase().includes('t.me/') ? '💬 Открыть в Telegram' : '🌐 Перейти на сайт';

  modal.innerHTML = `
    <div class="bottom-sheet-handle"></div>
    <div class="sheet-top-nav">
      <button class="sheet-back-btn" onclick="closeShopModal()"><span>‹</span> К карте точек</button>
      <button class="sheet-close-btn" onclick="closeShopModal()">✕</button>
    </div>

    ${s.is_partner ? `<span class="sheet-badge" style="background:rgba(245,158,11,0.18);color:#fbbf24;border:1px solid #f59e0b;">⭐️ Партнёр Abhaz Band</span>` : ''}
    <h3 class="sheet-title" style="margin-bottom:4px;">${_escHtmlCab(s.name)}</h3>
    <div class="sheet-subtitle" style="display:flex;align-items:center;flex-wrap:wrap;gap:4px;margin-bottom:10px;">
      <span>🗺 ${_escHtmlCab(locText)}</span>${distLine}
    </div>

    ${tagsHtml}
    ${benefitHtml}

    ${s.notes ? `
      <div class="sheet-section-title">📝 Подробности и контакты</div>
      <div style="font-size:13px;color:#cbd5e1;line-height:1.5;margin-bottom:16px;white-space:pre-line;">${_escHtmlCab(s.notes)}</div>
    ` : ''}

    <div style="display:flex;flex-direction:column;gap:8px;">
      ${ymapsUrl ? `<a href="${ymapsUrl}" target="_blank" class="btn" style="padding:11px 0;text-decoration:none;background:#10b981;color:#0f172a;font-weight:700;">🗺 Маршрут в Яндекс Картах</a>` : ''}
      <div style="display:flex;gap:8px;">
        ${hasUrl ? `<a href="${cleanUrl}" target="_blank" class="btn btn-secondary" style="flex:1;padding:11px 0;text-decoration:none;">${urlBtnLbl}</a>` : ''}
        <button onclick="shareShopPlace(${Number(s.id)})" class="btn btn-secondary" style="flex:1;padding:11px 0;font-size:13px;">📤 Поделиться местом</button>
      </div>
      ${cabinetState.isSubscriber !== true ? `
        <button onclick="openBotOnboardingFromMiniApp()" class="btn" style="padding:10px 0;font-size:12px;background:linear-gradient(135deg,#0284c7 0%,#0ea5e9 100%);">
          🤖 Запустить помощника и забрать +1 000 ₽
        </button>
      ` : ''}
    </div>
  `;

  overlay.classList.add('active');
  document.body.style.overflow = 'hidden';
}

function closeShopModal(event) {
  if (event && event.target && event.target.closest('#shop-sheet-modal') && !event.target.closest('.sheet-back-btn') && !event.target.closest('.sheet-close-btn')) {
    return;
  }
  const overlay = document.getElementById('shop-sheet-overlay');
  if (overlay) {
    overlay.classList.remove('active');
    document.body.style.overflow = '';
  }
  if (window.Telegram?.WebApp?.BackButton) {
    window.Telegram.WebApp.BackButton.hide();
    window.Telegram.WebApp.BackButton.offClick(closeShopModal);
  }
}


function openSuggestShopViaBot() {
  const botUrl = 'https://t.me/AbhazBand_bot?start=suggest';
  const tg = window.Telegram && window.Telegram.WebApp;
  if (tg && tg.HapticFeedback) {
    try { tg.HapticFeedback.impactOccurred('light'); } catch (e) {}
  }
  if (tg && typeof tg.openTelegramLink === 'function') {
    tg.openTelegramLink(botUrl);
    if (typeof tg.close === 'function') setTimeout(() => tg.close(), 150);
    return;
  }
  window.open(botUrl, '_blank');
}


function shareShopPlace(shopId) {
  const s = (shopsMapState.allShops || []).find(x => Number(x.id) === Number(shopId));
  if (!s) return;
  const titleStr = s.city ? `${s.name} (${s.city})` : s.name;
  const discPart = s.discount ? ` • Скидка клуба Abhaz Band: ${s.discount}` : '';
  const deepLink = `https://t.me/AbhazBand_bot?startapp=shop_${Number(s.id)}`;
  const shareText = `📍 ${titleStr}${discPart}\nСмотри контакты и маршрут на вело-карте Abhaz Band Hub:`;
  const shareUrl = `https://t.me/share/url?url=${encodeURIComponent(deepLink)}&text=${encodeURIComponent(shareText)}`;
  const tg = window.Telegram && window.Telegram.WebApp;
  if (tg && tg.HapticFeedback) {
    try { tg.HapticFeedback.impactOccurred('light'); } catch (e) {}
  }
  if (tg && typeof tg.openTelegramLink === 'function') {
    tg.openTelegramLink(shareUrl);
    return;
  }
  window.open(shareUrl, '_blank');
}


function openBotOnboardingFromMiniApp() {
  const botUrl = 'https://t.me/AbhazBand_bot?start=onboarding';
  const tg = window.Telegram && window.Telegram.WebApp;
  if (tg && tg.HapticFeedback) {
    try { tg.HapticFeedback.impactOccurred('medium'); } catch (e) {}
  }
  if (tg && typeof tg.openTelegramLink === 'function') {
    tg.openTelegramLink(botUrl);
    if (typeof tg.close === 'function') setTimeout(() => tg.close(), 150);
    return;
  }
  window.open(botUrl, '_blank');
}
