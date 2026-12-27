// --- ИНИЦИАЛИЗАЦИЯ TELEGRAM WEBAPP ---
const tg = window.Telegram?.WebApp;
if (tg) {
  try {
    tg.ready();
    tg.expand();
  } catch (e) {
    console.warn("Telegram WebApp init error:", e);
  }
}
const tgUser = tg?.initDataUnsafe?.user;

// --- КОНФИГУРАЦИЯ SUPABASE ---
const SUPABASE_URL = "https://eotbacbevzxckhyodgak.supabase.co";
const SUPABASE_ANON_KEY = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6ImVvdGJhY2Jldnp4Y2toeW9kZ2FrIiwicm9sZSI6ImFub24iLCJpYXQiOjE3ODc0MDc2OTAsImV4cCI6MjEwMjk4MzY5MH0.v0lKQkwB7YXOD52TFH-V9a5BKm67M52QBImzdsG_cec";

// --- ПАРАМЕТРЫ АДМИНИСТРАТОРА ---
// Токен бота вычищен из публичного фронтенда (рассылки и уведомления работают через сервер на Render)
const BROADCAST_BOT_TOKEN = "";
const BROADCAST_ADMIN_ID = 303365656;

// --- API БЭКЕНДА ПОМОЩНИКА (RENDER) ---
// Публичный URL сервера помощника на Render (можно переопределить через window.ABHAZ_API_URL или ?api=...)
const BOT_API_URL = (
  (typeof window !== "undefined" && window.ABHAZ_API_URL) ||
  (typeof window !== "undefined" && new URLSearchParams(window.location.search).get("api")) ||
  ""
).trim().replace(/\/+$/, "");

// --- КОД ДОСТУПА В ЗАКРЫТЫЙ КЕМП ---
const CAMP_SECRET_PIN = "ABHAZ2026";
