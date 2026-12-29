let supabaseClient = null;
try {
  if (window.supabase && typeof window.supabase.createClient === 'function') {
    supabaseClient = window.supabase.createClient(SUPABASE_URL, SUPABASE_ANON_KEY);
  }
} catch (e) {
  console.warn("Supabase init bypassed:", e);
}

// Проверка и инициализация статуса тумблера
async function initSubscriptionToggle() {
  const toggle = document.getElementById('sub-toggle');
  if (!toggle) return;

  if (!tgUser?.id || !supabaseClient) {
    toggle.checked = true;
    return;
  }

  try {
    const { data } = await supabaseClient
      .from('subscribers')
      .select('is_subscribed')
      .eq('user_id', tgUser.id)
      .maybeSingle();

    if (data !== null && data.is_subscribed !== undefined) {
      toggle.checked = data.is_subscribed;
    } else {
      toggle.checked = true;
      await supabaseClient
        .from('subscribers')
        .upsert({
          user_id: tgUser.id,
          username: tgUser.username || '',
          first_name: tgUser.first_name || '',
          is_subscribed: true,
          updated_at: new Date().toISOString()
        });
    }
  } catch (err) {
    console.error('Ошибка подписки при входе:', err);
    toggle.checked = true;
  }
}

// Изменение статуса подписки
async function toggleSubscription(isSubscribed) {
  if (!tgUser?.id) {
    if (tg?.showAlert) {
      tg.showAlert("Для управления подпиской откройте приложение через Telegram.");
    }
    return;
  }

  if (!supabaseClient) return;

  try {
    const { error } = await supabaseClient
      .from('subscribers')
      .upsert({
        user_id: tgUser.id,
        username: tgUser.username || '',
        first_name: tgUser.first_name || '',
        is_subscribed: isSubscribed,
        updated_at: new Date().toISOString()
      });

    if (error) {
      console.error('Ошибка сохранения подписки:', error);
    } else {
      tg?.HapticFeedback?.impactOccurred('light');
    }
  } catch (err) {
    console.error('Ошибка отправки подписки в Supabase:', err);
  }
}

// Проверка прав администратора
function checkAdmin() {
  if (tgUser && Number(tgUser.id) === BROADCAST_ADMIN_ID) {
    const panel = document.getElementById("admin-panel");
    if (panel) panel.style.display = "block";
  }
}

// Рассылка сообщений
async function startBroadcast() {
  const imageUrl = document.getElementById("broadcast-image").value.trim();
  const text = document.getElementById("broadcast-text").value.trim();
  const btnText = document.getElementById("broadcast-btn-text").value.trim();
  const btnUrl = document.getElementById("broadcast-btn-url").value.trim();
  const statusDiv = document.getElementById("broadcast-status");
  const btn = document.getElementById("send-broadcast-btn");

  if (!text) {
    alert("Заполните текст сообщения!");
    return;
  }

  if (!confirm("Вы уверены, что хотите запустить рассылку по всем подписчикам?")) {
    return;
  }

  btn.disabled = true;
  btn.style.opacity = "0.5";
  statusDiv.innerHTML = "⏳ Загрузка подписчиков из Supabase...";

  try {
    if (!supabaseClient) throw new Error("Supabase не инициализирован");

    const { data: subscribers, error } = await supabaseClient
      .from('subscribers')
      .select('user_id')
      .eq('is_subscribed', true);

    if (error) throw error;

    if (!subscribers || subscribers.length === 0) {
      statusDiv.innerHTML = "❌ В базе нет активных подписчиков.";
      btn.disabled = false;
      btn.style.opacity = "1";
      return;
    }

    let replyMarkup = null;
    if (btnText && btnUrl) {
      replyMarkup = { inline_keyboard: [[{ text: btnText, url: btnUrl }]] };
    }

    let sent = 0;
    let blocked = 0;
    let errors = 0;

    for (let i = 0; i < subscribers.length; i++) {
      const userId = subscribers[i].user_id;
      statusDiv.innerHTML = `🚀 Отправка: ${i + 1} из ${subscribers.length}...`;

      const method = imageUrl ? 'sendPhoto' : 'sendMessage';
      const payload = {
        chat_id: userId,
        parse_mode: 'HTML',
        reply_markup: replyMarkup
      };

      if (imageUrl) {
        payload.photo = imageUrl;
        payload.caption = text;
      } else {
        payload.text = text;
      }

      try {
        const res = await fetch(`https://api.telegram.org/bot${BROADCAST_BOT_TOKEN}/${method}`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload)
        });

        const result = await res.json();

        if (result.ok) {
          sent++;
        } else {
          if (result.description && result.description.toLowerCase().includes("blocked")) {
            blocked++;
            await supabaseClient
              .from('subscribers')
              .update({ is_subscribed: false })
              .eq('user_id', userId);
          } else {
            errors++;
          }
        }
      } catch (err) {
        errors++;
      }

      await new Promise(r => setTimeout(r, 50));
    }

    statusDiv.innerHTML = `
      <div style="color: #30d158; font-weight: 600; margin-bottom: 4px;">✅ Рассылка завершена!</div>
      • Успешно доставлено: <b>${sent}</b><br>
      • Заблокировали бота (отписаны): <b>${blocked}</b><br>
      • Ошибки: <b>${errors}</b>
    `;

  } catch (err) {
    statusDiv.innerHTML = `❌ Ошибка: ${err.message || err}`;
  } finally {
    btn.disabled = false;
    btn.style.opacity = "1";
  }
}

// Единая нормализация записи слота (одинаковая для GET /api/cabinet и резервного чтения из Supabase)
function normalizeSlotRecord(raw) {
  if (!raw || typeof raw !== 'object') return null;
  const status = String(raw.status || 'confirmed').trim().toLowerCase();
  const note = String(raw.tariff_note || '');
  const noteLow = note.toLowerCase();

  let group = String(raw.group || '').trim().toLowerCase();
  if (group !== 'shosse' && group !== 'gravel') {
    if (noteLow.includes('шоссе') || noteLow.includes('shosse')) group = 'shosse';
    else if (noteLow.includes('гравел') || noteLow.includes('gravel')) group = 'gravel';
    else group = '';
  }
  const groupLabel = group === 'shosse' ? 'Шоссе' : (group === 'gravel' ? 'Гравел' : '');

  const paymentExempt = Boolean(
    raw.payment_exempt === true ||
    noteLow.includes('без оплаты') ||
    noteLow.includes('payment_exempt')
  );

  let totalAmount = Number(raw.total_amount || 0);
  let paidAmount = Number(raw.paid_amount || 0);
  if (totalAmount === 0 && paidAmount === 0 && !paymentExempt) {
    const m = noteLow.match(/оплата\s*:\s*(\d+)\s*\/\s*(\d+)/);
    if (m) {
      paidAmount = Number(m[1]) || 0;
      totalAmount = Number(m[2]) || 0;
    }
  }

  return Object.assign({}, raw, {
    slot_id: String(raw.slot_id || ''),
    slot_type: String(raw.slot_type || 'social'),
    slot_title: String(raw.slot_title || raw.slot_id || ''),
    status,
    group,
    group_label: groupLabel,
    payment_exempt: paymentExempt,
    total_amount: paymentExempt ? 0 : totalAmount,
    paid_amount: paymentExempt ? 0 : paidAmount,
    tariff_note: note
  });
}

function _dedupeNormalizedSlots(rows) {
  const byId = new Map();
  for (const row of rows) {
    const norm = normalizeSlotRecord(row);
    if (!norm || !norm.slot_id) continue;
    const prev = byId.get(norm.slot_id);
    if (!prev) {
      byId.set(norm.slot_id, norm);
      continue;
    }
    const prevConf = prev.status === 'confirmed' || prev.status === 'active';
    const curConf = norm.status === 'confirmed' || norm.status === 'active';
    if (curConf && !prevConf) {
      byId.set(norm.slot_id, norm);
    }
  }
  return Array.from(byId.values());
}

// Получение подтверждённых слотов участника из Supabase
async function fetchUserConfirmedSlots(telegramId) {
  if (!supabaseClient || !telegramId) return [];
  try {
    const { data, error } = await supabaseClient
      .from('user_slots')
      .select('*')
      .eq('telegram_id', Number(telegramId));
    if (error) {
      console.warn('Ошибка чтения user_slots:', error);
      return [];
    }
    const filtered = (data || []).filter(r => {
      const st = String(r.status || '').trim().toLowerCase();
      return st === 'confirmed' || st === 'active';
    });
    return _dedupeNormalizedSlots(filtered);
  } catch (e) {
    console.warn('Ошибка fetchUserConfirmedSlots:', e);
    return [];
  }
}

// Получение всех активных и ожидающих слотов участника из Supabase (резервный источник, если Render недоступен)
async function fetchUserAllSlots(telegramId) {
  if (!supabaseClient || !telegramId) return [];
  try {
    const { data, error } = await supabaseClient
      .from('user_slots')
      .select('*')
      .eq('telegram_id', Number(telegramId));
    if (error) {
      console.warn('Ошибка чтения всех user_slots:', error);
      return [];
    }
    const filtered = (data || []).filter(r => {
      const st = String(r.status || '').trim().toLowerCase();
      return st === 'confirmed' || st === 'active' || st === 'pending';
    });
    return _dedupeNormalizedSlots(filtered);
  } catch (e) {
    console.warn('Ошибка fetchUserAllSlots:', e);
    return [];
  }
}

// Получение личного кабинета и слотов через защищённый API помощника (GET /api/cabinet)
async function fetchCabinetFromApi() {
  const apiBase = (typeof BOT_API_URL !== 'undefined' && BOT_API_URL) ? String(BOT_API_URL).replace(/\/+$/, '') : '';
  const initData = (window.Telegram && window.Telegram.WebApp && window.Telegram.WebApp.initData) || '';
  if (!apiBase || !initData) return null;

  const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
  const timer = controller ? setTimeout(() => controller.abort(), 10000) : null;
  try {
    const resp = await fetch(`${apiBase}/api/cabinet`, {
      method: 'GET',
      headers: {
        'X-Telegram-Init-Data': initData
      },
      signal: controller ? controller.signal : undefined
    });
    if (!resp.ok) return null;
    const data = await resp.json();
    if (data && data.ok) {
      data.slots = _dedupeNormalizedSlots(Array.isArray(data.slots) ? data.slots : []);
      return data;
    }
    return null;
  } catch (e) {
    console.warn('Ошибка GET /api/cabinet:', e);
    return null;
  } finally {
    if (timer) clearTimeout(timer);
  }
}

// Запись на заезд в 1 клик через защищённый API помощника (POST /api/rides/register)
async function registerRideOneClickWebApp({ rideId, group }) {
  const apiBase = (typeof BOT_API_URL !== 'undefined' && BOT_API_URL) ? String(BOT_API_URL).replace(/\/+$/, '') : '';
  const initData = (window.Telegram && window.Telegram.WebApp && window.Telegram.WebApp.initData) || '';
  if (!apiBase || !initData) {
    return { ok: false, fallbackToBot: true, error: 'API бэкенда не подключён или открыто вне Telegram.' };
  }

  try {
    const resp = await fetch(`${apiBase}/api/rides/register`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Telegram-Init-Data': initData
      },
      body: JSON.stringify({
        ride_id: String(rideId || '').trim(),
        group: String(group || '').trim()
      })
    });
    const data = await resp.json().catch(() => ({}));
    if (resp.ok && data && data.ok) {
      return {
        ok: true,
        alreadyExists: Boolean(data.already_exists),
        status: data.status || 'pending',
        slot: data.slot ? normalizeSlotRecord(data.slot) : null,
        message: data.message || 'Заявка отправлена, ждём подтверждения.'
      };
    }
    return {
      ok: false,
      fallbackToBot: resp.status >= 500,
      error: (data && data.error) || `Ошибка сервера (${resp.status})`
    };
  } catch (e) {
    console.warn('Ошибка POST /api/rides/register:', e);
    return { ok: false, fallbackToBot: true, error: 'Не удалось связаться с сервером помощника.' };
  }
}

// Смена выбранной группы (Шоссе / Гравел) через защищённый API помощника (POST /api/slots/group)
async function updateSlotGroupWebApp({ slotId, group }) {
  const apiBase = (typeof BOT_API_URL !== 'undefined' && BOT_API_URL) ? String(BOT_API_URL).replace(/\/+$/, '') : '';
  const initData = (window.Telegram && window.Telegram.WebApp && window.Telegram.WebApp.initData) || '';
  if (apiBase && initData) {
    try {
      const resp = await fetch(`${apiBase}/api/slots/group`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Telegram-Init-Data': initData
        },
        body: JSON.stringify({
          slot_id: String(slotId || '').trim(),
          group: String(group || '').trim()
        })
      });
      const data = await resp.json().catch(() => ({}));
      if (resp.ok && data && data.ok) {
        return {
          ok: true,
          slot: data.slot ? normalizeSlotRecord(data.slot) : null
        };
      }
      return { ok: false, error: (data && data.error) || `Ошибка сервера (${resp.status})` };
    } catch (e) {
      console.warn('Ошибка POST /api/slots/group:', e);
    }
  }
  return { ok: false, error: 'Не удалось обновить группу через API помощника.' };
}


// Получение профиля пользователя для синхронизации (скидка, бонусы, сохранённые замеры)
async function fetchUserProfile(telegramId) {
  if (!supabaseClient || !telegramId) return null;
  try {
    const { data, error } = await supabaseClient
      .from('subscribers')
      .select('user_id, username, first_name, region, riding_profiles, digest_enabled, digest_hour, digest_topics, club_discount_pct, bonus_balance, body_measurements, club_xp, achievements')
      .eq('user_id', Number(telegramId))
      .maybeSingle();
    if (error) {
      console.warn('Ошибка чтения профиля subscribers:', error);
      return null;
    }
    return data || null;
  } catch (e) {
    console.warn('Ошибка fetchUserProfile:', e);
    return null;
  }
}

// Отправка заказа велоформы из Mini App (через API-мост Render или напрямую в Supabase + Telegram)
async function submitKitOrderFromWebApp({ userId, username, firstName, items, measurements, subtotal, discountPct, finalTotal, formattedText }) {
  // 1. Если задан BOT_API_URL (Render), отправляем через единый API-мост
  if (typeof BOT_API_URL !== 'undefined' && BOT_API_URL) {
    try {
      const apiUrl = String(BOT_API_URL).replace(/\/+$/, '') + '/api/kit-order';
      const resp = await fetch(apiUrl, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          user_id: userId,
          username: username || '',
          first_name: firstName || '',
          items,
          measurements
        })
      });
      const resJson = await resp.json();
      if (resp.ok && resJson && resJson.ok) {
        return { ok: true, orderId: resJson.order_id || null, formattedText: resJson.formatted_text || formattedText };
      }
    } catch (e) {
      console.warn('BOT_API_URL fallback to Supabase:', e);
    }
  }

  // 2. Прямое сохранение в Supabase (subscribers.body_measurements + kit_orders)
  let orderId = null;
  if (supabaseClient && userId) {
    try {
      const { data: existing } = await supabaseClient
        .from('subscribers')
        .select('body_measurements')
        .eq('user_id', Number(userId))
        .maybeSingle();

      const mergedMeas = Object.assign({}, (existing && existing.body_measurements) || {}, measurements || {});
      await supabaseClient
        .from('subscribers')
        .upsert({
          user_id: Number(userId),
          username: username || '',
          first_name: firstName || '',
          body_measurements: mergedMeas,
          updated_at: new Date().toISOString()
        });

      const { data: insData } = await supabaseClient
        .from('kit_orders')
        .insert({
          user_id: Number(userId),
          username: username || '',
          items,
          measurements,
          subtotal,
          discount_pct: discountPct,
          final_total: finalTotal,
          formatted_text: formattedText,
          status: 'new'
        })
        .select('id')
        .maybeSingle();
      if (insData && insData.id) orderId = insData.id;
    } catch (e) {
      console.warn('Supabase kit_orders save error:', e);
    }
  }

  // 3. Отправка уведомления админу и клиенту через Telegram Bot API (если доступен токен в config.js)
  if (typeof BROADCAST_BOT_TOKEN !== 'undefined' && BROADCAST_BOT_TOKEN && typeof BROADCAST_ADMIN_ID !== 'undefined') {
    const ordBadge = orderId ? ` #${orderId}` : '';
    const who = username ? `@${username}` : (firstName || `ID ${userId || '?'}`);
    const esc = (s) => String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    const adminMsg =
      `👕 <b>Новая заявка на велоформу из Mini App${ordBadge}!</b>\n` +
      `• Райдер: ${esc(who)} (ID: <code>${userId || 'web'}</code>)\n\n` +
      `<pre>${esc(formattedText)}</pre>`;
    try {
      await fetch(`https://api.telegram.org/bot${BROADCAST_BOT_TOKEN}/sendMessage`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          chat_id: BROADCAST_ADMIN_ID,
          text: adminMsg,
          parse_mode: 'HTML'
        })
      });
    } catch (e) {
      console.warn('Admin TG notify error:', e);
    }

    if (userId) {
      const userMsg =
        `✅ <b>Заявка на велоформу${ordBadge} принята!</b>\n\n` +
        `<pre>${esc(formattedText)}</pre>\n\n` +
        `Замеры сохранены в твоём Личном кабинете. Организатор (@Piti4) скоро свяжется для подтверждения дизайна и деталей.`;
      try {
        await fetch(`https://api.telegram.org/bot${BROADCAST_BOT_TOKEN}/sendMessage`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            chat_id: Number(userId),
            text: userMsg,
            parse_mode: 'HTML'
          })
        });
      } catch (e) {
        console.warn('User TG notify error:', e);
      }
    }
  }

  return { ok: true, orderId, formattedText };
}


// Обновление полей профиля пользователя в Supabase (синхронизация Mini App <-> Бот)
async function updateUserProfile(telegramId, fields) {
  if (!supabaseClient || !telegramId || !fields) return { ok: false, error: 'Нет подключения к Supabase' };
  try {
    const payload = Object.assign({}, fields, {
      user_id: Number(telegramId),
      updated_at: new Date().toISOString()
    });
    const { error } = await supabaseClient
      .from('subscribers')
      .upsert(payload, { onConflict: 'user_id' });
    if (error) {
      console.warn('Ошибка updateUserProfile:', error);
      return { ok: false, error: error.message || String(error) };
    }
    return { ok: true };
  } catch (e) {
    console.warn('Ошибка updateUserProfile:', e);
    return { ok: false, error: String(e) };
  }
}

// История бонусных операций из bonus_transactions
async function fetchUserBonusTransactions(telegramId, limit = 15) {
  if (!supabaseClient || !telegramId) return [];
  try {
    const { data, error } = await supabaseClient
      .from('bonus_transactions')
      .select('id, amount, code, note, created_at')
      .eq('user_id', Number(telegramId))
      .order('id', { ascending: false })
      .limit(limit);
    if (error) {
      console.warn('Ошибка fetchUserBonusTransactions:', error);
      return [];
    }
    return data || [];
  } catch (e) {
    console.warn('Ошибка fetchUserBonusTransactions:', e);
    return [];
  }
}

// История платежей по слотам из slot_payments
async function fetchUserSlotPayments(telegramId, limit = 15) {
  if (!supabaseClient || !telegramId) return [];
  try {
    const { data, error } = await supabaseClient
      .from('slot_payments')
      .select('id, user_slot_id, slot_id, amount, note, created_at')
      .eq('telegram_id', Number(telegramId))
      .order('id', { ascending: false })
      .limit(limit);
    if (error) {
      console.warn('Ошибка fetchUserSlotPayments:', error);
      return [];
    }
    return data || [];
  } catch (e) {
    console.warn('Ошибка fetchUserSlotPayments:', e);
    return [];
  }
}

// Список заказов клубной велоформы из kit_orders
async function fetchUserKitOrders(telegramId, limit = 15) {
  if (!supabaseClient || !telegramId) return [];
  try {
    const { data, error } = await supabaseClient
      .from('kit_orders')
      .select('id, items, subtotal, discount_pct, final_total, formatted_text, status, created_at')
      .eq('user_id', Number(telegramId))
      .order('id', { ascending: false })
      .limit(limit);
    if (error) {
      console.warn('Ошибка fetchUserKitOrders:', error);
      return [];
    }
    return data || [];
  } catch (e) {
    console.warn('Ошибка fetchUserKitOrders:', e);
    return [];
  }
}

// Счётчики активных напоминаний и заявок на компаньона
async function fetchUserActivityCounts(telegramId) {
  const res = { reminders: 0, buddies: 0 };
  if (!supabaseClient || !telegramId) return res;
  try {
    const { count: remCount } = await supabaseClient
      .from('user_reminders')
      .select('id', { count: 'exact', head: true })
      .eq('user_id', Number(telegramId))
      .eq('status', 'pending');
    if (typeof remCount === 'number') res.reminders = remCount;
  } catch (e) {}

  try {
    const todayIso = new Date().toISOString().slice(0, 10);
    const { count: bdCount } = await supabaseClient
      .from('ride_buddies')
      .select('id', { count: 'exact', head: true })
      .eq('user_id', Number(telegramId))
      .eq('status', 'active')
      .gte('ride_date', todayIso);
    if (typeof bdCount === 'number') res.buddies = bdCount;
  } catch (e) {}

  return res;
}


// ==================== ПОИСК КОМПАНЬОНА / ПОПУТЧИКОВ (ride_buddies) ====================
function _todayIsoLocal() {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, '0');
  const d = String(now.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

async function fetchRideBuddies({ region = null, userId = null, limit = 25 } = {}) {
  if (!supabaseClient) return [];
  try {
    let q = supabaseClient
      .from('ride_buddies')
      .select('id, user_id, chat_id, display_name, username, region, discipline, ride_date, details, status, created_at')
      .eq('status', 'active')
      .gte('ride_date', _todayIsoLocal())
      .order('ride_date', { ascending: true })
      .order('id', { ascending: false })
      .limit(limit);
    if (region && region !== 'all') q = q.eq('region', region);
    if (userId) q = q.eq('user_id', Number(userId));
    const { data, error } = await q;
    if (error) {
      console.warn('Ошибка fetchRideBuddies:', error);
      return [];
    }
    return data || [];
  } catch (e) {
    console.warn('Ошибка fetchRideBuddies:', e);
    return [];
  }
}

async function createRideBuddyWebApp({ userId, displayName, username, region, discipline, rideDate, details }) {
  if (!supabaseClient || !userId) return { ok: false, error: 'Открой приложение через Telegram.' };
  const cleanDet = String(details || '').replace(/[\r\n\t]+/g, ' ').trim().slice(0, 280);
  if (cleanDet.length < 4) return { ok: false, error: 'Напиши чуть подробнее (маршрут, старт, темп).' };

  try {
    const payload = {
      user_id: Number(userId),
      chat_id: Number(userId),
      display_name: String(displayName || 'Райдер').trim().slice(0, 60),
      username: String(username || '').trim().replace(/^@/, '').slice(0, 80),
      region: region || 'sochi_abhazia',
      discipline: discipline || 'road',
      ride_date: String(rideDate || _todayIsoLocal()).slice(0, 10),
      details: cleanDet,
      status: 'active'
    };

    const { data, error } = await supabaseClient
      .from('ride_buddies')
      .insert(payload)
      .select('*')
      .maybeSingle();

    if (error || !data) {
      return { ok: false, error: (error && error.message) || 'Не удалось сохранить заявку.' };
    }

    // Авто-матчинг: ищем других райдеров в том же регионе на ту же дату с совместимой дисциплиной
    const sameDay = await fetchRideBuddies({ region: payload.region, limit: 25 });
    const matches = [];
    const seen = new Set();
    for (const item of sameDay) {
      const uid = Number(item.user_id || 0);
      if (!uid || uid === Number(userId) || seen.has(uid)) continue;
      if (String(item.ride_date || '').slice(0, 10) !== payload.ride_date) continue;
      const d1 = payload.discipline;
      const d2 = item.discipline || 'road';
      if (d1 === 'all' || d2 === 'all' || d1 === d2) {
        seen.add(uid);
        matches.push(item);
      }
    }

    // Отправляем проактивный пуш-матч совпавшим райдерам (как в боте)
    if (matches.length > 0 && typeof BROADCAST_BOT_TOKEN !== 'undefined' && BROADCAST_BOT_TOKEN) {
      const esc = (s) => String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
      const dMap = { road: '🛣️ Шоссе', gravel: '🪨 Гравел', mtb: '🚵 МТБ', all: '🚴 Любой формат' };
      const discLbl = dMap[payload.discipline] || '🚴 Выезд';
      for (const m of matches.slice(0, 5)) {
        const targetChat = Number(m.chat_id || m.user_id || 0);
        if (!targetChat) continue;
        const msg =
          `🤝 <b>Нашёлся попутчик на ${esc(payload.ride_date)}!</b>\n\n` +
          `• Формат: ${discLbl}\n` +
          `• Райдер: <b>${esc(payload.display_name)}</b>${payload.username ? ` (@${esc(payload.username)})` : ''}\n` +
          `• Детали: <i>${esc(payload.details)}</i>\n\n` +
          `Нажми кнопку ниже, чтобы списаться 👇`;
        const kbRows = [];
        if (payload.username) {
          kbRows.push([{ text: `💬 Написать ${payload.display_name.slice(0, 20)}`, url: `https://t.me/${payload.username}` }]);
        }
        kbRows.push([{ text: '🤝 Все попутчики', callback_data: `bd_board:${payload.region}` }]);
        try {
          await fetch(`https://api.telegram.org/bot${BROADCAST_BOT_TOKEN}/sendMessage`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              chat_id: targetChat,
              text: msg,
              parse_mode: 'HTML',
              reply_markup: { inline_keyboard: kbRows }
            })
          });
        } catch (e) {}
      }
    }

    return { ok: true, buddy: data, matches };
  } catch (e) {
    return { ok: false, error: String(e) };
  }
}

async function cancelRideBuddyWebApp(buddyId, userId) {
  if (!supabaseClient || !buddyId) return false;
  try {
    let q = supabaseClient
      .from('ride_buddies')
      .update({ status: 'cancelled' })
      .eq('id', Number(buddyId));
    if (userId) q = q.eq('user_id', Number(userId));
    const { error } = await q;
    return !error;
  } catch (e) {
    return false;
  }
}

async function joinRideBuddyWebApp(buddy, responder) {
  if (!buddy || !responder) return { ok: false, error: 'Недостаточно данных.' };
  const authorChat = Number(buddy.chat_id || buddy.user_id || 0);
  if (!authorChat) return { ok: false, error: 'Контакт автора недоступен.' };

  if (typeof BROADCAST_BOT_TOKEN !== 'undefined' && BROADCAST_BOT_TOKEN) {
    const esc = (s) => String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    const rName = String(responder.displayName || 'Райдер').trim();
    const rUname = String(responder.username || '').trim().replace(/^@/, '');
    const rContact = rUname
      ? `<b>${esc(rName)}</b> (@${esc(rUname)})`
      : `<a href="tg://user?id=${Number(responder.userId || 0)}"><b>${esc(rName)}</b></a>`;
    const msg =
      `👋 <b>${esc(buddy.display_name || 'Райдер')}, на твой выезд нашёлся компаньон!</b>\n\n` +
      `• Дата: <b>${esc(buddy.ride_date || '')}</b>\n` +
      `• Откликнулся: ${rContact}${responder.profileStr ? ` (${esc(responder.profileStr)})` : ''}\n\n` +
      `Спишитесь в личке, чтобы договориться о точке старта и времени!`;
    const kbRows = [];
    if (rUname) {
      kbRows.push([{ text: `💬 Написать ${rName.slice(0, 20)}`, url: `https://t.me/${rUname}` }]);
    }
    kbRows.push([{ text: '📋 Мои заявки', callback_data: 'bd_mine' }]);
    try {
      const resp = await fetch(`https://api.telegram.org/bot${BROADCAST_BOT_TOKEN}/sendMessage`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          chat_id: authorChat,
          text: msg,
          parse_mode: 'HTML',
          reply_markup: { inline_keyboard: kbRows }
        })
      });
      const resJson = await resp.json();
      if (!resJson.ok) {
        return { ok: false, error: 'Не удалось доставить уведомление автору (возможно, он остановил бота).' };
      }
    } catch (e) {
      return { ok: false, error: 'Ошибка отправки уведомления.' };
    }
  }
  return { ok: true };
}


// ==================== КАРТА МАГАЗИНОВ И ВЕЛОСЕРВИСОВ (shops) ====================
async function fetchActiveShops(limit = 150) {
  if (!supabaseClient) return [];
  try {
    const { data, error } = await supabaseClient
      .from('shops')
      .select('id, name, region, city, ships_rf, in_stock_categories, on_order_categories, is_partner, tags, discount, promo_code, url, notes, lat, lon, is_active')
      .eq('is_active', true)
      .order('is_partner', { ascending: false })
      .order('id', { ascending: false })
      .limit(limit);
    if (error) {
      console.warn('Ошибка fetchActiveShops:', error);
      return [];
    }
    return data || [];
  } catch (e) {
    console.warn('Ошибка fetchActiveShops:', e);
    return [];
  }
}


// ==================== ПЕРЕОПРЕДЕЛЕНИЯ СОБЫТИЙ И ТРЕКОВ (OVERRIDES) ====================
async function fetchRuntimeOverrides(timeoutMs = 4500) {
  const emptyResult = { events: {}, tracks: {} };

  // 1. Быстрое чтение напрямую из Supabase (публичный SELECT для anon-ключа)
  if (typeof supabaseClient !== 'undefined' && supabaseClient) {
    try {
      const sbPromise = Promise.all([
        supabaseClient.from('events_overrides').select('*'),
        supabaseClient.from('tracks_overrides').select('*')
      ]);
      const timerPromise = new Promise((_, reject) =>
        setTimeout(() => reject(new Error('supabase overrides timeout')), timeoutMs)
      );
      const [evRes, trRes] = await Promise.race([sbPromise, timerPromise]);
      if (!evRes.error && !trRes.error) {
        const events = {};
        const tracks = {};
        (evRes.data || []).forEach((row) => {
          if (row && row.event_id) events[String(row.event_id)] = row;
        });
        (trRes.data || []).forEach((row) => {
          if (row && row.track_id) tracks[String(row.track_id)] = row;
        });
        return { events, tracks };
      }
    } catch (e) {
      console.warn('fetchRuntimeOverrides Supabase fallback:', e && e.message ? e.message : e);
    }
  }

  // 2. Резервный запрос к GET /api/overrides с коротким таймаутом
  if (typeof BOT_API_URL !== 'undefined' && BOT_API_URL) {
    const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
    const timer = controller ? setTimeout(() => controller.abort(), timeoutMs) : null;
    try {
      const resp = await fetch(`${BOT_API_URL.replace(/\/+$/, '')}/api/overrides`, {
        method: 'GET',
        signal: controller ? controller.signal : undefined
      });
      if (resp.ok) {
        const json = await resp.json();
        if (json && json.ok !== false) {
          return {
            events: (json.events && typeof json.events === 'object') ? json.events : {},
            tracks: (json.tracks && typeof json.tracks === 'object') ? json.tracks : {}
          };
        }
      }
    } catch (e) {
      console.warn('fetchRuntimeOverrides API fallback:', e && e.message ? e.message : e);
    } finally {
      if (timer) clearTimeout(timer);
    }
  }

  return emptyResult;
}


// ==================== ГЕЙМИФИКАЦИЯ (XP И АЧИВКИ: user_gamification) ====================
async function fetchUserGamification(telegramId) {
  if (typeof supabaseClient === 'undefined' || !supabaseClient || !telegramId) return null;
  try {
    const { data, error } = await supabaseClient
      .from('user_gamification')
      .select('telegram_id, total_xp, branch_progress, unlocked_stages, special_badges, updated_at')
      .eq('telegram_id', Number(telegramId))
      .maybeSingle();
    if (error) {
      return null;
    }
    return data || null;
  } catch (e) {
    return null;
  }
}


