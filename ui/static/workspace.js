// ============ Dev Hot-Reload（仅 URL 带 ?dev=1 时启用，生产零影响） ============
(function () {
  if (!/[\?&]dev=1(&|$)/.test(location.search)) return;
  var last = null;
  setInterval(function () {
    fetch('/api/dev/version', { cache: 'no-store' })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (last === null) { last = d.ts; return; }
        if (d.ts !== last) location.reload();
      })
      .catch(function () { /* 后端未就绪时静默重试 */ });
  }, 2000);
})();

// ============ 使用小贴士（各页面右上角按钮 + 可拖拽浮窗） ============
var PAGE_TIPS = {
  inspect: {
    title: "经典巡检",
    items: [
      "点击「立即巡检」执行一次完整巡检：关键端口(80/443/8080/3306/6379) / Nginx / OA应用 / 磁盘 / 内存 五项检测",
      "巡检完成自动附带 AI 预警分析报告：异常项按严重程度排序，并给出优先级改进策略",
      "拖动滑条设置巡检间隔（10~300 秒），点「定时巡检」启动自动调度，运行中可「调整间隔」或「停止」",
      "「巡检历史」按天数（1~30 天）查询历史记录，「数据库统计」查看巡检数据的存储概况",
      "默认模拟模式使用随机数据；如需真实检测，在 config.yaml 配置 SSH 或 local 模式（巡检结果会同步推送至「实时监控」页）"
    ]
  },
  log: {
    title: "日志分析",
    items: [
      "粘贴运维日志到输入框，点击分析后自动匹配 10+ 常见故障模式",
      "点击「识别截图」上传报错截图，OCR 自动提取日志文本再分析",
      "分析结果输出：故障原因定位 + 严重程度评估 + 分步排查建议",
      "适合场景：Nginx 502/504、服务崩溃、端口冲突、连接超时等"
    ]
  },
  qa: {
    title: "知识问答",
    items: [
      "基于知识库的 Agentic RAG 多步推理问答，回答严格依据已导入文档",
      "回答以流式输出，并在末尾标注引用来源（点击可查看原始文档）",
      "「新对话」开启全新上下文；左侧会话列表可切换历史对话或删除",
      "批量问答：每行一个问题（最多 20 题），适合批量验证文档知识覆盖",
      "知识库引擎未就绪时（侧边栏状态），问答会自动拦截并提示等待"
    ]
  },
  kb: {
    title: "知识库",
    items: [
      "支持拖拽或点击上传 PDF / Word / PPT / HTML / TXT / 图片，自动分块向量化",
      "图谱探索：按实体类型搜索（服务/主机/文档/人员等），关系图谱可视化",
      "单击图谱节点查看详情，双击展开邻居节点，支持路径发现（实体 A→B 的关联链）",
      "「全图」加载完整图谱，「全屏」进入沉浸式浏览，Esc 退出",
      "问答效果取决于文档质量与分块策略，建议上传结构化文档"
    ]
  },
  diag: {
    title: "诊断工具箱",
    items: [
      "SSL 证书：输入域名单检，或批量检测（每行一个域名）查看到期时间与链完整性",
      "网络诊断：Ping / 端口连通性 / DNS 解析 / 路由追踪 / HTTP 状态",
      "数据库：MySQL / Redis / SQL Server / Oracle 健康检查，支持慢查询分析",
      "安全基线：SSH配置 / 失败登录 / 防火墙 / 监听端口 单项审计，或一键全量审计",
      "所有结果输出到当前页面的输出框，可直接复制"
    ]
  },
  commands: {
    title: "运维命令大全",
    items: [
      "支持按命令名称或功能关键词双向搜索，实时过滤结果",
      "左侧分类标签筛选（系统信息 / 网络 / 进程 / 磁盘 / 日志等）",
      "点击命令卡片展开查看语法、参数说明与使用示例",
      "搜索关键词会在结果卡片中高亮显示"
    ]
  }
};

(function () {
  // 为每个功能页右上角注入小贴士按钮
  document.querySelectorAll('.page').forEach(function (p) {
    var key = p.id.replace('page-', '');
    if (!PAGE_TIPS[key]) return;
    var btn = document.createElement('button');
    btn.className = 'tip-btn';
    btn.title = '使用小贴士';
    btn.innerHTML = '<svg class="btn-icon"><use href="#icon-help-circle"></use></svg>使用小贴士';
    btn.addEventListener('click', function () { openTip(key); });
    if (key === 'dashboard') p.querySelector('.dash-controls').appendChild(btn);
    else p.appendChild(btn);
  });

  var win = document.getElementById('tip-window');
  var bar = document.getElementById('tip-bar');
  var titleEl = document.getElementById('tip-title');
  var bodyEl = document.getElementById('tip-body');
  var drag = null;

  function openTip(key) {
    var tip = PAGE_TIPS[key];
    if (!tip) return;
    titleEl.textContent = tip.title;
    bodyEl.innerHTML = '<ol>' + tip.items.map(function (t) {
      return '<li>' + t + '</li>';
    }).join('') + '</ol>';
    // 初始定位：视口居中
    win.style.display = 'block';
    var w = win.offsetWidth, h = win.offsetHeight;
    win.style.left = Math.max(8, Math.round((window.innerWidth - w) / 2)) + 'px';
    win.style.top = Math.max(8, Math.round((window.innerHeight - h) / 2)) + 'px';
  }
  function closeTip() { win.style.display = 'none'; }

  document.getElementById('tip-close').addEventListener('click', closeTip);
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && win.style.display !== 'none') closeTip();
  });

  // 拖拽（标题栏抓手，pointer capture 保证拖出窗口仍跟手）
  bar.addEventListener('pointerdown', function (e) {
    if (e.target.closest('.tip-close')) return;
    drag = { dx: e.clientX - win.offsetLeft, dy: e.clientY - win.offsetTop };
    try { bar.setPointerCapture(e.pointerId); } catch (err) {}
  });
  bar.addEventListener('pointermove', function (e) {
    if (!drag) return;
    var x = Math.min(Math.max(0, e.clientX - drag.dx), window.innerWidth - win.offsetWidth);
    var y = Math.min(Math.max(0, e.clientY - drag.dy), window.innerHeight - 40);
    win.style.left = x + 'px';
    win.style.top = y + 'px';
  });
  bar.addEventListener('pointerup', function () { drag = null; });
  bar.addEventListener('pointercancel', function () { drag = null; });
})();

// ============ Page Switching ============
function switchPage(page) {
  document.querySelectorAll('#nav-items .nav-item').forEach(el => el.classList.remove('active'));
  document.querySelector(`.nav-item[data-page="${page}"]`).classList.add('active');
  document.querySelectorAll('.page').forEach(el => el.classList.remove('active'));
  document.getElementById('page-' + page).classList.add('active');
}
function switchSubTab(sub, btn) {
  document.querySelectorAll('#page-diag .sub-tab').forEach(el => el.classList.remove('active'));
  btn.classList.add('active');
  document.querySelectorAll('#page-diag .sub-page').forEach(el => el.classList.remove('active'));
  document.getElementById('sub-' + sub).classList.add('active');
}
function switchKBSubTab(sub, btn) {
  document.querySelectorAll('#page-kb .sub-tab').forEach(el => el.classList.remove('active'));
  btn.classList.add('active');
  document.querySelectorAll('#page-kb .sub-page').forEach(el => el.classList.remove('active'));
  document.getElementById('sub-kb-' + sub).classList.add('active');
  if (sub === 'graph') {
    loadAsset('vendor/vis-network.min.js').catch(assetFailure);
    kgLoadStats();
  }
}

// ============ Knowledge Graph Explorer ============

async function kgCopyNodeId(button) {
  const code = button.previousElementSibling;
  try {
    await navigator.clipboard.writeText(code.textContent);
    showToast('已复制节点 ID，可粘贴到路径查询');
  } catch {
    const range = document.createRange();
    range.selectNodeContents(code);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    showToast('已选中节点 ID，请手动复制');
  }
}

function kgSearch() {
  var q = document.getElementById('kg-search-query').value.trim();
  var t = document.getElementById('kg-search-type').value;
  if (!q && t === 'all') { kgLoadStats(); return; }
  var container = document.getElementById('kg-search-results');
  container.innerHTML = '<span style="color:#8b8fa3;">搜索中...</span>';
  var body = { query: q };
  if (t !== 'all') body.entity_type = t;
  post('/api/kg/search', body).then(function(r) {
    if (r.error) { container.innerHTML = '<div class="cmd-no-results"><p>' + escapeHtml(r.error) + '</p></div>'; return; }
    if (!r.results || r.results.length === 0) {
      container.innerHTML = '<div class="cmd-no-results"><p>未找到匹配的实体</p></div>';
      return;
    }
    var h = '<div style="font-size:12px;color:var(--text-secondary);margin-bottom:8px;">找到 ' + r.results.length + ' 个实体，遇到同名实体可按来源选择节点 ID 查询路径。</div>';
    r.results.forEach(function(node) {
      const sources = Array.isArray(node.sources) ? node.sources.join('、') : '';
      h += '<div class="kg-node-item" style="display:flex;align-items:center;gap:10px;padding:8px 12px;margin:4px 0;background:var(--bg-secondary);border-radius:6px;cursor:pointer;" onclick="kgExplore(\'' + jsQuoteAttr(node.id) + '\')" title="点击探索邻居">';
      h += '<span class="kg-type-badge" style="font-size:11px;padding:2px 8px;border-radius:10px;background:var(--blue-100);color:var(--blue-700);white-space:nowrap;">' + escapeHtml(node.type) + '</span>';
      h += '<div style="flex:1;min-width:0;overflow-wrap:anywhere;"><strong>' + escapeHtml(node.name) + '</strong>';
      h += '<div style="font-size:12px;color:var(--text-secondary);">来源 ' + escapeHtml(sources || '未知') + '</div>';
      h += '<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-top:4px;">';
      h += '<code style="user-select:all;cursor:text;font-size:12px;" title="节点 ID" onclick="event.stopPropagation()">' + escapeHtml(node.id) + '</code>';
      h += '<button type="button" class="btn btn-secondary btn-sm" title="复制节点 ID" onclick="event.stopPropagation();kgCopyNodeId(this)">复制 ID</button></div></div>';
      h += '<span style="font-size:11px;color:#8b8fa3;">' + escapeHtml(node.frequency || 1) + '次</span>';
      h += '</div>';
    });
    container.innerHTML = h;
  });
}

// ============ Graph Visualization ============
var _kgNetwork = null;          // vis.js network instance
var _kgCurrentSubgraph = null;  // current subgraph data
var _kgViewMode = 'graph';      // 'graph' or 'cards'
var _kgHistory = [];            // 历史记录栈 [{subgraph, centerId}]

// Obsidian Graph View 风格：柔和、低饱和、静谧
var _kgConnectedCount = {};
var KG_NODE_COLORS = {
  SYSTEM:{dot:'#1d4ed8'}, SERVICE:{dot:'#187d89'}, DATABASE:{dot:'#6347c0'}, HOST:{dot:'#536b87'},
  COMPONENT:{dot:'#197cba'}, CONFIG:{dot:'#a35e19'}, FILE:{dot:'#7e6b53'}, ERROR:{dot:'#da3b52'},
  SYMPTOM:{dot:'#c66b1d'}, CAUSE:{dot:'#b52e52'}, CHECK:{dot:'#168369'}, SOLUTION:{dot:'#558330'},
  TECHNOLOGY:   { dot: '#5b9bd5', glow: '#5b9bd566' },
  ORGANIZATION: { dot: '#e0a040', glow: '#e0a04066' },
  PERSON:       { dot: '#9b7ec4', glow: '#9b7ec466' },
  LOCATION:     { dot: '#5aaa8c', glow: '#5aaa8c66' },
  CONCEPT:      { dot: '#8e98a8', glow: '#8e98a866' }
};
var KG_DEFAULT_COLOR = { dot: '#6b7280', glow: '#6b728066' };

function renderGraph(subgraph, pushHistory) {
  if (!window.vis) {
    loadAsset('vendor/vis-network.min.js').then(() => renderGraph(subgraph, pushHistory)).catch(assetFailure);
    return;
  }
  // 保存当前图谱到历史记录
  if (pushHistory !== false && _kgCurrentSubgraph) {
    _kgHistory.push({ subgraph: _kgCurrentSubgraph });
    // 最多保留 20 层历史
    if (_kgHistory.length > 20) _kgHistory.shift();
    document.getElementById('kg-back-btn').disabled = false;
  }
  if (_kgNetwork) { _kgNetwork.destroy(); _kgNetwork = null; }
  const filters = subgraph.filters;
  if (filters) {
    kgOffset=filters.offset; kgCenter=filters.node_id;
    ['mode','relation','minimum'].forEach(key => document.getElementById('kg-'+key).value=filters[key]);
  }
  document.getElementById('kg-prev').disabled=!filters || !kgOffset;
  document.getElementById('kg-next').disabled=!filters || !(kgOffset+60 < subgraph.total);
  document.getElementById('kg-main-area').style.display='flex';
  document.getElementById('kg-toggle').textContent='卡片';
  document.getElementById('kg-node-detail').style.display='none';
  document.getElementById('kg-search-results').textContent = !subgraph.nodes.length ? '当前筛选条件下没有匹配的关系。' :
    (subgraph.total ? '第 '+(kgOffset+1)+'–'+(kgOffset+subgraph.edges.length)+' 条，共 '+subgraph.total+' 条' :
      subgraph.bounded ? '已限制子图大小，可双击具体节点继续探索。' : '');
  _kgCurrentSubgraph = subgraph;
  _kgViewMode = 'graph';

  var card = document.getElementById('kg-graph-card');
  card.style.display = 'block';

  var container = document.getElementById('kg-graph-container');
  container.innerHTML = '';

  var info = document.getElementById('kg-graph-info');
  info.textContent = subgraph.nodes.length + ' 节点, ' + subgraph.edges.length + ' 边';

  // 字段映射 — 拆分：有连接的节点进图，孤立节点单独列
  _kgNodeMap = {};
  subgraph.nodes.forEach(function(n) { _kgNodeMap[n.id] = n; });

  // 统计每个节点的连接数（全局保存供详情面板用）
  _kgConnectedCount = {};
  subgraph.edges.forEach(function(e) {
    _kgConnectedCount[e.source_id] = (_kgConnectedCount[e.source_id] || 0) + 1;
    _kgConnectedCount[e.target_id] = (_kgConnectedCount[e.target_id] || 0) + 1;
  });
  var connectedNodes = _kgConnectedCount;

  var graphNodes = [];
  var orphans = [];
  subgraph.nodes.forEach(function(n) {
    if (connectedNodes[n.id]) {
      graphNodes.push(n);
    } else {
      orphans.push(n);
    }
  });

  // 如果全图都孤立（如搜索单个实体而无边），也全部渲染
  if (graphNodes.length === 0) { graphNodes = subgraph.nodes; orphans = []; }

  info.textContent = graphNodes.length + ' 节点, ' + subgraph.edges.length + ' 边' +
    (orphans.length > 0 ? '（' + orphans.length + ' 个孤立实体已折叠）' : '');

  var nodes = graphNodes.map(function(n) {
    var c = KG_NODE_COLORS[n.type] || KG_DEFAULT_COLOR;
    var edgeCount = connectedNodes[n.id] || 0;
    var nodeSize = n.aliases ? 13 : edgeCount >= 5 ? 8 : (edgeCount >= 2 ? 6 : 4.5);
    var shortName = n.name.length > 8 ? n.name.substring(0, 7) + '~' : n.name;
    return {
      id: n.id,
      shape: ({DATABASE:"database",FILE:"box",CAUSE:"diamond",CHECK:"triangle",HOST:"square",SYSTEM:"hexagon"})[n.type] || "dot",
      label: n.aliases ? n.name.slice(0,24) : shortName,             // 短标签，缩放拉近时可见
      title: '<b>' + escapeHtml(n.name) + '</b><br><small>' + escapeHtml(n.type) + '</small>' +
             (n.description ? '<br><small style="opacity:0.7;">' + escapeHtml(n.description).substring(0, 80) + '</small>' : ''),
      color: {
        background: c.dot,
        border: c.dot,
        highlight: { background: c.dot, border: c.dot },
        hover: { background: c.dot, border: c.dot }
      },
      borderWidth: 0,
      borderWidthSelected: 2,
      size: nodeSize,
      font: { color: '#999999', size: 10, face: 'Inter, sans-serif', strokeWidth: 0, strokeColor: 'transparent', align: 'center' }
    };
  });

  // 判断是否深色主题，标签颜色跟随
  var labelColor = document.documentElement.getAttribute('data-theme') === 'dark' ? '#d3dfef' : '#3a4a61';
  nodes.forEach(function(nd) { nd.font.color = labelColor; });

  var edges = subgraph.edges.map(function(e, index) {
    if (!_kgNodeMap[e.source_id] || !_kgNodeMap[e.target_id]) return null;
    var w = e.weight || 1;
    return {
      from: e.source_id,
      to: e.target_id,
      length: e.evidence?.length ? 245 : 120,
      id: index,
      label: e.evidence?.length ? e.label : '',
      font: {size:12, color:'#405770', strokeWidth:2, strokeColor:'#f6f9fc', align:'horizontal'},
      width: e.evidence?.length ? 2 : 0.6,
      title: escapeHtml(e.label || e.relation) + ' · ' + w,
      color: {color:subgraph.path ? '#e38a20' : (e.evidence?.length ? '#47899d' : '#b3bdc7'), highlight:'#ed842a'},
      dashes: !e.evidence?.length,
      arrows: { to: {enabled: !!e.evidence?.length, scaleFactor:0.65} },
      smooth: { type: 'continuous', roundness: 0.5 }
    };
  }).filter(Boolean);

  // 孤立节点显示为下方文字列表
  var orphanEl = document.getElementById('kg-orphan-list');
  if (orphans.length > 0) {
    var oh = '';
    orphans.forEach(function(n) {
      oh += '<span style="display:inline-block;padding:2px 8px;margin:2px;background:var(--bg-secondary);border-radius:10px;font-size:11px;cursor:pointer;" onclick="kgExplore(\'' + jsQuoteAttr(n.id) + '\')" title="点击探索">' +
            '<span class="kg-type-badge" style="font-size:9px;padding:1px 5px;border-radius:6px;background:var(--blue-100);color:var(--blue-700);margin-right:3px;">' + escapeHtml(n.type) + '</span>' +
            escapeHtml(n.name) + '</span>';
    });
    orphanEl.innerHTML = '<div style="font-size:11px;color:var(--text-secondary);margin-bottom:4px;">孤立实体（无关联边，点击可探索）：</div>' + oh;
    orphanEl.style.display = 'block';
  } else {
    orphanEl.style.display = 'none';
  }

  // Obsidian Graph View 风格配置
  var options = {
    autoResize: true,
    physics: {
      solver: 'forceAtlas2Based',
      forceAtlas2Based: {
        gravitationalConstant: -35,
        centralGravity: 0.008,
        springLength: 120,
        springConstant: 0.02,
        damping: 0.65,
        avoidOverlap: 0.3
      },
      stabilization: { iterations: 400, fit: true, updateInterval: 25 },
      maxVelocity: 8,
      minVelocity: 0.2,
      timestep: 0.5
    },
    interaction: {
      hover: true,
      hoverConnectedEdges: true,
      tooltipDelay: 200,
      zoomView: true,
      dragView: true,
      navigationButtons: false,
      hideEdgesOnDrag: true,
      keyboard: { enabled: true, bindToWindow: false }
    },
    nodes: {
      shape: 'dot',
      borderWidth: 0,
      borderWidthSelected: 2,
      chosen: {
        node: function(values) { values.size = 12; values.borderWidth = 2; values.borderColor = '#fff'; },
        label: false
      },
      color: { highlight: { border: '#ffffff88' } },
      shadow: { enabled: false },
      scaling: {
        min: 3, max: 10,
        label: { enabled: true, min: 7, max: 20, maxVisible: 30, drawThreshold: 3 }
      }
    },
    edges: {
      smooth: { type: 'continuous', roundness: 0.6 },
      width: 0.5,
      selectionWidth: 1,
      hoverWidth: 0.5,
      chosen: { edge: function(values) { values.width = 1.5; values.color = '#999999'; } },
      color: { inherit: false }
    },
    layout: { improvedLayout: true, randomSeed: 42 }
  };

  if (nodes.length <= 10 && subgraph.edges.some(e => e.evidence?.length)) {
    const narrow = container.clientWidth < 520;
    options.physics = false;
    options.layout = {hierarchical:{enabled:true, direction:narrow?'UD':'LR', sortMethod:'directed',
      levelSeparation:narrow?155:270, nodeSpacing:narrow?145:125, treeSpacing:145}};
    nodes.forEach(n => {n.font.size=16;});
    edges.forEach(e => {e.font.size=13; e.width=1.6; e.smooth=false;});
  }
  _kgNetwork = new vis.Network(container, { nodes: new vis.DataSet(nodes), edges: new vis.DataSet(edges) }, options);

  // 选中节点时在底部浮动条显示名称
  var floatingEl = document.getElementById('kg-floating-label');
  _kgNetwork.on('selectNode', function(params) {
    if (params.nodes.length > 0) {
      var n = _kgNodeMap[params.nodes[0]];
      if (n) {
        floatingEl.innerHTML = '<span style="color:' + (KG_NODE_COLORS[n.type]||KG_DEFAULT_COLOR).dot + ';">●</span> ' +
          escapeHtml(n.name) + ' <small style="opacity:0.5;">' + escapeHtml(n.type) + '</small>' +
          ' <small style="opacity:0.4;">· 双击展开</small>';
        floatingEl.style.opacity = '1';
        showNodeDetail(params.nodes[0]);
      }
    }
  });
  _kgNetwork.on('deselectNode', function() {
    floatingEl.style.opacity = '0';
  });

  // 单击空白 → 取消选中
  _kgNetwork.on('click', function(params) {
    if (!params.nodes.length && params.edges.length) { kgEdgeDetail(subgraph.edges[params.edges[0]]); return; }
    if (params.nodes.length === 0) {
      _kgNetwork.unselectAll();
      document.getElementById('kg-node-detail').innerHTML =
        '<div style="text-align:center;color:var(--text-muted);padding-top:60px;">👆 点击节点查看详情<br><small>双击展开邻居</small></div>';
    }
  });

  // 双击节点 → 展开
  _kgNetwork.on('doubleClick', function(params) {
    if (params.nodes.length > 0) {
      kgExplore(params.nodes[0]);
    }
  });

  // hover 时边高亮
  _kgNetwork.on('hoverNode', function(params) {
    if (params.node) {
      floatingEl.innerHTML = '<span style="color:' + (KG_NODE_COLORS[_kgNodeMap[params.node]?.type]||KG_DEFAULT_COLOR).dot + ';">●</span> ' +
        escapeHtml(_kgNodeMap[params.node]?.name || params.node);
      floatingEl.style.opacity = '1';
    } else {
      floatingEl.style.opacity = _kgNetwork.getSelectedNodes().length > 0 ? '1' : '0';
    }
  });
}

var _kgNodeMap = {}; // 当前子图节点映射（供详情面板查询）

function showNodeDetail(nodeId) {
  var n = _kgNodeMap[nodeId];
  if (!n) return;
  var panel = document.getElementById('kg-node-detail');
  panel.style.display = 'block';
  var c = KG_NODE_COLORS[n.type] || KG_DEFAULT_COLOR;
  var freq = n.frequency || 1;
  var desc = n.description || '暂无描述';
  var srcs = (n.sources || []).join('、') || '未知';
  panel.innerHTML =
    '<div style="font-size:16px;font-weight:600;margin-bottom:6px;color:' + c.dot + ';">' + escapeHtml(n.name) + '</div>' +
    '<div style="display:inline-block;font-size:11px;padding:2px 10px;border-radius:10px;background:' + c.dot + ';color:#fff;margin-bottom:10px;">' + escapeHtml(n.type) + '</div>' +
    '<div style="margin-bottom:8px;line-height:1.6;color:var(--text);">' + escapeHtml(desc) + '</div>' +
    '<div style="font-size:12px;color:var(--text-secondary);border-top:1px solid var(--border-color);padding-top:8px;">' +
      '<div>📄 来源: ' + escapeHtml(srcs) + '</div>' +
      '<div>🔢 频次: ' + freq + '</div>' +
      '<div>🔗 关联: ' + (_kgConnectedCount[nodeId] || 0) + ' 条边</div>' +
    '</div>' +
    '<button class="btn btn-primary btn-sm" style="margin-top:10px;width:100%;" onclick="kgExplore(\'' + jsQuoteAttr(nodeId) + '\')">🔍 展开此节点</button>';
}

function kgToggleFullscreen() {
  var card = document.getElementById('kg-graph-card');
  card.classList.toggle('kg-fullscreen');
  // 全屏时调整画布高度
  setTimeout(function() {
    if (_kgNetwork) _kgNetwork.fit({ animation: { duration: 500 } });
  }, 300);
}

function kgGoBack() {
  if (_kgHistory.length === 0) return;
  var prev = _kgHistory.pop();
  if (_kgHistory.length === 0) {
    document.getElementById('kg-back-btn').disabled = true;
  }
  // 不回写历史，直接渲染
  renderGraph(prev.subgraph, false);
}

function kgToggleView() {
  const cards = _kgViewMode === 'graph';
  _kgViewMode = cards ? 'cards' : 'graph';
  document.getElementById('kg-main-area').style.display = cards ? 'none' : 'flex';
  document.getElementById('kg-toggle').textContent = cards ? '图谱' : '卡片';
  if (cards) renderSubgraphCards(_kgCurrentSubgraph);
  else { document.getElementById('kg-search-results').textContent=''; _kgNetwork.fit(); }
}

function renderSubgraphCards(sg) {
  var container = document.getElementById('kg-search-results');
  var h = '<div style="font-size:13px;font-weight:600;margin-bottom:8px;">子图 (' + sg.nodes.length + ' 节点, ' + sg.edges.length + ' 边)</div>';
  h += '<div style="display:flex;flex-wrap:wrap;gap:6px;">';
  sg.nodes.forEach(function(n) {
    h += '<div style="padding:6px 10px;background:var(--bg-secondary);border-radius:6px;font-size:13px;cursor:pointer;" onclick="kgExplore(\'' + jsQuoteAttr(n.id) + '\')">';
    h += '<span class="kg-type-badge" style="font-size:10px;padding:1px 6px;border-radius:8px;background:var(--blue-100);color:var(--blue-700);margin-right:4px;">' + escapeHtml(n.type) + '</span>';
    h += '<strong>' + escapeHtml(n.name) + '</strong>';
    if (n.relation) h += '<br><small style="color:#8b8fa3;">' + escapeHtml(n.relation) + ' (权重' + (n.weight||1) + ')</small>';
    h += '</div>';
  });
  h += '</div>';
  container.innerHTML = h;
}

var kgOffset = 0, kgCenter = '*', kgRequest = 0;
function kgMode() { return document.getElementById('kg-mode').value; }
function kgChangeMode() {
  document.getElementById('kg-relation').value = '';
  document.getElementById('kg-note').textContent = kgMode() === 'impact'
    ? '双击起点查看可能受影响的对象。依赖关系逆向追踪，箭头保留原文方向。'
    : '图谱来自文档。点击连线查看原文，虚线仅表示历史共现。';
  kgRefresh();
}
function kgRefresh() { kgExplore(kgCenter); }
function kgLoadFullGraph() { kgExplore('*'); }
function kgPage(delta) { kgExplore('*', Math.max(0, kgOffset + delta)); }
function kgExplore(nodeId, offset) {
  const current = ++kgRequest;
  const container = document.getElementById('kg-search-results');
  container.textContent = '正在查询关系…';
  const filters = {node_id:nodeId, offset:offset||0, depth:3, mode:kgMode(),
    relation:document.getElementById('kg-relation').value,
    minimum:document.getElementById('kg-minimum').value};
  post('/api/kg/explore', filters).then(function(r) {
    if (current !== kgRequest) return;
    const sg = r.subgraph;
    if (!sg) throw Error('图谱不可用');
    sg.filters = filters;
    container.textContent = '';
    renderGraph(sg);
  }).catch(function() { if (current === kgRequest) container.textContent = '加载失败，请检查图谱状态。'; });
}
function kgEdgeDetail(e) {
  const panel = document.getElementById('kg-node-detail');
  panel.style.display = 'block';
  if (_kgNetwork) requestAnimationFrame(() => _kgNetwork.fit());
  const refs = e.evidence || [];
  panel.innerHTML = '<strong>' + escapeHtml(_kgNodeMap[e.source_id].name) + ' · ' + escapeHtml(e.label || e.relation)
    + ' · ' + escapeHtml(_kgNodeMap[e.target_id].name) + '</strong>' +
    (refs.length ? '<p>文档依据 · 最多展示 5 处</p>' : '<p>历史共现，仅供浏览。不能据此推断依赖或因果。</p>') +
    refs.map(function(ref) {
      const title = [ref.source, ref.section, ref.page ? '第'+ref.page+'页' : '', ref.uid].filter(Boolean).join(' · ');
      return '<blockquote>' + escapeHtml([ref.anchor, ref.quote].filter(Boolean).join(' … ')) +
        '</blockquote><small>' + escapeHtml(title) + ' · 抽取分 ' + Number(ref.confidence).toFixed(2) + '</small>';
    }).join('');
}
function kgFromIncident(id) {
  rcaCloseModal();
  document.querySelector('.nav-item[data-page="kb"]').click();
  document.getElementById('kg-tab').click();
  document.getElementById('kg-mode').value='fault';
  document.getElementById('kg-minimum').value='0.75';
  kgCenter=id;
  kgChangeMode();
}

function kgFindPath() {
  var src = document.getElementById('kg-path-source').value.trim();
  var tgt = document.getElementById('kg-path-target').value.trim();
  var container = document.getElementById('kg-path-result');
  if (!src || !tgt) { container.innerHTML = '<span style="color:var(--red-500);">请输入起始和目标实体的名称或节点 ID</span>'; return; }
  container.innerHTML = '<span style="color:#8b8fa3;">查找中...</span>';
  post('/api/kg/path', { source: src, target: tgt, mode: kgMode() }).then(function(r) {
    if (r.error) { container.innerHTML = '<div class="cmd-no-results"><p>' + escapeHtml(r.error) + '</p></div>'; return; }
    if (!r.path || r.path.length === 0) { container.innerHTML = '<p>未找到路径</p>'; return; }
    if (r.nodes?.length) renderGraph(r);
    var h = '<div style="font-size:13px;font-weight:600;margin-bottom:6px;">路径长度: ' + r.length + ' 步</div>';
    h += '<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">';
    r.path.forEach(function(name, i) {
      if (i > 0) h += '<span style="color:var(--blue-500);font-weight:bold;">→</span>';
      h += '<span style="padding:4px 10px;background:var(--blue-50);color:var(--blue-700);border-radius:12px;font-size:13px;font-weight:500;">' + escapeHtml(name) + '</span>';
    });
    h += '</div>';
    container.innerHTML = h;
  });
}

function kgLoadStats() {
  document.getElementById('kg-path-source').placeholder = '起始实体名称或节点 ID';
  document.getElementById('kg-path-target').placeholder = '目标实体名称或节点 ID';
  var container = document.getElementById('kg-stats-view');
  container.innerHTML = '<span style="color:#8b8fa3;">加载中...</span>';
  get('/api/kg/stats').then(function(r) {
    if (!r.available) { container.innerHTML = '<p style="color:#8b8fa3;">' + escapeHtml(r.message || '知识图谱不可用') + '</p>'; return; }
    const select = document.getElementById('kg-relation');
    if (r.labels && select.options.length===1) Object.entries(r.labels).forEach(([id,label])=>select.add(new Option(label,id)));
    var h = '<div class="kg-stats-grid">';
    if (r.relations) h += '<div><strong>'+(r.total_edges-(r.relations.CO_OCCURS||0))+'</strong><br><small>语义关系</small></div>';
    h += '<div><strong>' + r.total_nodes + '</strong><br><small>实体总数</small></div>';
    h += '<div><strong>' + r.total_edges + '</strong><br><small>关联边数</small></div>';
    if (r.nodes_by_type) {
      Object.keys(r.nodes_by_type).forEach(function(t) {
        h += '<div><strong>' + r.nodes_by_type[t] + '</strong><br><small>' + escapeHtml(t) + '</small></div>';
      });
    }
    h += '</div>';
    container.innerHTML = h;
  });
}

// ============ Toast 提示 ============
function showToast(message, type) {
  var toast = document.createElement('div');
  toast.className = 'toast ' + (type === 'error' ? 'toast-error' : 'toast-success');
  toast.setAttribute('role', type === 'error' ? 'alert' : 'status');
  toast.textContent = message;
  document.body.appendChild(toast);
  setTimeout(function() {
    toast.classList.add('toast-hide');
    setTimeout(function() { if (toast.parentNode) toast.parentNode.removeChild(toast); }, 300);
  }, 2500);
}

// ============ API Helper ============
// 只读请求最多等 15 秒，表单提交最多等 120 秒。
// 失败时不抛异常，返回 {error, msg}，避免调用链出现 unhandled rejection。
async function request(url, opts) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), opts.method === 'POST' ? 120000 : 15000);
  try {
    const resp = await fetch(url, Object.assign({}, opts, { signal: controller.signal }));
    const data = await resp.json().catch(() => null);
    if (!resp.ok || data == null) {
      const detail = data?.detail;
      const ref = resp.headers.get('X-Request-ID');
      throw new Error((typeof detail === 'string' ? detail : resp.status === 422 ? '请核对输入参数' : 'HTTP ' + resp.status) +
        (ref ? ' · 请求 ' + ref : ''));
    }
    return data;
  } catch (e) {
    const msg = (e && e.name === 'AbortError') ? '请求超时，请重试'
      : ('请求失败: ' + ((e && e.message) || '网络错误'));
    showToast(msg, 'error');
    return { error: msg, msg: msg, result: msg };
  } finally {
    clearTimeout(timer);
  }
}
async function post(url, body) {
  const form = (body instanceof FormData) ? body : new FormData();
  if (!(body instanceof FormData)) {
    for (let k in body) form.append(k, body[k]);
  }
  return request(url, { method: 'POST', body: form });
}
async function get(url) {
  return request(url, { method: 'GET' });
}
function setOutput(id, text) { var el = document.getElementById(id); if (el) el.textContent = (text == null) ? '' : text; }
function setLoading(id) { var el = document.getElementById(id); if (el) el.textContent = '处理中...'; }

// ============ 知识库引擎就绪轮询 ============
// 后端启动时后台预热嵌入模型，本轮询把就绪状态同步到 UI：
//   - 知识问答页工具条状态文本（#chat-info）
//   - 知识库页顶部横幅（#kb-ready-banner）
//   - chatSend/batchAsk 在未就绪时拦截并提示
var KB_READY = false;
var KB_STATE = 'loading';   // loading | ready | unavailable
var KB_ERROR = '';
function kbSetStatus(state, error) {
  KB_STATE = state;
  KB_ERROR = error || '';
  KB_READY = (state === 'ready');
  var info = document.getElementById('chat-info');
  var banner = document.getElementById('kb-ready-banner');
  var msg;
  if (state === 'ready') {
    msg = '就绪';
    if (info) info.textContent = msg;
    if (banner) banner.style.display = 'none';
    return;
  }
  msg = (state === 'unavailable')
    ? '知识库引擎不可用：' + (KB_ERROR || '请检查 LLM 配置')
    : '知识库引擎初始化中（首次加载嵌入模型约 20~40 秒），请稍候…';
  if (info) info.textContent = msg;
  if (banner) { banner.textContent = msg; banner.style.display = 'block'; }
}
function kbNotReadyMsg() {
  return KB_STATE === 'unavailable'
    ? '知识库引擎不可用：' + (KB_ERROR || '请检查 LLM 配置')
    : '知识库引擎正在初始化，请稍候片刻再试';
}
function kbPollHealth() {
  // 用原生 fetch 静默轮询：不走 request() 封装，避免后端暂不可达时 toast 刷屏
  fetch('/api/health').then(function(r) {
    return r.ok ? r.json() : null;
  }).then(function(h) {
    if (h && typeof h.kb_state === 'string') kbSetStatus(h.kb_state, h.kb_error);
  }).catch(function() { /* 后端暂不可达，下轮再试 */ });
}
setInterval(() => {
  if (!document.hidden && document.querySelector('#page-qa.active, #page-kb.active, #page-settings.active')) kbPollHealth();
}, 5000);

// ============ Inspection ============
function inspectRun() { setLoading('inspect-output'); post('/api/inspect/run').then(r => setOutput('inspect-output', r.result)); }
function inspectStart() { var iv = document.getElementById('inspect-interval').value; setLoading('inspect-output'); post('/api/inspect/start', {interval: iv}).then(r => { setOutput('inspect-output', r.msg); updateStatus(); }); }
function inspectStop() { post('/api/inspect/stop').then(r => { setOutput('inspect-output', r.msg); updateStatus(); }); }
function inspectAdjust() { var iv = document.getElementById('inspect-interval').value; post('/api/inspect/adjust', {interval: iv}).then(r => setOutput('inspect-output', r.msg)); }
async function inspectHistory() {
  const days = document.getElementById('history-days');
  if (!days.reportValidity()) return;
  setLoading('history-output');
  const data = await get('/api/inspect/history?days=' + days.value);
  if (data.error) return setOutput('history-output', data.error);
  const s = data.summary;
  const rows = data.records.map(r => [r.check_time, r.is_simulated ? '演示' : '实测', r.target,
    r.check_type_cn, ({normal:'正常', warning:'告警', error:'异常'})[r.status] || '未知', r.result].join('  '));
  setOutput('history-output', rows.length ? [
    '共 ' + s.total + ' 项 · 正常 ' + s.normal + ' · 告警 ' + s.warning + ' · 异常 ' + s.error,
    '最近 ' + rows.length + ' 条记录', ...rows
  ].join('\n\n') : '该时间段内暂无巡检记录。');
}
function dbOverview() { setLoading('history-output'); get('/api/db/overview').then(r => { if(r.error) setOutput('history-output', r.error); else setOutput('history-output', JSON.stringify(r, null, 2)); }); }
function updateStatus() { get('/api/inspect/status').then(r => { if (!r.status) return; document.querySelector('.sidebar-status .dot').className='dot '+(r.running?'dot-online':'dot-offline'); document.getElementById('scheduler-status-text').textContent = r.status; document.getElementById('inspect-status').textContent = r.status; }); }

// ============ Log Analysis ============
function logAnalyze() { var txt = document.getElementById('log-input').value; if(!txt.trim()) return; setLoading('log-output'); post('/api/log/analyze', {log_text: txt}).then(r => setOutput('log-output', r.result)); }
function logOCR() { var f = document.getElementById('log-image-input').files[0]; if(!f) return; var fd = new FormData(); fd.append('file', f); document.getElementById('log-ocr-status').textContent = 'OCR 识别中...'; setLoading('log-output'); post('/api/log/ocr', fd).then(function(r) { if (r.error) { document.getElementById('log-ocr-status').textContent = '识别失败'; setOutput('log-output', r.error); return; } var text = r.text || ''; document.getElementById('log-input').value = text; document.getElementById('log-ocr-status').textContent = '✓ 识别完成，' + text.length + ' 字'; document.getElementById('log-image-input').value = ''; setOutput('log-output', r.result); }); }

 // ============ 根因诊断（第 4 周：只读一键分析；/api/v1/incidents/analyze）============
var RCA_EVIDENCE_LABEL = {
log_pattern: '日志匹配', inspection_metric: '巡检指标', kb_citation: '知识库引用',
history_match: '历史故障', correlation: '多源互证', alert: '告警'
};
function rcaOpenModal() { document.getElementById('rca-modal').style.display = 'flex'; }
function rcaCloseModal() { document.getElementById('rca-modal').style.display = 'none'; }
function rcaFromLog() {
var txt = document.getElementById('log-input').value;
if (!txt.trim()) { showToast('请先粘贴或上传日志内容', 'error'); return; }
rcaAnalyze({ log_text: txt });
}
function rcaFromInspect() {
rcaAnalyze({ use_latest_inspection: true });
}
function rcaAnalyze(payload) {
var body = document.getElementById('rca-modal-body');
rcaOpenModal();
body.innerHTML = '<div style="padding:28px;color:var(--text-secondary);">诊断中：标准化事件 → 关联 → 检索知识库 → 证据验证与排序…</div>';
fetch('/api/v1/incidents/analyze', {
method: 'POST',
headers: { 'Content-Type': 'application/json' },
body: JSON.stringify(payload)
}).then(function (r) {
return r.json().then(function (data) { if (!r.ok) { throw new Error((data && data.detail) || ('HTTP ' + r.status)); } return data; });
}).then(function (resp) {
if (!resp || !resp.report) { throw new Error('响应缺少 report 字段'); }
rcaRender(resp.report);
loadIncidents();
}).catch(function (err) {
body.innerHTML = '<div style="padding:28px;color:var(--danger);">分析失败：' + escapeHtml(String((err && err.message) || err)) + '</div>';
});
}
function rcaRender(report) {
var ok = report.status === 'ok';
var h = '';
h += '<div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:14px;">';
h += '<span style="padding:4px 12px;border-radius:999px;font-size:12px;font-weight:700;background:' + (ok ? '#16a34a22' : '#f59e0b22') + ';color:' + (ok ? '#16a34a' : '#b45309') + ';">' + (ok ? '✓ 确定根因' : '⚠ 证据不足 · 不确定') + '</span>';
h += '<span style="font-size:12px;color:var(--text-secondary);">' + escapeHtml(report.incident_id || '') + ' · ' + escapeHtml(report.created_at || '') + ' · 只读诊断（不自动执行修复）</span>';
h += '</div>';
if (ok && report.root_cause) {
h += '<div style="padding:14px 16px;border-radius:10px;background:var(--bg-secondary);margin-bottom:14px;">';
h += '<div style="font-size:18px;font-weight:700;color:var(--text-primary);">' + escapeHtml(report.root_cause.title || '') + '</div>';
h += '<div style="margin-top:6px;font-size:13px;color:var(--text-secondary);">置信度 <b>' + Math.round((report.confidence || 0) * 100) + '%</b>' + (report.root_cause.category ? ' ｜ 类别 ' + escapeHtml(report.root_cause.category) : '') + '</div>';
h += '</div>';
} else {
var reasons = (report.uncertain_reasons || []).map(function (x) { return '· ' + escapeHtml(x); }).join('<br>');
h += '<div style="padding:12px 16px;border-radius:10px;background:#f59e0b14;color:#92400e;margin-bottom:14px;font-size:13px;line-height:1.7;">' + (reasons || '· 证据不足') + '</div>';
}
var ev = report.evidence || [];
h += '<h4 style="margin:12px 0 6px;font-size:14px;">🔗 证据链（' + ev.length + ' 条）</h4>';
ev.slice(0, 8).forEach(function (item, i) {
var label = RCA_EVIDENCE_LABEL[item.kind] || item.kind;
h += '<div style="border-left:3px solid var(--primary);padding:6px 10px;margin-bottom:6px;background:var(--bg-secondary);border-radius:0 8px 8px 0;font-size:13px;">';
h += '<span style="color:var(--primary);font-weight:600;">[' + (i + 1) + '] ' + escapeHtml(label) + '</span>';
if (item.source) { h += ' <span style="color:var(--text-secondary);">· ' + escapeHtml(item.source) + '</span>'; }
h += '<div style="margin-top:4px;color:var(--text-primary);word-break:break-all;">' + escapeHtml(item.content || '') + '</div>';
h += '</div>';
});
if (ev.length > 8) { h += '<div style="font-size:12px;color:var(--text-secondary);">… 另有 ' + (ev.length - 8) + ' 条证据，见诊断记录</div>'; }
var alts = report.alternatives || [];
if (alts.length) {
h += '<h4 style="margin:12px 0 6px;font-size:14px;">🎯 备选原因</h4><ul style="margin:0;padding-left:20px;font-size:13px;color:var(--text-secondary);">';
alts.slice(0, 4).forEach(function (c) { h += '<li>' + escapeHtml(c.title || c.cause_id) + '（' + Math.round((c.score || 0) * 100) + '%）</li>'; });
h += '</ul>';
}
if (report.meta?.graph_hints?.length) {
  h += '<h4>文档排查线索 · 不计入现场证据</h4>';
  report.meta.graph_hints.forEach(function(item) {
    if (!/^[a-f0-9]{24}$/.test(item.node_id)) return;
    h += '<button class="btn btn-secondary btn-sm" onclick="kgFromIncident(\''+item.node_id+'\')">' +
      escapeHtml(item.subject+' · '+item.label+' · '+item.object)+'</button> <small>'+escapeHtml(item.source)+'</small>';
  });
}
var sug = report.suggestions || [];
h += '<h4 style="margin:12px 0 6px;font-size:14px;">🛠 处置建议（仅供参考，需人工执行）</h4><ol style="margin:0;padding-left:20px;font-size:13px;line-height:1.8;">';
sug.forEach(function (s) { h += '<li>' + escapeHtml(s) + '</li>'; });
h += '</ol>';
var cites = report.citations || [];
if (cites.length) {
h += '<h4 style="margin:12px 0 6px;font-size:14px;">📚 引用资料</h4><div style="font-size:13px;color:var(--text-secondary);">' + cites.map(escapeHtml).join('　') + '</div>';
}
if (report.meta && report.meta.llm_narrative) {
h += '<h4 style="margin:12px 0 6px;font-size:14px;">🤖 LLM 叙述（基于既有证据，不新增根因）</h4><div style="font-size:13px;color:var(--text-secondary);line-height:1.7;">' + escapeHtml(report.meta.llm_narrative) + '</div>';
}
if (report.meta && report.meta.degraded) {
h += '<div style="margin-top:12px;font-size:12px;color:var(--text-secondary);">⚠ 知识库检索本次不可用/未就绪，报告基于规则信号与输入证据生成。</div>';
}
document.getElementById('rca-modal-body').innerHTML = h;
}

// ============ Chatbot ============

var chatConversationId = null;
var chatConversationTitle = '';

function chatSend() {
  var input = document.getElementById('chat-input');
  var msg = input.value.trim();
  if (!msg) return;

  // 引擎未就绪时拦截（后端预热中/不可用）
  if (!KB_READY) { showToast(kbNotReadyMsg(), 'error'); return; }

  // 确保有活动对话（首次进入/删除后可能为空）
  if (!chatConversationId) {
    ensureActiveConversation(function() { chatSend(); });
    return;
  }

  // 禁用输入
  input.disabled = true;
  document.getElementById('chat-send-btn').disabled = true;

  // 添加用户气泡
  appendChatBubble('user', msg);
  input.value = '';

  // 进度和正文使用同一个气泡，首段正文到达后替换进度。
  var answerBubbleId = appendChatBubble('assistant', '正在连接知识库…', true);

  // 清除欢迎消息
  var welcome = document.querySelector('.chat-welcome');
  if (welcome) welcome.remove();

  // SSE 流式请求（POST + fetch ReadableStream）
  var form = new FormData();
  form.append('message', msg);
  form.append('conversation_id', chatConversationId);
  form.append('progress', 'true');

  const cancel = new AbortController();
  const stop = document.getElementById('chat-abort');
  stop.hidden = false;
  stop.onclick = () => cancel.abort();
  const timeout = setTimeout(() => cancel.abort(), 180000);
  const originalConversation = chatConversationId;
  var finished = false;
  function finish() {
    if (finished) return;
    finished = true;
    clearTimeout(timeout);
    stop.hidden = true;
    input.disabled = false;
    document.getElementById('chat-send-btn').disabled = false;
    input.focus();
    // 刷新会话列表（更新排序/消息数/自动标题）
    convRefresh();
    // 推荐命令
    if (chatConversationId === originalConversation && !cancel.signal.aborted && typeof searchCommands !== 'undefined') {
      var cmds = searchCommands(msg, null);
      if (cmds.length > 0) {
        renderChatCommands(cmds.slice(0, 5));
      }
    }
  }
  function getBubble() {
    var row = document.getElementById(answerBubbleId);
    return row ? row.querySelector('.chat-bubble') : null;
  }

  fetch('/api/kb/chat/stream', { method: 'POST', body: form, signal: cancel.signal }).then(function(resp) {
    if (!resp.ok || !resp.body) {
      throw new Error('HTTP ' + resp.status);
    }
    var reader = resp.body.getReader();
    var decoder = new TextDecoder();
    var buffer = '';
    var fullText = '';
    var started = false;

    function handleLine(line) {
      var t = line.trim();
      if (!t || t.indexOf('data:') !== 0) return;
      var payload;
      try { payload = JSON.parse(t.slice(5).trim()); } catch (e) { return; }
      var bubble = getBubble();
      if (payload.error) {
        if (bubble) {
          bubble.classList.remove('thinking');
          bubble.innerHTML = formatChatContent('[错误] ' + payload.error);
        }
        showToast('回答失败', 'error');
        finish();
        return;
      }
      if (payload.stage && !started) {
        const labels = {
          retrieve: '正在检索知识库…',
          router: '正在判断是否需要补充资料…',
          graph: '正在核对知识图谱…',
          answer: '正在根据资料生成回答…'
        };
        if (bubble && Object.hasOwn(labels, payload.stage)) bubble.textContent = labels[payload.stage];
        return;
      }
      if (payload.delta) {
        if (!started) {
          started = true;
          if (bubble) bubble.classList.remove('thinking');
        }
        fullText += payload.delta;
        if (bubble) bubble.innerHTML = formatChatContent(fullText);
        return;
      }
      if (payload.done) {
        finish();
      }
    }

    function pump() {
      return reader.read().then(function(result) {
        if (result.done) {
          // 流结束兜底
          var bubble = getBubble();
          if (!finished && bubble) {
            bubble.classList.remove('thinking');
            bubble.textContent = fullText + '\n[连接中断] 回答未完整接收。';
          }
          finish();
          return;
        }
        buffer += decoder.decode(result.value, { stream: true });
        var lines = buffer.split('\n');
        buffer = lines.pop();
        for (var i = 0; i < lines.length; i++) handleLine(lines[i]);
        return pump();
      });
    }

    return pump();
  }).catch(function(e) {
    var bubble = getBubble();
    if (bubble) {
      bubble.classList.remove('thinking');
      bubble.innerHTML = formatChatContent('[错误] 流式请求失败：' + (e.message || '网络错误'));
    }
    if (cancel.signal.aborted && bubble) bubble.textContent = '已停止接收本次回答。';
    else showToast('流式请求失败', 'error');
    finish();
  });
}

function appendChatBubble(role, content, isThinking) {
  var container = document.getElementById('chat-messages');
  var id = 'msg-' + Date.now() + '-' + Math.random().toString(36).slice(2, 6);
  var div = document.createElement('div');
  div.id = id;
  div.className = 'chat-row ' + (role === 'user' ? 'user' : 'assistant');

  var bubble = document.createElement('div');
  bubble.className = 'chat-bubble ' + (role === 'user' ? 'user' : 'assistant') + (isThinking ? ' thinking' : '');

  if (isThinking) {
    bubble.textContent = content;
  } else {
    // 渲染 Markdown 风格的代码块
    bubble.innerHTML = formatChatContent(content);
  }

  div.appendChild(bubble);
  container.appendChild(div);

  // 滚动到底部
  container.scrollTop = container.scrollHeight;
  return id;
}

function formatChatContent(text) {
  // 简单格式化：代码块和换行
  var escaped = escapeHtml(text);
  // 代码块 ```
  escaped = escaped.replace(/```(\w*)\n?([\s\S]*?)```/g, '<pre style="background:rgba(0,0,0,0.06);padding:8px;border-radius:4px;overflow-x:auto;font-size:13px;"><code>$2</code></pre>');
  // 行内代码 `
  escaped = escaped.replace(/`([^`]+)`/g, '<code style="background:rgba(0,0,0,0.08);padding:1px 4px;border-radius:3px;font-size:13px;">$1</code>');
  // 《文档名》→ 可点击链接（onclick 参数经 jsQuoteAttr 转义防注入）
  escaped = escaped.replace(/《([^》]+)》/g, function(m, docName) {
    return '<a href="javascript:void(0)" onclick="showDocModal(\'' + jsQuoteAttr(docName) + '\')" style="color:#4f46e5;text-decoration:underline;cursor:pointer;" title="点击查看文档全文">📄《' + docName + '》</a>';
  });
  // 换行
  escaped = escaped.replace(/\n/g, '<br>');
  return escaped;
}

// ============ 文档预览弹窗 ============
function showDocModal(docName) {
  var modal = document.getElementById('doc-modal');
  var body = document.getElementById('doc-modal-body');
  body.innerHTML = '<div style="text-align:center;padding:40px;color:var(--text-secondary);">⏳ 加载中...</div>';
  modal.style.display = 'flex';
  // 从 API 获取文档全文
  get('/api/kb/document/' + encodeURIComponent(docName)).then(function(data) {
    if (data && data.error) {
      body.innerHTML = '<div style="text-align:center;padding:40px;color:var(--danger);">' + escapeHtml(data.msg || '加载失败，请重试') + '</div>';
      return;
    }
    var text = (data && data.result) || '';
    if (text.indexOf('[错误]') === 0) {
      body.innerHTML = '<div style="text-align:center;padding:40px;color:var(--danger);">' + escapeHtml(text) + '</div>';
      return;
    }
    body.innerHTML = '<pre style="white-space:pre-wrap;word-break:break-word;font-size:13px;line-height:1.8;font-family:inherit;">' + escapeHtml(text) + '</pre>';
  });
}
function closeDocModal() {
  document.getElementById('doc-modal').style.display = 'none';
}

function chatNew() {
  // 新建对话（持久化）
  post('/api/kb/conversation', {}).then(function(r) {
    if (r && r.conversation_id) {
      chatConversationId = r.conversation_id;
      chatConversationTitle = r.title || '新对话';
      resetChatArea();
      document.getElementById('chat-info').textContent = '新对话';
      document.getElementById('chat-input').focus();
      convRefresh();
    } else {
      showToast((r && r.error) ? r.error : '新建对话失败', 'error');
    }
  });
}

// ============ 会话列表管理 ============
function resetChatArea() {
  var container = document.getElementById('chat-messages');
  container.innerHTML = '<div class="chat-welcome"><div class="chat-welcome-icon">💬</div><p>你好！我是 OA 运维知识助手。</p><p style="color:#8b8fa3;">可以问我任何运维相关问题，我会基于知识库为你解答。支持多轮对话记忆与历史记录。</p></div>';
}

function qaInit() {
  if (document.getElementById('conv-list').getAttribute('data-loaded') === '1') return;
  document.getElementById('conv-list').setAttribute('data-loaded', '1');
  // 恢复面板收起状态
  if (localStorage.getItem('oa-qa-panel-collapsed') === '1') {
    document.getElementById('qa-layout').classList.add('collapsed');
  }
  convLoad();
}

function qaTogglePanel() {
  var layout = document.getElementById('qa-layout');
  layout.classList.toggle('collapsed');
  localStorage.setItem('oa-qa-panel-collapsed', layout.classList.contains('collapsed') ? '1' : '0');
}

function convLoad() {
  get('/api/kb/conversations').then(function(r) {
    var list = (r && r.conversations) || [];
    if (list.length === 0) {
      convRender([]);
      return;
    }
    // 若当前没有选中对话，默认打开最近一个
    if (!chatConversationId) {
      chatConversationId = list[0].id;
      loadConversationMessages(list[0].id);
    }
    convRender(list);
  });
}

function convRefresh() {
  get('/api/kb/conversations').then(function(r) {
    var list = (r && r.conversations) || [];
    convRender(list);
  });
}

function convRender(list) {
  var container = document.getElementById('conv-list');
  if (!list || list.length === 0) {
    container.innerHTML = '<div class="qa-conv-empty">暂无对话，点击「🔄 新对话」开始</div>';
    return;
  }
  var html = '';
  var activeInfo = null;
  for (var i = 0; i < list.length; i++) {
    var c = list[i];
    var title = escapeHtml(c.title || '新对话');
    var count = c.message_count || 0;
    var time = qaTime(c.updated_at);
    var activeCls = (c.id === chatConversationId) ? ' active' : '';
    if (c.id === chatConversationId) activeInfo = c;
    html += '<div class="conv-item' + activeCls + '" onclick="convSwitch(\'' + jsQuoteAttr(c.id) + '\')">' +
      '<button class="conv-item-del" title="删除对话" onclick="event.stopPropagation();convDelete(\'' + jsQuoteAttr(c.id) + '\')">✕</button>' +
      '<div class="conv-item-title">' + title + '</div>' +
      '<div class="conv-item-meta">' + count + ' 条消息 · ' + time + '</div>' +
      '</div>';
  }
  container.innerHTML = html;
  if (activeInfo) {
    chatConversationTitle = activeInfo.title || '新对话';
    document.getElementById('chat-info').textContent = '对话：' + chatConversationTitle;
  }
}

function convSwitch(id) {
  if (id === chatConversationId) return;
  chatConversationId = id;
  chatConversationTitle = '';
  document.getElementById('chat-info').textContent = '对话：加载中...';
  loadConversationMessages(id);
  convRefresh();
}

function loadConversationMessages(id) {
  get('/api/kb/chat/history?conversation_id=' + encodeURIComponent(id)).then(function(r) {
    var msgs = (r && r.messages) || [];
    var container = document.getElementById('chat-messages');
    if (msgs.length === 0) {
      resetChatArea();
      return;
    }
    container.innerHTML = '';
    for (var i = 0; i < msgs.length; i++) {
      if (msgs[i].role === 'user' || msgs[i].role === 'assistant') {
        appendChatBubble(msgs[i].role, msgs[i].content);
      }
    }
  });
}

function convDelete(id) {
  if (!confirm('确定删除该对话吗？删除后不可恢复。')) return;
  post('/api/kb/conversation/delete', { conversation_id: id }).then(function(r) {
    if (r && r.ok) {
      showToast('对话已删除', 'success');
      if (id === chatConversationId) {
        chatConversationId = null;
        chatConversationTitle = '';
        convLoad();
      } else {
        convRefresh();
      }
    } else {
      showToast('删除失败', 'error');
    }
  });
}

function ensureActiveConversation(callback) {
  if (chatConversationId) { if (callback) callback(); return; }
  post('/api/kb/conversation', {}).then(function(r) {
    if (r && r.conversation_id) {
      chatConversationId = r.conversation_id;
      chatConversationTitle = r.title || '新对话';
      document.getElementById('chat-info').textContent = '新对话';
      convRefresh();
      if (callback) callback();
    } else {
      showToast((r && r.error) ? r.error : '新建对话失败', 'error');
    }
  });
}

function qaTime(ts) {
  if (!ts) return '';
  var t = new Date(String(ts).replace(' ', 'T'));
  if (isNaN(t.getTime())) return '';
  var diff = Math.floor((new Date() - t) / 1000);
  if (diff < 60) return '刚刚';
  if (diff < 3600) return Math.floor(diff / 60) + ' 分钟前';
  if (diff < 86400) return Math.floor(diff / 3600) + ' 小时前';
  var d = Math.floor(diff / 86400);
  if (d < 30) return d + ' 天前';
  return (t.getFullYear()) + '-' + (t.getMonth() + 1) + '-' + t.getDate();
}

function renderChatCommands(cmds) {
  // 在最后一条消息后添加命令推荐
  var container = document.getElementById('chat-messages');
  if (cmds.length === 0) return;
  var div = document.createElement('div');
  div.style.cssText = 'margin:4px 0 12px 0;padding-left:10px;';
  div.innerHTML = '<div style="font-size:12px;color:#8b8fa3;margin-bottom:6px;">🛠 相关命令推荐：' +
    cmds.map(function(c) { return '<code style="cursor:pointer;margin:0 4px;padding:2px 6px;background:var(--bg-secondary);border-radius:4px;" onclick="document.getElementById(\'chat-input\').value=\'' + escapeHtml(c.name) + ' 的用法\';chatSend();">' + escapeHtml(c.name) + '</code>'; }).join('') +
    '</div>';
  container.appendChild(div);
  container.scrollTop = container.scrollHeight;
}

// Keep old kbAsk for compatibility (single-shot, no memory)
function kbAsk() {
  var q = document.getElementById('chat-input').value;
  if (!q.trim()) return;
  chatSend();
}

// ============ Batch Q&A ============

function batchAsk() {
  var text = document.getElementById('batch-questions').value;
  var lines = text.split('\n').filter(function(l) { return l.trim(); });
  if (lines.length === 0) return;

  // 引擎未就绪时拦截（后端预热中/不可用）
  if (!KB_READY) { showToast(kbNotReadyMsg(), 'error'); return; }

  var maxBatch = 20;
  if (lines.length > maxBatch) {
    lines = lines.slice(0, maxBatch);
    alert('最多 ' + maxBatch + ' 题，已截取前 ' + maxBatch + ' 题');
  }

  var btn = document.getElementById('batch-ask-btn');
  var progress = document.getElementById('batch-progress');
  var container = document.getElementById('batch-results');

  btn.disabled = true;
  btn.textContent = '⏳ 处理中...';
  progress.textContent = '0/' + lines.length;
  container.innerHTML = '';

  post('/api/kb/batch-ask', { questions: lines.join('\n') }).then(function(r) {
    btn.disabled = false;
    btn.textContent = '⚡ 批量提问';
    progress.textContent = '';

    if (r.error) { container.innerHTML = '<p style="color:var(--red-500);">' + escapeHtml(r.error) + '</p>'; return; }

    var total = r.total || 0;
    var h = '<div style="font-size:13px;color:#8b8fa3;margin-bottom:10px;">共 ' + total + ' 题</div>';
    r.results.forEach(function(item, i) {
      h += '<div class="batch-result-item" style="margin-bottom:10px;border:1px solid var(--border-color);border-radius:8px;overflow:hidden;">';
      h += '<div class="batch-q" onclick="var b=this.nextElementSibling;b.style.display=b.style.display===\'none\'?\'block\':\'none\';" style="padding:10px 14px;background:var(--bg-secondary);cursor:pointer;font-weight:500;font-size:14px;">';
      h += '<span style="color:var(--blue-500);margin-right:6px;">Q' + (i+1) + '.</span> ' + escapeHtml(item.question);
      h += '<span style="float:right;color:#8b8fa3;font-size:11px;">' + (item.answer ? '已完成' : '处理中') + '</span>';
      h += '</div>';
      h += '<div class="batch-a" style="display:block;padding:10px 14px;background:white;white-space:pre-wrap;font-size:13px;line-height:1.6;">' + escapeHtml(item.answer || '（无回答）') + '</div>';
      h += '</div>';
    });
    container.innerHTML = h;
  }).catch(function(e) {
    btn.disabled = false;
    btn.textContent = '⚡ 批量提问';
    progress.textContent = '请求失败';
  });
}

function kbList() { setLoading('kb-output'); get('/api/kb/list').then(r => setOutput('kb-output', r.result)); }
function kbStats() { setLoading('kb-output'); get('/api/kb/stats').then(r => setOutput('kb-output', r.result)); }
async function confirmKnowledgeChange(path, target) {
  const preview = await post('/api/operations/preview', {path, target});
  if (!preview.approval || !confirm(preview.level + ' · ' + preview.effect + (target ? '\n' + target : '') + '\n确认继续？')) return;
  const form = new FormData();
  if (target) form.append('doc_name', target);
  setLoading('kb-output');
  const result = await request(path, {method:'POST', body:form, headers:{'X-OA-Approval':preview.approval}});
  setOutput('kb-output', result.result || result.error);
}
function kbDelete() {
  const name = document.getElementById('kb-delete-name').value.trim();
  if (name) confirmKnowledgeChange('/api/kb/delete', name);
  else showToast('请填写需要删除的文档名称', 'error');
}
function kbClear() { confirmKnowledgeChange('/api/kb/clear', ''); }
function kbDrop(e) { e.preventDefault(); e.currentTarget.classList.remove('drag-over'); var f = e.dataTransfer.files[0]; if(f) { document.getElementById('kb-file-input').files = e.dataTransfer.files; kbUpload(); } }
function kbUpload() { var f = document.getElementById('kb-file-input').files[0]; if(!f) return; var fd = new FormData(); fd.append('file', f); document.getElementById('kb-upload-status').textContent = '上传中...'; setLoading('kb-output'); post('/api/kb/import', fd).then(function(r) { if (r.error) { document.getElementById('kb-upload-status').textContent = '✗ 上传失败'; return; } setOutput('kb-output', r.result); document.getElementById('kb-upload-status').textContent = '✓ 上传完成'; document.getElementById('kb-file-input').value = ''; }); }

// ============ SSL ============
function sslCheck() { var d = document.getElementById('ssl-domain').value; if(!d.trim()) return; setLoading('ssl-single-output'); post('/api/ssl/check', {domain: d}).then(r => setOutput('ssl-single-output', r.result)); }
function sslBatch() { var d = document.getElementById('ssl-batch').value; if(!d.trim()) return; setLoading('ssl-batch-output'); post('/api/ssl/batch', {domains: d}).then(r => setOutput('ssl-batch-output', r.result)); }

// ============ Network ============
function netDiag(type) { var t = document.getElementById('net-target').value; if(!t.trim()) return; setLoading('net-output'); post('/api/net/' + type, type==='port'?{host_port:t}:type==='dns'?{domain:t}:type==='http'?{url:t}:{host:t}).then(r => setOutput('net-output', r.result)); }

// ============ Database ============
function dbCheck(type) {
  if(type === 'mysql') { var h=document.getElementById('mysql-host').value, p=document.getElementById('mysql-port').value, u=document.getElementById('mysql-user').value, pw=document.getElementById('mysql-pass').value; setLoading('mysql-output'); post('/api/db/mysql', {host:h, port:p, user:u, password:pw}).then(r => setOutput('mysql-output', r.result)); }
  else if(type === 'mysql_slow') { var h=document.getElementById('mysql-host').value, p=document.getElementById('mysql-port').value, u=document.getElementById('mysql-user').value, pw=document.getElementById('mysql-pass').value; setLoading('mysql-output'); post('/api/db/mysql/slow', {host:h, port:p, user:u, password:pw}).then(r => setOutput('mysql-output', r.result)); }
  else if(type === 'redis') { var h=document.getElementById('redis-host').value, p=document.getElementById('redis-port').value, pw=document.getElementById('redis-pass').value; setLoading('redis-output'); post('/api/db/redis', {host:h, port:p, password:pw}).then(r => setOutput('redis-output', r.result)); }
  else if(type === 'mssql') { var h=document.getElementById('ms-host').value, p=document.getElementById('ms-port').value, u=document.getElementById('ms-user').value, pw=document.getElementById('ms-pass').value; setLoading('ms-output'); post('/api/db/mssql', {host:h, port:p, user:u, password:pw}).then(r => setOutput('ms-output', r.result)); }
  else if(type === 'oracle') { var h=document.getElementById('ora-host').value, p=document.getElementById('ora-port').value, u=document.getElementById('ora-user').value, pw=document.getElementById('ora-pass').value, s=document.getElementById('ora-svc').value; setLoading('ora-output'); post('/api/db/oracle', {host:h, port:p, user:u, password:pw, service:s}).then(r => setOutput('ora-output', r.result)); }
}

// ============ Security ============
function secAudit(type) { setLoading('sec-output'); post('/api/sec/' + type).then(r => setOutput('sec-output', r.result)); }

// ============ Theme ============
function switchTheme(theme) {
  document.documentElement.setAttribute('data-theme', theme);
  localStorage.setItem('oa-ops-theme', theme);
  applyChartTheme();
  document.getElementById('theme-light-btn').className = theme === 'light' ? 'btn btn-primary' : 'btn btn-secondary';
  document.getElementById('theme-dark-btn').className = theme === 'dark' ? 'btn btn-primary' : 'btn btn-secondary';
  document.getElementById('theme-status').textContent = '当前：' + (theme === 'dark' ? '深色模式 🌙' : '浅色模式 ☀️');
}
// 读取保存的主题
(function() {
  var saved = localStorage.getItem('oa-ops-theme');
  if (['dark','light'].includes(saved)) {
    switchTheme(saved);
  } else {
    document.getElementById('theme-status').textContent = '当前：跟随系统（未设置）';
  }
})();

// ============ Settings ============
var currentMode = 'local';
function switchMode(mode) {
  currentMode = mode;
  document.getElementById('mode-local-btn').className = mode==='local' ? 'btn btn-primary' : 'btn btn-secondary';
  document.getElementById('mode-api-btn').className = mode==='api' ? 'btn btn-primary' : 'btn btn-secondary';
  if(mode === 'local') {
    document.getElementById('api-key').disabled = true; document.getElementById('api-base').disabled = true; document.getElementById('api-model').disabled = true;
    document.getElementById('api-key').value = 'ollama'; document.getElementById('api-base').value = 'http://127.0.0.1:11434/v1'; document.getElementById('api-model').value = 'qwen3:8b';
    document.getElementById('api-key').placeholder = '离线模式无需填写';
    document.getElementById('mode-status').textContent = '当前：本机离线 · Ollama qwen3:8b';
  } else {
    document.getElementById('api-key').disabled = false; document.getElementById('api-base').disabled = false; document.getElementById('api-model').disabled = false;
    document.getElementById('api-key').value = ''; document.getElementById('api-base').value = 'https://api.deepseek.com/v1'; document.getElementById('api-model').value = 'deepseek-chat';
    document.getElementById('api-key').placeholder = '请输入 API Key';
    document.getElementById('mode-status').textContent = '当前：云端在线 · DeepSeek';
  }
  document.getElementById('init-log').textContent = '已切换模式，请点击「保存配置并热切换」使配置生效';
}
async function initSystem() {
  var logEl = document.getElementById('init-log');
  logEl.textContent = '正在保存配置...';
  var provider = currentMode === 'local' ? 'ollama' : 'deepseek';
  var apiKey = document.getElementById('api-key').value;
  var baseUrl = document.getElementById('api-base').value;
  var model = document.getElementById('api-model').value;

  if (currentMode !== 'local' && !apiKey) {
    logEl.textContent = '❌ 云端模式需要填写 API Key';
    return;
  }

  try {
    var resp = await post('/api/config/save', {
      provider: provider,
      api_key: apiKey,
      base_url: baseUrl,
      model: model
    });
    if (resp.ok) {
      document.getElementById('api-key').value = '';
      kbSetStatus('loading');
      kbPollHealth();
      document.getElementById('mode-status').textContent =
        '当前：' + (provider === 'ollama' ? '本机离线 · ' + model : '云端在线 · ' + (resp.model || model));
      logEl.textContent = '✅ 已切换到 ' + (provider === 'ollama' ? 'Ollama ' + model : '云端 ' + (resp.model || model)) + '，下次问答即刻生效';
    } else {
      logEl.textContent = '❌ 保存失败: ' + (resp.error || '未知错误');
    }
  } catch(e) {
    logEl.textContent = '❌ 请求失败: ' + e.message;
  }
}

// ============ Periodic Status Update ============
setInterval(() => { if (!document.hidden) updateStatus(); }, 30000);

// ==================== 运维命令大全 ====================

var cmdCurrentCategory = 'all';

function cmdInit() {
  if (typeof OPS_COMMANDS === 'undefined') {
    document.getElementById('cmd-list').innerHTML = '<div class="cmd-no-results"><div class="cmd-no-results-icon">⚠️</div><p>命令数据加载失败，请刷新重试</p></div>';
    return;
  }
  cmdRenderNav();
  cmdRenderList();
}

function cmdRenderNav() {
  var nav = document.getElementById('cmd-nav');
  var total = OPS_COMMANDS.commands.length;
  var h = '<a class="cmd-cat active" data-cat="all" onclick="cmdSelectCat(\'all\',this)"><span class="cmd-cat-icon">📋</span>全部<span class="cmd-cat-count">' + total + '</span></a>';
  OPS_COMMANDS.categories.forEach(function(cat) {
    var n = OPS_COMMANDS.commands.filter(function(c) { return c.category === cat.id; }).length;
    h += '<a class="cmd-cat" data-cat="' + cat.id + '" onclick="cmdSelectCat(\'' + cat.id + '\',this)"><span class="cmd-cat-icon">' + cat.icon + '</span>' + cat.name + '<span class="cmd-cat-count">' + n + '</span></a>';
  });
  nav.innerHTML = h;
}

function cmdSelectCat(cat, el) {
  cmdCurrentCategory = cat;
  document.querySelectorAll('.cmd-cat').forEach(function(e) { e.classList.remove('active'); });
  el.classList.add('active');
  cmdFilter();
}

function cmdFilter() {
  var kw = document.getElementById('cmd-search-input').value;
  var clearBtn = document.getElementById('cmd-search-clear');
  clearBtn.style.display = kw ? 'inline-block' : 'none';
  var list = searchCommands(kw, cmdCurrentCategory === 'all' ? null : cmdCurrentCategory);
  cmdRenderCards(list, kw);
  document.getElementById('cmd-result-count').textContent = (list.length === OPS_COMMANDS.commands.length) ? '共 ' + list.length + ' 条' : '找到 ' + list.length + ' / ' + OPS_COMMANDS.commands.length + ' 条';
}

function cmdClearSearch() {
  document.getElementById('cmd-search-input').value = '';
  cmdFilter();
  document.getElementById('cmd-search-input').focus();
}

function cmdRenderCards(list, kw) {
  var container = document.getElementById('cmd-list');
  if (list.length === 0) {
    container.innerHTML = '<div class="cmd-no-results"><div class="cmd-no-results-icon">🔎</div><p>未找到匹配的命令</p><p class="cmd-no-results-hint">试试换个关键词，或选择全部命令浏览</p></div>';
    return;
  }
  var h = '';
  list.forEach(function(cmd, i) {
    var cat = OPS_COMMANDS.categories.find(function(c) { return c.id === cmd.category; }) || {};
    var hlName = highlightText(cmd.name, kw);
    var hlDesc = highlightText(cmd.description, kw);
    h += '<div class="cmd-card" id="cmd-card-' + i + '">';
    h += '<div class="cmd-card-header" onclick="cmdToggle(this.parentElement)">';
    h += '<div class="cmd-card-left"><span class="cmd-card-name">' + hlName + '</span><span class="cmd-card-cat">' + (cat.icon||'') + ' ' + (cat.name||'') + '</span></div>';
    h += '<div class="cmd-card-right"><span class="cmd-card-desc">' + hlDesc + '</span><span class="cmd-card-arrow">▶</span></div>';
    h += '</div>';
    h += '<div class="cmd-card-body">';
    h += '<div class="cmd-section"><span class="cmd-label">语法</span><code class="cmd-syntax">' + escapeHtml(cmd.syntax) + '</code></div>';
    h += '<div class="cmd-section"><span class="cmd-label">示例</span><div class="cmd-examples">';
    cmd.examples.forEach(function(ex) {
      h += '<div class="cmd-example-item"><code class="cmd-example-cmd">' + highlightText(ex.cmd, kw) + '</code><span class="cmd-example-desc">' + escapeHtml(ex.desc) + '</span></div>';
    });
    h += '</div></div>';
    if (cmd.keywords && cmd.keywords.length) {
      h += '<div class="cmd-section"><span class="cmd-label">标签</span><div class="cmd-keywords">';
      cmd.keywords.forEach(function(k) { h += '<span class="cmd-keyword-tag">' + highlightText(k, kw) + '</span>'; });
      h += '</div></div>';
    }
    h += '</div></div>';
  });
  container.innerHTML = h;
}

function cmdToggle(card) {
  var was = card.classList.contains('expanded');
  card.classList.toggle('expanded');
  var arrow = card.querySelector('.cmd-card-arrow');
  if (arrow) arrow.textContent = was ? '▶' : '▼';
}

function cmdRenderList() { cmdFilter(); }

// 属性/JS 字符串安全转义（防 onclick 单引号逃逸 XSS）
function jsQuoteAttr(s) {
  return String(s).replace(/&/g, '&amp;').replace(/\r|\n/g, ' ').replace(/\\/g, '\\\\').replace(/'/g, "\\x27").replace(/"/g, "\\x22").replace(/</g, "\\x3C").replace(/>/g, "\\x3E");
}
function escapeHtml(str) {
  var div = document.createElement('div');
  div.appendChild(document.createTextNode(str));
  return div.innerHTML.replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

// ---- 页面切换时自动初始化仪表盘 ----
var origSwitchPage = switchPage;
switchPage = function(page) {
  origSwitchPage(page);
  if (page === 'dashboard') dashboardInit();
  if (page === 'commands') loadAsset('commands.js').then(cmdInit).catch(assetFailure);
  if (page === 'qa') { loadAsset('commands.js').catch(assetFailure); qaInit(); }
  if (['qa', 'kb', 'settings'].includes(page)) kbPollHealth();
  if (page === 'log') loadIncidents();
  if (page === 'settings') loadModel();
  if (page === 'inspect') updateStatus();
  const active = document.querySelector('.nav-item.active');
  document.querySelectorAll('.nav-item').forEach(item => item.removeAttribute('aria-current'));
  active.setAttribute('aria-current','page');
  document.getElementById('current-page').textContent = active.textContent;
  document.title = active.textContent + ' · OA 智能运维';
  if (innerWidth < 861) active.scrollIntoView({block:'nearest', inline:'nearest'});
  window.scrollTo(0,0);
};
const assets = new Map();
function loadAsset(file) {
  if (!assets.has(file)) assets.set(file, new Promise((resolve, reject) => {
    const el = document.createElement('script');
    el.src = '/static/' + file;
    el.onload = resolve;
    el.onerror = () => { assets.delete(file); reject(new Error(file)); };
    document.head.appendChild(el);
  }));
  return assets.get(file);
}
function assetFailure() { showToast('本地资源加载失败，请重试或检查安装文件', 'error'); }
function openPage() {
  const name = location.hash.slice(1);
  switchPage(Array.from(document.querySelectorAll('.nav-item')).some(a => a.dataset.page === name) ? name : 'dashboard');
}
window.addEventListener('hashchange', openPage);
document.getElementById('theme-toggle').onclick = () =>
  switchTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');

async function loadModel() {
  const data = await get('/api/config/model');
  if (data.provider) setOutput('mode-status', '正在使用 ' + data.provider + ' · ' + data.model);
}

async function loadIncidents() {
  const panel = document.getElementById('incident-list');
  panel.textContent = '正在读取…';
  const data = await get('/api/v1/incidents?limit=8');
  panel.replaceChildren();
  if (!data.items?.length) { panel.textContent = data.error || '还没有诊断记录。可从日志或最近的真实巡检发起根因分析。'; return; }
  data.items.forEach(item => {
    const row = document.createElement('button');
    row.className = 'incident-row';
    [item.created_at.replace('T', ' ').slice(0,19), item.root_title || '证据不足',
     item.status === 'ok' ? '查看证据' : '待核实'].forEach(value => {
       const span = document.createElement('span'); span.textContent = value; row.appendChild(span);
     });
    row.onclick = async () => {
      const result = await get('/api/v1/incidents/' + encodeURIComponent(item.id));
      if (result.report) { rcaOpenModal(); rcaRender(result.report); }
    };
    panel.appendChild(row);
  });
}
document.addEventListener('DOMContentLoaded', openPage);

// 全局禁用浏览器自动填充 — SPA单页，所有"页面"共享同一DOM，
// 密码字段（api-key/mysql-pass等）导致浏览器误判所有输入框为登录表单
document.addEventListener('DOMContentLoaded', function() {
  document.querySelectorAll('input').forEach(function(el) {
    el.setAttribute('autocomplete', 'off');
  });
});

// ============ 会话（第 5 周）：登录态展示 + 401 兜底跳转 ============
function refreshSession() {
  fetch('/api/auth/session').then(function (resp) { return resp.ok ? resp.json() : null; }).then(function (info) {
    var box = document.getElementById('session-box');
    if (!box || !info) return;
    document.body.dataset.role = info.role;
    if (info.role === 'viewer') {
      document.querySelectorAll('button[onclick], input[type=file]').forEach(el => {
        if (/^(inspect(Start|Adjust|Stop|Run)|dashboardInspect|initSystem|kb(Delete|Clear|Upload))\(/.test(el.getAttribute('onclick') || '') || el.id === 'kb-file-input') {
          el.disabled = true; el.title = '此操作需要管理员权限';
        }
      });
    }
    if (info.mode === 'session' && info.authenticated) {
      box.style.display = 'flex';
      var user = document.getElementById('session-user');
      if (user) user.textContent = info.username + '（' + (info.role || 'viewer') + '）';
    } else {
      box.style.display = 'none';
    }
  }).catch(function () {});
}
function logoutSession() {
  fetch('/api/auth/logout', { method: 'POST' }).catch(function () {}).finally(function () {
    location.href = '/login';
  });
}
(function installAuthRedirect() {
  // 会话失效（远端场景）时任意 API 的 401 都跳登录页；auth 接口自身除外，避免循环。
  var originalFetch = window.fetch.bind(window);
  window.fetch = function (input, init) {
    return originalFetch(input, init).then(function (resp) {
      try {
        var url = (typeof input === 'string') ? input : ((input && input.url) || '');
        if (resp.status === 401 && url.indexOf('/api/auth/') !== 0 && location.pathname.indexOf('/login') !== 0) {
          location.href = '/login?next=' + encodeURIComponent(location.pathname + location.search);
        }
      } catch (e) { /* 忽略 */ }
      return resp;
    });
  };
})();
document.addEventListener('DOMContentLoaded', refreshSession);
