// ==================== 实时监控仪表盘 ====================

// ---- SSE / Polling 连接管理 ----
var dashEventSource = null;
var dashPaused = false;
var dashUsePolling = false;
var dashPollTimer = null;

function dashboardInit() {
  // 页面首次切换到仪表盘时初始化
  if (dashPaused || dashEventSource || dashPollTimer) return; // 已初始化
  if (!trendChart && window.Chart) initTrendChart();
  if (window.EventSource && !dashUsePolling) {
    connectSSE();
  } else {
    startPolling();
  }
}

function connectSSE() {
  if (dashEventSource) { dashEventSource.close(); }
  dashEventSource = new EventSource('/api/dashboard/stream');
  dashEventSource.onopen = function() {
    setDashConnection(true, 'SSE 已连接');
    dashboardRefresh();
  };
  dashEventSource.onmessage = function(e) {
    try {
      var data = JSON.parse(e.data);
      dashboardUpdate(data);
    } catch(err) {}
  };
  dashEventSource.onerror = function() {
    setDashConnection(false, 'SSE 断开，重连中...');
    document.getElementById('dash-subtitle').textContent = '连接中断 · 自动重连中';
    // EventSource 自动重连，8秒后如果还没恢复就降级为轮询
    if (dashEventSource._fallbackTimer) return;
    dashEventSource._fallbackTimer = setTimeout(function() {
      if (dashEventSource) dashEventSource._fallbackTimer = null;
      if (dashEventSource && dashEventSource.readyState !== 1) {
        dashEventSource.close();
        dashEventSource = null;
        dashUsePolling = true;
        startPolling();
      }
    }, 8000);
  };
}

function startPolling() {
  setDashConnection(true, '轮询模式');
  document.getElementById('dash-subtitle').textContent = '轮询中 · 每 5 秒';
  dashboardRefresh();
  dashPollTimer = setInterval(dashboardRefresh, 5000);
}

function stopPolling() {
  if (dashPollTimer) { clearInterval(dashPollTimer); dashPollTimer = null; }
}

function dashboardTogglePause() {
  dashPaused = !dashPaused;
  var btn = document.getElementById('dash-pause-btn');
  if (dashPaused) {
    btn.textContent = '▶ 恢复';
    btn.className = 'btn btn-primary btn-sm';
    if (dashEventSource) { dashEventSource.close(); dashEventSource = null; }
    stopPolling();
    setDashConnection(false, '已暂停');
    document.getElementById('dash-subtitle').textContent = '已暂停 · 点击恢复';
  } else {
    btn.textContent = '⏸ 暂停';
    btn.className = 'btn btn-secondary btn-sm';
    if (window.EventSource && !dashUsePolling) {
      connectSSE();
    } else {
      startPolling();
    }
  }
}

function setDashConnection(connected, text) {
  var dot = document.getElementById('dash-connection-dot');
  dot.className = 'dot ' + (connected ? 'dot-online' : 'dot-offline');
  document.getElementById('dash-connection-text').textContent = text;
}

function dashboardRefresh() {
  get('/api/dashboard/metrics').then(function(r) {
    if (r && r.checks && r.checks.length > 0) {
      dashboardUpdate(r);
    }
  });
}

async function dashboardInspect() {
  const btn = document.querySelector('[onclick="dashboardInspect()"]');
  const note = document.getElementById('monitor-note');
  btn.disabled = true;
  btn.textContent = '正在巡检…';
  try {
    const result = await post('/api/inspect/run', {});
    if (result.error) {
      note.hidden = false;
      note.textContent = '巡检未完成。' + result.error;
    } else {
      note.hidden = true;
      dashboardRefresh();
    }
  } finally {
    btn.disabled = false;
    btn.textContent = '立即巡检';
  }
}

// ---- Chart.js 趋势图 ----
var trendChart = null;

function initTrendChart() {
  var ctx = document.getElementById('trend-chart').getContext('2d');
  trendChart = new Chart(ctx, {
    type: 'line',
    data: {
      labels: [],
      datasets: [
        { label: '内存 %', data: [], borderColor: '#4f46e5', backgroundColor: 'rgba(79,70,229,0.05)', tension: 0.3, fill: true, pointRadius: 1 },
        { label: '磁盘峰值 %', data: [], borderColor: '#f59e0b', backgroundColor: 'rgba(245,158,11,0.05)', tension: 0.3, fill: true, pointRadius: 1 }
        ,{ label: 'CPU %', data: [], borderColor: '#059985', pointRadius: 2, tension: 0 }
      ]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      scales: {
        y: { min: 0, max: 100, ticks: { callback: function(v) { return v + '%'; } } },
        x: { ticks: { maxTicksLimit: 12, autoSkip: true } }
      },
      plugins: { legend: { position: 'bottom' } }
    }
  });

  applyChartTheme();
  get('/api/dashboard/history?minutes=60').then(r => {
    (r.timeline || []).slice().reverse().forEach(pt => addChartPoint(pt, true));
    trendChart.update('none');
  });
}

function applyChartTheme() {
  if (!trendChart) return;
  const style = getComputedStyle(document.documentElement);
  for (const axis of ['x', 'y']) {
    trendChart.options.scales[axis].ticks.color = style.getPropertyValue('--text-secondary');
    trendChart.options.scales[axis].grid.color = style.getPropertyValue('--border');
  }
  trendChart.options.plugins.legend.labels.color = style.getPropertyValue('--text');
  trendChart.update('none');
}

function addChartPoint(pt, prepend = false) {
  if (!trendChart || !pt.time || trendChart.data.labels.includes(pt.time)) return;
  const disks = Object.keys(pt).filter(k => /dev|^[a-z]:|^disk_pct$/i.test(k) && Number.isFinite(pt[k])).map(k => pt[k]);
  const disk = disks.length ? Math.max(...disks) : null;
  if (disk == null && pt.memory_pct == null && pt.cpu_pct == null) return;
  document.getElementById('trend-empty').hidden = true;
  const method = prepend ? 'unshift' : 'push';
  const data = trendChart.data;
  data.labels[method](pt.time);
  data.datasets[0].data[method](pt.memory_pct ?? null);
  data.datasets[1].data[method](disk);
  data.datasets[2].data[method](pt.cpu_pct ?? null);
  if (data.labels.length > 720) {
    data.labels.shift();
    data.datasets.forEach(ds => ds.data.shift());
  }
  if (!prepend) trendChart.update('none');
}

// ---- 仪表盘更新 ----
var _lastLogTimestamp = '';

function dashboardUpdate(metrics) {
  if (dashPaused) return;

  // 卡片和图表始终更新
  if (metrics.timestamp !== _lastLogTimestamp) document.getElementById("monitor-note").hidden = true;
  updateStatusCards(metrics.checks);

  // 告警和日志做去重：同一次巡检数据不重复追加
  var ts = metrics.timestamp || '';
  var isDuplicate = ts && ts === _lastLogTimestamp;
  if (ts && !isDuplicate) _lastLogTimestamp = ts;

  if (!isDuplicate) {
    updateAlertFeed(metrics.alerts);
    updateLiveLog(metrics);
  }

  // 添加图表数据点（从 checks 中提取）
  var tsPoint = extractTimeseriesPoint(metrics.checks, metrics.timestamp);
  if (!isDuplicate) addChartPoint(tsPoint);

  // 更新副标题
  var s = metrics.summary;
  var modeText = metrics.mode ? (' [' + metrics.mode + ']') : '';
  document.getElementById('dash-subtitle').textContent =
    ts + '  ·  正常 ' + (s.normal || 0) + ' · 告警:' + (s.warning || 0) + ' · 异常:' + (s.error || 0) + modeText;
}

function extractTimeseriesPoint(checks, timestamp) {
  var pt = { time: timestamp ? timestamp.substring(11, 19) : '' };
  for (var i = 0; i < checks.length; i++) {
    var c = checks[i];
    var items = c.items || [];
    for (var j = 0; j < items.length; j++) {
      var detail = items[j].detail || '';
      var num = parseFloat(detail);
      if (!isNaN(num) && num <= 100) {
        pt[items[j].label] = num;
        if (c.type === "disk") pt.disk_pct = Math.max(pt.disk_pct || 0, num);
      }
    }
    if (c.type === "cpu" && c.summary?.includes("%")) pt.cpu_pct = parseFloat(c.summary);
    // 内存：从 summary 提取百分比
    if (c.type === 'memory') {
      var pctMatch = (c.summary || '').match(/(\d+\.?\d*)%/);
      if (pctMatch) pt.memory_pct = parseFloat(pctMatch[1]);
    }
  }
  return pt;
}

// ---- 状态卡片 ----
var CARD_MAP = {
  'ports': 'card-ports',
  'nginx': 'card-nginx',
  'oa':    'card-oa',
  'disk':  'card-disk',
  'cpu':'card-cpu',
  'memory':'card-memory'
};

function updateStatusCards(checks) {
  const labels = {normal:'正常', warning:'告警', error:'异常'};
  Object.entries(CARD_MAP).forEach(([type, id]) => {
    const card = document.getElementById(id);
    const check = checks.find(x => x.type === type);
    const items = check?.items || [];
    const summary = check?.summary || '未采集到此项';
    const values = items.map(x => parseFloat(x.detail)).filter(Number.isFinite);
    let value = labels[check?.status] || '未知';
    if (type === 'disk') value = values.length ? Math.max(...values) + '%' : '—';
    if (type === 'memory' || type === 'cpu') value = summary.match(/[0-9.]+%/)?.[0] || '—';
    if (type === 'ports') value = items.length ? items.filter(x => x.status === 'ok').length + '/' + items.length : '—';
    card.dataset.status = check?.status || 'unknown';
    card.querySelector('.card-value').textContent = value;
    card.querySelector('.card-detail').textContent = summary;
  });
}

// ---- 告警时间线 ----
var alertCount = 0;
function updateAlertFeed(alerts) {
  var feed = document.getElementById('alert-feed');
  if (!alerts || alerts.length === 0) {
    if (alertCount === 0) feed.innerHTML = '<div class="alert-empty">暂无告警</div>';
    return;
  }
  // 清空空状态
  if (alertCount === 0) feed.innerHTML = '';
  for (var i = alerts.length - 1; i >= 0; i--) {
    alertCount++;
    var a = alerts[i];
    var div = document.createElement('div');
    div.className = 'alert-item alert-' + a.severity;
    div.innerHTML = '<span class="alert-dot"></span><span class="alert-time">' + escapeHtml(a.time) + '</span><span class="alert-msg">' + escapeHtml(a.title) + '</span>';
    feed.insertBefore(div, feed.firstChild);
  }
  // 保留最近 50 条
  while (feed.children.length > 50) feed.removeChild(feed.lastChild);
}

// ---- 实时日志控制台 ----
var logLineCount = 0;
function updateLiveLog(metrics) {
  var log = document.getElementById('live-log');
  if (logLineCount === 0) log.innerHTML = '';
  logLineCount++;
  var s = metrics.summary || {};
  var line = document.createElement('div');
  line.className = 'log-line';
  var time = (metrics.timestamp || '').substring(11, 19) || new Date().toTimeString().substring(0, 8);
  line.innerHTML = '<span class="log-time">[' + escapeHtml(time) + ']</span> 巡检完成 | 正常:<span class="log-ok">' + (s.normal || 0) + '</span> 告警:<span class="log-warn">' + (s.warning || 0) + '</span> 异常:<span class="log-err">' + (s.error || 0) + '</span>';
  log.appendChild(line);
  log.scrollTop = log.scrollHeight;
  // 保留最近 100 条
  while (log.children.length > 100) log.removeChild(log.firstChild);
}
