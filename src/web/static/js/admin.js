'use strict';

(function (root) {
  function applyTaskStatus(task, doc = typeof document !== 'undefined' ? document : null) {
    if (!doc || !task) return { ended: false };
    const stateEl = doc.getElementById('task-state');
    const startBtn = doc.getElementById('start-btn');
    const stopBtn = doc.getElementById('stop-btn');
    const container = doc.getElementById('progress-container');
    const bar = doc.getElementById('progress-bar');
    const progressText = doc.getElementById('progress-text');
    const progressPercent = doc.getElementById('progress-percent');

    const running = Boolean(task.is_running);
    const label = STATE_LABELS[task.state] || task.state || '未知';
    if (stateEl) {
      stateEl.textContent = task.error ? `${label}：${task.error}` : label;
    }
    if (startBtn) {
      startBtn.disabled = running;
      startBtn.textContent = running ? '⏳ 处理中…' : '▶ 开始处理';
    }
    if (stopBtn) {
      stopBtn.disabled = !running || task.state === 'stopping';
      stopBtn.textContent = task.state === 'stopping' ? '正在停止…' : '■ 停止任务';
    }

    if (running) {
      if (task.phase === 'scanning' || task.phase === 'initializing') {
        if (container) container.classList.remove('d-none');
        if (progressText) {
          progressText.textContent =
            task.phase === 'scanning' ? '正在扫描所有所选目录，文件总数尚未确定' : '正在初始化';
        }
        if (progressPercent) progressPercent.textContent = '—';
        if (stateEl && task.state !== 'stopping' && task.phase === 'scanning') {
          stateEl.textContent = '正在扫描，完成统计后开始处理';
        }
      } else if (task.total > 0) {
        if (container) container.classList.remove('d-none');
        const percent = Math.min(100, Math.round((task.processed / task.total) * 100));
        if (bar) bar.style.width = `${percent}%`;
        if (progressText) progressText.textContent = `${task.processed}/${task.total}`;
        if (progressPercent) progressPercent.textContent = `${percent}%`;
      }
    }

    const ended = ['completed', 'stopped', 'failed', 'interrupted'].includes(task.state);
    const summaryEl = doc.getElementById('task-summary');
    const summary = task.summary;
    if (summaryEl && root.WS?.el && typeof summaryEl.replaceChildren === 'function') {
      const chips = [
        ['检出归档', summary?.succeeded || 0, 'text-bg-success'],
        ['未检出待标注', summary?.no_detection || 0, 'text-bg-warning'],
        ['模糊跳过', summary?.quality_filtered || 0, 'text-bg-secondary'],
        ['跳过重复/拒绝', summary?.skipped || 0, 'text-bg-info'],
        ['失败', summary?.failed || 0, 'text-bg-danger'],
      ];
      const hasAny = summary && chips.some(([, count]) => count > 0);
      if (hasAny || (ended && Number(task.total || 0) > 0)) {
        summaryEl.classList.remove('d-none');
        summaryEl.replaceChildren(
          ...chips.map(([title, count, cls]) =>
            root.WS.el('span', { className: `badge ${cls}` }, `${title} ${count}`)
          )
        );
      } else {
        summaryEl.classList.add('d-none');
        summaryEl.replaceChildren();
      }
    }
    return { running, ended };
  }

  const STATE_LABELS = {
    idle: '空闲中',
    starting: '正在初始化任务…',
    running: '正在处理照片…',
    stopping: '正在请求停止，等待当前照片完成…',
    stopped: '已停止',
    completed: '处理完成',
    failed: '任务失败',
    interrupted: '上次处理已中断，可重新扫描续跑',
  };

  const adminHelpers = { applyTaskStatus, STATE_LABELS };
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = adminHelpers;
  }
  root.WSAdminHelpers = adminHelpers;

  if (typeof document === 'undefined' || !root.WS) {
    return;
  }

  const { el, toast, fetchJson } = root.WS;

  const MAX_LOG_LINES = 5000;

  let ws = null;
  let pollTimer = null;
  let lastTaskKey = '';
  let lastRunning = false;
  const selectedFolders = new Set();
  const recursiveSelection = typeof root.WingScribeFolderSelection === 'function'
    ? new root.WingScribeFolderSelection()
    : null;
  const childrenCache = {};

  function showProgress() {
    const container = document.getElementById('progress-container');
    if (container) container.classList.remove('d-none');
  }

  function appendLog(text, colorClass = '') {
    const consoleBox = document.getElementById('console');
    if (!consoleBox) return;
    const line = el('div', colorClass ? { className: colorClass } : null, String(text));
    consoleBox.appendChild(line);
    while (consoleBox.children.length > MAX_LOG_LINES) {
      consoleBox.removeChild(consoleBox.firstChild);
    }
    consoleBox.scrollTop = consoleBox.scrollHeight;
  }

  function clearConsole() {
    const consoleBox = document.getElementById('console');
    consoleBox.replaceChildren(el('div', { className: 'ws-muted' }, '日志已清空。'));
  }

  function updateProgress(processed, total) {
    const container = document.getElementById('progress-container');
    const bar = document.getElementById('progress-bar');
    container.classList.remove('d-none');
    const percent = total > 0 ? Math.min(100, Math.round((processed / total) * 100)) : 0;
    bar.style.width = `${percent}%`;
    document.getElementById('progress-text').textContent = `${processed}/${total}`;
    document.getElementById('progress-percent').textContent = `${percent}%`;
  }

  function hideProgress() {
    document.getElementById('progress-container').classList.add('d-none');
  }

  function connectWS() {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${protocol}//${window.location.host}/ws/progress`;
    ws = new WebSocket(wsUrl);

    ws.onopen = () => {
      appendLog('[WS] 已连接实时日志流', 'text-info');
    };

    ws.onmessage = (event) => {
      const match = String(event.data).match(/\[PROGRESS\]\s*(\d+)\/(\d+)/);
      if (match) {
        // Status polling is authoritative; replayed logs may be stale.
        return;
      }
      appendLog(event.data);
    };

    ws.onerror = () => {
      appendLog('[WS] 日志连接出现异常', 'text-danger');
    };

    ws.onclose = () => {
      setTimeout(connectWS, 2500);
    };
  }

  async function loadStats() {
    try {
      const data = await fetchJson('/api/stats');
      document.getElementById('total-photos').textContent = data.total_photos ?? 0;
      document.getElementById('total-species').textContent = data.total_species ?? 0;
    } catch (_) {
      // ignore transient errors during task start
    }
  }

  function formatStatusBadge(status) {
    const map = {
      Completed: ['已完成', 'bg-success'],
      Stopped: ['已停止', 'bg-warning text-dark'],
      Failed: ['失败', 'bg-danger'],
      Running: ['运行中', 'bg-primary'],
    };
    const [label, cls] = map[status] || [status || '未知', 'bg-secondary'];
    return el('span', { className: `badge ${cls}` }, label);
  }

  async function loadHistory() {
    const tbody = document.getElementById('history-body');
    try {
      const rows = await fetchJson('/api/scan_history');
      tbody.replaceChildren();
      if (!Array.isArray(rows) || rows.length === 0) {
        tbody.appendChild(el('tr', null, el('td', { colspan: '5', className: 'ws-muted py-3' }, '暂无扫描记录')));
        return;
      }

      for (const row of rows) {
        const startParts = String(row.start_time || '').split(' ');
        const dateCell = el(
          'td',
          null,
          startParts[0] || '-',
          el('br'),
          el('small', { className: 'ws-muted' }, startParts[1] || '')
        );

        const rangeCell = el('td');
        const rangeStart = String(row.range_start || '');
        if (rangeStart.startsWith('Folders:')) {
          const paths = rangeStart.replace('Folders:', '').split(',').map((p) => p.trim()).filter(Boolean);
          paths.forEach((p, idx) => {
            if (idx > 0) rangeCell.appendChild(el('br'));
            rangeCell.appendChild(el('span', { className: 'text-info' }, p));
          });
        } else if (rangeStart.startsWith('Culling:')) {
          rangeCell.append(
            el('span', { className: 'badge bg-info text-dark me-1' }, '选片归档'),
            el('span', null, rangeStart.replace('Culling:', '').trim())
          );
          if (row.range_end) {
            rangeCell.append(el('br'), el('small', { className: 'ws-muted' }, String(row.range_end)));
          }
        } else {
          rangeCell.append(rangeStart || '全部', el('br'), el('span', { className: 'ws-muted' }, '↓'), el('br'), String(row.range_end || ''));
        }

        const tr = el(
          'tr',
          null,
          dateCell,
          rangeCell,
          el('td', null, String(row.processed_count ?? 0)),
          el('td', null, `${row.duration_seconds ?? 0} 秒`),
          el('td', null, formatStatusBadge(row.status))
        );
        tbody.appendChild(tr);
      }
    } catch (err) {
      tbody.replaceChildren(el('tr', null, el('td', { colspan: '5', className: 'text-danger py-3' }, `加载记录失败：${err.message}`)));
    }
  }

  function recursiveFolderMode() {
    const box = document.getElementById('recursive-folders');
    return box ? box.checked : true;
  }

  function folderSelectionPayload() {
    if (recursiveFolderMode() && recursiveSelection) {
      return recursiveSelection.payload();
    }
    return { paths: Array.from(selectedFolders).sort(), excluded_paths: [] };
  }

  function refreshFolderChecks() {
    for (const checkbox of document.querySelectorAll('#folder-tree .folder-checkbox')) {
      const state = (recursiveFolderMode() && recursiveSelection)
        ? recursiveSelection.state(checkbox.value)
        : { checked: selectedFolders.has(checkbox.value), indeterminate: false };
      checkbox.checked = state.checked;
      checkbox.indeterminate = state.indeterminate;
      checkbox.setAttribute('aria-checked', state.indeterminate ? 'mixed' : String(state.checked));
      if (checkbox.parentElement) {
        checkbox.parentElement.classList.toggle('selected', state.checked || state.indeterminate);
      }
    }
  }

  function updateSelectedPaths() {
    const selection = folderSelectionPayload();
    document.getElementById('selected-paths').value = selection.paths
      .map((path) => `包含：${path}`)
      .concat(selection.excluded_paths.map((path) => `排除：${path}`))
      .join('\n');
    document.getElementById('selected-count').textContent =
      `${selection.paths.length} 个包含入口，${selection.excluded_paths.length} 个排除目录`;
    refreshFolderChecks();
  }

  function renderFolderTree(nodes, container) {
    container.replaceChildren();
    if (!nodes || nodes.length === 0) {
      container.appendChild(el('div', { className: 'ws-muted small px-3 py-2' }, '未找到可扫描目录'));
      return;
    }

    const ul = el('ul');
    for (const node of nodes) {
      const li = el('li');
      const row = el('div', { className: 'folder-row' });

      const arrow = el('span', {
        className: 'folder-arrow',
        dataset: { loaded: 'false' },
      }, '▶');

      arrow.addEventListener('click', async (e) => {
        e.stopPropagation();
        if (arrow.dataset.loaded === 'true') {
          const existing = li.querySelector('.folder-children');
          if (existing) existing.remove();
          arrow.textContent = '▶';
          arrow.dataset.loaded = 'false';
          return;
        }
        if (arrow.dataset.loaded !== 'false') return;
        arrow.textContent = '…';
        arrow.dataset.loaded = 'loading';
        try {
          let data;
          if (Object.prototype.hasOwnProperty.call(childrenCache, node.path)) {
            data = { children: childrenCache[node.path] };
          } else {
            data = await fetchJson(`/api/pipeline/folders/${encodeURIComponent(node.path)}`);
            if (data.error) throw new Error(data.error);
            childrenCache[node.path] = data.children || [];
          }
          if (data.children && data.children.length > 0) {
            childrenCache[node.path] = data.children;
            const childHost = el('div', { className: 'folder-children' });
            renderFolderTree(data.children, childHost);
            li.appendChild(childHost);
            refreshFolderChecks();
            arrow.textContent = '▼';
            arrow.dataset.loaded = 'true';
          } else {
            arrow.textContent = '·';
            arrow.dataset.loaded = 'leaf';
          }
        } catch (err) {
          arrow.textContent = '▶';
          arrow.dataset.loaded = 'false';
          row.title = `目录加载失败，点击箭头重试：${err.message}`;
          toast(`展开目录失败：${err.message}`, 'warning');
        }
      });

      const checkbox = el('input', {
        type: 'checkbox',
        className: 'form-check-input m-0 folder-checkbox',
        value: node.path,
        'aria-label': node.name,
      });

      checkbox.addEventListener('change', () => {
        if (recursiveFolderMode() && recursiveSelection) {
          recursiveSelection.set(node.path, checkbox.checked);
        } else if (checkbox.checked) {
          selectedFolders.add(node.path);
          row.classList.add('selected');
        } else {
          selectedFolders.delete(node.path);
          row.classList.remove('selected');
        }
        updateSelectedPaths();
      });

      const nameSpan = el('span', { className: 'text-truncate' }, node.name);
      nameSpan.addEventListener('click', () => {
        checkbox.checked = !checkbox.checked;
        checkbox.dispatchEvent(new Event('change'));
      });

      row.append(arrow, checkbox, nameSpan);
      li.appendChild(row);
      ul.appendChild(li);
    }
    container.appendChild(ul);
    refreshFolderChecks();
  }

  async function loadFolderTree() {
    const host = document.getElementById('folder-tree');
    try {
      const data = await fetchJson('/api/pipeline/folders');
      if (data.error) {
        host.replaceChildren(el('div', { className: 'text-danger small px-3 py-2' }, `加载目录失败：${data.error}`));
        return;
      }
      renderFolderTree(data.tree || [], host);
    } catch (err) {
      host.replaceChildren(el('div', { className: 'text-danger small px-3 py-2' }, `加载目录失败：${err.message}`));
    }
  }

  function schedulePoll(isRunning) {
    clearTimeout(pollTimer);
    if (document.hidden) return;
    pollTimer = setTimeout(refreshTaskState, isRunning ? 1500 : 5000);
  }

  async function refreshTaskState() {
    const stateEl = document.getElementById('task-state');
    let running = false;

    try {
      const task = await fetchJson('/api/pipeline/status');
      const status = applyTaskStatus(task);
      running = Boolean(status.running);
      lastRunning = running;

      const key = `${task.task_id}:${task.state}`;
      if (key !== lastTaskKey && status.ended) {
        loadHistory();
        loadStats();
        hideProgress();
      }
      lastTaskKey = key;
    } catch (_) {
      stateEl.textContent = '暂时无法读取任务状态，正在重试…';
    } finally {
      schedulePoll(running);
    }
  }

  async function startPipeline() {
    const startBtn = document.getElementById('start-btn');
    const selection = folderSelectionPayload();
    const paths = selection.paths;
    if (paths.length === 0) {
      toast('请至少选择一个目录', 'warning');
      return;
    }
    const recursive = recursiveFolderMode();
    const msg = `确认开始处理选中的 ${paths.length} 个目录${recursive ? '（包含子目录）' : ''}？` +
      (selection.excluded_paths.length
        ? `\n排除以下目录（更深的显式包含入口仍生效）：\n${selection.excluded_paths.join('\n')}`
        : '');
    if (!confirm(msg)) return;

    startBtn.disabled = true;
    startBtn.textContent = '⏳ 启动中…';
    showProgress();
    appendLog('=== 请求按目录启动批量处理 ===', 'text-warning');

    try {
      const data = await fetchJson('/api/pipeline/start_by_folders', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          paths,
          recursive,
          excluded_paths: selection.excluded_paths,
        }),
      });
      if (data.status === 'error') {
        toast(data.message || '启动失败', 'danger');
        appendLog(`启动被拒绝：${data.message}`, 'text-danger');
      } else {
        toast(`已启动 ${paths.length} 个目录的处理任务`, 'success');
      }
    } catch (err) {
      toast(`启动失败：${err.message}`, 'danger');
      appendLog(`请求失败：${err.message}`, 'text-danger');
    } finally {
      refreshTaskState();
    }
  }

  async function stopPipeline() {
    const stopBtn = document.getElementById('stop-btn');
    stopBtn.disabled = true;
    stopBtn.textContent = '正在停止…';
    try {
      const data = await fetchJson('/api/pipeline/stop', { method: 'POST' });
      if (data.status === 'error') {
        toast(data.message || '当前没有运行中的任务', 'warning');
      } else {
        toast('已请求停止任务，等待当前照片处理结束', 'info');
        appendLog('已发送停止请求，等待当前照片处理完毕…', 'text-warning');
      }
    } catch (err) {
      toast(`停止失败：${err.message}`, 'danger');
    } finally {
      refreshTaskState();
    }
  }

  async function rebuildStats() {
    const btn = document.getElementById('rebuild-stats-btn');
    btn.disabled = true;
    try {
      const data = await fetchJson('/api/admin/rebuild_stats', { method: 'POST' });
      if (data.status === 'success') {
        toast('鸟种统计已重建', 'success');
        loadStats();
      } else {
        toast(data.detail || '重建统计失败', 'danger');
      }
    } catch (err) {
      toast(`重建统计失败：${err.message}`, 'danger');
    } finally {
      btn.disabled = false;
    }
  }

  async function resetSystem() {
    if (!confirm('确认重置系统？此操作将清空 SQLite 数据库与所有裁切输出文件（原始照片不会被删除）。')) return;
    if (!confirm('再次确认：重置后历史识别记录和人工校对标签将全部清除，是否继续？')) return;

    try {
      const data = await fetchJson('/api/admin/reset', { method: 'POST' });
      if (data.status === 'success') {
        toast('系统已重置，即将刷新页面…', 'success');
        setTimeout(() => window.location.reload(), 800);
      } else {
        toast(data.detail || '重置失败', 'danger');
      }
    } catch (err) {
      toast(`重置失败：${err.message}`, 'danger');
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    document.getElementById('start-btn').addEventListener('click', startPipeline);
    document.getElementById('stop-btn').addEventListener('click', stopPipeline);
    document.getElementById('clear-console-btn').addEventListener('click', clearConsole);
    document.getElementById('clear-folders-btn').addEventListener('click', () => {
      selectedFolders.clear();
      if (recursiveSelection) recursiveSelection.rules.clear();
      updateSelectedPaths();
      loadFolderTree();
    });
    document.getElementById('recursive-folders').addEventListener('change', updateSelectedPaths);
    document.getElementById('rebuild-stats-btn').addEventListener('click', rebuildStats);
    document.getElementById('reset-system-btn').addEventListener('click', resetSystem);
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) refreshTaskState();
    });

    connectWS();
    loadFolderTree();
    refreshTaskState();
    loadHistory();
    loadStats();
  });
})(typeof window !== 'undefined' ? window : globalThis);
