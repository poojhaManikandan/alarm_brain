const API_BASE = 'http://127.0.0.1:8001';
const WS_URL = 'ws://127.0.0.1:8001/ws/alarms';

let alarms = [];
let ackedIds = new Set();
let currentFilter = 'all';
let ackTotal = 0;
let suppCount = 0;
function tickClock() {
  document.getElementById('clock').textContent =
    new Date().toLocaleTimeString('en-GB', { hour12: false });
}

tickClock();
setInterval(tickClock, 1000);

function setLiveDot(online) {
  const dot = document.getElementById('live-dot');

  if (online) {
    dot.classList.remove('offline');
    return;
  }

  dot.classList.add('offline');
}

async function loadInitialState() {
  try {
    const [activeResponse, metricsResponse] = await Promise.all([
      fetch(`${API_BASE}/alarms/active`),
      fetch(`${API_BASE}/metrics`),
    ]);
    const activeData = await activeResponse.json();
    const metricsData = await metricsResponse.json();

    alarms = sortAlarms((activeData.alarms || []).map(mapBackendAlarm));
    applyMetrics(metricsData);
    addLog(now(), `Loaded ${alarms.length} active alarms`, 'muted');
    renderAll();
  } catch (error) {
    setLiveDot(false);
    addLog(now(), 'Backend unavailable', 'muted');
  }
}

async function startDemoFeed() {
  try {
    const response = await fetch(`${API_BASE}/simulator/start`, { method: 'POST' });
    const data = await response.json();
    addLog(now(), `Random event feed ${data.status}`, 'success');
  } catch (error) {
    addLog(now(), 'Random event feed unavailable', 'muted');
  }
}

async function refreshActiveAlarms() {
  try {
    const response = await fetch(`${API_BASE}/alarms/active`);
    const data = await response.json();
    alarms = sortAlarms((data.alarms || []).map(mapBackendAlarm));
    renderAll();
  } catch (error) {
    setLiveDot(false);
  }
}

function connectWS() {
  let ws;

  try {
    ws = new WebSocket(WS_URL);
  } catch (error) {
    setLiveDot(false);
    return;
  }

  ws.onopen = () => {
    setLiveDot(true);
    addLog(now(), 'Backend WebSocket connected', 'success');
  };

  ws.onclose = () => {
    setLiveDot(false);
    addLog(now(), 'Connection lost; retrying in 5s', 'muted');
    setTimeout(connectWS, 5000);
  };

  ws.onerror = () => {
    ws.close();
  };

  ws.onmessage = (event) => {
    try {
      handleBackendMessage(JSON.parse(event.data));
    } catch (error) {
      console.error('WebSocket parse error', error);
    }
  };
}

function handleBackendMessage(message) {
  if (message.type === 'snapshot') {
    alarms = sortAlarms((message.alarms || []).map(mapBackendAlarm));
    applyMetrics(message.metrics || {});
    addLog(now(), `Loaded ${alarms.length} active alarms`, 'muted');
    renderAll();
    return;
  }

  if (message.type === 'alarm.broadcast' && message.alarm) {
    upsertAlarm(mapBackendAlarm(message.alarm, message.reason));
    addLog(now(), `${message.alarm.alarm_code} prioritized`, severityClass(message.alarm.severity));
    refreshMetrics();
    renderAll();
    return;
  }

  if (message.type === 'alarm.resolved' && message.alarm) {
    removeAlarm(message.alarm.id);
    addLog(now(), `${message.alarm.alarm_code} returned normal`, 'success');
    refreshMetrics();
    renderAll();
    return;
  }

  if (message.type === 'alarm.acknowledged' && message.alarm) {
    const mapped = mapBackendAlarm(message.alarm);
    ackedIds.add(mapped.id);
    upsertAlarm(mapped);
    ackTotal = Math.max(ackTotal, ackedIds.size);
    addLog(now(), `${mapped.alarmCode} acknowledged`, 'success');
    refreshMetrics();
    renderAll();
  }
}

function upsertAlarm(alarm) {
  const index = alarms.findIndex((item) => item.id === alarm.id);
  if (index >= 0) {
    alarms[index] = alarm;
  } else {
    alarms.unshift(alarm);
  }
  alarms = sortAlarms(alarms);
}

function removeAlarm(id) {
  alarms = alarms.filter((alarm) => alarm.id !== id);
}

function sortAlarms(items) {
  return [...items].sort((left, right) => {
    const scoreDifference = (right.score || right.priority_score || 0) - (left.score || left.priority_score || 0);
    if (scoreDifference !== 0) return scoreDifference;
    return String(right.timestamp || right.last_seen || '').localeCompare(String(left.timestamp || left.last_seen || ''));
  });
}

function mapBackendAlarm(alarm, reason) {
  const uiSeverity = normalizeSeverity(alarm.severity);
  const timestamp = new Date(alarm.last_seen || alarm.first_seen || Date.now());

  if (alarm.status === 'acknowledged') {
    ackedIds.add(alarm.id);
  }

  return {
    id: alarm.id,
    alarmCode: alarm.alarm_code,
    machineId: alarm.machine_id,
    source: alarm.source,
    title: alarm.message,
    sub: buildSubText(alarm),
    severity: uiSeverity,
    score: alarm.priority_score,
    reasons: buildReasons(alarm, reason),
    zone: alarm.metadata?.zone || alarm.machine_id,
    timestamp: timestamp.toLocaleTimeString('en-GB', { hour12: false }),
    status: alarm.status,
  };
}

function normalizeSeverity(severity) {
  if (severity === 'critical') return 'critical';
  if (severity === 'high' || severity === 'medium') return 'warning';
  return 'info';
}

function severityClass(severity) {
  const normalized = normalizeSeverity(severity);
  if (normalized === 'critical') return 'danger';
  if (normalized === 'warning') return 'warning';
  return 'muted';
}

function buildSubText(alarm) {
  const parts = [alarm.machine_id, alarm.source, alarm.alarm_code];

  if (alarm.value !== null && alarm.value !== undefined) {
    const unit = alarm.unit || '';
    parts.push(`value ${alarm.value}${unit}`);
  }

  if (alarm.threshold !== null && alarm.threshold !== undefined) {
    const unit = alarm.unit || '';
    parts.push(`threshold ${alarm.threshold}${unit}`);
  }

  return parts.join(' | ');
}

function buildReasons(alarm, backendReason) {
  const reasons = [];

  if (backendReason) reasons.push(backendReason);
  reasons.push(`${alarm.severity} severity scored by backend`);

  if (alarm.occurrence_count > 1) {
    reasons.push(`${alarm.occurrence_count} repeated events merged into one alarm`);
  }

  if (alarm.value !== null && alarm.threshold !== null && alarm.value !== undefined && alarm.threshold !== undefined) {
    reasons.push(`Measured value ${alarm.value} crossed threshold ${alarm.threshold}`);
  }

  if (alarm.metadata?.safety_related) reasons.push('Safety related event');
  if (alarm.metadata?.production_blocking) reasons.push('Production blocking event');

  return reasons;
}

function renderAll() {
  try {
    renderAlarms();
    updateStats();
    updateZones();
  } catch (error) {
    console.error('Render failed', error);
    addLog(now(), `Render failed: ${error.message}`, 'danger');
  }
}

function renderAlarms() {
  const list = document.getElementById('alarm-list');
  const syncStatus = document.getElementById('sync-status');

  const normalizedAlarms = alarms.map(normalizeUiAlarm);
  if (syncStatus) syncStatus.textContent = `Active: ${normalizedAlarms.length}`;
  const visible = normalizedAlarms.filter((alarm) => {
    const isAcked = ackedIds.has(alarm.id) || alarm.status === 'acknowledged';
    if (currentFilter === 'all') return true;
    if (currentFilter === 'critical') return alarm.severity === 'critical' && !isAcked;
    if (currentFilter === 'warning') return alarm.severity === 'warning' && !isAcked;
    if (currentFilter === 'acked') return isAcked;
    return true;
  });

  if (visible.length === 0) {
    list.innerHTML = emptyStateHTML(normalizedAlarms.length);
  } else {
    list.innerHTML = visible.map(safeCardHTML).join('');
  }

  const note = document.getElementById('supp-note');
  note.style.display = suppCount > 0 ? 'flex' : 'none';
  document.getElementById('supp-text').textContent =
    `${suppCount} alarms suppressed by backend policy`;
}

function emptyStateHTML(receivedCount = 0) {
  return `<div class="empty-state" id="empty-state">
    <i class="ti ti-wifi-off"></i>
    <p>${receivedCount > 0 ? 'No alarms match this filter.' : 'Waiting for backend alarms...'}</p>
    <p class="empty-sub">Received ${receivedCount} active alarms from backend</p>
  </div>`;
}

function normalizeUiAlarm(alarm) {
  return {
    id: alarm.id || crypto.randomUUID(),
    alarmCode: alarm.alarmCode || alarm.alarm_code || 'UNKNOWN',
    machineId: alarm.machineId || alarm.machine_id || 'UNKNOWN',
    source: alarm.source || 'UNKNOWN',
    title: alarm.title || alarm.message || 'Industrial alarm',
    sub: alarm.sub || buildSubText({
      machine_id: alarm.machineId || alarm.machine_id || 'UNKNOWN',
      source: alarm.source || 'UNKNOWN',
      alarm_code: alarm.alarmCode || alarm.alarm_code || 'UNKNOWN',
      value: alarm.value,
      threshold: alarm.threshold,
      unit: alarm.unit,
    }),
    severity: normalizeSeverity(alarm.severity),
    score: alarm.score || alarm.priority_score || 0,
    reasons: Array.isArray(alarm.reasons) ? alarm.reasons : ['Prioritized by backend decision engine'],
    zone: alarm.zone || alarm.metadata?.zone || alarm.machineId || alarm.machine_id || 'Plant',
    timestamp: alarm.timestamp || new Date(alarm.last_seen || alarm.first_seen || Date.now()).toLocaleTimeString('en-GB', { hour12: false }),
    status: alarm.status || 'active',
  };
}

function safeCardHTML(alarm) {
  try {
    return cardHTML(alarm);
  } catch (error) {
    return fallbackCardHTML(alarm, error);
  }
}

function fallbackCardHTML(alarm, error) {
  return `<div class="acard warning">
    <div class="acard-top">
      <div>
        <div class="acard-meta">
          <span class="pill pill-warning">Warning</span>
          <span style="font-size:10px;color:var(--text-muted)">${escHtml(alarm.zone)}</span>
        </div>
        <div class="acard-title">${escHtml(alarm.title)}</div>
        <div class="acard-sub">Render fallback: ${escHtml(error.message)}</div>
      </div>
    </div>
  </div>`;
}

function cardHTML(alarm) {
  const isAcked = ackedIds.has(alarm.id) || alarm.status === 'acknowledged';
  const scoreClass = alarm.severity === 'critical' ? 'danger'
    : alarm.severity === 'warning' ? 'warning'
    : 'info';
  const pillClass = alarm.severity === 'critical' ? 'pill-danger'
    : alarm.severity === 'warning' ? 'pill-warning'
    : 'pill-info';
  const fillColor = alarm.severity === 'critical' ? 'var(--red)'
    : alarm.severity === 'warning' ? 'var(--amber)'
    : 'var(--blue)';
  const scorePct = Math.min(100, alarm.score);

  const reasonsHTML = alarm.reasons.map((reason) => {
    const icon = reasonIcon(reason);
    return `<div class="reason">
      <i class="ti ${icon.cls} ${icon.color}" aria-hidden="true"></i>${escHtml(reason)}
    </div>`;
  }).join('');

  return `
  <div class="acard ${alarm.severity}${isAcked ? ' acked' : ''}" id="card-${alarm.id}">
    <div class="acard-top">
      <div style="flex:1;min-width:0">
        <div class="acard-meta">
          <span class="pill ${pillClass}">${label(alarm.severity)}</span>
          <span style="font-size:10px;color:var(--text-muted)">
            <i class="ti ti-map-pin" style="font-size:9px" aria-hidden="true"></i>
            ${escHtml(alarm.zone)}
          </span>
          <span style="font-size:10px;color:var(--text-muted)">${escHtml(alarm.timestamp)}</span>
        </div>
        <div class="acard-title">${escHtml(alarm.title)}</div>
        <div class="acard-sub">${escHtml(alarm.sub)}</div>
      </div>
      <div class="score-col">
        <span class="score-n ${scoreClass}">${alarm.score}</span>
        <span class="score-lbl">SCORE</span>
        <div class="score-track">
          <div class="score-fill" style="width:${scorePct}%;background:${fillColor}"></div>
        </div>
      </div>
    </div>
    <div class="reasons">
      <div class="reasons-lbl">WHY PRIORITIZED</div>
      ${reasonsHTML}
    </div>
    <button class="ack-btn" onclick="ackAlarm('${alarm.id}', this)" ${isAcked ? 'disabled' : ''}>
      ${isAcked ? 'Acknowledged' : 'Acknowledge'}
    </button>
  </div>`;
}

function reasonIcon(reason) {
  const text = reason.toLowerCase();
  if (text.includes('critical') || text.includes('severity')) {
    return { cls: 'ti-flame', color: 'danger' };
  }
  if (text.includes('repeat') || text.includes('merged')) {
    return { cls: 'ti-refresh', color: 'warning' };
  }
  if (text.includes('production') || text.includes('safety')) {
    return { cls: 'ti-shield-exclamation', color: 'danger' };
  }
  if (text.includes('threshold') || text.includes('crossed')) {
    return { cls: 'ti-trending-up', color: 'warning' };
  }
  return { cls: 'ti-info-circle', color: 'muted' };
}

async function ackAlarm(id, btn) {
  btn.disabled = true;

  try {
    const response = await fetch(`${API_BASE}/alarms/${id}/ack`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        operator_id: 'control-room-operator',
        note: 'Acknowledged from HMI dashboard',
      }),
    });
    const data = await response.json();

    if (data.status !== 'acknowledged') {
      throw new Error('Alarm not found');
    }

    ackedIds.add(id);
    ackTotal = Math.max(ackTotal, ackedIds.size);
    btn.textContent = 'Acknowledged';
    const card = document.getElementById(`card-${id}`);
    if (card) card.classList.add('acked');
    addLog(now(), `Alarm ${id.slice(0, 6)} acknowledged`, 'success');
    refreshMetrics();
    renderAll();
  } catch (error) {
    btn.disabled = false;
    addLog(now(), 'Acknowledge failed', 'danger');
  }
}

function setFilter(btn, type) {
  currentFilter = type;
  document.querySelectorAll('.filter-btn').forEach((button) => button.classList.remove('active'));
  btn.classList.add('active');
  renderAlarms();
}

function updateStats() {
  const unacked = alarms.filter((alarm) => !ackedIds.has(alarm.id) && alarm.status !== 'acknowledged');
  const criticalCount = unacked.filter((alarm) => alarm.severity === 'critical').length;
  const warningCount = unacked.filter((alarm) => alarm.severity === 'warning').length;

  document.getElementById('crit-count').textContent = criticalCount;
  document.getElementById('warn-count').textContent = warningCount;
  document.getElementById('supp-count').textContent = suppCount;
  document.getElementById('ack-count').textContent = ackTotal;
}

function updateZones() {
  const zoneCounts = new Map();

  alarms
    .filter((alarm) => !ackedIds.has(alarm.id) && alarm.status !== 'acknowledged')
    .forEach((alarm) => {
      const current = zoneCounts.get(alarm.zone) || { critical: 0, warning: 0 };
      if (alarm.severity === 'critical') current.critical += 1;
      if (alarm.severity === 'warning') current.warning += 1;
      zoneCounts.set(alarm.zone, current);
    });

  const zones = Array.from(zoneCounts.entries()).slice(0, 4);
  while (zones.length < 4) {
    zones.push([`Zone ${String.fromCharCode(65 + zones.length)}`, { critical: 0, warning: 0 }]);
  }

  document.getElementById('zone-grid').innerHTML = zones.map(([zone, counts]) => {
    const stateClass = counts.critical > 0 ? 'hot' : counts.warning > 0 ? 'warm' : '';
    const labelText = counts.critical > 0 ? `${counts.critical} critical`
      : counts.warning > 0 ? `${counts.warning} warning`
      : 'clear';

    return `<div class="zone ${stateClass}">
      <div class="zone-name ${stateClass ? '' : 'muted'}">${escHtml(zone)}</div>
      <div class="zone-count">${escHtml(labelText)}</div>
    </div>`;
  }).join('');
}

async function refreshMetrics() {
  try {
    const response = await fetch(`${API_BASE}/metrics`);
    applyMetrics(await response.json());
    updateStats();
  } catch (error) {
    addLog(now(), 'Metric refresh failed', 'muted');
  }
}

function applyMetrics(metrics) {
  suppCount = metrics.alarms_suppressed ?? suppCount;
}

function addLog(time, message, type = 'muted') {
  const log = document.getElementById('log');
  const row = document.createElement('div');
  row.className = 'log-row';
  row.innerHTML = `<span class="log-time">${escHtml(time)}</span><span class="log-msg ${type}">${escHtml(message)}</span>`;
  log.prepend(row);

  while (log.children.length > 8) {
    log.removeChild(log.lastChild);
  }
}

function now() {
  return new Date().toLocaleTimeString('en-GB', { hour12: false });
}

function label(value) {
  return value.charAt(0).toUpperCase() + value.slice(1);
}

function escHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, (char) => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#039;',
  }[char]));
}

window.addEventListener('DOMContentLoaded', () => {
  startDemoFeed();
  loadInitialState();
  connectWS();
  setInterval(refreshActiveAlarms, 3000);
  setInterval(refreshMetrics, 5000);
});
