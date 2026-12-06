'use strict';

(function (root) {
  function buildPhotosQueryParams(state) {
    const params = new URLSearchParams();
    const s = state || {};
    const tax = s.taxonomy || {};

    if (s.q && String(s.q).trim()) params.set('q', String(s.q).trim());
    if (s.status) params.set('status', String(s.status));
    if (s.date) params.set('date', String(s.date));
    if (s.location) params.set('location', String(s.location));
    if (tax.order_sci) params.set('order_sci', String(tax.order_sci));
    if (tax.family_sci) params.set('family_sci', String(tax.family_sci));
    if (tax.genus_sci) params.set('genus_sci', String(tax.genus_sci));
    if (tax.scientific_name) params.set('scientific_name', String(tax.scientific_name));
    if (s.sort) params.set('sort', String(s.sort));
    params.set('limit', String(Number(s.limit) || 50));
    params.set('offset', String(Math.max(0, Number(s.offset) || 0)));
    return params;
  }

  function shouldTriggerSpeciesSearch(query) {
    return String(query || '').trim().length >= 1;
  }

  function resolveLightboxShortcut(event, state) {
    if (!state || !state.lightboxOpen || state.editModalOpen) return null;
    if (event.ctrlKey || event.metaKey || event.altKey) return null;
    const tag = String(event.target?.tagName || '').toUpperCase();
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || event.target?.isContentEditable) {
      return null;
    }
    if (event.key === 'ArrowLeft') return 'prev';
    if (event.key === 'ArrowRight') return 'next';
    if (event.key === 'Escape') return 'close';
    return null;
  }

  function toggleSelectionSet(selectedSet, photoId, forceValue) {
    const next = new Set(selectedSet);
    const id = Number(photoId);
    const shouldAdd = forceValue !== undefined ? Boolean(forceValue) : !next.has(id);
    if (shouldAdd) next.add(id);
    else next.delete(id);
    return next;
  }

  function createCorrectionController({
    dialog,
    body,
    closeBtn,
    progressEl,
    submitFn,
    onSuccess,
    onError,
    getActiveElement = () => (typeof document !== 'undefined' ? document.activeElement : null),
  }) {
    let busy = false;
    function setBusy(nextBusy) {
      busy = Boolean(nextBusy);
      if (dialog?.setAttribute) dialog.setAttribute('aria-busy', String(busy));
      if (body) body.inert = busy;
      if (closeBtn) closeBtn.disabled = busy;
      if (progressEl) {
        progressEl.hidden = !busy;
        if (progressEl.style) progressEl.style.display = busy ? 'flex' : 'none';
        if (busy && typeof progressEl.focus === 'function') progressEl.focus();
      }
    }
    if (dialog && typeof dialog.addEventListener === 'function') {
      dialog.addEventListener('hide.bs.modal', (event) => {
        if (busy && event && typeof event.preventDefault === 'function') {
          event.preventDefault();
        }
      });
    }
    return {
      isBusy: () => busy,
      async run(...args) {
        if (busy) return null;
        const previousFocus = getActiveElement();
        setBusy(true);
        let succeeded = false;
        try {
          const result = await submitFn(...args);
          succeeded = true;
          setBusy(false);
          if (typeof onSuccess === 'function') await onSuccess(result);
          return result;
        } catch (err) {
          if (typeof onError === 'function') onError(err);
          return null;
        } finally {
          setBusy(false);
          if (!succeeded && previousFocus && dialog?.contains?.(previousFocus) && typeof previousFocus.focus === 'function') {
            previousFocus.focus();
          }
        }
      },
    };
  }

  const exported = {
    buildPhotosQueryParams,
    shouldTriggerSpeciesSearch,
    resolveLightboxShortcut,
    toggleSelectionSet,
    createCorrectionController,
  };

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = exported;
  }
  root.WSGalleryHelpers = exported;

  if (typeof document === 'undefined' || !root.WS) {
    return;
  }

  const { el, toast, fetchJson } = root.WS;

  const EXPAND_STATE_KEY = 'wingscribe_tree_expand_state';

  const state = {
    viewMode: 'grid', // 'grid' | 'species'
    q: '',
    status: '', // '' | 'uncertain' | 'unverified' | 'verified'
    date: '',
    location: '',
    sort: 'date_desc',
    limit: 50,
    offset: 0,
    taxonomy: null, // { type, label, order_sci, family_sci, genus_sci, scientific_name }
    photos: [],
    totalCount: 0,
    hasPrev: false,
    hasNext: false,
    speciesCards: [],
    selectedIds: new Set(),
    lightboxIndex: -1,
    lbPreferRaw: false,
    editContext: null, // { mode: 'single'|'batch', photoIds: number[], candidates: array, title: string }
    sidebarVisible: true,
  };

  let expandState = {};
  let taxonomyTreeData = [];
  let searchDebounce = null;
  let treeCollapseAll = false;
  const exifCache = new Map();

  let lightboxModalInst = null;
  let editModalInst = null;
  let correctionController = null;

  function ensureCorrectionController() {
    if (correctionController) return correctionController;
    const dialog = $('species-edit-modal');
    correctionController = createCorrectionController({
      dialog,
      body: dialog ? dialog.querySelector('.modal-body') : null,
      closeBtn: dialog ? dialog.querySelector('.btn-close') : null,
      progressEl: $('correction-progress'),
      submitFn: async ({ ctx, scientificName, chineseName }) => {
        if (ctx.mode === 'batch') {
          const res = await fetchJson('/api/photos/batch_update_label', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              photo_ids: ctx.photoIds,
              scientific_name: scientificName,
              chinese_name: chineseName,
            }),
          });
          return { mode: 'batch', res, chineseName };
        }
        const res = await fetchJson('/api/update_label', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            photo_id: ctx.photoIds[0],
            scientific_name: scientificName,
            chinese_name: chineseName,
          }),
        });
        return { mode: 'single', res, chineseName };
      },
      onSuccess: async ({ mode, res, chineseName }) => {
        if (mode === 'batch') {
          toast(
            res.failed_count > 0
              ? `已修正 ${res.updated_count} 张，${res.failed_count} 张失败`
              : `已成功批量修正 ${res.updated_count} 张为「${chineseName}」`,
            res.failed_count > 0 ? 'warning' : 'success'
          );
          state.selectedIds.clear();
        } else {
          toast(`已修正为「${chineseName}」`, 'success');
        }
        editModalInst?.hide();
        await Promise.all([refreshCurrentView(), loadTaxonomyTree()]);
        if (isModalOpen('lightbox-modal')) {
          renderLightboxCurrent();
        }
      },
      onError: (err) => {
        toast(`未能确认保存结果，请先刷新核对后再决定是否重试：${err.message}`, 'danger');
      },
    });
    return correctionController;
  }

  function $(id) {
    return document.getElementById(id);
  }

  function loadExpandState() {
    try {
      const saved = localStorage.getItem(EXPAND_STATE_KEY);
      if (saved) expandState = JSON.parse(saved) || {};
    } catch (_) {
      expandState = {};
    }
  }

  function saveExpandState() {
    try {
      localStorage.setItem(EXPAND_STATE_KEY, JSON.stringify(expandState));
    } catch (_) {
      // ignore storage quota errors
    }
  }

  function isModalOpen(id) {
    const node = $(id);
    return Boolean(node && node.classList.contains('show'));
  }

  function syncUrlState() {
    if (!window.history?.replaceState) return;
    const p = new URLSearchParams();
    if (state.q.trim()) p.set('q', state.q.trim());
    if (state.status) p.set('filter', state.status);
    if (state.date) p.set('date', state.date);
    if (state.location) p.set('location', state.location);
    if (state.sort !== 'date_desc') p.set('sort', state.sort);
    if (state.limit !== 50) p.set('limit', String(state.limit));
    if (state.offset > 0) p.set('offset', String(state.offset));
    if (state.viewMode === 'species') p.set('view', 'species');
    const qs = p.toString();
    const target = qs ? `${window.location.pathname}?${qs}` : window.location.pathname;
    window.history.replaceState(null, '', target);
  }

  function updateClearFiltersButton() {
    const hasAny = Boolean(
      state.q.trim() || state.status || state.date || state.location || state.taxonomy
    );
    $('clear-filters-btn').classList.toggle('d-none', !hasAny);

    const chip = $('active-taxonomy-chip');
    if (state.taxonomy?.label) {
      chip.textContent = `分类：${state.taxonomy.label}`;
      chip.classList.remove('d-none');
    } else {
      chip.classList.add('d-none');
    }
  }

  const STATUS_FILTER_HINTS = {
    '': '当前筛选：全部已入库照片（含 AI 识别、待确认、未检出与已人工确认）',
    no_detection: '当前筛选：YOLO 未检测到鸟类的原图（不计入图鉴与输出目录，点击打开后选定鸟种即可自动归档）',
    uncertain: '当前筛选：AI 置信度低于阈值的低置信度照片，建议优先人工复核',
    unverified: '当前筛选：尚未经过人工确认的照片（含 AI 自动识别、待确认与未检出）',
    verified: '当前筛选：已经人工确认或修正的最终归档结果',
  };

  function isNoDetectionPhoto(photo) {
    return Boolean(
      photo &&
        (photo.label_source === 'no_detection' ||
          photo.scientific_name === 'NoDetection' ||
          photo.primary_bird_cn === '未检测到鸟类')
    );
  }

  function updateStatusPills() {
    $('status-pills').querySelectorAll('button[data-status]').forEach((btn) => {
      const active = btn.dataset.status === state.status;
      btn.classList.toggle('active', active);
    });
    const hintEl = $('status-filter-hint');
    if (hintEl) {
      hintEl.textContent = STATUS_FILTER_HINTS[state.status] || STATUS_FILTER_HINTS[''];
    }
  }

  function updateBatchBar() {
    const count = state.selectedIds.size;
    const bar = $('batch-action-bar');
    if (count === 0 || state.viewMode !== 'grid') {
      bar.classList.add('d-none');
      return;
    }
    bar.classList.remove('d-none');
    $('batch-selected-count').textContent = `已选 ${count} 张`;
  }

  function syncCardSelectionStyles() {
    document.querySelectorAll('.ws-photo-card[data-photo-id]').forEach((card) => {
      const pid = Number(card.dataset.photoId);
      const checked = state.selectedIds.has(pid);
      card.classList.toggle('is-selected', checked);
      const cb = card.querySelector('.ws-photo-select');
      if (cb) cb.checked = checked;
    });
    updateBatchBar();
  }

  function updateFacetSelects(facets) {
    if (!facets) return;
    const dateSelect = $('filter-date');
    const curDate = state.date;
    dateSelect.replaceChildren(
      el('option', { value: '' }, '全部日期'),
      ...(facets.dates || []).map((d) => el('option', { value: d }, d))
    );
    dateSelect.value = (facets.dates || []).includes(curDate) ? curDate : '';

    const locSelect = $('filter-location');
    const curLoc = state.location;
    locSelect.replaceChildren(
      el('option', { value: '' }, '全部地点'),
      ...(facets.locations || []).map((l) => el('option', { value: l }, l))
    );
    locSelect.value = (facets.locations || []).includes(curLoc) ? curLoc : '';
  }

  function buildPaginationControls() {
    const group = el('div', { className: 'btn-group btn-group-sm' });
    const prevBtn = el(
      'button',
      {
        type: 'button',
        className: 'btn btn-outline-secondary',
        disabled: !state.hasPrev,
        onClick: () => {
          state.offset = Math.max(0, state.offset - state.limit);
          refreshCurrentView();
        },
      },
      '上一页'
    );
    const nextBtn = el(
      'button',
      {
        type: 'button',
        className: 'btn btn-outline-secondary',
        disabled: !state.hasNext,
        onClick: () => {
          state.offset = state.offset + state.limit;
          refreshCurrentView();
        },
      },
      '下一页'
    );

    const totalPages = Math.max(1, Math.ceil(state.totalCount / state.limit));
    const currentPage = Math.floor(state.offset / state.limit) + 1;
    const pageInfo = el(
      'button',
      { type: 'button', className: 'btn btn-outline-secondary disabled' },
      `${currentPage} / ${totalPages} 页`
    );

    group.append(prevBtn, pageInfo, nextBtn);
    return group;
  }

  function formatStatusBadge(photo) {
    if (isNoDetectionPhoto(photo)) {
      return el('span', { className: 'badge text-bg-secondary border border-warning text-warning' }, '未检出·待标注');
    }
    const isUncertain =
      photo.primary_bird_cn === '待确认鸟种' || photo.scientific_name === 'Uncertain';
    if (isUncertain) {
      return el('span', { className: 'badge text-bg-warning' }, '待确认');
    }
    if (photo.label_source === 'manual') {
      return el('span', { className: 'badge text-bg-success' }, '✓ 已人工确认');
    }
    return el('span', { className: 'badge bg-dark bg-opacity-75 text-light border border-secondary' }, 'AI 识别');
  }

  function renderPhotoGrid() {
    const grid = $('photo-gallery-container');
    const speciesHost = $('species-cards-container');
    const emptyEl = $('gallery-empty');
    const selectPageBtn = $('select-page-btn');

    speciesHost.classList.add('d-none');
    grid.classList.remove('d-none');
    selectPageBtn.classList.remove('d-none');

    const startIdx = state.totalCount > 0 ? state.offset + 1 : 0;
    const endIdx = state.offset + state.photos.length;
    $('gallery-summary').textContent = `显示第 ${startIdx}–${endIdx} 张 / 共 ${state.totalCount} 张照片`;

    $('pagination-top').replaceChildren(buildPaginationControls());
    $('pagination-bottom').replaceChildren(buildPaginationControls());

    grid.replaceChildren();
    if (state.photos.length === 0) {
      emptyEl.classList.remove('d-none');
      updateBatchBar();
      return;
    }
    emptyEl.classList.add('d-none');

    for (const [idx, photo] of state.photos.entries()) {
      const isNoDet = isNoDetectionPhoto(photo);
      const isUncertain =
        photo.primary_bird_cn === '待确认鸟种' || photo.scientific_name === 'Uncertain';
      const processedUrl = photo.web_processed_path || '';
      const rawUrl = photo.web_raw_path || '';
      let showingRaw = !processedUrl && Boolean(rawUrl);

      const card = el('article', {
        className: `ws-photo-card${isUncertain || isNoDet ? ' is-uncertain' : ''}${state.selectedIds.has(photo.id) ? ' is-selected' : ''}`,
        dataset: { photoId: String(photo.id) },
      });

      const img = el('img', {
        src: showingRaw ? rawUrl : processedUrl,
        alt: photo.primary_bird_cn || photo.filename || '鸟类照片',
        loading: 'lazy',
      });

      const checkbox = el('input', {
        type: 'checkbox',
        className: 'form-check-input ws-photo-select m-0',
        checked: state.selectedIds.has(photo.id),
        title: '勾选以批量确认或纠错',
        onClick: (e) => e.stopPropagation(),
        onChange: () => {
          state.selectedIds = toggleSelectionSet(state.selectedIds, photo.id, checkbox.checked);
          syncCardSelectionStyles();
        },
      });

      const procToggleBtn = el(
        'button',
        {
          type: 'button',
          className: `btn ${!showingRaw && processedUrl ? 'btn-primary' : 'btn-dark bg-opacity-75'}`,
          disabled: !processedUrl,
          title: !processedUrl && isNoDet ? '未检测到鸟体，暂无裁切图；选定鸟种后将归档原图' : '',
        },
        !processedUrl && isNoDet ? '无裁切' : '裁切'
      );
      const rawToggleBtn = el(
        'button',
        {
          type: 'button',
          className: `btn ${showingRaw ? 'btn-primary' : 'btn-dark bg-opacity-75'}`,
          disabled: !rawUrl,
        },
        '原图'
      );

      procToggleBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        if (!processedUrl) return;
        showingRaw = false;
        img.src = processedUrl;
        procToggleBtn.className = 'btn btn-primary';
        rawToggleBtn.className = 'btn btn-dark bg-opacity-75';
      });
      rawToggleBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        if (!rawUrl) return;
        showingRaw = true;
        img.src = rawUrl;
        rawToggleBtn.className = 'btn btn-primary';
        procToggleBtn.className = 'btn btn-dark bg-opacity-75';
      });

      const confPct = typeof photo.confidence_score === 'number'
        ? `${Math.round(photo.confidence_score * 100)}%`
        : '-';
      const confBadge = el(
        'span',
        { className: 'badge bg-dark bg-opacity-75 text-light' },
        `置信度 ${confPct}`
      );

      const thumbWrap = el(
        'div',
        {
          className: 'ws-photo-thumb-wrap',
          title: '点击打开大图与 EXIF 详情',
          onClick: () => openLightbox(idx),
        },
        img,
        el(
          'div',
          { className: 'ws-photo-overlay-top' },
          el('div', { className: 'btn-group btn-group-sm' }, procToggleBtn, rawToggleBtn),
          el('div', { className: 'bg-dark bg-opacity-75 rounded p-1 lh-1' }, checkbox)
        ),
        el(
          'div',
          { className: 'ws-photo-overlay-bottom' },
          formatStatusBadge(photo),
          confBadge
        )
      );

      const body = el('div', { className: 'ws-photo-card-body' });
      const title = el('div', { className: 'fw-semibold text-truncate', title: photo.primary_bird_cn }, photo.primary_bird_cn || '未知鸟种');
      const sci = el('div', { className: 'small fst-italic ws-muted text-truncate', title: photo.scientific_name }, photo.scientific_name || '');
      const metaLine = el(
        'div',
        { className: 'd-flex justify-content-between align-items-center small ws-muted gap-2 mt-1' },
        el('span', { className: 'text-truncate', title: photo.location_tag || '' }, `📍 ${photo.location_tag || '未知地点'}`),
        el('span', { className: 'flex-shrink-0' }, photo.captured_date || '')
      );

      const actionRow = el('div', { className: 'd-flex gap-2 mt-2 pt-2 border-top', style: 'border-color: var(--ws-border) !important;' });
      if (photo.label_source !== 'manual' && !isUncertain && !isNoDet) {
        actionRow.appendChild(
          el(
            'button',
            {
              type: 'button',
              className: 'btn btn-outline-success btn-sm flex-fill',
              onClick: () => confirmSingleOrBatch([photo.id]),
            },
            '✓ 确认 AI 正确'
          )
        );
      }
      actionRow.appendChild(
        el(
          'button',
          {
            type: 'button',
            className: 'btn btn-outline-primary btn-sm flex-fill',
            onClick: () => openSingleEditModal(photo),
          },
          isNoDet ? '✎ 选定鸟种归档' : '✎ 纠错'
        )
      );

      body.append(title, sci, metaLine, actionRow);
      card.append(thumbWrap, body);
      grid.appendChild(card);
    }

    updateBatchBar();
  }

  function renderSpeciesCards(data) {
    const grid = $('photo-gallery-container');
    const speciesHost = $('species-cards-container');
    const emptyEl = $('gallery-empty');
    const selectPageBtn = $('select-page-btn');

    grid.classList.add('d-none');
    speciesHost.classList.remove('d-none');
    selectPageBtn.classList.add('d-none');
    updateBatchBar();

    const cards = data.species || [];
    state.speciesCards = cards;
    $('gallery-summary').textContent = `鸟种图鉴（Life-List）：共记录 ${data.total_species ?? cards.length} 种，${data.total_photos ?? 0} 张有效照片`;
    $('pagination-top').replaceChildren();
    $('pagination-bottom').replaceChildren();

    speciesHost.replaceChildren();
    if (cards.length === 0) {
      emptyEl.classList.remove('d-none');
      return;
    }
    emptyEl.classList.add('d-none');

    for (const sp of cards) {
      const coverUrl = sp.cover_processed_path || sp.cover_raw_path || '';
      const card = el('article', {
        className: 'ws-photo-card',
        style: 'cursor: pointer;',
        onClick: () => {
          state.viewMode = 'grid';
          state.offset = 0;
          state.taxonomy = {
            type: 'species',
            label: sp.chinese_name,
            scientific_name: sp.scientific_name,
          };
          syncViewModeButtons();
          updateClearFiltersButton();
          refreshCurrentView();
        },
      });

      const thumb = el(
        'div',
        { className: 'ws-photo-thumb-wrap', title: `点击查看 ${sp.chinese_name} 的全部照片` },
        coverUrl ? el('img', { src: coverUrl, alt: sp.chinese_name, loading: 'lazy' }) : null,
        el(
          'div',
          { className: 'ws-photo-overlay-bottom' },
          el('span', { className: 'badge text-bg-info' }, `${sp.photo_count} 张`),
          sp.verified_count > 0
            ? el('span', { className: 'badge text-bg-success' }, `已确认 ${sp.verified_count}`)
            : null
        )
      );

      const seenText = sp.first_seen && sp.last_seen
        ? (sp.first_seen === sp.last_seen ? sp.last_seen : `${sp.first_seen} ~ ${sp.last_seen}`)
        : '未知日期';
      const locsText = (sp.locations || []).join('、') || '未知地点';

      const body = el(
        'div',
        { className: 'ws-photo-card-body' },
        el('div', { className: 'fw-semibold' }, sp.chinese_name),
        el('div', { className: 'small fst-italic ws-muted' }, sp.scientific_name),
        sp.family_cn
          ? el('div', { className: 'small ws-muted' }, `${sp.order_cn || ''} · ${sp.family_cn}`)
          : null,
        el('div', { className: 'small ws-muted text-truncate', title: locsText }, `📍 ${locsText}`),
        el('div', { className: 'small ws-muted' }, `📅 ${seenText}`)
      );

      card.append(thumb, body);
      speciesHost.appendChild(card);
    }
  }

  async function refreshCurrentView() {
    updateClearFiltersButton();
    syncUrlState();

    try {
      if (state.viewMode === 'species') {
        const spParams = new URLSearchParams();
        if (state.q.trim()) spParams.set('q', state.q.trim());
        if (state.date) spParams.set('date', state.date);
        if (state.taxonomy?.order_sci) spParams.set('order_sci', state.taxonomy.order_sci);
        if (state.taxonomy?.family_sci) spParams.set('family_sci', state.taxonomy.family_sci);
        if (state.taxonomy?.genus_sci) spParams.set('genus_sci', state.taxonomy.genus_sci);
        const data = await fetchJson(`/api/species/cards?${spParams.toString()}`);
        renderSpeciesCards(data);
        return;
      }

      const params = buildPhotosQueryParams(state);
      const data = await fetchJson(`/api/photos?${params.toString()}`);
      state.photos = Array.isArray(data.photos) ? data.photos : [];
      state.totalCount = Number(data.total_count || 0);
      state.hasPrev = Boolean(data.has_prev);
      state.hasNext = Boolean(data.has_next);
      updateFacetSelects(data.facets);
      renderPhotoGrid();
    } catch (err) {
      $('gallery-summary').textContent = `加载失败：${err.message}`;
      toast(`加载图库数据失败：${err.message}`, 'danger');
    }
  }

  // --- Taxonomy Sidebar Tree ---
  function renderTreeBranch(nodes, level, parentCtx = {}) {
    const ul = el('ul', { className: 'list-unstyled ps-0 mb-0' });
    for (const node of nodes) {
      if (!node.photo_count) continue;
      const li = el('li');
      let labelText = '';
      let nodeKey = '';
      let nextCtx = { ...parentCtx };
      let childrenData = [];

      if (level === 'order') {
        labelText = node.order_cn || node.order_sci;
        nodeKey = `order_${labelText}`;
        nextCtx = { order_sci: node.order_sci };
        childrenData = node.families || [];
      } else if (level === 'family') {
        labelText = node.family_cn || node.family_sci;
        nodeKey = `family_${labelText}`;
        nextCtx = { ...parentCtx, family_sci: node.family_sci };
        childrenData = node.genera || [];
      } else if (level === 'genus') {
        labelText = node.genus_cn || node.genus_sci;
        nodeKey = `genus_${labelText}`;
        nextCtx = { ...parentCtx, genus_sci: node.genus_sci };
        childrenData = node.species || [];
      } else {
        labelText = node.chinese_name || node.scientific_name;
        nodeKey = `species_${node.scientific_name}`;
        nextCtx = { ...parentCtx, scientific_name: node.scientific_name };
      }

      const isLeaf = level === 'species';
      const isExpanded = !isLeaf && !treeCollapseAll && Boolean(expandState[nodeKey]);
      const toggle = el('span', { className: 'ws-tree-toggle' }, isLeaf ? '·' : (isExpanded ? '▼' : '▶'));

      const row = el(
        'div',
        { className: 'ws-tree-node', dataset: { key: nodeKey } },
        toggle,
        el('span', { className: 'text-truncate' }, labelText),
        el('span', { className: 'small ws-muted ms-auto' }, `(${node.photo_count})`)
      );

      let childrenContainer = null;
      if (!isLeaf) {
        const nextLevel = level === 'order' ? 'family' : (level === 'family' ? 'genus' : 'species');
        childrenContainer = el('div', { className: `ws-tree-children${isExpanded ? ' expanded' : ''}` });
        childrenContainer.appendChild(renderTreeBranch(childrenData, nextLevel, nextCtx));
      }

      row.addEventListener('click', (e) => {
        e.stopPropagation();
        if (childrenContainer) {
          treeCollapseAll = false;
          const expandedNow = childrenContainer.classList.toggle('expanded');
          toggle.textContent = expandedNow ? '▼' : '▶';
          expandState[nodeKey] = expandedNow;
          saveExpandState();
        }
        document.querySelectorAll('.ws-tree-node.active').forEach((n) => n.classList.remove('active'));
        row.classList.add('active');
        state.taxonomy = { type: level, label: labelText, ...nextCtx };
        state.offset = 0;
        refreshCurrentView();
      });

      li.appendChild(row);
      if (childrenContainer) li.appendChild(childrenContainer);
      ul.appendChild(li);
    }
    return ul;
  }

  async function loadTaxonomyTree() {
    const host = $('taxonomy-tree');
    try {
      const data = await fetchJson('/api/taxonomy/tree?include_empty=false');
      taxonomyTreeData = Array.isArray(data) ? data : [];
      if (taxonomyTreeData.length === 0) {
        host.replaceChildren(el('div', { className: 'ws-muted py-2 text-center' }, '暂无已归档物种'));
        return;
      }
      host.replaceChildren(renderTreeBranch(taxonomyTreeData, 'order'));
    } catch (err) {
      host.replaceChildren(el('div', { className: 'text-danger py-2' }, `分类树加载失败：${err.message}`));
    }
  }

  // --- Lightbox & EXIF ---
  function renderExifPanel(data) {
    const host = $('lb-exif-body');
    if (!data || !data.available) {
      host.replaceChildren(el('div', { className: 'ws-muted' }, data?.note || '无法读取 EXIF 信息'));
      return;
    }
    const ex = data.exif || {};
    const rows = [
      ['来源文件', data.source === 'original' ? '相机原图' : '裁切图（原图不可访问）'],
      ['分辨率', data.dimensions || '-'],
      ['文件体积', data.file_size_mb ? `${data.file_size_mb} MB` : '-'],
      ['相机机身', ex.camera || '-'],
      ['镜头型号', ex.lens || '-'],
      ['焦距', ex.focal_length_35mm ? `${ex.focal_length || '-'} (等效 ${ex.focal_length_35mm})` : (ex.focal_length || '-')],
      ['光圈 / 快门 / ISO', [ex.aperture, ex.shutter_speed, ex.iso].filter(Boolean).join(' · ') || '-'],
      ['曝光补偿', ex.exposure_bias || '-'],
      ['拍摄时间', ex.taken_at || '-'],
    ];
    const grid = el('div', { className: 'ws-exif-grid' });
    for (const [k, v] of rows) {
      grid.append(
        el('span', { className: 'ws-muted' }, k),
        el('span', { className: 'text-break' }, String(v))
      );
    }
    host.replaceChildren(grid);
  }

  async function loadLightboxExif(photoId) {
    const host = $('lb-exif-body');
    if (exifCache.has(photoId)) {
      renderExifPanel(exifCache.get(photoId));
      return;
    }
    host.replaceChildren(el('div', { className: 'ws-muted' }, '正在读取拍摄参数…'));
    try {
      const data = await fetchJson(`/api/photos/${encodeURIComponent(photoId)}/exif`);
      exifCache.set(photoId, data);
      const current = state.photos[state.lightboxIndex];
      if (current && current.id === photoId) {
        renderExifPanel(data);
      }
    } catch (err) {
      host.replaceChildren(el('div', { className: 'text-danger' }, `读取 EXIF 失败：${err.message}`));
    }
  }

  function renderLightboxCurrent() {
    const photo = state.photos[state.lightboxIndex];
    if (!photo) return;
    const isNoDet = isNoDetectionPhoto(photo);
    const isUncertain =
      photo.primary_bird_cn === '待确认鸟种' || photo.scientific_name === 'Uncertain';

    $('lb-title').textContent = photo.primary_bird_cn || '未知鸟种';
    $('lb-sci').textContent = isNoDet ? 'YOLO 未检测到鸟体（原图预览）' : (photo.scientific_name || '');
    $('lb-counter').textContent = `${state.lightboxIndex + 1} / ${state.photos.length}`;

    const procBtn = $('lb-view-processed');
    const rawBtn = $('lb-view-raw');
    const hasProc = Boolean(photo.web_processed_path);
    const hasRaw = Boolean(photo.web_raw_path);
    procBtn.disabled = !hasProc;
    procBtn.textContent = (!hasProc && isNoDet) ? '无裁切图' : '裁切图';
    rawBtn.disabled = !hasRaw;

    const showRaw = (state.lbPreferRaw && hasRaw) || (!hasProc && hasRaw);
    procBtn.className = `btn ${!showRaw && hasProc ? 'btn-primary active' : 'btn-outline-primary'}`;
    rawBtn.className = `btn ${showRaw ? 'btn-primary active' : 'btn-outline-primary'}`;

    $('lb-image').src = showRaw ? (photo.web_raw_path || '') : (photo.web_processed_path || '');
    $('lb-prev-btn').disabled = state.lightboxIndex <= 0;
    $('lb-next-btn').disabled = state.lightboxIndex >= state.photos.length - 1;

    const verifyBadge = $('lb-verify-badge');
    if (isNoDet) {
      verifyBadge.className = 'badge text-bg-secondary border border-warning text-warning';
      verifyBadge.textContent = '未检测到鸟类（不计入图鉴）';
    } else if (isUncertain) {
      verifyBadge.className = 'badge text-bg-warning';
      verifyBadge.textContent = '待确认鸟种';
    } else if (photo.label_source === 'manual') {
      verifyBadge.className = 'badge text-bg-success';
      verifyBadge.textContent = '✓ 已人工确认';
    } else {
      verifyBadge.className = 'badge text-bg-info';
      verifyBadge.textContent = 'AI 自动识别（待核验）';
    }

    const confPct = isNoDet
      ? '—'
      : (typeof photo.confidence_score === 'number' ? `${Math.round(photo.confidence_score * 100)}%` : '-');
    $('lb-conf-badge').textContent = isNoDet ? '未检出' : `置信度 ${confPct}`;
    $('lb-date-loc').textContent = `📅 ${photo.captured_date || '未知日期'} · 📍 ${photo.location_tag || '未知地点'}`;
    $('lb-filename').textContent = `📁 ${photo.filename || ''}`;

    const confirmBtn = $('lb-confirm-btn');
    confirmBtn.disabled = isUncertain || isNoDet || photo.label_source === 'manual';
    confirmBtn.textContent = isNoDet
      ? '需先选定鸟种后归档'
      : (photo.label_source === 'manual' ? '✓ 已确认为最终结果' : '✓ 确认 AI 识别正确');
    $('lb-edit-btn').textContent = isNoDet ? '✎ 选定鸟种并归档' : '✎ 修正鸟种名称';

    const dlProc = $('lb-dl-processed');
    const dlRaw = $('lb-dl-raw');
    dlProc.href = photo.web_processed_path || '#';
    dlProc.classList.toggle('disabled', !hasProc);
    dlRaw.href = photo.web_raw_path || '#';
    dlRaw.classList.toggle('disabled', !hasRaw);

    const candBox = $('lb-candidates-box');
    const candHint = $('lb-candidates-hint');
    const candList = $('lb-candidates-list');
    const cands = Array.isArray(photo.candidates) ? photo.candidates : [];
    const hasCenterHint = cands.some((c) => c && c.source === 'center_crop_hint') || isNoDet;
    if (candHint) {
      if (hasCenterHint && cands.length > 0) {
        candHint.textContent = '未检测到鸟体，以下为画面中心区域 AI 参考猜测；点右上「选定鸟种并归档」可直接应用：';
        candHint.classList.remove('d-none');
      } else {
        candHint.textContent = '';
        candHint.classList.add('d-none');
      }
    }
    if (cands.length > 0) {
      candBox.classList.remove('d-none');
      candList.replaceChildren(
        ...cands.slice(0, 5).map((c) =>
          el(
            'div',
            { className: 'd-flex justify-content-between align-items-center' },
            el('span', { className: 'text-truncate' }, `${c.cn || c.sci} (${c.sci})`),
            el('span', { className: 'badge bg-secondary' }, `${((c.score || 0) * 100).toFixed(1)}%`)
          )
        )
      );
    } else {
      candBox.classList.add('d-none');
    }

    loadLightboxExif(photo.id);
  }

  function openLightbox(index) {
    if (index < 0 || index >= state.photos.length) return;
    if (!lightboxModalInst && root.bootstrap?.Modal) {
      lightboxModalInst = new root.bootstrap.Modal($('lightbox-modal'));
    }
    state.lightboxIndex = index;
    renderLightboxCurrent();
    lightboxModalInst?.show();
  }

  // --- Confirm & Species Edit ---
  async function confirmSingleOrBatch(photoIds) {
    try {
      const res = await fetchJson('/api/photos/confirm', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ photo_ids: photoIds }),
      });
      if (res.confirmed_count > 0) {
        toast(`已确认 ${res.confirmed_count} 张照片识别结果`, 'success');
      } else if (res.skipped_uncertain?.length) {
        toast('「待确认鸟种」请先修正物种名称后再确认', 'warning');
      }
      const confirmedSet = new Set(res.confirmed_ids || []);
      for (const p of state.photos) {
        if (confirmedSet.has(p.id)) {
          p.label_source = 'manual';
        }
      }
      if (photoIds.length > 1) {
        state.selectedIds.clear();
      }
      renderPhotoGrid();
      if (isModalOpen('lightbox-modal')) {
        renderLightboxCurrent();
      }
    } catch (err) {
      toast(`确认失败：${err.message}`, 'danger');
    }
  }

  function renderSpeciesResultButton(sci, cn, subtitleText = '') {
    return el(
      'button',
      {
        type: 'button',
        className: 'list-group-item list-group-item-action d-flex justify-content-between align-items-center',
        onClick: () => submitSpeciesUpdate(sci, cn),
      },
      el(
        'div',
        null,
        el('strong', null, cn),
        el('span', { className: 'small fst-italic ws-muted ms-2' }, sci)
      ),
      subtitleText ? el('span', { className: 'badge bg-primary rounded-pill' }, subtitleText) : null
    );
  }

  function openEditModal(ctx) {
    if (!editModalInst && root.bootstrap?.Modal) {
      editModalInst = new root.bootstrap.Modal($('species-edit-modal'));
    }
    ensureCorrectionController();
    state.editContext = ctx;
    $('species-modal-title').textContent = ctx.mode === 'batch'
      ? `批量修正 ${ctx.photoIds.length} 张照片的鸟种`
      : `修正鸟种：${ctx.title}`;
    $('species-modal-subtitle').textContent = ctx.mode === 'batch'
      ? '将同步更新数据库标签、重命名裁切文件（若配置模板包含物种）及 EXIF 元数据'
      : '';

    const candSection = $('ai-candidates-section');
    const candHint = $('ai-candidates-hint');
    const candHost = $('ai-candidates-list');
    if (Array.isArray(ctx.candidates) && ctx.candidates.length > 0) {
      const hasCenterHint = ctx.candidates.some((c) => c && c.source === 'center_crop_hint');
      if (candHint) {
        candHint.textContent = hasCenterHint
          ? '未检测到鸟体，以下为画面中心 60% 区域 AI 参考猜测（点击直接选定并归档完整原图）：'
          : 'AI 候选列表（点击直接应用）：';
        candHint.className = hasCenterHint ? 'small text-info mb-2' : 'small ws-muted mb-2';
      }
      candSection.classList.remove('d-none');
      candHost.replaceChildren(
        ...ctx.candidates.map((c) =>
          renderSpeciesResultButton(c.sci, c.cn || c.sci, `${((c.score || 0) * 100).toFixed(1)}%`)
        )
      );
    } else {
      candSection.classList.add('d-none');
      candHost.replaceChildren();
    }

    $('species-search-input').value = '';
    $('species-search-results').replaceChildren();
    editModalInst?.show();
    setTimeout(() => $('species-search-input').focus(), 200);
  }

  function openSingleEditModal(photo) {
    openEditModal({
      mode: 'single',
      photoIds: [photo.id],
      candidates: Array.isArray(photo.candidates) ? photo.candidates : [],
      title: `${photo.primary_bird_cn || ''} (${photo.filename || ''})`,
    });
  }

  async function submitSpeciesUpdate(scientificName, chineseName) {
    const ctx = state.editContext;
    if (!ctx || !ctx.photoIds.length) return;
    await ensureCorrectionController().run({ ctx, scientificName, chineseName });
  }

  function syncViewModeButtons() {
    const isGrid = state.viewMode === 'grid';
    $('view-mode-grid').className = `btn ${isGrid ? 'btn-primary active' : 'btn-outline-primary'}`;
    $('view-mode-species').className = `btn ${!isGrid ? 'btn-primary active' : 'btn-outline-primary'}`;
    $('status-pills').classList.toggle('d-none', !isGrid);
    const hintEl = $('status-filter-hint');
    if (hintEl) hintEl.classList.toggle('d-none', !isGrid);
  }

  function hydrateInitialState() {
    const rootEl = $('gallery-root');
    const url = new URLSearchParams(window.location.search);
    state.q = url.get('q') ?? rootEl.dataset.initialQ ?? '';
    state.status = url.get('filter') ?? rootEl.dataset.initialFilter ?? '';
    state.date = url.get('date') ?? rootEl.dataset.initialDate ?? '';
    state.location = url.get('location') ?? '';
    state.sort = url.get('sort') || 'date_desc';
    state.limit = Number(url.get('limit') || rootEl.dataset.initialLimit || 50) || 50;
    state.offset = Number(url.get('offset') || rootEl.dataset.initialOffset || 0) || 0;
    state.viewMode = url.get('view') === 'species' ? 'species' : 'grid';

    $('filter-search').value = state.q;
    $('filter-date').value = state.date;
    $('filter-sort').value = state.sort;
    $('filter-limit').value = String(state.limit);
    syncViewModeButtons();
    updateStatusPills();
  }

  document.addEventListener('DOMContentLoaded', () => {
    loadExpandState();
    hydrateInitialState();

    $('view-mode-grid').addEventListener('click', () => {
      state.viewMode = 'grid';
      syncViewModeButtons();
      refreshCurrentView();
    });
    $('view-mode-species').addEventListener('click', () => {
      state.viewMode = 'species';
      syncViewModeButtons();
      refreshCurrentView();
    });

    $('status-pills').addEventListener('click', (e) => {
      const btn = e.target.closest('button[data-status]');
      if (!btn) return;
      state.status = btn.dataset.status;
      state.offset = 0;
      updateStatusPills();
      refreshCurrentView();
    });

    $('filter-form').addEventListener('submit', (e) => {
      e.preventDefault();
      state.q = $('filter-search').value;
      state.offset = 0;
      refreshCurrentView();
    });
    $('filter-date').addEventListener('change', () => {
      state.date = $('filter-date').value;
      state.offset = 0;
      refreshCurrentView();
    });
    $('filter-location').addEventListener('change', () => {
      state.location = $('filter-location').value;
      state.offset = 0;
      refreshCurrentView();
    });
    $('filter-sort').addEventListener('change', () => {
      state.sort = $('filter-sort').value;
      state.offset = 0;
      refreshCurrentView();
    });
    $('filter-limit').addEventListener('change', () => {
      state.limit = Number($('filter-limit').value) || 50;
      state.offset = 0;
      refreshCurrentView();
    });

    $('clear-filters-btn').addEventListener('click', () => {
      state.q = '';
      state.status = '';
      state.date = '';
      state.location = '';
      state.taxonomy = null;
      state.offset = 0;
      $('filter-search').value = '';
      $('filter-date').value = '';
      $('filter-location').value = '';
      document.querySelectorAll('.ws-tree-node.active').forEach((n) => n.classList.remove('active'));
      updateStatusPills();
      refreshCurrentView();
    });

    $('toggle-sidebar-btn').addEventListener('click', () => {
      state.sidebarVisible = !state.sidebarVisible;
      $('taxonomy-sidebar-col').classList.toggle('d-none', !state.sidebarVisible);
      $('gallery-main-col').className = state.sidebarVisible ? 'col-lg-9 col-xl-10' : 'col-12';
    });

    $('expand-all-btn').addEventListener('click', () => {
      treeCollapseAll = false;
      document.querySelectorAll('#taxonomy-tree .ws-tree-children').forEach((c) => c.classList.add('expanded'));
      document.querySelectorAll('#taxonomy-tree .ws-tree-toggle').forEach((t) => {
        if (t.textContent !== '·') t.textContent = '▼';
      });
    });
    $('collapse-all-btn').addEventListener('click', () => {
      treeCollapseAll = true;
      expandState = {};
      saveExpandState();
      document.querySelectorAll('#taxonomy-tree .ws-tree-children').forEach((c) => c.classList.remove('expanded'));
      document.querySelectorAll('#taxonomy-tree .ws-tree-toggle').forEach((t) => {
        if (t.textContent !== '·') t.textContent = '▶';
      });
    });
    $('reset-tree-btn').addEventListener('click', () => {
      state.taxonomy = null;
      state.offset = 0;
      document.querySelectorAll('.ws-tree-node.active').forEach((n) => n.classList.remove('active'));
      refreshCurrentView();
    });

    // Multi-select & batch actions
    const selectAllOnPage = () => {
      for (const p of state.photos) {
        state.selectedIds.add(p.id);
      }
      syncCardSelectionStyles();
    };
    $('select-page-btn').addEventListener('click', selectAllOnPage);
    $('batch-select-page-btn').addEventListener('click', selectAllOnPage);
    $('batch-clear-btn').addEventListener('click', () => {
      state.selectedIds.clear();
      syncCardSelectionStyles();
    });
    $('batch-confirm-btn').addEventListener('click', () => {
      if (state.selectedIds.size > 0) {
        confirmSingleOrBatch(Array.from(state.selectedIds));
      }
    });
    $('batch-edit-btn').addEventListener('click', () => {
      if (state.selectedIds.size > 0) {
        openEditModal({
          mode: 'batch',
          photoIds: Array.from(state.selectedIds),
          candidates: [],
          title: '',
        });
      }
    });

    // Lightbox events
    $('lb-prev-btn').addEventListener('click', () => {
      if (state.lightboxIndex > 0) {
        state.lightboxIndex -= 1;
        renderLightboxCurrent();
      }
    });
    $('lb-next-btn').addEventListener('click', () => {
      if (state.lightboxIndex < state.photos.length - 1) {
        state.lightboxIndex += 1;
        renderLightboxCurrent();
      }
    });
    $('lb-view-processed').addEventListener('click', () => {
      state.lbPreferRaw = false;
      renderLightboxCurrent();
    });
    $('lb-view-raw').addEventListener('click', () => {
      state.lbPreferRaw = true;
      renderLightboxCurrent();
    });
    $('lb-confirm-btn').addEventListener('click', () => {
      const p = state.photos[state.lightboxIndex];
      if (p) confirmSingleOrBatch([p.id]);
    });
    $('lb-edit-btn').addEventListener('click', () => {
      const p = state.photos[state.lightboxIndex];
      if (p) openSingleEditModal(p);
    });

    // Species search (>= 1 char!)
    $('species-search-input').addEventListener('input', () => {
      const q = $('species-search-input').value;
      clearTimeout(searchDebounce);
      const resultsHost = $('species-search-results');
      if (!shouldTriggerSpeciesSearch(q)) {
        resultsHost.replaceChildren();
        return;
      }
      searchDebounce = setTimeout(async () => {
        try {
          const items = await fetchJson(`/api/search_species?q=${encodeURIComponent(q.trim())}`);
          if (!Array.isArray(items) || items.length === 0) {
            resultsHost.replaceChildren(el('div', { className: 'list-group-item ws-muted small' }, '未找到匹配鸟种'));
            return;
          }
          resultsHost.replaceChildren(
            ...items.map((sp) => renderSpeciesResultButton(sp.scientific_name, sp.chinese_name))
          );
        } catch (err) {
          resultsHost.replaceChildren(el('div', { className: 'list-group-item text-danger small' }, `搜索失败：${err.message}`));
        }
      }, 180);
    });

    document.addEventListener('keydown', (event) => {
      const action = resolveLightboxShortcut(event, {
        lightboxOpen: isModalOpen('lightbox-modal'),
        editModalOpen: isModalOpen('species-edit-modal'),
      });
      if (!action) return;
      if (action === 'prev' && state.lightboxIndex > 0) {
        event.preventDefault();
        state.lightboxIndex -= 1;
        renderLightboxCurrent();
      } else if (action === 'next' && state.lightboxIndex < state.photos.length - 1) {
        event.preventDefault();
        state.lightboxIndex += 1;
        renderLightboxCurrent();
      } else if (action === 'close') {
        lightboxModalInst?.hide();
      }
    });

    refreshCurrentView();
    loadTaxonomyTree();
  });
})(typeof window !== 'undefined' ? window : globalThis);
