// In-tab paper observation only. Pass null to start a new, independent watch.
function paperWatch(previous, snapshot, connectionId, rules, nowMs) {
  const pause = text => Object.freeze({status: 'paused', text,
    connectionId: Number.isSafeInteger(connectionId) ? connectionId : null})
  const card = snapshot?.connection
  if (!Number.isSafeInteger(connectionId) || connectionId <= 0 ||
      (previous && previous.connectionId !== connectionId)) {
    return pause('Paused · Start a new watch for this account.')
  }
  if (previous?.status === 'paused' || previous?.status === 'hit') return previous
  if (card?.id !== connectionId || card.account_key !== 'mtapi:' + connectionId ||
      card.status !== 'active' || (card.connector_type && card.connector_type !== 'matchtrader_api')) {
    return pause('Paused · Could not verify the active account.')
  }
  const {activation, distance} = rules || {}
  if (!Number.isSafeInteger(activation) || activation <= 0 ||
      !Number.isSafeInteger(distance) || distance <= 0 ||
      (rules.trail !== undefined && rules.trail !== true) ||
      (previous && (previous.activation !== activation || previous.distance !== distance))) {
    return pause('Paused · Review your trailing rules and start again.')
  }

  // The API reports UTC timestamps. A new response can contain an old sync.
  function time(value) {
    if (typeof value !== 'string' ||
        !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|\+00:00)$/.test(value)) return NaN
    const ms = Date.parse(value)
    return Number.isFinite(ms) && new Date(ms).toISOString().slice(0, 19) === value.slice(0, 19) ? ms : NaN
  }
  const fresh = snapshot.freshness?.positions
  const at = time(fresh?.last_success_at), server = time(snapshot.server_time)
  if (fresh?.status !== 'fresh' || fresh.is_stale !== false || fresh.last_error != null ||
      !Number.isSafeInteger(nowMs) || !(at <= server && server <= nowMs && nowMs - at <= 60000) ||
      (previous && (at < previous.at || server < previous.server))) {
    return pause('Paused · Position data is delayed or unverified.')
  }

  const base = {connectionId, activation, distance, at, server}
  const rows = snapshot.positions
  if (!Array.isArray(rows)) return pause('Paused · Open trades are unavailable.')
  const tickets = new Set()
  let trade
  for (const row of rows) {
    const id = row?.id
    if (!((typeof id === 'string' && id.trim() && id === id.trim()) ||
          (Number.isSafeInteger(id) && id > 0)) || tickets.has(String(id)) ||
        typeof row.symbol !== 'string' || !row.symbol.trim()) {
      return pause('Paused · Could not verify the open trades.')
    }
    tickets.add(String(id))
    if (row.symbol !== 'US30') continue
    if (trade) return pause('Paused · More than one US30 trade is open.')
    trade = row
  }
  if (!trade) {
    if (previous?.status === 'tracking') return pause('Paused · The watched US30 trade is no longer listed.')
    return Object.freeze({...base, status: 'waiting', text: 'Waiting for one open US30 trade with a stop.'})
  }

  // Use integer millionths for comparisons, including fractional point quotes.
  const scale = 1_000_000
  function price(value) {
    if ((typeof value !== 'string' && typeof value !== 'number') ||
        !/^\d{1,9}(?:\.\d{1,6})?$/.test(String(value))) return 0
    return Math.round(Number(value) * scale)
  }
  const side = typeof trade.side === 'string' ? trade.side.toUpperCase() : ''
  const dir = side === 'BUY' ? 1 : side === 'SELL' ? -1 : 0
  const entry = price(trade.open_price), current = price(trade.current_price), venue = price(trade.sl_price)
  if (!dir || !entry || !current) return pause('Paused · Check the US30 direction and prices.')
  if (!venue || dir * (current - venue) <= 0) return pause('Paused · A valid US30 stop is required.')
  const prior = previous?.status === 'tracking' ? previous : null
  if (prior && (prior.ticket !== trade.id || prior.side !== side || prior.entry !== entry / scale)) {
    return pause('Paused · The US30 trade changed. Start a new watch.')
  }
  if (previous && at === previous.at &&
      (!prior || prior.price !== current / scale || prior.venue !== venue / scale)) {
    return pause('Paused · Conflicting prices for the same sync.')
  }
  const tighter = dir === 1 ? Math.max : Math.min
  const best = tighter(current, prior ? price(prior.best) : entry)
  let stop = tighter(venue, prior ? price(prior.stop) : venue)
  const hit = dir * (current - stop) <= 0
  const active = dir * (best - entry) >= activation * scale
  if (active && !hit) stop = tighter(stop, best - dir * distance * scale)
  const level = stop / scale
  const text = hit ? `US30 · Paper stop reached at ${level}. No order sent.`
    : active ? `US30 · Paper stop ${level} · Best price ${best / scale}`
    : `US30 · Paper stop ${level} · Waiting for +${activation} points`
  return Object.freeze({...base, ticket: trade.id, side, entry: entry / scale,
    price: current / scale, venue: venue / scale, best: best / scale, stop: level,
    status: hit ? 'hit' : 'tracking', text})
}
