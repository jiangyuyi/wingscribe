'use strict';

(function (root) {
  function normalizeSlash(value) {
    return String(value || '')
      .replace(/\\/g, '/')
      .replace(/\/+$/, '');
  }

  function matchSourceFolder(selectedPath, sources) {
    const cleanTarget = normalizeSlash(selectedPath);
    if (!cleanTarget || !Array.isArray(sources)) return null;
    const isWin = /^[a-zA-Z]:/.test(cleanTarget) || cleanTarget.startsWith('//');
    const norm = (s) => (isWin ? s.toLowerCase() : s);
    const targetNorm = norm(cleanTarget);

    let best = null;
    for (const src of sources) {
      const rootPath = normalizeSlash(src.path);
      if (!rootPath) continue;
      const rootNorm = norm(rootPath);
      if (targetNorm === rootNorm) {
        if (!best || rootNorm.length > best.len) {
          best = { sourceId: src.id, relative: '', len: rootNorm.length };
        }
      } else if (targetNorm.startsWith(rootNorm + '/')) {
        if (!best || rootNorm.length > best.len) {
          const rel = cleanTarget.slice(rootPath.length + 1);
          best = { sourceId: src.id, relative: rel, len: rootNorm.length };
        }
      }
    }
    return best ? { sourceId: best.sourceId, relative: best.relative } : null;
  }

  function computeSummaryCounts(snapshot) {
    if (!snapshot || !snapshot.version_map) {
      return { total: 0, keep: 0, reject: 0, undecided: 0 };
    }
    const versions = Object.values(snapshot.version_map);
    const decisions = snapshot.decisions || {};
    let keep = 0;
    let reject = 0;
    let undecided = 0;
    for (const vid of versions) {
      const d = decisions[vid]?.decision || 'undecided';
      if (d === 'keep') keep += 1;
      else if (d === 'reject') reject += 1;
      else undecided += 1;
    }
    return { total: versions.length, keep, reject, undecided };
  }

  function calcSyncedScroll(source, target) {
    const srcMaxX = (source.scrollWidth || 0) - (source.clientWidth || 0);
    const srcMaxY = (source.scrollHeight || 0) - (source.clientHeight || 0);
    const tgtMaxX = Math.max(0, (target.scrollWidth || 0) - (target.clientWidth || 0));
    const tgtMaxY = Math.max(0, (target.scrollHeight || 0) - (target.clientHeight || 0));
    return {
      left: srcMaxX > 0 ? Math.round((source.scrollLeft / srcMaxX) * tgtMaxX) : 0,
      top: srcMaxY > 0 ? Math.round((source.scrollTop / srcMaxY) * tgtMaxY) : 0,
    };
  }

  function resolveShortcutAction(event, state) {
    if (!state || !state.hasSnapshot) return null;
    if (event.ctrlKey || event.metaKey || event.altKey) return null;
    const tag = String(event.target?.tagName || '').toUpperCase();
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || event.target?.isContentEditable) {
      return null;
    }
    if (state.blockingModalOpen) return null;

    const key = String(event.key || '');
    const lower = key.toLowerCase();

    if (state.compareOpen) {
      if (lower === 'b') return { type: 'blink' };
      if (lower === 'p') return { type: 'decide_compare', decision: 'keep' };
      if (lower === 'x') return { type: 'decide_compare', decision: 'reject' };
      if (lower === 'u') return { type: 'decide_compare', decision: 'undecided' };
      return null;
    }

    if (lower === 'p') return { type: 'decide', decision: 'keep' };
    if (lower === 'x') return { type: 'decide', decision: 'reject' };
    if (lower === 'u') return { type: 'decide', decision: 'undecided' };
    if (key === 'ArrowRight') return { type: 'navigate', delta: 1 };
    if (key === 'ArrowLeft') return { type: 'navigate', delta: -1 };
    if (key === ' ' || event.code === 'Space') return { type: 'open_compare' };
    return null;
  }

  const exported = {
    normalizeSlash,
    matchSourceFolder,
    computeSummaryCounts,
    calcSyncedScroll,
    resolveShortcutAction,
  };

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = exported;
  }
  root.WSCullingHelpers = exported;

  if (typeof document === 'undefined' || !root.WS) {
    return;
  }

  const { el, toast, fetchJson } = root.WS;

  const JOB_STATES = {
    completed: ['已完成', 'bg-success'],
    failed: ['部分失败', 'bg-danger'],
    stopped: ['已停止', 'bg-warning text-dark'],
    interrupted: ['上次中断', 'bg-secondary'],
    running: ['分析中', 'bg-primary'],
    pending: ['等待中', 'bg-info text-dark'],
  };

  const QUARANTINE_STATES = {
    pending: '待执行',
    moving: '隔离中 / 待核对，可重试',
    quarantined: '已隔离',
    restoring: '恢复中 / 待核对，可重试',
    restored: '已恢复',
    failed: '失败',
  };

  let snapshot = null;
  let sourcesCache = [];
  let activeFilter = 'all';
  let focusedVersionId = null;
  let autoOpenedInitial = false;
  let busyOperation = false;
  let pollTimer = null;
  let archivePollTimer = null;
  let pendingSubjectRequest = null;
  let pendingQuarantineOp = null;

  // Per-version serialized auto-save queues so fast P/X/U presses stay strictly ordered
  const saveQueues = new Map();
  const inFlightPromises = new Set();

  // Folder picker modal state
  const folderChildrenCache = {};
  let selectedFolderPath = '';

  // Compare modal state
  let compareMode = 'side'; // 'side' | 'blink'
  let compareZoom = 1;
  let blinkSide = 'a';
  let syncingScroll = false;

  // Subject modal state
  let subjectTargetVersion = null;
  let subjectTargetFilename = '';
  let subjectChosenIndex = null;

  // Bootstrap modal/offcanvas lazy handles
  let folderModalInst = null;
  let compareModalInst = null;
  let subjectModalInst = null;
  let quarantineDrawerInst = null;

  function $(id) {
    return document.getElementById(id);
  }

  function apiCulling(path, body) {
    const opts =
      body === undefined
        ? {}
        : {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
          };
    return fetchJson('/api/culling' + path, opts);
  }

  function mediaUrl(versionId, crop = false) {
    return `/api/culling/snapshots/${encodeURIComponent(snapshot.id)}/media/${encodeURIComponent(versionId)}?crop=${Boolean(crop)}`;
  }

  function isModalOpen(id) {
    const node = $(id);
    return Boolean(node && node.classList.contains('show'));
  }

  async function flushPendingSaves() {
    if (inFlightPromises.size === 0) return;
    await Promise.allSettled(Array.from(inFlightPromises));
  }

  function scheduleStatusPoll(running) {
    clearTimeout(pollTimer);
    if (document.hidden) return;
    pollTimer = setTimeout(refreshCullingStatus, running ? 1500 : 4000);
  }

  function formatJobOption(job) {
    const dirName = job.directory ? normalizeSlash(job.directory).split('/').filter(Boolean).pop() || job.directory : '默认目录';
    const [stateText] = JOB_STATES[job.status] || [job.status || '未知'];
    const done = Object.entries(job.counts || {})
      .filter(([k]) => ['completed', 'failed', 'skipped'].includes(k))
      .reduce((acc, [, v]) => acc + v, 0);
    const ts = String(job.created_at || '').slice(0, 16).replace('T', ' ');
    return `${ts} · ${dirName} · ${done}张 (${stateText})`;
  }

  async function refreshCullingStatus() {
    let running = false;
    try {
      const data = await apiCulling('/status');
      running = Boolean(data.current?.running);
      sourcesCache = Array.isArray(data.sources) ? data.sources : [];

      const srcSelect = $('source-select');
      const prevSrc = srcSelect.value;
      srcSelect.replaceChildren(
        ...sourcesCache.map((s) => el('option', { value: String(s.id) }, s.path))
      );
      if (prevSrc && sourcesCache.some((s) => String(s.id) === prevSrc)) {
        srcSelect.value = prevSrc;
      }

      $('start-btn').disabled = running;
      $('stop-btn').disabled = !running;

      const jobs = Array.isArray(data.jobs) ? data.jobs : [];
      const active = jobs[0];
      const badge = $('cull-status-badge');
      const progressText = $('cull-progress-text');

      if (data.current?.error) {
        badge.className = 'badge bg-danger';
        badge.textContent = '出错';
        progressText.textContent = data.current.error;
      } else if (running) {
        badge.className = 'badge bg-primary';
        badge.textContent = '分析中';
        const done = active
          ? Object.entries(active.counts || {})
              .filter(([k]) => ['completed', 'failed', 'skipped'].includes(k))
              .reduce((n, [, v]) => n + v, 0)
          : 0;
        progressText.textContent = `正在扫描与评分（已处理 ${done} 张），可随时停止`;
      } else if (active) {
        const [label, cls] = JOB_STATES[active.status] || [active.status, 'bg-secondary'];
        badge.className = `badge ${cls}`;
        badge.textContent = label;
        const done = Object.entries(active.counts || {})
          .filter(([k]) => ['completed', 'failed', 'skipped'].includes(k))
          .reduce((n, [, v]) => n + v, 0);
        progressText.textContent = active.error
          ? `最近任务已处理 ${done} 张（错误：${active.error}）`
          : `最近分析已处理 ${done} 张`;
      } else {
        badge.className = 'badge bg-secondary';
        badge.textContent = '待命';
        progressText.textContent = '暂无选片任务';
      }

      const historySelect = $('history-select');
      const prevHist = historySelect.value;
      const validJobs = jobs.filter((j) => j.latest_snapshot_id || j.snapshot_id);
      if (validJobs.length === 0) {
        historySelect.replaceChildren(el('option', { value: '' }, '暂无历史选片结果'));
      } else {
        historySelect.replaceChildren(
          ...validJobs.map((j) =>
            el('option', { value: j.latest_snapshot_id || j.snapshot_id }, formatJobOption(j))
          )
        );
        if (prevHist && validJobs.some((j) => (j.latest_snapshot_id || j.snapshot_id) === prevHist)) {
          historySelect.value = prevHist;
        }
      }

      if (!autoOpenedInitial && !snapshot && validJobs.length > 0) {
        autoOpenedInitial = true;
        const firstId = validJobs[0].latest_snapshot_id || validJobs[0].snapshot_id;
        historySelect.value = firstId;
        await openSnapshot(firstId, { silent: true });
      }
    } catch (err) {
      $('cull-progress-text').textContent = `读取选片状态失败：${err.message}`;
    } finally {
      scheduleStatusPoll(running);
    }
  }

  function getGroupRanking(group) {
    return group.ranking_modes?.safe || group.ranking || { recommended: [], ranked: [], unranked: [], scale_guard_triggered: false };
  }

  function getTopRankMap(group) {
    const ranking = getGroupRanking(group);
    const map = new Map();
    const order = (ranking.recommended && ranking.recommended.length > 0)
      ? ranking.recommended
      : (ranking.ranked || []).slice(0, 3);
    order.slice(0, 3).forEach((key, idx) => {
      map.set(key, idx + 1);
    });
    return map;
  }

  function updateSummaryUI() {
    if (!snapshot) return;
    const counts = computeSummaryCounts(snapshot);
    $('summary-counts').textContent = `共 ${counts.total} 张 · 保留 ${counts.keep} · 拒绝 ${counts.reject} · 待定 ${counts.undecided}`;
    $('keep-btn-count').textContent = String(counts.keep);
    $('quarantine-count-badge').textContent = String(counts.reject);
    $('archive-kept-btn').disabled = counts.keep === 0 || busyOperation;
  }

  function applyCardVisualState(versionId) {
    const card = document.querySelector(`.ws-cull-card[data-version-id="${CSS.escape(versionId)}"]`);
    if (!card || !snapshot) return;
    const d = snapshot.decisions[versionId]?.decision || 'undecided';
    card.classList.remove('state-keep', 'state-reject', 'state-undecided');
    card.classList.add(`state-${d}`);

    card.querySelectorAll('.ws-decision-btn').forEach((btn) => {
      const target = btn.dataset.decision;
      const isSelected = target === d;
      btn.classList.toggle('active', isSelected);
      if (target === 'keep') {
        btn.className = `btn ws-decision-btn ${isSelected ? 'btn-success active' : 'btn-outline-success'}`;
      } else if (target === 'reject') {
        btn.className = `btn ws-decision-btn ${isSelected ? 'btn-danger active' : 'btn-outline-danger'}`;
      } else {
        btn.className = `btn ws-decision-btn ${isSelected ? 'btn-secondary active' : 'btn-outline-secondary'}`;
      }
    });
  }

  function setActiveFocus(versionId, scroll = true) {
    focusedVersionId = versionId;
    document.querySelectorAll('.ws-cull-card.is-active').forEach((elNode) => {
      elNode.classList.remove('is-active');
    });
    if (!versionId) return;
    const card = document.querySelector(`.ws-cull-card[data-version-id="${CSS.escape(versionId)}"]`);
    if (card) {
      card.classList.add('is-active');
      if (scroll && typeof card.scrollIntoView === 'function') {
        card.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
      }
    }
  }

  function setSaveStatus(versionId, text, colorClass = 'ws-muted') {
    const statusEl = document.querySelector(`.ws-save-state[data-version-id="${CSS.escape(versionId)}"]`);
    if (!statusEl) return;
    statusEl.className = `small ws-save-state ${colorClass}`;
    statusEl.textContent = text;
  }

  function enqueueDecisionSave(versionId, nextDecision, nextNote) {
    if (!snapshot) return Promise.resolve();
    const sid = snapshot.id;
    const prev = snapshot.decisions[versionId] ? { ...snapshot.decisions[versionId] } : null;
    const currentNote = nextNote !== undefined ? nextNote : (prev?.note || '');
    const targetDecision = nextDecision !== undefined ? nextDecision : (prev?.decision || 'undecided');

    // Optimistic state update
    snapshot.decisions[versionId] = {
      version_id: versionId,
      decision: targetDecision,
      note: currentNote,
    };
    applyCardVisualState(versionId);
    updateSummaryUI();
    updateCompareDecisionButtons();
    setSaveStatus(versionId, '保存中…', 'text-info');

    const prevChain = saveQueues.get(versionId) || Promise.resolve();
    const nextTask = prevChain
      .catch(() => {})
      .then(async () => {
        try {
          const saved = await apiCulling(`/snapshots/${encodeURIComponent(sid)}/decisions/${encodeURIComponent(versionId)}`, {
            decision: targetDecision,
            note: currentNote,
          });
          if (snapshot && snapshot.id === sid) {
            snapshot.decisions[versionId] = saved;
            setSaveStatus(versionId, '已保存', 'text-success');
          }
        } catch (err) {
          if (snapshot && snapshot.id === sid) {
            snapshot.decisions[versionId] = prev;
            applyCardVisualState(versionId);
            updateSummaryUI();
            updateCompareDecisionButtons();
            setSaveStatus(versionId, '保存失败', 'text-danger');
          }
          toast(`保存标记失败：${err.message}`, 'danger');
          throw err;
        }
      });

    saveQueues.set(versionId, nextTask);
    inFlightPromises.add(nextTask);
    nextTask.finally(() => inFlightPromises.delete(nextTask));
    return nextTask;
  }

  function matchesFilter(versionId, isTop3) {
    if (activeFilter === 'all') return true;
    const d = snapshot.decisions[versionId]?.decision || 'undecided';
    if (activeFilter === 'top3') return isTop3;
    return d === activeFilter;
  }

  function renderSnapshot() {
    const host = $('culling-results');
    const emptyEl = $('culling-empty');
    const workspaceBar = $('workspace-bar');

    if (!snapshot || !snapshot.report) {
      workspaceBar.classList.add('d-none');
      emptyEl.classList.remove('d-none');
      host.replaceChildren();
      return;
    }

    emptyEl.classList.add('d-none');
    workspaceBar.classList.remove('d-none');
    updateSummaryUI();

    const report = snapshot.report;
    const hintParts = [];
    hintParts.push(report.input_set_complete ? '输入已完整分析' : '部分结果（曾停止或有错误）');
    hintParts.push(`缓存命中 ${report.cache_hits ?? 0} · 新分析 ${report.computed ?? 0}`);
    $('snapshot-meta-hint').textContent = hintParts.join(' · ');

    host.replaceChildren();
    let visibleFirstVersion = null;
    let focusedStillVisible = false;

    for (const [idx, group] of (report.groups || []).entries()) {
      const ranking = getGroupRanking(group);
      const topRanks = getTopRankMap(group);
      const visibleKeys = group.version_ids.filter((k) =>
        matchesFilter(snapshot.version_map[k], topRanks.has(k))
      );

      if (visibleKeys.length === 0) continue;

      const groupCard = el('section', { className: 'ws-card p-3' });
      const header = el('div', { className: 'd-flex flex-wrap justify-content-between align-items-center gap-2 mb-3' });
      const titleWrap = el('div', { className: 'd-flex flex-wrap align-items-center gap-2' },
        el('h2', { className: 'h6 mb-0' }, `第 ${idx + 1} 组 · ${group.version_ids.length} 张`),
        ranking.scale_guard_triggered
          ? el('span', { className: 'badge bg-warning-subtle text-warning border border-warning-subtle' }, '主体尺度差异较大，建议对比确认')
          : null
      );

      const topNames = Array.from(topRanks.entries())
        .map(([k, r]) => `#${r} ${report.items[k].filename}`)
        .join(' · ');
      const headerRight = el('div', { className: 'd-flex align-items-center gap-2' },
        topNames ? el('span', { className: 'small ws-muted' }, `锐度推荐：${topNames}`) : null
      );
      header.append(titleWrap, headerRight);
      groupCard.appendChild(header);

      const grid = el('div', { className: 'ws-cull-grid' });

      for (const key of visibleKeys) {
        const item = report.items[key];
        const vid = snapshot.version_map[key];
        const dec = snapshot.decisions[vid];
        const dVal = dec?.decision || 'undecided';
        const rankNum = topRanks.get(key);

        if (!visibleFirstVersion) visibleFirstVersion = vid;
        if (vid === focusedVersionId) focusedStillVisible = true;

        const card = el('article', {
          className: `ws-cull-card state-${dVal}`,
          dataset: { versionId: vid, itemKey: key },
        });

        const img = el('img', {
          loading: 'lazy',
          alt: item.filename,
          src: mediaUrl(vid, false),
        });
        img.addEventListener('error', () => {
          img.alt = '照片不可用或已修改';
        });

        const topBadgesLeft = el('div', { className: 'd-flex flex-wrap gap-1' });
        if (rankNum === 1) {
          topBadgesLeft.appendChild(el('span', { className: 'badge text-bg-warning' }, '★ #1 推荐'));
        } else if (rankNum) {
          topBadgesLeft.appendChild(el('span', { className: 'badge text-bg-info' }, `#${rankNum}`));
        }
        if (item.evidence?.status === 'review') {
          topBadgesLeft.appendChild(el('span', { className: 'badge text-bg-secondary' }, '建议人工查看'));
        }

        const scoreVal = item.evidence?.score;
        const scoreBadge =
          typeof scoreVal === 'number'
            ? el('span', { className: 'badge bg-dark bg-opacity-75 text-light' }, `锐度 ${scoreVal.toFixed(1)}`)
            : null;

        const thumbWrap = el(
          'div',
          {
            className: 'ws-cull-thumb-wrap',
            title: '点击选中焦点 · 双击打开 100% 原像素对比',
            onClick: () => setActiveFocus(vid, false),
            onDblclick: () => openCompareFor(vid, group.version_ids),
          },
          img,
          el('div', { className: 'ws-cull-badges-top' }, topBadgesLeft, scoreBadge)
        );

        const body = el('div', { className: 'ws-cull-card-body' });

        const titleRow = el(
          'div',
          { className: 'd-flex justify-content-between align-items-center gap-2' },
          el('span', { className: 'small fw-semibold text-truncate', title: item.filename }, item.filename),
          el('span', { className: 'small ws-save-state ws-muted', dataset: { versionId: vid } }, dec ? '已保存' : '未标记')
        );

        const btnGroup = el('div', { className: 'btn-group w-100 ws-decision-group', role: 'group' });
        for (const [val, label] of [['keep', 'P 保留'], ['undecided', 'U 待定'], ['reject', 'X 拒绝']]) {
          const btn = el(
            'button',
            {
              type: 'button',
              className: 'btn ws-decision-btn',
              dataset: { decision: val },
              onClick: (e) => {
                e.stopPropagation();
                setActiveFocus(vid, false);
                enqueueDecisionSave(vid, val);
              },
            },
            label
          );
          btnGroup.appendChild(btn);
        }

        const toolsRow = el('div', { className: 'd-flex justify-content-between align-items-center gap-1 flex-wrap' });
        const compareMiniBtn = el(
          'button',
          {
            type: 'button',
            className: 'btn btn-link btn-sm p-0 text-decoration-none small',
            onClick: (e) => {
              e.stopPropagation();
              openCompareFor(vid, group.version_ids);
            },
          },
          '🔍 对比原像素'
        );

        const rightTools = el('div', { className: 'd-flex align-items-center gap-2' });
        if (Array.isArray(item.boxes) && item.boxes.length > 1) {
          rightTools.appendChild(
            el(
              'button',
              {
                type: 'button',
                className: 'btn btn-outline-warning btn-sm py-0 px-2',
                style: 'font-size: 0.75rem;',
                onClick: (e) => {
                  e.stopPropagation();
                  openSubjectModal(vid, item);
                },
              },
              `改选主体 (${item.boxes.length}只)`
            )
          );
        }

        const noteToggle = el(
          'button',
          {
            type: 'button',
            className: 'btn btn-link btn-sm p-0 text-decoration-none ws-muted small',
          },
          dec?.note ? '📝 已写备注' : '📝 备注'
        );

        const noteBox = el('input', {
          type: 'text',
          className: `form-control form-control-sm mt-1 ${dec?.note ? '' : 'd-none'}`,
          placeholder: '输入备注（失焦或回车自动保存）',
          maxLength: 4000,
          value: dec?.note || '',
        });
        noteToggle.addEventListener('click', (e) => {
          e.stopPropagation();
          noteBox.classList.toggle('d-none');
          if (!noteBox.classList.contains('d-none')) noteBox.focus();
        });
        noteBox.addEventListener('blur', () => {
          const currentNote = snapshot.decisions[vid]?.note || '';
          if (noteBox.value !== currentNote) {
            noteToggle.textContent = noteBox.value ? '📝 已写备注' : '📝 备注';
            enqueueDecisionSave(vid, undefined, noteBox.value);
          }
        });
        noteBox.addEventListener('keydown', (e) => {
          if (e.key === 'Enter') {
            e.preventDefault();
            noteBox.blur();
          }
        });

        rightTools.appendChild(noteToggle);
        toolsRow.append(compareMiniBtn, rightTools);

        body.append(titleRow, btnGroup, toolsRow, noteBox);
        card.append(thumbWrap, body);
        grid.appendChild(card);

        // Apply active decision styling immediately
        applyCardVisualState(vid);
      }

      groupCard.appendChild(grid);
      host.appendChild(groupCard);
    }

    if (host.children.length === 0) {
      host.appendChild(
        el('div', { className: 'ws-card p-4 text-center ws-muted' }, '当前筛选条件下没有符合的照片，请切换上方筛选标签。')
      );
      setActiveFocus(null, false);
    } else {
      setActiveFocus(focusedStillVisible ? focusedVersionId : visibleFirstVersion, false);
    }
  }

  async function openSnapshot(sid, { silent = false } = {}) {
    if (!sid) return;
    await flushPendingSaves();
    busyOperation = true;
    updateSummaryUI();
    try {
      const next = await apiCulling(`/snapshots/${encodeURIComponent(sid)}`);
      snapshot = next;
      const hist = $('history-select');
      if (hist && [...hist.options].some((o) => o.value === sid)) {
        hist.value = sid;
      }
      renderSnapshot();
      if (!silent) {
        toast('已载入分析结果', 'info');
      }
    } catch (err) {
      toast(`加载分析结果失败：${err.message}`, 'danger');
    } finally {
      busyOperation = false;
      updateSummaryUI();
    }
  }

  // --- Folder Picker Modal ---
  function renderFolderNodes(nodes, host) {
    host.replaceChildren();
    if (!nodes || nodes.length === 0) {
      host.appendChild(el('div', { className: 'ws-muted small px-3 py-2' }, '未找到可扫描的来源目录'));
      return;
    }
    const ul = el('ul');
    for (const node of nodes) {
      const li = el('li');
      const row = el('div', { className: 'folder-row' });
      const cached = Array.isArray(folderChildrenCache[node.path]) && folderChildrenCache[node.path].length > 0;
      const arrow = el(
        'span',
        { className: 'folder-arrow', dataset: { loaded: cached ? 'true' : 'false' } },
        cached ? '▼' : '▶'
      );

      arrow.addEventListener('click', async (e) => {
        e.stopPropagation();
        if (arrow.dataset.loaded === 'true') {
          const childDiv = li.querySelector('.folder-children');
          if (childDiv) childDiv.remove();
          arrow.textContent = '▶';
          arrow.dataset.loaded = 'false';
          return;
        }
        if (arrow.dataset.loaded !== 'false') return;
        arrow.textContent = '…';
        try {
          const data = await fetchJson(`/api/pipeline/folders/${encodeURIComponent(node.path)}`);
          if (data.children && data.children.length > 0) {
            folderChildrenCache[node.path] = data.children;
            const childHost = el('div', { className: 'folder-children' });
            renderFolderNodes(data.children, childHost);
            li.appendChild(childHost);
            arrow.textContent = '▼';
            arrow.dataset.loaded = 'true';
          } else {
            arrow.textContent = '·';
            arrow.dataset.loaded = 'leaf';
          }
        } catch (err) {
          arrow.textContent = '▶';
          toast(`展开目录失败：${err.message}`, 'warning');
        }
      });

      const nameSpan = el('span', { className: 'text-truncate' }, `📁 ${node.name}`);
      row.addEventListener('click', () => {
        host.closest('.ws-folder-tree').querySelectorAll('.folder-row.selected').forEach((n) => n.classList.remove('selected'));
        row.classList.add('selected');
        selectedFolderPath = node.path;
        $('cull-folder-selected-preview').textContent = `已选：${node.path}`;
        $('confirm-folder-picker-btn').disabled = false;
      });

      row.append(arrow, nameSpan);
      li.appendChild(row);
      ul.appendChild(li);
    }
    host.appendChild(ul);
  }

  async function openFolderPicker() {
    if (!folderModalInst && root.bootstrap?.Modal) {
      folderModalInst = new root.bootstrap.Modal($('folder-picker-modal'));
    }
    selectedFolderPath = '';
    $('confirm-folder-picker-btn').disabled = true;
    $('cull-folder-selected-preview').textContent = '';
    const host = $('cull-folder-tree');
    host.replaceChildren(el('div', { className: 'ws-muted small px-3 py-2' }, '正在加载目录…'));
    folderModalInst?.show();
    try {
      const data = await fetchJson('/api/pipeline/folders');
      if (data.error) {
        host.replaceChildren(el('div', { className: 'text-danger small px-3 py-2' }, data.error));
        return;
      }
      renderFolderNodes(data.tree || [], host);
    } catch (err) {
      host.replaceChildren(el('div', { className: 'text-danger small px-3 py-2' }, `加载失败：${err.message}`));
    }
  }

  function applySelectedFolder() {
    if (!selectedFolderPath) return;
    const matched = matchSourceFolder(selectedFolderPath, sourcesCache);
    if (!matched) {
      toast('所选目录不在当前已启用的照片来源范围内', 'warning');
      return;
    }
    $('source-select').value = String(matched.sourceId);
    $('relative-input').value = matched.relative;
    folderModalInst?.hide();
  }

  // --- Compare Modal (Side-by-Side Sync + A/B Blink) ---
  function getAllSnapshotOptions() {
    if (!snapshot || !snapshot.report) return [];
    const list = [];
    for (const group of snapshot.report.groups || []) {
      for (const key of group.version_ids) {
        const vid = snapshot.version_map[key];
        const item = snapshot.report.items[key];
        list.push({ versionId: vid, key, filename: item.filename, hasBounds: Boolean(item.evidence?.bounds) });
      }
    }
    return list;
  }

  function applyZoomToImages() {
    const imgs = ['compare-img-a', 'compare-img-b', 'blink-img-a', 'blink-img-b'];
    for (const id of imgs) {
      const img = $(id);
      if (img && img.naturalWidth > 0) {
        img.style.width = `${Math.round(img.naturalWidth * compareZoom)}px`;
      }
    }
  }

  function loadCompareImages() {
    if (!snapshot) return;
    const opts = getAllSnapshotOptions();
    const byVid = new Map(opts.map((o) => [o.versionId, o]));
    const vidA = $('compare-select-a').value;
    const vidB = $('compare-select-b').value;
    const optA = byVid.get(vidA);
    const optB = byVid.get(vidB);

    const urlA = optA ? mediaUrl(vidA, optA.hasBounds) : '';
    const urlB = optB ? mediaUrl(vidB, optB.hasBounds) : '';

    $('compare-caption-a').textContent = optA ? `${optA.filename}${optA.hasBounds ? ' (主体裁切)' : ' (全图)'}` : '图 A';
    $('compare-caption-b').textContent = optB ? `${optB.filename}${optB.hasBounds ? ' (主体裁切)' : ' (全图)'}` : '图 B';

    for (const [id, src] of [['compare-img-a', urlA], ['blink-img-a', urlA], ['compare-img-b', urlB], ['blink-img-b', urlB]]) {
      const img = $(id);
      img.onload = () => applyZoomToImages();
      if (src) img.src = src;
    }
    updateBlinkDisplay();
    updateCompareDecisionButtons();
  }

  function setCompareMode(mode) {
    compareMode = mode === 'blink' ? 'blink' : 'side';
    $('compare-mode-side').classList.toggle('active', compareMode === 'side');
    $('compare-mode-side').className = `btn ${compareMode === 'side' ? 'btn-primary active' : 'btn-outline-primary'}`;
    $('compare-mode-blink').className = `btn ${compareMode === 'blink' ? 'btn-primary active' : 'btn-outline-primary'}`;
    $('compare-side-stage').classList.toggle('d-none', compareMode !== 'side');
    $('compare-blink-stage').classList.toggle('d-none', compareMode !== 'blink');
    $('blink-toggle-btn').classList.toggle('d-none', compareMode !== 'blink');
    updateBlinkDisplay();
    updateCompareDecisionButtons();
  }

  function updateBlinkDisplay() {
    $('blink-img-a').classList.toggle('d-none', blinkSide !== 'a');
    $('blink-img-b').classList.toggle('d-none', blinkSide !== 'b');
    const sel = blinkSide === 'a' ? $('compare-select-a') : $('compare-select-b');
    const name = sel?.selectedOptions?.[0]?.textContent || '';
    $('blink-status-text').textContent = `当前显示：${blinkSide.toUpperCase()} · ${name}`;
  }

  function toggleBlinkSide() {
    if (compareMode !== 'blink') {
      setCompareMode('blink');
    } else {
      blinkSide = blinkSide === 'a' ? 'b' : 'a';
      updateBlinkDisplay();
      updateCompareDecisionButtons();
    }
  }

  function getActiveCompareVersionId() {
    if (compareMode === 'blink' && blinkSide === 'b') {
      return $('compare-select-b').value;
    }
    return $('compare-select-a').value;
  }

  function updateCompareDecisionButtons() {
    if (!snapshot) return;
    const vid = getActiveCompareVersionId();
    const d = snapshot.decisions[vid]?.decision || 'undecided';
    const selOpt = (compareMode === 'blink' && blinkSide === 'b')
      ? $('compare-select-b')?.selectedOptions?.[0]?.textContent
      : $('compare-select-a')?.selectedOptions?.[0]?.textContent;
    $('compare-active-label').textContent = selOpt ? `当前标记目标：${selOpt}` : '';
    document.querySelectorAll('.compare-mark-btn').forEach((btn) => {
      const target = btn.dataset.decision;
      const isSelected = target === d;
      if (target === 'keep') {
        btn.className = `btn compare-mark-btn ${isSelected ? 'btn-success active' : 'btn-outline-success'}`;
      } else if (target === 'reject') {
        btn.className = `btn compare-mark-btn ${isSelected ? 'btn-danger active' : 'btn-outline-danger'}`;
      } else {
        btn.className = `btn compare-mark-btn ${isSelected ? 'btn-secondary active' : 'btn-outline-secondary'}`;
      }
    });
  }

  function openCompareFor(primaryVid, groupKeys = null) {
    if (!snapshot) return;
    if (!compareModalInst && root.bootstrap?.Modal) {
      compareModalInst = new root.bootstrap.Modal($('compare-modal'));
    }
    const allOpts = getAllSnapshotOptions();
    if (allOpts.length === 0) return;

    const selA = $('compare-select-a');
    const selB = $('compare-select-b');
    selA.replaceChildren(...allOpts.map((o) => el('option', { value: o.versionId }, o.filename)));
    selB.replaceChildren(...allOpts.map((o) => el('option', { value: o.versionId }, o.filename)));

    const vidA = primaryVid || focusedVersionId || allOpts[0].versionId;
    let vidB = vidA;
    if (Array.isArray(groupKeys) && groupKeys.length > 1) {
      const groupVids = groupKeys.map((k) => snapshot.version_map[k]);
      const idx = groupVids.indexOf(vidA);
      vidB = groupVids[(idx + 1) % groupVids.length];
    } else if (allOpts.length > 1) {
      const idx = allOpts.findIndex((o) => o.versionId === vidA);
      vidB = allOpts[(Math.max(0, idx) + 1) % allOpts.length].versionId;
    }

    selA.value = vidA;
    selB.value = vidB;
    blinkSide = 'a';
    setCompareMode('side');
    loadCompareImages();
    compareModalInst?.show();
  }

  function bindCompareViewport(sourceEl, targetEl) {
    if (!sourceEl || !targetEl) return;
    sourceEl.addEventListener('scroll', () => {
      if (syncingScroll) return;
      syncingScroll = true;
      const pos = calcSyncedScroll(sourceEl, targetEl);
      targetEl.scrollLeft = pos.left;
      targetEl.scrollTop = pos.top;
      requestAnimationFrame(() => {
        syncingScroll = false;
      });
    });

    let dragging = false;
    let startX = 0;
    let startY = 0;
    let origLeft = 0;
    let origTop = 0;

    sourceEl.addEventListener('mousedown', (e) => {
      dragging = true;
      startX = e.clientX;
      startY = e.clientY;
      origLeft = sourceEl.scrollLeft;
      origTop = sourceEl.scrollTop;
      sourceEl.classList.add('is-dragging');
    });

    window.addEventListener('mousemove', (e) => {
      if (!dragging) return;
      sourceEl.scrollLeft = origLeft - (e.clientX - startX);
      sourceEl.scrollTop = origTop - (e.clientY - startY);
    });

    window.addEventListener('mouseup', () => {
      if (!dragging) return;
      dragging = false;
      sourceEl.classList.remove('is-dragging');
    });
  }

  // --- Subject Modal (Multi-bird only) ---
  function openSubjectModal(versionId, item) {
    if (!snapshot) return;
    if (!subjectModalInst && root.bootstrap?.Modal) {
      subjectModalInst = new root.bootstrap.Modal($('subject-modal'));
    }
    subjectTargetVersion = versionId;
    subjectTargetFilename = item.filename;
    subjectChosenIndex = item.subject_override == null ? null : Number(item.subject_override);

    $('subject-modal-desc').textContent = `${item.filename} 检测到 ${item.boxes.length} 个候选主体（黄色为当前选中主体，蓝色为其他框）：`;

    const choiceHost = $('subject-choice-list');
    choiceHost.replaceChildren();
    const choices = [[null, '自动选择最大主体'], ...item.boxes.map((_, i) => [i, `主体 ${i + 1}`])];

    const refreshPreview = () => {
      const idxParam = subjectChosenIndex == null ? '' : `?index=${subjectChosenIndex}`;
      $('subject-preview-img').src = `/api/culling/snapshots/${encodeURIComponent(snapshot.id)}/subjects/${encodeURIComponent(versionId)}${idxParam}`;
      choiceHost.querySelectorAll('.ws-subj-btn').forEach((b) => {
        const val = b.dataset.idx === '' ? null : Number(b.dataset.idx);
        const active = val === subjectChosenIndex;
        b.className = `btn btn-sm ws-subj-btn ${active ? 'btn-warning active' : 'btn-outline-secondary'}`;
      });
    };

    for (const [val, label] of choices) {
      const btn = el(
        'button',
        {
          type: 'button',
          className: 'btn btn-sm ws-subj-btn',
          dataset: { idx: val == null ? '' : String(val) },
          onClick: () => {
            subjectChosenIndex = val;
            refreshPreview();
          },
        },
        label
      );
      choiceHost.appendChild(btn);
    }

    refreshPreview();
    subjectModalInst?.show();
  }

  async function applySubjectSelection() {
    if (!snapshot || !subjectTargetVersion) return;
    await flushPendingSaves();
    const btn = $('apply-subject-btn');
    btn.disabled = true;
    try {
      const sig = JSON.stringify([snapshot.id, subjectTargetVersion, subjectChosenIndex]);
      if (pendingSubjectRequest?.sig !== sig) {
        pendingSubjectRequest = { sig, key: crypto.randomUUID() };
      }
      const res = await apiCulling(`/snapshots/${encodeURIComponent(snapshot.id)}/subject`, {
        request_key: pendingSubjectRequest.key,
        version_id: subjectTargetVersion,
        detection_index: subjectChosenIndex,
      });
      pendingSubjectRequest = null;
      subjectModalInst?.hide();
      focusedVersionId = subjectTargetVersion;
      await refreshCullingStatus();
      await openSnapshot(res.snapshot_id, { silent: true });
      toast(`已更新 ${subjectTargetFilename} 的评分主体`, 'success');
    } catch (err) {
      toast(`主体切换失败：${err.message}`, 'danger');
    } finally {
      btn.disabled = false;
    }
  }

  // --- Quarantine Drawer ---
  function renderQuarantineOperation(op) {
    const card = el('div', { className: 'ws-source-card p-2' });
    card.appendChild(
      el('div', { className: 'small fw-semibold mb-1' }, `操作 ${op.plan.operation_id.slice(0, 8)} · ${op.created_at.slice(0, 19).replace('T', ' ')}`)
    );
    const list = el('ul', { className: 'small mb-2 ps-3' });
    for (const item of op.plan.items) {
      const st = op.states[item.version_id];
      list.appendChild(
        el(
          'li',
          null,
          `${item.original_path} → ${item.destination_path}（${QUARANTINE_STATES[st.state] || st.state}${st.error ? '：' + st.error : ''}）`
        )
      );
    }
    card.appendChild(list);
    const states = Object.values(op.states).map((s) => s.state);
    const btns = el('div', { className: 'd-flex gap-2 flex-wrap' });
    if (states.some((s) => ['pending', 'moving'].includes(s))) {
      btns.appendChild(
        el(
          'button',
          {
            type: 'button',
            className: 'btn btn-outline-warning btn-sm',
            onClick: () => executeQuarantinePlan(op.plan),
          },
          '核对并重试未完成隔离'
        )
      );
    }
    if (states.some((s) => ['quarantined', 'restoring'].includes(s))) {
      btns.appendChild(
        el(
          'button',
          {
            type: 'button',
            className: 'btn btn-outline-info btn-sm',
            onClick: () => previewRestore(op.plan.operation_id),
          },
          '预览恢复清单'
        )
      );
    }
    if (btns.children.length > 0) card.appendChild(btns);
    return card;
  }

  async function loadQuarantineHistory() {
    const host = $('quarantine-operations');
    try {
      const ops = await apiCulling('/quarantine');
      if (!Array.isArray(ops) || ops.length === 0) {
        host.replaceChildren(el('div', { className: 'small ws-muted' }, '暂无隔离操作记录。'));
        return;
      }
      host.replaceChildren(...ops.map(renderQuarantineOperation));
    } catch (err) {
      host.replaceChildren(el('div', { className: 'small text-danger' }, `加载隔离历史失败：${err.message}`));
    }
  }

  async function loadQuarantinePreview() {
    if (!snapshot) return;
    await flushPendingSaves();
    const host = $('quarantine-preview-result');
    host.replaceChildren(el('div', { className: 'ws-muted' }, '正在校验待隔离原片内容…'));
    try {
      const plan = await apiCulling(`/snapshots/${encodeURIComponent(snapshot.id)}/quarantine-preview`, {});
      pendingQuarantineOp = plan;
      host.replaceChildren();
      host.appendChild(
        el('div', { className: 'fw-semibold mb-2' }, `待隔离 ${plan.count} 张 · ${(plan.total_bytes / 1024 / 1024).toFixed(1)} MB`)
      );
      if (plan.items && plan.items.length > 0) {
        const list = el('ul', { className: 'ps-3 mb-2' });
        for (const item of plan.items) {
          list.appendChild(
            el(
              'li',
              { className: item.error ? 'text-danger' : '' },
              `${item.original_path || item.version_id} → ${item.destination_path || '无法确定'}${item.error ? '（错误：' + item.error + '）' : ''}`
            )
          );
        }
        host.appendChild(list);
      } else {
        host.appendChild(el('div', { className: 'ws-muted mb-2' }, '当前没有标记为「拒绝」且未隔离的原片。'));
      }
      const execBtn = el(
        'button',
        {
          type: 'button',
          className: 'btn btn-danger btn-sm',
          disabled: !plan.ready,
          onClick: () => executeQuarantinePlan(plan),
        },
        '确认隔离上述原片'
      );
      host.appendChild(execBtn);
    } catch (err) {
      host.replaceChildren(el('div', { className: 'text-danger' }, `预览失败：${err.message}`));
    }
  }

  async function executeQuarantinePlan(plan) {
    await flushPendingSaves();
    try {
      const op = await apiCulling(`/snapshots/${encodeURIComponent(plan.snapshot_id)}/quarantine`, {
        operation_id: plan.operation_id,
        preview_hash: plan.preview_hash,
      });
      $('quarantine-preview-result').replaceChildren(renderQuarantineOperation(op));
      await loadQuarantineHistory();
      toast('隔离操作已执行完成', 'success');
    } catch (err) {
      toast(`隔离执行失败：${err.message}`, 'danger');
    }
  }

  async function previewRestore(oid) {
    const host = $('quarantine-restore-preview');
    host.replaceChildren(el('div', { className: 'ws-muted small' }, '正在校验恢复路径与文件完整性…'));
    try {
      const plan = await apiCulling(`/quarantine/${encodeURIComponent(oid)}/restore-preview`, {});
      host.replaceChildren();
      const box = el('div', { className: 'ws-source-card p-2' });
      box.appendChild(el('div', { className: 'small fw-semibold mb-1' }, `准备恢复 ${plan.items.length} 张原片`));
      const list = el('ul', { className: 'small ps-3 mb-2' });
      for (const item of plan.items) {
        list.appendChild(
          el(
            'li',
            { className: item.error ? 'text-danger' : '' },
            `${item.quarantine_path} → ${item.original_path}${item.error ? '（错误：' + item.error + '）' : ''}`
          )
        );
      }
      box.appendChild(list);
      box.appendChild(
        el(
          'button',
          {
            type: 'button',
            className: 'btn btn-info btn-sm',
            disabled: !plan.ready,
            onClick: () => executeRestorePlan(plan),
          },
          '确认恢复到原路径'
        )
      );
      host.appendChild(box);
    } catch (err) {
      host.replaceChildren(el('div', { className: 'text-danger small' }, `恢复预览失败：${err.message}`));
    }
  }

  async function executeRestorePlan(plan) {
    try {
      const op = await apiCulling(`/quarantine/${encodeURIComponent(plan.operation_id)}/restore`, {
        preview_hash: plan.preview_hash,
      });
      $('quarantine-restore-preview').replaceChildren(renderQuarantineOperation(op));
      await loadQuarantineHistory();
      toast('原片已恢复', 'success');
    } catch (err) {
      toast(`恢复失败：${err.message}`, 'danger');
    }
  }

  function openQuarantineDrawer() {
    if (!quarantineDrawerInst && root.bootstrap?.Offcanvas) {
      quarantineDrawerInst = new root.bootstrap.Offcanvas($('quarantine-drawer'));
    }
    quarantineDrawerInst?.show();
    loadQuarantinePreview();
    loadQuarantineHistory();
  }

  // --- Culling -> Archive CTA & Pipeline Polling ---
  function renderArchiveBanner(task) {
    const banner = $('archive-status-banner');
    const badge = $('archive-status-badge');
    const text = $('archive-status-text');
    const bar = $('archive-progress-bar');

    const isRunning = Boolean(task.is_running);
    const total = task.total || 0;
    const processed = task.processed || 0;
    const pct = total > 0 ? Math.min(100, Math.round((processed / total) * 100)) : (isRunning ? 15 : 100);

    banner.classList.remove('d-none');
    bar.style.width = `${pct}%`;

    if (isRunning) {
      badge.className = 'badge bg-primary';
      badge.textContent = '识别归档中';
      text.textContent = `正在识别与归档保留片 (${processed}/${total})…`;
      bar.className = 'progress-bar progress-bar-striped progress-bar-animated bg-success';
    } else if (task.state === 'completed') {
      badge.className = 'badge bg-success';
      badge.textContent = '归档完成';
      text.textContent = `保留片识别与归档已完成（共处理 ${processed}/${total} 张），可前往图库查看结果。`;
      bar.className = 'progress-bar bg-success';
    } else if (task.state === 'failed') {
      badge.className = 'badge bg-danger';
      badge.textContent = '归档失败';
      text.textContent = task.error ? `归档任务失败：${task.error}` : '归档任务执行失败，请查看任务管理日志。';
      bar.className = 'progress-bar bg-danger';
    } else if (task.state === 'stopped') {
      badge.className = 'badge bg-warning text-dark';
      badge.textContent = '已停止';
      text.textContent = '归档任务已停止。';
      bar.className = 'progress-bar bg-warning';
    }
  }

  async function pollArchivePipeline({ hideIfIdle = false } = {}) {
    clearTimeout(archivePollTimer);
    try {
      const task = await fetchJson('/api/pipeline/status');
      if (task.is_running) {
        renderArchiveBanner(task);
        archivePollTimer = setTimeout(() => pollArchivePipeline({ hideIfIdle: false }), 1500);
        return;
      }
      if (!hideIfIdle) {
        renderArchiveBanner(task);
        if (task.state === 'completed') {
          toast('保留片已全部识别并归档！', 'success');
        } else if (task.state === 'failed') {
          toast(`归档失败：${task.error || '请检查日志'}`, 'danger');
        }
      }
    } catch (_) {
      // ignore transient error
    }
  }

  async function archiveKeptPhotos() {
    if (!snapshot) return;
    await flushPendingSaves();
    const counts = computeSummaryCounts(snapshot);
    if (counts.keep === 0) {
      toast('请先将至少一张照片标记为“保留”', 'warning');
      return;
    }
    if (!confirm(`确认将本轮选出的 ${counts.keep} 张保留片送去识别与归档？（将直接复用选片检测框并跳过模糊剔除）`)) {
      return;
    }
    const btn = $('archive-kept-btn');
    btn.disabled = true;
    try {
      const res = await apiCulling(`/snapshots/${encodeURIComponent(snapshot.id)}/archive`, {});
      toast(`已启动 ${res.count} 张保留片的识别与归档任务`, 'success');
      await pollArchivePipeline({ hideIfIdle: false });
    } catch (err) {
      toast(`启动归档失败：${err.message}`, 'danger');
    } finally {
      updateSummaryUI();
    }
  }

  // --- Navigation & Keyboard Handling ---
  function navigateCards(delta) {
    const cards = Array.from(document.querySelectorAll('.ws-cull-card'));
    if (cards.length === 0) return;
    const vids = cards.map((c) => c.dataset.versionId);
    const currentIdx = focusedVersionId ? vids.indexOf(focusedVersionId) : -1;
    let nextIdx = 0;
    if (currentIdx === -1) {
      nextIdx = delta >= 0 ? 0 : vids.length - 1;
    } else {
      nextIdx = Math.max(0, Math.min(vids.length - 1, currentIdx + delta));
    }
    setActiveFocus(vids[nextIdx], true);
  }

  function handleKeydown(event) {
    const action = resolveShortcutAction(event, {
      hasSnapshot: Boolean(snapshot),
      compareOpen: isModalOpen('compare-modal'),
      blockingModalOpen:
        isModalOpen('folder-picker-modal') ||
        isModalOpen('subject-modal') ||
        isModalOpen('quarantine-drawer'),
    });
    if (!action) return;

    event.preventDefault();
    if (action.type === 'decide' && focusedVersionId) {
      enqueueDecisionSave(focusedVersionId, action.decision);
    } else if (action.type === 'navigate') {
      navigateCards(action.delta);
    } else if (action.type === 'open_compare') {
      openCompareFor(focusedVersionId);
    } else if (action.type === 'blink') {
      toggleBlinkSide();
    } else if (action.type === 'decide_compare') {
      const vid = getActiveCompareVersionId();
      if (vid) enqueueDecisionSave(vid, action.decision);
    }
  }

  // --- Event Binding ---
  document.addEventListener('DOMContentLoaded', () => {
    $('start-btn').addEventListener('click', async () => {
      const source = Number($('source-select').value);
      const relative = $('relative-input').value.trim();
      const gap = Number($('gap-input').value) || 5;
      const span = Number($('span-input').value) || 30;
      try {
        await apiCulling('/start', { source, relative, gap, span });
        toast('选片分析任务已提交', 'success');
        autoOpenedInitial = false;
        await refreshCullingStatus();
      } catch (err) {
        toast(`启动选片失败：${err.message}`, 'danger');
      }
    });

    $('stop-btn').addEventListener('click', async () => {
      try {
        await apiCulling('/stop', {});
        toast('已请求停止选片，等待当前照片完成', 'info');
      } catch (err) {
        toast(`停止失败：${err.message}`, 'danger');
      }
    });

    $('history-select').addEventListener('change', () => {
      const sid = $('history-select').value;
      if (sid) openSnapshot(sid);
    });

    $('open-folder-picker-btn').addEventListener('click', openFolderPicker);
    $('confirm-folder-picker-btn').addEventListener('click', applySelectedFolder);

    $('filter-pills').addEventListener('click', (e) => {
      const btn = e.target.closest('button[data-filter]');
      if (!btn) return;
      activeFilter = btn.dataset.filter;
      $('filter-pills').querySelectorAll('button').forEach((b) => {
        b.classList.toggle('active', b === btn);
      });
      renderSnapshot();
    });

    $('open-compare-btn').addEventListener('click', () => openCompareFor(focusedVersionId));
    $('open-quarantine-btn').addEventListener('click', openQuarantineDrawer);
    $('archive-kept-btn').addEventListener('click', archiveKeptPhotos);

    // Compare modal controls
    $('compare-mode-side').addEventListener('click', () => setCompareMode('side'));
    $('compare-mode-blink').addEventListener('click', () => setCompareMode('blink'));
    $('blink-toggle-btn').addEventListener('click', toggleBlinkSide);
    $('compare-blink-viewport').addEventListener('click', toggleBlinkSide);
    $('compare-select-a').addEventListener('change', loadCompareImages);
    $('compare-select-b').addEventListener('change', loadCompareImages);
    document.querySelectorAll('.compare-zoom-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        compareZoom = Number(btn.dataset.zoom) || 1;
        document.querySelectorAll('.compare-zoom-btn').forEach((b) => b.classList.toggle('active', b === btn));
        applyZoomToImages();
      });
    });
    document.querySelectorAll('.compare-mark-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        const vid = getActiveCompareVersionId();
        if (vid) enqueueDecisionSave(vid, btn.dataset.decision);
      });
    });
    bindCompareViewport($('compare-viewport-a'), $('compare-viewport-b'));
    bindCompareViewport($('compare-viewport-b'), $('compare-viewport-a'));

    // Subject & Quarantine drawer controls
    $('apply-subject-btn').addEventListener('click', applySubjectSelection);
    $('refresh-quarantine-preview-btn').addEventListener('click', loadQuarantinePreview);
    $('refresh-quarantine-history-btn').addEventListener('click', loadQuarantineHistory);

    document.addEventListener('keydown', handleKeydown);
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) refreshCullingStatus();
    });

    refreshCullingStatus();
    pollArchivePipeline({ hideIfIdle: true });
  });
})(typeof window !== 'undefined' ? window : globalThis);
