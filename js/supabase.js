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

// Получение подтверждённых слотов участника из Supabase
async function fetchUserConfirmedSlots(telegramId) {
  if (!supabaseClient || !telegramId) return [];
  try {
    const { data, error } = await supabaseClient
      .from('user_slots')
      .select('id, slot_id, slot_type, slot_title, status, total_amount, paid_amount, tariff_note, created_at')
      .eq('telegram_id', Number(telegramId))
      .eq('status', 'confirmed')
      .order('created_at', { ascending: false });
    if (error) {
      console.warn('Ошибка чтения user_slots:', error);
      return [];
    }
    return data || [];
  } catch (e) {
    console.warn('Ошибка fetchUserConfirmedSlots:', e);
    return [];
  }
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
