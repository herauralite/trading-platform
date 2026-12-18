/* Telegram Mini App launch handling for /app. Loaded before every other TaliTrade script.
 *
 * Telegram opens a Mini App with launch parameters in the URL fragment (tgWebAppData, tgWebAppVersion,
 * tgWebAppPlatform, tgWebAppThemeParams…). telegram-web-app.js exposes the same signed string as
 * Telegram.WebApp.initData. Only the TaliTrade API can verify it (POST /auth/telegram/webapp).
 *
 * Fail closed: as soon as this file runs, any recognized Telegram launch (any tgWebApp* fragment
 * parameter, or SDK launch data), valid or not, removes every tgWebApp* parameter from the address bar
 * and removes the stored session before any other script can read it. A stored session is never
 * approved by the unsigned id inside the launch data; the page waits for the server to issue a session
 * for the verified user. Launch data is kept only in memory and never written to storage.
 */
(function (global) {
  'use strict';

  const MAX_INIT_DATA_LENGTH = 4096;
  const SESSION_KEYS = ['tali_session_token_v1', 'tali_user_v1'];

  function fragmentParams(hash) {
    try { return new URLSearchParams(String(hash || '').replace(/^#/, '')); }
    catch { return new URLSearchParams(); }
  }

  function validShape(initData) {
    return typeof initData === 'string' && initData.length > 0 && initData.length <= MAX_INIT_DATA_LENGTH &&
      /(^|&)hash=[0-9a-f]{64}(&|$)/.test(initData) && (initData.match(/(^|&)hash=/g) || []).length === 1;
  }

  // { recognized, initData }. recognized: Telegram launched this page. initData: '' unless well formed.
  function read(location, win) {
    const params = fragmentParams(location && location.hash);
    const keys = Array.from(params.keys());
    const fromUrl = keys.some((k) => /^tgWebApp/.test(k));
    const webApp = win && win.Telegram && win.Telegram.WebApp;
    const sdkData = webApp && typeof webApp.initData === 'string' ? webApp.initData : '';
    const hashData = params.getAll('tgWebAppData');
    let initData = sdkData || (hashData.length === 1 ? hashData[0] : '');
    if (hashData.length > 1 || !validShape(initData)) initData = '';
    return { recognized: fromUrl || !!sdkData, initData };
  }

  // Remove every tgWebApp* parameter from the fragment; keep any other fragment content.
  function strip(location, history) {
    if (!location || !location.hash) return false;
    const params = fragmentParams(location.hash);
    let removed = false;
    for (const key of Array.from(params.keys())) {
      if (/^tgWebApp/.test(key)) { params.delete(key); removed = true; }
    }
    if (!removed) return false;
    const rest = params.toString();
    history.replaceState(history.state, '', location.pathname + location.search + (rest ? '#' + rest : ''));
    return true;
  }

  // The Telegram user whose session was stored before this launch, read from storage before it is
  // cleared. Used only after the server has verified the launch, to decide whether that previous user's
  // remembered account choices on this device must also be removed.
  function storedUserId(storage) {
    try {
      const u = JSON.parse(storage.getItem('tali_user_v1') || 'null');
      return String((u && (u.telegramUserId || u.telegram_user_id)) || '');
    } catch { return ''; }
  }

  function capture(win) {
    let launch = { recognized: false, initData: '' };
    try { launch = read(win.location, win); } catch { launch = { recognized: false, initData: '' }; }
    if (!launch.recognized) return Object.freeze({ recognized: false, initData: '', previousUserId: '' });
    try { strip(win.location, win.history); } catch { /* the launch is still handled fail-closed below */ }
    let previousUserId = '';
    try {
      previousUserId = storedUserId(win.localStorage);
      for (const key of SESSION_KEYS) win.localStorage.removeItem(key);
      win.sessionStorage.removeItem('tali_tg_done');
    } catch { /* storage unavailable: nothing stored to fall back to */ }
    return Object.freeze({ recognized: true, initData: launch.initData, previousUserId });
  }

  // Message for a rejected, failed or unusable Mini App sign-in. `retry`: resending can help.
  function failure(status, reason) {
    if (status === 403) return { retry: false, text: 'Automatic sign-in is not available for this account yet. Continue with Telegram below.' };
    if (reason === 'launch_unusable') {
      return { retry: false, text: 'Telegram did not provide sign-in details for this launch. Close TaliTrade and open it again from the TaliTrade bot, or sign in below.' };
    }
    if (status === 0) return { retry: true, text: 'TaliTrade could not be reached. Check your connection and try again.' };
    if (status === 429) return { retry: true, text: 'Too many sign-in attempts. Wait a minute, then try again.' };
    if (reason === 'webapp_stale' || reason === 'webapp_replayed') {
      return { retry: false, text: 'This Telegram sign-in has expired. Close TaliTrade and open it again from Telegram, or sign in below.' };
    }
    if (status >= 500) return { retry: true, text: 'Telegram sign-in is temporarily unavailable. Try again in a moment, or sign in below.' };
    return { retry: false, text: 'Telegram could not confirm this sign-in. Close TaliTrade and open it again from Telegram, or sign in below.' };
  }

  const api = { read, strip, capture, failure, MAX_INIT_DATA_LENGTH };
  if (typeof window !== 'undefined' && global === window) api.launch = capture(window);
  global.TaliTelegramLaunch = Object.freeze(api);
})(typeof window !== 'undefined' ? window : globalThis);
