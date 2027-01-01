// ─────────────────────────────────────────────────────────────────────────────
// TaliTrade Extension — content.js
// Scrapes FundingPips every 5s, enforces risk rules, syncs closed trades to DB.
//
// Data flow:
//   poll() every 5s  →  extractData()  →  detectTradeEvents()  →  checkRules()
//                    →  POST /extension/data  (live state + Telegram alerts)
//   scrapeAndSyncHistory() every 60s
//                    →  scrapeClosedPositionRows()
//                    →  POST /extension/trade  (sole DB writer for analytics)
// Every API call goes through the extension's service worker (background.js, op 'data' | 'trade' |
// 'link'): a fetch from here would carry the FundingPips page origin and be refused by the API's CORS
// policy, and the credentials stay in the worker instead of this script.
// ─────────────────────────────────────────────────────────────────────────────

const POLL_MS      = 5000;
const SCRAPE_MS    = 60000;
const TALI_STORAGE_KEY = 'tali_telegram_uid';  // key in chrome.storage.local

// ─── Telegram user helpers ────────────────────────────────────────────────────
// The web app (talitrade.com) and this content script run on different origins,
// so localStorage is NOT shared. Instead, talitrade.com writes the telegramUserId
// to chrome.storage.local via externally_connectable messaging (see manifest.json),
// and we read it here. Falls back to null gracefully if not set yet.
let _cachedTelegramUserId = null;
let _telegramUserIdLoaded = false;

function normalizeTelegramUserId(value) {
  if (value == null) return null;
  const str = String(value).trim();
  return str || null;
}

function setCachedTelegramUserId(value) {
  _cachedTelegramUserId = normalizeTelegramUserId(value);
  _telegramUserIdLoaded = true;
}

function clearTelegramUserIdCache() {
  _cachedTelegramUserId = null;
  _telegramUserIdLoaded = false;
}

// The worker bounds its fetch at 20s. A missing browser API reply must also release the poll.
const BROWSER_REPLY_TIMEOUT_MS = 30000;
async function waitForBrowserReply(promise) {
  let timer;
  try {
    return await Promise.race([promise, new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error('browser_reply_timeout')), BROWSER_REPLY_TIMEOUT_MS);
    })]);
  } finally {
    clearTimeout(timer);
  }
}

async function getTelegramUserId() {
  if (_telegramUserIdLoaded) return _cachedTelegramUserId;
  try {
    const result = await waitForBrowserReply(chrome.storage.local.get(TALI_STORAGE_KEY));
    setCachedTelegramUserId(result[TALI_STORAGE_KEY]);
    return _cachedTelegramUserId;
  } catch(e) { return null; }
}

// One API call through the service worker. Resolves to a Response-like object, or null when the
// extension has no sign-in yet (the caller keeps its queue for later). Network failures, timeouts and a
// reloaded extension ("context invalidated") throw, so callers keep their queues and retry.
let _warnedNotSignedIn = false;
async function taliApi(op, payload) {
  let reply;
  try {
    reply = await waitForBrowserReply(chrome.runtime.sendMessage({ type: 'TALI_API', op, payload }));
  } catch (e) {
    throw new Error('relay_unavailable');
  }
  if (!reply) throw new Error('relay_unavailable');
  if (!reply.status) {
    if (reply.error === 'not_signed_in') {
      if (!_warnedNotSignedIn) {
        console.warn('TaliTrade: not signed in. Open www.talitrade.com/app and sign in to enable syncing.');
        _warnedNotSignedIn = true;
      }
      return null;
    }
    throw new Error(reply.error || 'network');
  }
  _warnedNotSignedIn = false;
  return { ok: !!reply.ok, status: reply.status, json: async () => (reply.body == null ? {} : reply.body) };
}

let identityVersion = 0;
if (chrome?.storage?.onChanged) {
  chrome.storage.onChanged.addListener((changes, areaName) => {
    if (areaName !== 'local') return;

    if (changes.tali_session_token || changes.tali_ingest_token || changes[TALI_STORAGE_KEY]) {
      identityVersion++;
      state.turnover = state.candidatePanel = state.scrapeConfig = null;
      state.observationGap = true;
      state.openingBalance = null;
      state.recentLosses = [];
      state.lossHistoryByAccount?.clear();
      state.pendingNotifications = [];
    }
    if (changes[TALI_STORAGE_KEY]) {
      const nextUid = normalizeTelegramUserId(changes[TALI_STORAGE_KEY].newValue);
      const prevUid = normalizeTelegramUserId(changes[TALI_STORAGE_KEY].oldValue);
      if (nextUid) setCachedTelegramUserId(nextUid);
      else clearTelegramUserIdCache();
      if (nextUid !== prevUid) linkedAccountsThisSession.clear();
    }
  });
}

// Auto-link an account to the logged-in Telegram user (fire-and-forget).
// Called once per account per extension session to keep prop_accounts table current.
const linkedAccountsThisSession = new Set();
async function ensureAccountLinked(accountId, accountType, accountSize, accountLabel) {
  const tgUid = await getTelegramUserId();
  const sessionLinkKey = tgUid && accountId ? `${tgUid}:${accountId}` : null;
  if (!sessionLinkKey || linkedAccountsThisSession.has(sessionLinkKey)) return;
  linkedAccountsThisSession.add(sessionLinkKey);  // optimistic — avoids duplicate calls
  try {
    const res = await taliApi('link', {
      account_id:   accountId,
      account_type: accountType ?? null,
      account_size: accountSize ?? null,
      label:        accountLabel || accountId,
    });
    if (!res) throw new Error('not_signed_in');
    if (!res.ok) throw new Error(`link_failed_${res.status}`);
    console.log(`TaliTrade: account ${accountId} linked via canonical session contract`);
  } catch(e) {
    linkedAccountsThisSession.delete(sessionLinkKey);  // allow retry next cycle
  }
}

// ─── Rule tables ──────────────────────────────────────────────────────────────
const ACCOUNT_RULES = {
  '2step_master':    { dailyLossPct: 0.05, overallLossPct: 0.10, trailingOverall: false },
  '2step_eval':      { dailyLossPct: 0.05, overallLossPct: 0.10, trailingOverall: false },
  '2steppro_master': { dailyLossPct: 0.03, overallLossPct: 0.06, trailingOverall: false },
  '2steppro_eval':   { dailyLossPct: 0.03, overallLossPct: 0.06, trailingOverall: false },
  '1step_master':    { dailyLossPct: 0.03, overallLossPct: 0.06, trailingOverall: false },
  'zero_master':     { dailyLossPct: 0.03, overallLossPct: 0.05, trailingOverall: true  },
  'eval':            { dailyLossPct: 0.05, overallLossPct: 0.10, trailingOverall: false },
};

function getTradeIdeaLimit(accountSize, isMaster) {
  if (!isMaster) return null;
  return accountSize < 50000 ? accountSize * 0.03 : accountSize * 0.02;
}

const THRESHOLDS = { warn: 0.50, danger: 0.80, critical: 0.90 };

// ─── State ────────────────────────────────────────────────────────────────────
const state = {
  // Alert dedup — tracks last fired level per type per account


  // Live trade tracking — for risk calc and Telegram close notifications
  openTrades:       {},   // `${symbol}_${direction}` → trade details
  lastPositions:    [],
  lastBalance:      null,
  lastProfit:       null,

  // Daily loss — opening balance captured once per calendar day per account
  openingBalance:          null,
  openingBalanceDate:      null,
  openingBalanceAccountId: null,

  // 10-minute trade idea risk window
  recentLosses: [],

  // Real-time close notifications queued for next /extension/data poll
  // Cleared only after successful send so network failures retry naturally
  pendingNotifications: [],

  // Closed position scraper
  scrapedTradeKeys: new Set(),  // dedup: symbol+direction+closeTime+profit
  historyScraped:   false,      // true after first 365-day backfill
  derivedBalances:  {},         // accountId → accountSize + sum(scraped pnl)
  lastMetricsExpandAt: 0,       // throttle header dropdown clicks

  // Config passed to scraper (set in scrapeAndSyncHistory)
  scrapeConfig: null,
};


// ─── Utilities ────────────────────────────────────────────────────────────────
function parseAmount(raw) {
  const text = String(raw ?? '').trim();
  if (!/^[+-]?\$?(?:\d+|\d{1,3}(?:,\d{3})+|\d{1,3}(?:[ \u00a0\u202f]\d{3})+)(?:\.\d+)?$/.test(text)) return null;
  const value = Number(text.replace(/[$,\s]/g,''));
  return Number.isFinite(value) ? value : null;
}

function tryExpandHeaderMetrics() {
  const now = Date.now();
  if (now - state.lastMetricsExpandAt < 15000) return false;
  state.lastMetricsExpandAt = now;
  try {
    // Find the Profit label text node, then look for a nearby clickable toggle
    const profitNode = [...document.querySelectorAll('span, div, p')]
      .find(el => el.childElementCount === 0 && el.textContent?.trim() === 'Profit');
    if (!profitNode) return false;
    const profitRect = profitNode.getBoundingClientRect();
    const toggle = [...document.querySelectorAll('button, [role="button"]')]
      .find(el => {
        const r = el.getBoundingClientRect?.();
        if (!r) return false;
        return Math.abs(r.left - profitRect.right) < 180
            && Math.abs(r.top  - profitRect.top)   < 80
            && r.width > 8 && r.height > 8;
      });
    if (toggle) {
      toggle.click();
      console.log('TaliTrade: Expanded top metrics dropdown');
      return true;
    }
  } catch (e) {
    console.warn('TaliTrade: tryExpandHeaderMetrics failed', e);
  }
  return false;
}


// ─── Account config detection ─────────────────────────────────────────────────
// Ignore unrelated disabled controls such as Live chat. A visible blocking
// overlay can hide a stale panel even without any readable loading text.
function changingAccount() {
  const selectors = document.querySelectorAll?.('button:disabled, [aria-disabled="true"], .select--disabled') || [];
  if ([...selectors].some(el => /^(?:accounts?|.*\b\d{7})$/i.test((el.innerText || '').trim()))) return true;
  if (/^\s*(?:loading (?:account|portfolio)|switching account|please wait|loading)(?:\.{3}|…)?\s*$/im.test(document.body?.innerText || "")) return true;
  return [...(document.body?.children || [])].some(el => {
    const rect = el.getBoundingClientRect();
    return rect.width >= window.innerWidth && rect.height >= window.innerHeight &&
      window.getComputedStyle(el).position === 'fixed' &&
      (el.matches('[aria-busy="true"],[role="progressbar"]') ||
       el.querySelector('.spinner,[role="progressbar"],[aria-busy="true"]'));
  });
}

function readHeaderLogin() {
  const header = document.querySelector?.('header')?.innerText || '';
  return header.match(/(?:^|\n|\b\d{1,4}K[ \t]+)(?:account(?:[ \t]+id)?|demo|live)[ \t:#]+(\d{7})[ \t]*$/i);
}

function detectAccountConfig() {
  if (changingAccount()) return {};
  const text = document.body.innerText;

  // A standalone ticket or price must never become the account identity.
  // Header whitespace can collapse into a single line (e.g. "100K Account 1234567").
  const active = document.querySelectorAll?.('button[data-testid="active-account-button"]') || [];
  if (active.length) {
    const button = active[0];
    const names = button.querySelectorAll('[data-testid="trading-account-name"]');
    if (active.length !== 1 || button.disabled || button.getAttribute('aria-expanded') === 'true' ||
        button.getAttribute('aria-disabled') === 'true' || names.length !== 1 ||
        !button.getClientRects().length || !names[0].getClientRects().length ||
        !/^\d{7}$/.test(names[0].innerText.trim())) return {};
  }
  const headerLogin = readHeaderLogin();
  const selectors = [...text.matchAll(/^[ \t]*(?:account(?:[ \t]+id)?|demo|live)[ \t:#]*(?:\r?\n[ \t]*)?(\d{7})[ \t]*$/gim)];
  if (headerLogin) selectors.push(headerLogin);
  if (active.length) selectors.push([null,active[0].querySelector('[data-testid="trading-account-name"]').innerText.trim()]);
  const ids = new Set(selectors.map(m => m[1]));
  const accountId = ids.size === 1 ? selectors[0][1] : null;

  // Labels come only from the account header, never from the history grid.
  const header = (document.querySelector('header')?.innerText || text.split(/\r?\n/, 1)[0] || '').slice(0, 500);
  const accountLabel = header.match(/\b(?:Evaluation-[\w-]+|Student +\d+K|Master)\b/i)?.[0] || '';
  const sizes = [...header.matchAll(/\b(\d{1,4})[ \t]*K\b/gi)];
  const sizeMatch = sizes.length === 1 ? sizes[0] : null;
  const accountSize = sizeMatch && Number(sizeMatch[1]) > 0 ? Number(sizeMatch[1]) * 1000 : null;
  const lbl = header.toLowerCase();
  const step = lbl.match(/\b([12])[- ]?step\b/);
  const master = /\bmaster\b/.test(lbl);
  const phase = /\bphase[- ]?([12])\b/.exec(lbl)?.[1];
  let accountType = null;
  if (/\bzero\b/.test(lbl)) accountType = 'zero_master';
  else if (step?.[1] === '1' && master) accountType = '1step_master';
  else if (step?.[1] === '1' && phase === '1') accountType = '1_step_phase1';
  else if (step?.[1] === '2') {
    const pro = /\bpro\b/.test(lbl);
    if (master) accountType = pro ? '2_step_pro_master' : '2_step_master';
    else if (phase) accountType = (pro ? '2_step_pro_phase' : '2_step_phase') + phase;
  }
  if (new Set([...lbl.matchAll(/\b([12])[- ]?step\b/g)].map(m => m[1])).size > 1 ||
      new Set([...lbl.matchAll(/\bphase[- ]?([12])\b/g)].map(m => m[1])).size > 1 ||
      (master && phase) || (/\bzero\b/.test(lbl) && (step || phase))) accountType = null;
  const isMaster = Boolean(accountType?.includes('master'));
  const ruleKey = {
    '2_step_master': '2step_master', '2_step_pro_master': '2steppro_master',
    '2_step_phase1': '2step_eval', '2_step_phase2': '2step_eval',
    '2_step_pro_phase1': '2steppro_eval', '2_step_pro_phase2': '2steppro_eval',
  }[accountType] || accountType;
  const rules = ACCOUNT_RULES[ruleKey];

  return {
    accountId, accountSize, accountType, accountLabel, isMaster,
    accountSizeSource: accountSize === null ? 'unknown' : 'reported',
    accountTypeSource: accountType === null ? 'unknown' : 'reported',
    trailingOverall: Boolean(rules?.trailingOverall),
    limits: {
      dailyLoss:  accountSize != null && rules ? accountSize * rules.dailyLossPct : null,
      overallLoss: accountSize != null && rules ? accountSize * rules.overallLossPct : null,
      tradeIdea:  accountSize != null && rules ? getTradeIdeaLimit(accountSize, isMaster) : null,
    },
  };
}


// ─── Page data extraction ─────────────────────────────────────────────────────
// Resolve ownership on the smallest financial subtree. A stale attribute
// must not be bypassed by walking up to a matching header or body text.
function panelOwner(panel) {
  const owners = new Set();
  // Only identifiers enclosing all readings can grant ownership. A marker
  // on an individual row can contradict it, but cannot authorize the rest.
  for (let el = panel; el && el !== document.body; el = el.parentElement) {
    const id = el.getAttribute?.('data-account-id');
    if (id != null) owners.add(id);
  }
  for (const el of panel?.querySelectorAll?.('[data-account-id]') || []) {
    if (!owners.has(el.getAttribute('data-account-id'))) return 'conflict';
  }
  return owners.size === 0 ? null : owners.size === 1 ? [...owners][0] : 'conflict';
}

function accountPanel(id) {
  if (!document.createTreeWalker) return null;
  const walker = document.createTreeWalker(document.body, 4);
  const matches = new Set();
  for (let node; (node = walker.nextNode());) {
    if (!/\bBalance\b/i.test(node.nodeValue)) continue;
    for (let el = node.parentElement; el && el !== document.body; el = el.parentElement) {
      const text = el.innerText || '';
      if (!/\bBalance\b/i.test(text) || !/\bEquity\b/i.test(text)) continue;
      const owner = panelOwner(el);
      const label = text.match(/(?:^|\n)\s*(?:account(?:[ \t]+id)?|demo|live)[\s:#]*(\d{7})\s*(?:\n|$)/i);
      if (owner != null && owner !== id || label && label[1] !== id) return null;
      if (owner === id || label || readHeaderLogin()?.[1] === id) matches.add(el);
      break;
    }
  }
  return matches.size === 1 ? [...matches][0] : null;
}

function extractData(config, panel) {
  const text = (panel || document.body).innerText;

  // Consume exactly one complete value. Ambiguous readings stay unknown.
  const lines = text.split(/\r?\n/).map(line => line.trim());
  function reading(label, count = false) {
    const values = new Set();
    for (let i = 0; i < lines.length; i++) {
      const match = lines[i].match(label);
      if (!match) continue;
      const raw = match[1] || lines[i+1] || '';
      if (count && !/^\d+$/.test(raw)) return null;
      const value = count ? Number(raw) : parseAmount(raw);
      if (!Number.isFinite(value) || (count && !Number.isSafeInteger(value))) return null;
      values.add(value);
    }
    return values.size === 1 ? [...values][0] : null;
  }
  const balance = reading(/^Balance\b[\s:]*(.*)$/i);
  const equity = reading(/^Equity\b[\s:]*(.*)$/i);
  const profit = reading(/^Profit\b[\s:]*(.*)$/i);
  const openPositionCount = reading(/^Open Positions\b[\s:]*(.*)$/i, true);

  const positions = [];
  const posPattern = /^([A-Z0-9][A-Z0-9._\/-]{1,31})\n(Buy|Sell)\n([^\n]+)\n([^\n]+)\n(?:TP:[^\n]+\n)?(?:SL:[^\n]+\n)?([^\n]+)$/gim;
  for (const m of lines.join('\n').matchAll(posPattern)) {
    const [volume, openPrice, profit] = m.slice(3).map(parseAmount);
    if (!(volume > 0 && openPrice > 0 && profit !== null)) continue;
    positions.push({symbol:m[1], direction:m[2], volume, openPrice, profit});
  }

  // Try to expand the header dropdown if balance/equity are hidden
  if ((balance == null || equity == null) && tryExpandHeaderMetrics()) {
    /* next poll will catch the revealed values */
  }


  // An unread count is sent as an explicit null, never left out. A backend with the provenance contract (#202) reads
  // null as unknown. An older backend rejects null (422) and keeps its stored positions; were the fields left out it
  // would default them to false/0 and mark every stored open position closed.
  if (openPositionCount == null) return { profit, balance, equity, hasPositions: null, openPositionCount: null, positions };
  // A count that the parsed rows do not match is a partial snapshot (a row the pattern missed, or one still rendering).
  // hasPositions is then sent as null: an older backend rejects it (422) instead of reading the listed rows as complete
  // and closing every stored position missing from them; a backend with #202 keeps the count and reconciles nothing.
  if (openPositionCount !== positions.length) return { profit, balance, equity, hasPositions: null, openPositionCount, positions };
  return { profit, balance, equity, hasPositions: openPositionCount > 0, openPositionCount, positions };
}


// ─── Trade event detection ────────────────────────────────────────────────────
// Purpose: track open/close state for risk calc + queue Telegram close alerts.
// NOT a DB writer — the scraper owns the trades table.
function detectTradeEvents(data, config) {
  if (state.positionAccountId !== config.accountId) {
    state.lossHistoryByAccount ??= new Map();
    if (state.positionAccountId) state.lossHistoryByAccount.set(state.positionAccountId, state.recentLosses);
    const cutoff = Date.now() - 600_000;
    for (const [accountId, losses] of state.lossHistoryByAccount) {
      const recent = losses.filter(loss => loss.closedAt > cutoff);
      if (recent.length) state.lossHistoryByAccount.set(accountId, recent);
      else state.lossHistoryByAccount.delete(accountId);
    }
    state.recentLosses = state.lossHistoryByAccount.get(config.accountId) || [];
    state.lossHistoryByAccount.delete(config.accountId);
    state.positionAccountId = config.accountId;
    state.lastPositions = [];
    state.openTrades = {};
    state.lastBalance = null;
    state.lastProfit = null;
  }
  const { positions, balance, profit } = data;
  const now = new Date().toISOString();

  // Match one displayed leg at a time. A reduction in a basket cannot
  // identify the closed leg or establish how to apportion the balance delta.
  const countSide = (rows, p) => rows.filter(x => x.symbol === p.symbol && x.direction === p.direction).length;
  if (data.openPositionCount === positions.length && state.lastPositions.some(p =>
      countSide(positions, p) > 0 && countSide(positions, p) < countSide(state.lastPositions, p))) {
    state.recentLosses.push({ loss: null, closedAt: Date.now() });
  }

  // Detect opened positions
  positions.forEach(pos => {
    const key = `${pos.symbol}_${pos.direction}`;
    if (!state.openTrades[key]) {
      state.openTrades[key] = {
        symbol:    pos.symbol, direction: pos.direction,
        volume:    pos.volume, openPrice: pos.openPrice,
        openTime:  now,        openBalance: balance,
      };
      console.log(`TaliTrade: OPENED ${pos.direction} ${pos.symbol} @ ${pos.openPrice}`);
    }
  });

  // An incomplete scrape cannot establish that a position closed.
  if (data.openPositionCount !== positions.length) return;

  // Only history can apportion a balance change between multiple closes.
  const closed = state.lastPositions.filter(prev =>
    !positions.some(p => p.symbol === prev.symbol && p.direction === prev.direction));
  closed.forEach(prev => {
    const key = `${prev.symbol}_${prev.direction}`;
    const openInfo = state.openTrades[key];
    if (!openInfo) return;
    if (closed.length !== 1 || !Number.isFinite(balance) || !Number.isFinite(state.lastBalance)) {
      delete state.openTrades[key];
      state.recentLosses.push({ loss: null, closedAt: Date.now() });
      return;
    }
    const closedPnl = balance - state.lastBalance;

    console.log(`TaliTrade: CLOSED ${prev.direction} ${prev.symbol} P&L: $${closedPnl.toFixed(2)}`);

    // Track for 10-min trade idea risk window
    if (closedPnl < 0) {
      state.recentLosses.push({ loss: Math.abs(closedPnl), closedAt: Date.now() });
    }

    // Queue Telegram notification — flushed via next /extension/data poll (within 5s)
    state.pendingNotifications.push({
      accountId:     config.accountId,
      accountType:   config.accountType,
      accountSize:   config.accountSize,
      symbol:        prev.symbol,
      direction:     prev.direction,
      volume:        prev.volume,
      openPrice:     prev.openPrice,
      pnl:           parseFloat(closedPnl.toFixed(2)),
      balanceAfter:  balance,
      dailyLossUsed: state.openingBalance != null && balance != null
                       ? Math.max(0, state.openingBalance - balance) : null,
      dailyLossLimit:  config.limits.dailyLoss,
      overallLossUsed: balance != null && config.accountSize != null ? Math.max(0, config.accountSize - balance) : null,
      overallLossLimit: config.limits.overallLoss,
    });

    delete state.openTrades[key];
  });

  state.lastPositions = [...positions];
  state.lastBalance   = balance;
  state.lastProfit    = profit;
}


// ─── Rule engine ──────────────────────────────────────────────────────────────
function getLevel(pct) {
  if (pct >= THRESHOLDS.critical) return 'critical';
  if (pct >= THRESHOLDS.danger)   return 'danger';
  if (pct >= THRESHOLDS.warn)     return 'warn';
  return null;
}

function calcTradeRisk(data, config) {
  const {positions, openPositionCount} = data;
  if (!config.limits.tradeIdea || openPositionCount !== positions.length ||
      positions.some(position => !Number.isFinite(position.profit))) return null;

  let floatingLoss = 0;
  if (positions.length > 0) {
    positions.forEach(p => { if (p.profit < 0) floatingLoss += Math.abs(p.profit); });
  }

  const now = Date.now();
  state.recentLosses = state.recentLosses.filter(l => now - l.closedAt < 600_000);
  if (state.recentLosses.some(l => l.loss == null)) return null;
  const recentClosed = state.recentLosses.reduce((s, l) => s + l.loss, 0);
  const combined     = floatingLoss + recentClosed;

  return {
    floatingLoss, recentClosed, combined,
    remaining: config.limits.tradeIdea - combined,
    limit:     config.limits.tradeIdea,
    pct:       combined / config.limits.tradeIdea,
  };
}

function checkRules(data, config) {
  const alerts = [];
  const { profit, balance, equity, positions } = data;
  const { accountId, limits, isMaster } = config;

  // Repeat active levels. The backend owns delivery receipts and retries.


  // Trade idea risk (master accounts only)
  if (isMaster) {
    const risk = calcTradeRisk(data, config);
    if (risk) {
      const level = getLevel(risk.pct);
      if (level) {
        const msgs = {
          warn:     `⚠️ RISK PER TRADE IDEA — 50%\nLoss: $${risk.combined.toFixed(2)} / $${risk.limit}\nRemaining: $${risk.remaining.toFixed(2)}\nAccount: ${accountId}`,
          danger:   `🔴 RISK PER TRADE IDEA — 75%\nLoss: $${risk.combined.toFixed(2)} / $${risk.limit}\nRemaining: $${risk.remaining.toFixed(2)}\n⛔ DO NOT add!\nAccount: ${accountId}`,
          critical: `🚨 BREACH IMMINENT!\nRisk: $${risk.combined.toFixed(2)} / $${risk.limit}\nOnly $${risk.remaining.toFixed(2)} left!\n🚨 CLOSE ALL — Account: ${accountId}`,
        };
        alerts.push({ type: 'risk_per_trade_idea', level, message: msgs[level] });
      }
    }
  }

  // Daily loss — based on opening balance (correct), not floating equity
  const dailyUsed = state.openingBalance != null && balance != null
    ? Math.max(0, state.openingBalance - balance) : null;
  if (dailyUsed !== null && limits.dailyLoss > 0) {
    const pct   = dailyUsed / limits.dailyLoss;
    const rem   = (limits.dailyLoss - dailyUsed).toFixed(2);
    const level = getLevel(pct);
    if (level) {
      const msgs = {
        warn:     `⚠️ DAILY LOSS 50%\n$${dailyUsed.toFixed(2)} / $${limits.dailyLoss}\nRemaining: $${rem}\nAccount: ${accountId}`,
        danger:   `🔴 DAILY LOSS 80%\n$${dailyUsed.toFixed(2)} / $${limits.dailyLoss}\nRemaining: $${rem}\nAccount: ${accountId}`,
        critical: `🚨 DAILY LOSS 90%+\n$${dailyUsed.toFixed(2)} / $${limits.dailyLoss}\nOnly $${rem} left!\n🚨 STOP — Account: ${accountId}`,
      };
      alerts.push({ type: 'daily_loss', level, message: msgs[level] });
    }
  }

  // Overall loss
  if (limits.overallLoss > 0 && balance !== null) {
    const used  = Math.max(0, config.accountSize - balance);
    const pct   = used / limits.overallLoss;
    const rem   = (limits.overallLoss - used).toFixed(2);
    const level = getLevel(pct);
    if (level) {
      const msgs = {
        warn:     `⚠️ OVERALL LOSS 50%\n$${used.toFixed(2)} / $${limits.overallLoss}\nBuffer: $${rem}\nAccount: ${accountId}`,
        danger:   `🔴 OVERALL LOSS 80%\n$${used.toFixed(2)} / $${limits.overallLoss}\nBuffer: $${rem}\nAccount: ${accountId}`,
        critical: `🚨 ACCOUNT CRITICAL\n$${used.toFixed(2)} / $${limits.overallLoss}\nOnly $${rem} left!\nAccount: ${accountId}`,
      };
      alerts.push({ type: 'overall_loss', level, message: msgs[level] });
    }
  }

  return alerts;
}


// ─── Main poll loop ───────────────────────────────────────────────────────────
let pollInFlight = false;
async function poll() {
  if (pollInFlight) return;
  const config = detectAccountConfig();
  if (!config.accountId) {
    state.turnover = state.candidatePanel = state.scrapeConfig = null;
    state.unsettled = Boolean(state.lastPanel || changingAccount());
    if (state.unsettled) state.observationGap = true;
    return;
  }
  pollInFlight = true;
  try {
    await pollOnce(config);
  } finally {
    pollInFlight = false;
  }
}

async function pollOnce(config) {
  const version = identityVersion;
  const previous = state.lastPanel;
  if (previous && previous.id !== config.accountId && document.body.isConnected) {
    // Let separately rendered selector and panel settle, then re-read both.
    state.unsettled = config.accountId;
    state.scrapeConfig = null;
    await new Promise(resolve => setTimeout(resolve, 500));
    const again = detectAccountConfig();
    if (again.accountId !== config.accountId) {
      state.observationGap = true;
      state.candidatePanel = null;
      return;
    }
    config = again;
  }
  const observedAt = new Date().toISOString();
  const panel = accountPanel(config.accountId);
  const switching = previous && previous.id !== config.accountId;
  let data = extractData(config, panel);
  const bound = panelOwner(panel) === config.accountId;
  const size = config.accountSize;
  const bookKey = rows => JSON.stringify(rows.map(p =>
    JSON.stringify([p.symbol,p.direction,p.openPrice,p.volume])).sort());
  const book = bookKey(data.positions);
  const sample = JSON.stringify([config.accountId, size, config.accountType, data.balance, data.openPositionCount, book]);
  const repeat = state.candidatePanel === sample;
  const changedSize = previous && previous.size !== size;
  const unchanged = previous && previous.balance === data.balance && previous.book === book;
  const missing = !panel && !!document.createTreeWalker;
  // A label-only snapshot cannot distinguish a turnover from a future
  // login's figures. Never replay a balance delta across an ownership gap.
  const changed = previous && !switching && previous.balance !== data.balance;
  const sides = data.positions.map(p => JSON.stringify([p.symbol,p.direction]));
  const turnover = previous?.count && sides.length &&
    !sides.some(side => previous.sides.includes(side));
  const repeatedOwner = switching && unchanged && (changedSize || previous.count || data.balance !== size);
  // Size is a rule input, never a proxy for account identity. If the
  // program label moved first, quarantine the first conflicting reading
  // under the new login until the financial panel itself catches up.
  if (changedSize && !switching && !bound && changed) state.splitSize = size;
  if (switching && changedSize && !bound && size != null && state.splitSize === size &&
      state.splitReading == null && data.balance !== size) state.splitReading = data.balance;
  const inconsistent = switching && changedSize &&
    (previous.balance === data.balance || state.splitReading === data.balance);
  const transition = switching && (repeatedOwner || inconsistent ||
    (!repeat && (data.balance !== size || unchanged)));
  // A repeated ambiguous book is never proof of ownership. After API
  // recovery keep checking until a marked panel takes over.
  const disputed = !bound && ((!switching && turnover) || repeatedOwner || inconsistent ||
    previous?.bound || previous?.apiVerified);
  let verified = false;
  if (disputed && panel && data.hasPositions != null && Number.isFinite(data.balance)) {
    if (state.turnover?.key !== sample || state.turnover.since > Date.now()) state.turnover = {key:sample, since:Date.now()};
    if (repeat || previous?.apiVerified && !switching && !changedSize && unchanged) {
      try {
        const result = await taliApi('confirmTurnover', {accountId:config.accountId,
          since:state.turnover.since, balance:data.balance, positions:data.positions});
        const proof = result?.ok && await result.json();
        const marks = proof?.observed;
        const again = detectAccountConfig();
        const latest = extractData(again,panel);
        verified = proof?.confirmed === true && Array.isArray(marks?.marks) &&
          marks.marks.length === data.positions.length &&
          [marks.equity,marks.profit,...marks.marks].every(Number.isFinite) &&
          again.accountId === config.accountId && again.accountSize === size &&
          again.accountType === config.accountType && accountPanel(config.accountId) === panel &&
          panelOwner(panel) === null && latest.balance === data.balance &&
          latest.hasPositions === data.hasPositions && bookKey(latest.positions) === book;
        if (verified) {
          // Use the matched account's readings, never the unowned page's P&L.
          data.equity = marks.equity;
          data.profit = marks.profit;
          data.positions.forEach((p,i) => { p.profit = marks.marks[i]; });
        }
      } catch { /* No independent evidence. Keep coverage paused. */ }
    }
  } else state.turnover = null;
  const uncertain = !verified && !bound && (disputed || transition ||
    ((changed || changedSize) && !switching && !repeat));
  if (version !== identityVersion) return;
  if (missing || uncertain || (switching && (data.balance == null || data.equity == null))) {
    if (!state.observationGap) console.warn('TaliTrade: monitoring paused until account ownership is clear');
    state.candidatePanel = panel ? sample : null;
    state.unsettled = config.accountId;
    state.scrapeConfig = null;
    state.observationGap = true;
    data = {balance:null, equity:null, profit:null, openPositionCount:null, hasPositions:null, positions:[]};
  } else {
    if (state.observationGap || verified) {
      state.lastBalance = null;
      state.openTrades = {};
      state.lastPositions = [];
      state.observationGap = false;
    }
    state.splitSize = state.splitReading = null;
    state.unsettled = null;
    state.candidatePanel = null;
    state.lastPanel = {book, sides, id:config.accountId, balance:data.balance, size, count:data.openPositionCount, bound, apiVerified:verified};
    if (state.openingBalanceAccountId !== config.accountId || state.openingBalanceDate !== observedAt.slice(0,10)) state.openingBalance = null;
    detectTradeEvents(data, config);
  }

  // Ask for the server's shared first observation. A new tab has no
  // local authority to reset a daily loss to zero after a reload.
  const todayStr = observedAt.slice(0, 10);
  if (!state.unsettled && data.balance != null && state.openingBalance == null) {
    state.openingBalanceDate = todayStr;
    state.openingBalanceAccountId = config.accountId;
    if (data.balance === config.accountSize) state.openingBalance = data.balance;
  }

  const alerts  = state.unsettled ? [] : checkRules(data, config);
  const risk    = calcTradeRisk(data, config);
  const dailyUsed   = state.openingBalance != null && data.balance != null
    ? Math.max(0, state.openingBalance - data.balance) : null;
  const overallUsed = data.balance != null && config.accountSize != null
    ? Math.max(0, config.accountSize - data.balance) : null;

  // Snapshot pending notifications — cleared only after successful send
  const closedTrades = state.pendingNotifications.filter(trade => trade.accountId === config.accountId);

  const telegramUserId = await getTelegramUserId();

  if (version !== identityVersion) return;
  const payload = {
    profit:           data.profit,
    balance:          data.balance,
    equity:           data.equity,
    accountId:        config.accountId,
    accountType:      config.accountType,
    accountSize:      config.accountSize,
    accountSizeSource: config.accountSizeSource,
    accountTypeSource: config.accountTypeSource,
    accountLabel:     config.accountLabel,
    isMaster:         config.isMaster,
    hasPositions:     data.hasPositions,
    openPositionCount: data.openPositionCount,
    positions:        data.positions,
    closedTrades,
    riskPerTradeIdea: risk ? {
      combined:    risk.combined, floatingLoss: risk.floatingLoss,
      recentClosed: risk.recentClosed, remaining: risk.remaining,
      limit:       risk.limit, pct: Math.round(risk.pct * 100), applicable: true,
    } : (config.accountType && !config.isMaster ? { applicable: false } : null),
    dailyLoss: {
      basis: 'first_observed_utc',
      used:      dailyUsed,
      remaining: dailyUsed != null && config.limits.dailyLoss > 0 ? config.limits.dailyLoss - dailyUsed : null,
      limit:     config.limits.dailyLoss,
      pct:       dailyUsed != null && config.limits.dailyLoss > 0 ? Math.round(dailyUsed / config.limits.dailyLoss * 100) : null,
    },
    overallLoss: {
      used:      overallUsed,
      remaining: overallUsed != null && config.limits.overallLoss > 0 ? config.limits.overallLoss - overallUsed : null,
      limit:     config.limits.overallLoss,
      pct:       overallUsed != null && config.limits.overallLoss > 0 ? Math.round(overallUsed / config.limits.overallLoss * 100) : null,
      trailing:  config.trailingOverall,
    },
    alerts,
    timestamp:       observedAt,
    url:             window.location.href,
    telegramUserId,  // null if user hasn't linked Telegram yet
  };

  // Auto-link account to Telegram user (no-op if already done this session or not logged in)
  if (!state.unsettled) ensureAccountLinked(config.accountId, config.accountType, config.accountSize, config.accountLabel);

  if (!verified) console.log(`TaliTrade [${config.accountId}] ${config.accountType} ${config.accountSize==null?'size unknown':config.accountSize/1000+'K'}:`, {
    balance: data.balance, equity: data.equity, profit: data.profit,
    daily:   dailyUsed   != null ? `$${dailyUsed.toFixed(2)}/$${config.limits.dailyLoss}` : 'N/A',
    overall: overallUsed != null ? `$${overallUsed.toFixed(2)}/$${config.limits.overallLoss}` : 'N/A',
    openPositions: data.openPositionCount, alerts: alerts.length || 'none',
  });

  try {
    const res = await taliApi('data', payload);
    if (!res) return;  // not signed in: pendingNotifications kept; retried once signed in
    if (!res.ok) {
      console.warn(`TaliTrade: extension/data returned HTTP ${res.status}`);
      return;
    }
    const ack = await res.json().catch(() => ({}));
    if (version !== identityVersion) return;
    if (ack.stateAccepted && ack.account === config.accountId &&
        ack.dailyBasis?.day === todayStr && Number.isFinite(ack.dailyBasis.balance) && !state.unsettled) {
      state.openingBalance = ack.dailyBasis.balance;
      state.openingBalanceAccountId = config.accountId;
      state.openingBalanceDate = todayStr;
    }
    if (!telegramUserId || !ack.telegramLinked) {
      console.warn(`TaliTrade: Telegram not linked for account ${config.accountId}; heartbeat sent without telegramUserId`);
    }
    // Clear only the notifications we just sent — new ones queued during the fetch stay
    if (closedTrades.length) {
      state.pendingNotifications = state.pendingNotifications.filter(n => !closedTrades.includes(n));
    }
  } catch (e) {
    console.error('TaliTrade: poll send failed', e);
    // pendingNotifications NOT cleared — retries on next poll
  }
}


// ─── Closed positions scraper

function getClosedPositionsRoot() {
  const selectors = [
    'trade-closed-positions-desktop',
    'trade-closed-positions',
    '[data-testid="closed-positions-desktop"]',
    '[data-testid*="closed-positions"]',
  ];
  for (const sel of selectors) {
    const el = document.querySelector(sel);
    if (el) return el;
  }
  return null;
}

// ─────────────────────────────────────────────────
// Sole writer to the trades table. Reads from the FundingPips closed positions
// tab so closed_at timestamps and pnl values are authoritative.


function getClosedPositionsTab() {
  const selectors = [
    '[tabid="closed"]',
    '[data-testid*="closed"][role="tab"]',
    '[role="tab"][aria-controls*="closed"]',
  ];
  for (const sel of selectors) {
    const el = document.querySelector(sel);
    if (el) return el;
  }
  const byText = [...document.querySelectorAll('button, [role="tab"], [class*="tab"]')]
    .find(el => /closed\s*positions/i.test(el.innerText || ''));
  return byText || null;
}

async function waitForClosedPositionsReadiness({ timeoutMs = 6000, pollMs = 250 } = {}) {
  const startedAt = Date.now();
  let tabSeen = false;
  let rootSeen = false;

  while (Date.now() - startedAt < timeoutMs) {
    const closedTab = getClosedPositionsTab();
    const closedRoot = getClosedPositionsRoot();

    if (closedTab) tabSeen = true;
    if (closedRoot) rootSeen = true;

    if (closedTab && closedRoot) {
      console.log(`TaliTrade: closed positions readiness ok after ${Date.now() - startedAt}ms`);
      return { closedTab, closedRoot };
    }

    await new Promise(r => setTimeout(r, pollMs));
  }

  const waitedMs = Date.now() - startedAt;
  console.warn(`TaliTrade: closed positions readiness timed out after ${waitedMs}ms`, {
    tabSeen,
    rootSeen,
  });
  return {
    closedTab: getClosedPositionsTab(),
    closedRoot: getClosedPositionsRoot(),
  };
}

// FundingPips history is interpreted as a UTC display clock. Never use
// the operating system locale to parse a broker timestamp.
function historyTime(raw) {
  const m = raw?.match(/^(\d{2})[.\/-](\d{2})[.\/-](\d{4})[\s,]+(\d{2}):(\d{2})(?::(\d{2}))?$/);
  if (!m) return null;
  const iso = m[3]+'-'+m[2]+'-'+m[1]+'T'+m[4]+':'+m[5]+':'+(m[6] || '00')+'.000Z';
  const time = new Date(iso);
  return Number.isFinite(time.valueOf()) && time.toISOString() === iso ? iso : null;
}

function scrapeClosedPositionRows() {
  const container = getClosedPositionsRoot();
  if (!container) return [];

  const acctSz = state.scrapeConfig?.accountSize ?? null;
  const withinSize = (value) => Number.isFinite(value) && (acctSz === null || Math.abs(value) <= acctSz);
  const rows   = [];

  const rowSelectors = [
    '.ui-list__row-wrapper > *',
    'ui-list-row',
    '[data-testid*="closed"][data-testid*="row"]',
    '[data-testid*="row"]',
    '[role="row"]',
    '.ui-list__inner-container > div:not(.ui-list__header-wrapper)',
  ];
  let rowEls = [];
  let rowSelectorUsed = '';
  for (const sel of rowSelectors) {
    const matched = [...container.querySelectorAll(sel)];
    if (matched.length) {
      rowEls = matched;
      rowSelectorUsed = sel;
      break;
    }
  }

  if (!rowEls.length) {
    console.warn('TaliTrade: closed positions root found but no rows matched', {
      tag: container.tagName?.toLowerCase(),
      className: container.className || '',
    });
  } else {
    console.log(`TaliTrade: closed positions rows selector = ${rowSelectorUsed} (${rowEls.length} rows)`);
  }

  if (!rowEls.length) {
    console.warn('TaliTrade: closed positions root found but no rows matched', {
      tag: container.tagName?.toLowerCase(),
      className: container.className || '',
    });
  }

  rowEls.forEach(row => {
    const text = row.innerText || row.textContent || '';

    // Symbol — prefer explicit element, fall back to pattern match
    const symbolEl = row.querySelector('[data-testid*="symbol"], [class*="symbol"]');
    const symMatch = text.match(/\b(DJI30|NAS100|SP500|XAUUSD|BTCUSD|EURUSD|GBPUSD|USDJPY|[A-Z]{3,10})\b/);
    const symbol   = symbolEl?.innerText?.trim() || (symMatch ? symMatch[1] : null);
    if (!symbol) return;

    // Direction
    const dirMatch  = text.match(/\b(Buy|Sell)\b/i);
    const direction = dirMatch ? dirMatch[1] : null;

    // Numeric suffix values in grid order: Volume | OpenPrice | ClosePrice | [Swap] | Profit
    const suffixVals = [...row.querySelectorAll('ui-suffix [data-testid="ui-suffix"], [data-testid="ui-suffix"]')]
      .map(el => parseAmount(el.innerText));
    const [volume, openPrice, closePrice] = suffixVals;
    // Dates, swap, price, volume and colour alone cannot establish realized P&L.
    const profitCell = row.querySelector('[data-testid="profit"], [data-testid="closed-position-profit"]');
    const profit = profitCell ? parseAmount(profitCell.innerText)
      : suffixVals.length === 5 ? suffixVals.at(-1) : null;
    if (!withinSize(profit) || ![volume, openPrice, closePrice].every(n => n > 0)) return;

    // Close time — take the LAST timestamp in the row (open time comes first)
    const timePats  = text.match(/\d{2}[.\/\-]\d{2}[.\/\-]\d{4}[\s,]+\d{2}:\d{2}(?::\d{2})?/g) || [];
    const closeTime = timePats.length === 2 ? historyTime(timePats[1]) : null;
    if (!closeTime || !direction) return;
    const rowSlot = row.getAttribute?.('aria-rowindex') || row.style?.top || null;

    if (!symbol || profit === null) return;
    rows.push({ symbol, direction, volume, openPrice, closePrice, closeTime, profit, rowSlot });
  });

  rows.incomplete = rows.length !== rowEls.length;
  return rows;
}

function makeTradeKey(row) {
  return JSON.stringify([row.symbol, row.direction, row.closeTime, row.profit, row.occurrence || 0]);
}

function resolveClosedPositionsScrollTarget() {
  const root = getClosedPositionsRoot();
  if (!root) {
    console.warn('TaliTrade: closed positions root not found');
    return null;
  }

  const isScrollable = (el) => !!el && ((el.scrollHeight - el.clientHeight) > 20);

  const candidates = [
    '.cdk-virtual-scroll-viewport',
    '.ui-list__inner-container',
    '.ui-list__content',
    '.ui-list',
    '[class*="virtual-scroll"]',
    '[class*="scroll"]',
  ];

  // Prefer the first element that is actually scrollable.
  for (const selector of candidates) {
    for (const el of root.querySelectorAll(selector)) {
      if (isScrollable(el)) {
        console.log(`TaliTrade: closed positions scroll target = ${selector} (h=${el.clientHeight}, sh=${el.scrollHeight})`);
        return el;
      }
    }
  }

  if (isScrollable(root)) {
    console.log(`TaliTrade: closed positions scroll target = root (h=${root.clientHeight}, sh=${root.scrollHeight})`);
    return root;
  }

  // Fallback: inspect descendants and find the largest scrollable region.
  let best = null;
  for (const el of root.querySelectorAll('*')) {
    const delta = el.scrollHeight - el.clientHeight;
    if (delta > 20 && (!best || delta > (best.scrollHeight - best.clientHeight))) {
      best = el;
    }
  }

  if (best) {
    console.log(`TaliTrade: closed positions scroll target fallback = ${best.tagName.toLowerCase()}${best.className ? '.' + best.className.toString().replace(/\s+/g, '.') : ''}`);
    return best;
  }

  // Some FundingPips builds keep the scroll container on a parent wrapper.
  let parent = root.parentElement;
  while (parent && parent !== document.body && parent !== document.documentElement) {
    if (isScrollable(parent)) {
      console.log(`TaliTrade: closed positions scroll target parent = ${parent.tagName.toLowerCase()}${parent.className ? '.' + parent.className.toString().replace(/\s+/g, '.') : ''}`);
      return parent;
    }
    parent = parent.parentElement;
  }

  console.warn('TaliTrade: no scrollable closed positions container found; using root element');
  return root;
}

async function scrapeAndSyncHistory(config) {
  if (changingAccount() || (state.historyRetry?.get(config.accountId) || 0) > Date.now()) return;
  if (!config.accountId || state.unsettled || state.historyRunning === config.accountId) return;
  state.historyRunning = config.accountId;
  try {
    // A list that moves underneath the scan has no stable row ordinals.
    // Discard it before posting and allow one fresh pass from the top.
    if (await readHistory(config) === 'moved' && !state.unsettled &&
        detectAccountConfig().accountId === config.accountId) await readHistory(config);
  }
  finally { if (state.historyRunning === config.accountId) state.historyRunning = null; }
}

async function readHistory(config) {
  const stillSelected = () => !state.unsettled &&
    (!state.lastPanel?.bound || panelOwner(accountPanel(config.accountId)) === config.accountId) && state.scrapeConfig === config &&
    detectAccountConfig().accountId === config.accountId &&
    (!state.lastPanel || state.lastPanel.id === config.accountId);
  if (state.scrapeConfig?.accountId !== config.accountId) state.historyScraped = false;
  state.scrapeConfig = config;

  // Wait briefly for the Closed Positions UI to mount on startup.
  const { closedTab } = await waitForClosedPositionsReadiness();

  // Ensure the Closed Positions tab is active
  if (!closedTab) {
    console.warn('TaliTrade: closed positions tab not found');
    return;
  }
  if (!stillSelected()) return;
  closedTab.click();
  await new Promise(r => setTimeout(r, 500)); // allow lazy table mount after tab switch

  // First run: set filter to Last 365 days for full history backfill.
  // All subsequent runs keep whatever filter is set (usually Last 24h is fine
  // since scrapedTradeKeys deduplicates already-seen rows).
  if (!state.historyScraped) {
    await new Promise(r => setTimeout(r, 800));
    const filterBtn = document.querySelector('[data-testid="closed-positions-actions-desktop-filter-button"]');
    if (filterBtn) {
      filterBtn.click();
      await new Promise(r => setTimeout(r, 600));

      // "Last 365 days" option may render in a portal — search entire document
      const opt365 = [...document.querySelectorAll('label, li, [role="option"], [class*="option"], [class*="item"], [class*="range"]')]
        .find(el => el.innerText?.trim() === 'Last 365 days');
      if (opt365) {
        opt365.click();
        console.log('TaliTrade: Set filter → Last 365 days');
      } else {
        const span365 = [...document.querySelectorAll('span, div, label')]
          .find(el => el.innerText?.trim() === 'Last 365 days');
        if (span365) {
          (span365.closest('label, li, [class*="item"], [class*="option"]') || span365).click();
          console.log('TaliTrade: Set filter via span → Last 365 days');
        }
      }
      await new Promise(r => setTimeout(r, 400));
      document.body.click(); // close dropdown
    }
  }

  // Wait for Angular to render the rows
  await new Promise(r => setTimeout(r, 1500));

  // Merge overlapping pages. The ordinal is local to an equal-close group,
  // never a change to its timestamp. Re-reading a page cannot add another copy.
  const rows = [];
  const slots = new Map(), occupied = new Map();
  const scrollContainer = resolveClosedPositionsScrollTarget();
  state.historyScraped = false;
  let complete = true;
  const extent = scrollContainer?.scrollHeight;
  if (scrollContainer) scrollContainer.scrollTop = 0;
  for (let page = 0; ; page++) {
    if (!stillSelected() || page >= 5000) return;
    await new Promise(r => setTimeout(r, 500));
    let batch = scrapeClosedPositionRows();
    for (let retry = 0; retry < 12 && (!batch.length || batch.incomplete); retry++) {
      await new Promise(r => setTimeout(r, 150));
      if (!stillSelected()) return;
      batch = scrapeClosedPositionRows();
    }
    if (!batch.length || !stillSelected()) return;
    if (scrollContainer?.scrollHeight !== extent) return 'moved';
    if (batch.incomplete) complete = false;
    const local = new Map();
    for (const row of batch) {
      const key = makeTradeKey(row);
      if (row.rowSlot) {
        if (occupied.has(row.rowSlot) && occupied.get(row.rowSlot) !== key) return 'moved';
        occupied.set(row.rowSlot, key);
      }
      const nth = local.get(key) || 0;
      local.set(key, nth + 1);
      const slot = row.rowSlot || 'ordinal-' + nth;
      if (!slots.has(key)) slots.set(key, new Set());
      const seen = slots.get(key);
      if (seen.has(slot)) continue;
      row.occurrence = seen.size;
      seen.add(slot);
      rows.push(row);
    }
    if (!scrollContainer) break;
    const {scrollTop, clientHeight, scrollHeight} = scrollContainer;
    if (clientHeight <= 0) {
      if (scrollHeight > 0) return;
      complete = false;
      break;
    }
    if (scrollTop + clientHeight >= scrollHeight - 1) break;
    scrollContainer.scrollTop += Math.max(1, Math.floor(clientHeight * .8));
    if (scrollContainer.scrollTop <= scrollTop) return;
  }
  if (!stillSelected()) return;
  if (scrollContainer) scrollContainer.scrollTop = 0;

  console.log(`TaliTrade: Scraped ${rows.length} closed positions`);

  // POST each unseen trade to the backend
  let sent = 0;
  for (const row of rows) {
    if (!stillSelected()) return;
    const key = config.accountId + ":" + makeTradeKey(row);
    if (state.scrapedTradeKeys.has(key)) continue;

    const closedAt = row.closeTime;
    const trade = {
      accountId:        config.accountId,
      accountType:      config.accountType,
      accountSize:      config.accountSize,
      accountSizeSource: config.accountSizeSource,
      accountTypeSource: config.accountTypeSource,
      symbol:           row.symbol,
      direction:        row.direction,
      volume:           row.volume,
      openPrice:        row.openPrice,
      closePrice:       row.closePrice,
      pnl:              row.profit,
      balanceAfter:     null,  // not available from closed positions tab
      equityAfter:      null,
      dailyLossUsed:    null,
      dailyLossLimit:   config.limits.dailyLoss,
      overallLossUsed:  null,
      overallLossLimit: config.limits.overallLoss,
      closedAt,
      closeOccurrence: row.occurrence,
      source: 'scraper',
    };

    try {
      const res = await taliApi('trade', trade);
      if (!res) return;  // not signed in: leave trades unsynced so they retry later
      if (!res.ok || (await res.json()).persisted !== true) {
        complete = false;
        if (res.status === 409) {
          state.historyRetry ??= new Map();
          state.historyRetry.set(config.accountId, Date.now() + 300000);
          return;
        }
        // Do not mark as synced: a rejected trade (e.g. expired sign-in) must be retried.
        console.warn(`TaliTrade: extension/trade returned HTTP ${res.status}`);
        continue;
      }
      state.scrapedTradeKeys.add(key);
      sent++;
    } catch (e) {
      complete = false;
      console.error('TaliTrade: Failed to sync closed position', e);
    }
  }

  if (sent > 0) console.log(`TaliTrade: Synced ${sent} new trades to backend`);
  if (stillSelected()) state.historyScraped = complete;
}


// ─── Boot ─────────────────────────────────────────────────────────────────────
console.log('%cTaliTrade Active', 'color:#00ff88;font-size:14px;font-weight:bold;');

poll();
setInterval(poll, POLL_MS);

setTimeout(async () => {
  const config = detectAccountConfig();
  if (config.accountId) await scrapeAndSyncHistory(config);
}, 8000);

setInterval(async () => {
  const config = detectAccountConfig();
  if (config.accountId) await scrapeAndSyncHistory(config);
}, SCRAPE_MS);
