'use strict';

(function () {
  const { el, icon, toast, fetchJson } = window.WS;

  const state = {
    isFirstRun: false,
    initialConfig: {},
    secretsMeta: { dongniao: { url: '', has_key: false, key_masked: '' } },
    draft: {
      sources: [],
      values: {},
      secrets: {
        dongniao: { url: '', key: '', clear_key: false },
      },
    },
    activeTab: 'basic',
    saving: false,
  };

  function getPath(obj, path, fallback = '') {
    const keys = path.split('.');
    let cur = obj;
    for (const k of keys) {
      if (cur && typeof cur === 'object' && k in cur) {
        cur = cur[k];
      } else {
        return fallback;
      }
    }
    return cur === undefined || cur === null ? fallback : cur;
  }

  function cloneSources(config) {
    const raw = getPath(config, 'paths.sources', []);
    if (!Array.isArray(raw) || raw.length === 0) {
      return [{ path: '', recursive: true, enabled: true, structure_pattern: '' }];
    }
    return raw.map((s) => ({
      path: String(s?.path || ''),
      recursive: s?.recursive !== false,
      enabled: s?.enabled !== false,
      structure_pattern: String(s?.structure_pattern || ''),
    }));
  }

  function buildInitialValues(config) {
    return {
      'paths.output.root_dir': String(getPath(config, 'paths.output.root_dir', '')),
      'paths.output.structure_template': String(
        getPath(config, 'paths.output.structure_template', '{source_structure}/{filename}_{species_cn}_{confidence}')
      ),
      'paths.output.write_back_to_source': Boolean(getPath(config, 'paths.output.write_back_to_source', false)),
      'paths.db_path': String(getPath(config, 'paths.db_path', 'data/db/wingscribe.db')),
      'paths.taxonomy_catalogue_path': String(
        getPath(config, 'paths.taxonomy_catalogue_path', 'data/references/avilist-v2026.csv')
      ),
      'paths.china_catalogue_path': String(getPath(config, 'paths.china_catalogue_path', '')),
      'paths.references_path': String(getPath(config, 'paths.references_path', 'data/references')),
      'paths.model_cache_dir': String(getPath(config, 'paths.model_cache_dir', 'data/models')),
      'paths.china_list_taxonomy_version': String(getPath(config, 'paths.china_list_taxonomy_version', '')),

      'processing.device': String(getPath(config, 'processing.device', 'auto')),
      'processing.yolo_model': String(getPath(config, 'processing.yolo_model', 'data/models/yolo26n.pt')),
      'processing.confidence_threshold': String(getPath(config, 'processing.confidence_threshold', 0.5)),
      'processing.fallback_detect_imgsz': String(getPath(config, 'processing.fallback_detect_imgsz', 1280)),
      'processing.no_detection_policy': String(getPath(config, 'processing.no_detection_policy', 'record_with_hint')),
      'processing.quality_mode': String(getPath(config, 'processing.quality_mode', 'score_only')),
      'processing.blur_threshold': String(getPath(config, 'processing.blur_threshold', 40.0)),
      'processing.target_size': String(getPath(config, 'processing.target_size', 640)),
      'processing.crop_padding': String(getPath(config, 'processing.crop_padding', 200)),

      'recognition.mode': String(getPath(config, 'recognition.mode', 'local')),
      'recognition.local.model_type': String(getPath(config, 'recognition.local.model_type', 'bioclip-2')),
      'recognition.local.inference_batch_size': String(getPath(config, 'recognition.local.inference_batch_size', 16)),
      'recognition.hf_mirror': String(getPath(config, 'recognition.hf_mirror', 'https://hf-mirror.com')),
      'recognition.region_filter': String(getPath(config, 'recognition.region_filter', 'auto')),
      'recognition.top_k': String(getPath(config, 'recognition.top_k', 5)),
      'recognition.alternatives_threshold': String(getPath(config, 'recognition.alternatives_threshold', 70)),
      'recognition.low_confidence_threshold': String(getPath(config, 'recognition.low_confidence_threshold', 60)),

      'web.host': String(getPath(config, 'web.host', '127.0.0.1')),
      'web.port': String(getPath(config, 'web.port', 8000)),
      'web.log_level': String(getPath(config, 'web.log_level', 'info')),
    };
  }

  function switchTab(tab) {
    state.activeTab = tab;
    const isBasic = tab === 'basic';
    document.getElementById('tab-basic-btn').classList.toggle('active', isBasic);
    document.getElementById('tab-advanced-btn').classList.toggle('active', !isBasic);
    document.getElementById('basic-panel').classList.toggle('d-none', !isBasic);
    document.getElementById('advanced-panel').classList.toggle('d-none', isBasic);
  }

  async function validatePath(path, type, badgeEl, fieldKey = '') {
    const trimmed = (path || '').trim();
    if (!trimmed) {
      badgeEl.textContent = '';
      badgeEl.className = 'small mt-1';
      return;
    }
    badgeEl.textContent = '正在校验路径…';
    badgeEl.className = 'small mt-1 ws-muted';
    try {
      const data = await fetchJson(`/api/config/validate?path=${encodeURIComponent(trimmed)}&path_type=${encodeURIComponent(type)}`);
      if (data.error) {
        badgeEl.textContent = `校验失败：${data.error}`;
        badgeEl.className = 'small mt-1 text-danger';
        return;
      }
      if (!data.exists) {
        if (type === 'file' && fieldKey === 'paths.db_path') {
          badgeEl.textContent = '将在使用数据库时创建文件，请确保所在本机目录可写';
          badgeEl.className = 'small mt-1 ws-muted';
        } else {
          badgeEl.textContent = type === 'directory' ? '路径不存在（若为输出目录或可自动创建，请确认盘符可访问）' : '文件不存在';
          badgeEl.className = 'small mt-1 text-warning';
        }
        return;
      }
      if (type === 'directory' && !data.is_directory) {
        badgeEl.textContent = '目标不是文件夹';
        badgeEl.className = 'small mt-1 text-danger';
        return;
      }
      if (type === 'file' && !data.is_file) {
        badgeEl.textContent = '目标不是文件';
        badgeEl.className = 'small mt-1 text-danger';
        return;
      }
      badgeEl.textContent = data.can_write ? '✓ 路径可用（可读写）' : '✓ 路径可读（只读权限）';
      badgeEl.className = 'small mt-1 text-success';
    } catch (err) {
      badgeEl.textContent = `无法检测路径：${err.message}`;
      badgeEl.className = 'small mt-1 text-danger';
    }
  }

  let browseInFlight = false;
  let webPickerState = {
    kind: 'folder',
    save: false,
    fileTypes: '',
    currentPath: '',
    selectedPath: '',
    parentPath: null,
    onSelected: null,
    modal: null,
  };

  function ensureWebPickerWired() {
    if (webPickerState.modal) return webPickerState.modal;
    const modalEl = document.getElementById('path-browser-modal');
    if (!modalEl || !window.bootstrap || !window.bootstrap.Modal) return null;

    const modal = new window.bootstrap.Modal(modalEl);
    const upBtn = document.getElementById('path-browser-up');
    const goBtn = document.getElementById('path-browser-go');
    const pathInput = document.getElementById('path-browser-input');
    const confirmBtn = document.getElementById('path-browser-confirm');

    upBtn.addEventListener('click', () => {
      if (webPickerState.parentPath !== null) {
        loadWebPickerDir(webPickerState.parentPath);
      }
    });
    goBtn.addEventListener('click', () => {
      loadWebPickerDir(pathInput.value.trim());
    });
    pathInput.addEventListener('input', () => {
      if (webPickerState.kind === 'file' && webPickerState.save) {
        const typed = pathInput.value.trim();
        confirmBtn.disabled = !typed || typed === webPickerState.currentPath;
      }
    });
    pathInput.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        loadWebPickerDir(pathInput.value.trim());
      }
    });
    confirmBtn.addEventListener('click', () => {
      const typed = pathInput.value.trim();
      const picked = webPickerState.kind === 'folder'
        ? (typed || webPickerState.currentPath)
        : (webPickerState.selectedPath || (webPickerState.save && typed !== webPickerState.currentPath ? typed : ''));
      if (!picked) return;
      modal.hide();
      if (typeof webPickerState.onSelected === 'function') {
        webPickerState.onSelected(picked);
      }
    });

    webPickerState.modal = modal;
    return modal;
  }

  async function loadWebPickerDir(targetPath) {
    const rootsHost = document.getElementById('path-browser-roots');
    const listHost = document.getElementById('path-browser-list');
    const statusEl = document.getElementById('path-browser-status');
    const upBtn = document.getElementById('path-browser-up');
    const pathInput = document.getElementById('path-browser-input');
    const confirmBtn = document.getElementById('path-browser-confirm');

    statusEl.textContent = '正在读取目录…';
    listHost.replaceChildren();
    webPickerState.selectedPath = '';
    if (webPickerState.kind === 'file') {
      confirmBtn.disabled = true;
    }

    try {
      const params = new URLSearchParams({
        path: targetPath || '',
        kind: webPickerState.kind,
        file_types: webPickerState.fileTypes || '',
      });
      const data = await fetchJson(`/api/config/fs_list?${params.toString()}`);

      webPickerState.currentPath = data.current_path || '';
      webPickerState.parentPath = data.parent_path ?? null;
      pathInput.value = webPickerState.currentPath;
      upBtn.disabled = webPickerState.parentPath === null;

      if (webPickerState.kind === 'folder') {
        confirmBtn.disabled = !webPickerState.currentPath;
        confirmBtn.textContent = '选择此目录';
      } else {
        confirmBtn.disabled = true;
        confirmBtn.textContent = '选择此文件';
      }

      rootsHost.replaceChildren();
      for (const root of data.roots || []) {
        rootsHost.appendChild(
          el(
            'button',
            {
              type: 'button',
              className: 'btn btn-sm btn-outline-secondary',
              onClick: () => loadWebPickerDir(root.path),
            },
            root.label
          )
        );
      }

      if (data.error) {
        statusEl.textContent = `无法读取目录：${data.error}`;
      } else if (webPickerState.currentPath) {
        statusEl.textContent = webPickerState.kind === 'folder'
          ? `当前目录：${webPickerState.currentPath}（点击目录进入，确认后选择当前目录）`
          : `当前目录：${webPickerState.currentPath}（点击选择文件，双击直接确认）`;
      } else {
        statusEl.textContent = '请选择盘符或常用目录';
      }

      const entries = data.entries || [];
      if (!entries.length) {
        listHost.appendChild(el('div', { className: 'list-group-item small ws-muted' }, '此目录下没有可显示的项目'));
        return;
      }

      for (const entry of entries) {
        const itemBtn = el(
          'button',
          {
            type: 'button',
            className: 'list-group-item list-group-item-action d-flex align-items-center justify-content-between py-2',
            onClick: () => {
              if (entry.is_dir) {
                loadWebPickerDir(entry.path);
              } else {
                for (const sibling of listHost.querySelectorAll('.active')) {
                  sibling.classList.remove('active');
                }
                itemBtn.classList.add('active');
                webPickerState.selectedPath = entry.path;
                confirmBtn.disabled = false;
              }
            },
            onDblclick: () => {
              if (!entry.is_dir && webPickerState.kind === 'file') {
                webPickerState.selectedPath = entry.path;
                confirmBtn.click();
              }
            },
          },
          el(
            'span',
            { className: 'd-flex align-items-center gap-2 text-truncate' },
            icon(entry.is_dir ? 'folder' : 'file'),
            el('span', { className: 'text-truncate' }, entry.name)
          ),
          el('span', { className: 'small ws-muted' }, entry.is_dir ? '进入' : '文件')
        );
        listHost.appendChild(itemBtn);
      }
    } catch (err) {
      statusEl.textContent = `读取目录失败：${err.message}`;
    }
  }

  function openWebPathBrowser(kind, currentVal, onSelected, fileTypes = '', options = {}) {
    const modal = ensureWebPickerWired();
    if (!modal) {
      toast('当前页面未能初始化目录浏览器，请直接在输入框粘贴路径。', 'warning');
      return;
    }
    webPickerState.kind = kind === 'file' ? 'file' : 'folder';
    webPickerState.save = Boolean(options.save);
    webPickerState.fileTypes = fileTypes || '';
    webPickerState.onSelected = onSelected;
    document.getElementById('path-browser-title').textContent =
      options.title || (webPickerState.kind === 'folder' ? '选择文件夹（网页目录浏览器）' : '选择文件（网页文件浏览器）');
    modal.show();
    loadWebPickerDir(currentVal || '');
  }

  async function browsePath(kind, currentVal, onSelected, fileTypes = 'csv|db|pt', options = {}) {
    if (browseInFlight) {
      toast('正在等待上一次路径选择，请稍候…', 'info');
      return;
    }
    browseInFlight = true;
    try {
      const endpoint = kind === 'folder' ? '/api/config/browse_folder' : '/api/config/browse_file';
      const params = new URLSearchParams({
        title: options.title || (kind === 'folder' ? '选择文件夹' : '选择文件'),
        initial_path: currentVal || '',
      });
      if (kind === 'file') {
        params.set('file_types', fileTypes);
        if (options.save) params.set('save', 'true');
      }
      const data = await fetchJson(`${endpoint}?${params.toString()}`, { method: 'POST' });
      if (data.fallback === 'web' || data.error) {
        if (data.error) {
          toast(data.error, 'info');
        }
        openWebPathBrowser(kind, currentVal, onSelected, kind === 'file' ? fileTypes : '', options);
        return;
      }
      if (data.path) {
        onSelected(data.path);
      }
    } catch (_) {
      openWebPathBrowser(kind, currentVal, onSelected, kind === 'file' ? fileTypes : '', options);
    } finally {
      browseInFlight = false;
    }
  }

  function renderSources() {
    const host = document.getElementById('sources-list');
    host.replaceChildren();

    state.draft.sources.forEach((src, index) => {
      const statusBadge = el('div', { className: 'small mt-1' });
      const pathInput = el('input', {
        type: 'text',
        className: 'form-control form-control-sm',
        placeholder: '输入绝对路径，例如 D:/Photos/Birds/2026',
        value: src.path,
      });

      let timer = null;
      pathInput.addEventListener('input', () => {
        src.path = pathInput.value;
        clearTimeout(timer);
        timer = setTimeout(() => validatePath(src.path, 'directory', statusBadge), 350);
      });

      const browseBtn = el(
        'button',
        {
          type: 'button',
          className: 'btn btn-sm btn-outline-secondary',
          onClick: () =>
            browsePath('folder', src.path, (picked) => {
              src.path = picked;
              pathInput.value = picked;
              validatePath(picked, 'directory', statusBadge);
            }),
        },
        icon('folder'),
        ' 浏览'
      );

      const removeBtn = el(
        'button',
        {
          type: 'button',
          className: 'btn btn-sm btn-outline-danger',
          disabled: state.draft.sources.length <= 1,
          title: state.draft.sources.length <= 1 ? '至少保留一个照片源' : '移除此照片源',
          onClick: () => {
            if (state.draft.sources.length <= 1) return;
            state.draft.sources.splice(index, 1);
            renderSources();
          },
        },
        icon('trash')
      );

      const enabledBox = el('input', {
        type: 'checkbox',
        className: 'form-check-input',
        checked: src.enabled,
        onChange: () => {
          src.enabled = enabledBox.checked;
        },
      });
      const recursiveBox = el('input', {
        type: 'checkbox',
        className: 'form-check-input',
        checked: src.recursive,
        onChange: () => {
          src.recursive = recursiveBox.checked;
        },
      });
      const patternInput = el('input', {
        type: 'text',
        className: 'form-control form-control-sm',
        placeholder: '可选：自定义目录命名正则，如 (?P<date>\\d{8})_(?P<location>.+)',
        value: src.structure_pattern || '',
        onInput: () => {
          src.structure_pattern = patternInput.value;
        },
      });

      const card = el(
        'div',
        { className: 'ws-source-card' },
        el(
          'div',
          { className: 'd-flex justify-content-between align-items-center mb-2' },
          el('span', { className: 'small fw-semibold' }, `照片源 #${index + 1}`),
          removeBtn
        ),
        el('div', { className: 'input-group input-group-sm' }, pathInput, browseBtn),
        statusBadge,
        el(
          'div',
          { className: 'row g-2 align-items-center mt-2' },
          el(
            'div',
            { className: 'col-auto' },
            el('label', { className: 'form-check form-check-inline small m-0' }, enabledBox, el('span', { className: 'form-check-label' }, '启用'))
          ),
          el(
            'div',
            { className: 'col-auto' },
            el('label', { className: 'form-check form-check-inline small m-0' }, recursiveBox, el('span', { className: 'form-check-label' }, '递归子目录'))
          ),
          el('div', { className: 'col' }, patternInput)
        )
      );

      host.appendChild(card);
      if (src.path) {
        validatePath(src.path, 'directory', statusBadge);
      }
    });
  }

  function renderField(spec) {
    const col = el('div', { className: spec.fullWidth ? 'col-12' : 'col-md-6' });
    const id = `cfg-${spec.fullKey.replace(/[^a-zA-Z0-9]/g, '_')}`;
    const label = el('label', { className: 'form-label small fw-semibold', for: id }, spec.label);
    if (spec.required) {
      label.appendChild(el('span', { className: 'text-danger ms-1' }, '*'));
    }

    const currentVal = state.draft.values[spec.fullKey];

    if (spec.kind === 'bool') {
      const box = el('input', {
        id,
        type: 'checkbox',
        className: 'form-check-input',
        checked: Boolean(currentVal),
        onChange: () => {
          state.draft.values[spec.fullKey] = box.checked;
        },
      });
      const wrap = el(
        'div',
        { className: 'form-check form-switch mt-1' },
        box,
        el('label', { className: 'form-check-label small', for: id }, spec.switchText || '启用')
      );
      col.appendChild(label);
      col.appendChild(wrap);
      if (spec.help) {
        col.appendChild(el('div', { className: 'small ws-muted mt-1' }, spec.help));
      }
      return col;
    }

    if (spec.kind === 'select') {
      const select = el('select', {
        id,
        className: 'form-select form-select-sm',
        onChange: () => {
          state.draft.values[spec.fullKey] = select.value;
          if (spec.onChange) spec.onChange(select.value);
        },
      });
      for (const opt of spec.options) {
        const optionEl = el('option', { value: opt.value }, opt.label);
        if (String(currentVal) === String(opt.value)) {
          optionEl.selected = true;
        }
        select.appendChild(optionEl);
      }
      col.appendChild(label);
      col.appendChild(select);
      if (spec.help) {
        col.appendChild(el('div', { className: 'small ws-muted mt-1' }, spec.help));
      }
      return col;
    }

    const input = el('input', {
      id,
      type: spec.kind === 'number' ? 'number' : 'text',
      className: 'form-control form-control-sm',
      value: currentVal ?? '',
      step: spec.step || (spec.valueType === 'float' ? '0.05' : '1'),
      placeholder: spec.placeholder || '',
    });

    const statusBadge = spec.browse ? el('div', { className: 'small mt-1' }) : null;
    let timer = null;
    input.addEventListener('input', () => {
      state.draft.values[spec.fullKey] = input.value;
      if (statusBadge && spec.browse) {
        clearTimeout(timer);
        timer = setTimeout(() => validatePath(input.value, spec.browse, statusBadge, spec.fullKey), 350);
      }
    });

    col.appendChild(label);
    if (spec.browse) {
      const btn = el(
        'button',
        {
          type: 'button',
          className: 'btn btn-sm btn-outline-secondary',
          onClick: () =>
            browsePath(
              spec.browse === 'directory' ? 'folder' : 'file',
              input.value,
              (picked) => {
                input.value = picked;
                state.draft.values[spec.fullKey] = picked;
                validatePath(picked, spec.browse, statusBadge, spec.fullKey);
              },
              spec.fileTypes || 'csv|db|pt',
              { save: Boolean(spec.save), title: spec.browseTitle }
            ),
        },
        icon(spec.browse === 'directory' ? 'folder' : 'file'),
        ' 浏览'
      );
      col.appendChild(el('div', { className: 'input-group input-group-sm' }, input, btn));
      col.appendChild(statusBadge);
      if (input.value) {
        validatePath(input.value, spec.browse, statusBadge, spec.fullKey);
      }
    } else {
      col.appendChild(input);
    }

    if (spec.help) {
      col.appendChild(el('div', { className: 'small ws-muted mt-1' }, spec.help));
    }
    return col;
  }

  function updateRecognitionVisibility() {
    const mode = state.draft.values['recognition.mode'] || 'local';
    const dnPanel = document.getElementById('dongniao-secrets-panel');
    dnPanel.classList.toggle('d-none', mode !== 'dongniao');
  }

  function renderFieldsGroup(containerId, specs) {
    const host = document.getElementById(containerId);
    host.replaceChildren();
    for (const spec of specs) {
      host.appendChild(renderField(spec));
    }
  }

  function renderAllForms() {
    renderSources();

    renderFieldsGroup('basic-output-fields', [
      {
        fullKey: 'paths.output.root_dir',
        label: '输出目录',
        required: true,
        browse: 'directory',
        fullWidth: true,
        help: '保存检测裁切图与元数据归档的根目录（必填，绝对路径）',
      },
      {
        fullKey: 'paths.output.structure_template',
        label: '输出路径模板',
        help: '支持变量：{source_structure}、{year}、{month}、{day}、{date}、{location}、{species_cn}、{species_sci}、{confidence}、{filename}',
      },
      {
        fullKey: 'paths.output.write_back_to_source',
        label: '回写原图元数据',
        kind: 'bool',
        switchText: '允许写回原始照片 EXIF/IPTC（慎用）',
        help: '同时约束自动流水线与图库人工校对；默认关闭以保护原片哈希与连拍缓存。',
      },
      {
        fullKey: 'paths.db_path',
        label: 'SQLite 数据库路径（改后需重启）',
        required: true,
        browse: 'file',
        save: true,
        browseTitle: '选择或新建数据库文件',
        fileTypes: 'db|sqlite',
        fullWidth: true,
        help: '本机 SQLite 数据库；新安装默认保存在用户数据目录，卸载后保留。可选择已有文件或新建文件（照片可在 NAS 上）。',
      },
    ]);

    renderFieldsGroup('basic-recognition-fields', [
      {
        fullKey: 'recognition.mode',
        label: '识别模式',
        kind: 'select',
        options: [
          { value: 'local', label: 'local（本地 BioCLIP 推理）' },
          { value: 'dongniao', label: 'dongniao（懂鸟云端 API）' },
        ],
        onChange: updateRecognitionVisibility,
      },
      {
        fullKey: 'recognition.local.model_type',
        label: '本地识别模型',
        kind: 'select',
        options: [
          { value: 'bioclip-2', label: 'BioCLIP 2（推荐，均衡高精度）' },
          { value: 'bioclip-2.5-vith14', label: 'BioCLIP 2.5 ViT-H/14（实验，约 4GB 权重）' },
          { value: 'bioclip', label: 'BioCLIP v1（轻量兼容）' },
        ],
      },
      {
        fullKey: 'recognition.hf_mirror',
        label: 'HuggingFace 镜像地址',
        fullWidth: true,
        help: '国内网络推荐 https://hf-mirror.com，留空则直连 huggingface.co',
      },
    ]);

    renderFieldsGroup('advanced-processing-fields', [
      {
        fullKey: 'processing.device',
        label: '推理硬件设备',
        kind: 'select',
        options: [
          { value: 'auto', label: 'auto（自动检测 CUDA / MPS）' },
          { value: 'cuda', label: 'cuda（NVIDIA GPU）' },
          { value: 'mps', label: 'mps（Apple Silicon GPU）' },
          { value: 'cpu', label: 'cpu（仅 CPU）' },
        ],
      },
      {
        fullKey: 'processing.yolo_model',
        label: 'YOLO 检测模型路径',
        browse: 'file',
        fileTypes: 'pt',
      },
      {
        fullKey: 'processing.confidence_threshold',
        label: 'YOLO 检测置信度阈值 (0-1)',
        kind: 'number',
        valueType: 'float',
      },
      {
        fullKey: 'processing.fallback_detect_imgsz',
        label: '漏检高分辨率复检尺寸（像素）',
        kind: 'number',
        valueType: 'int',
        help: '首次常规尺寸未检测到鸟类时自动以此分辨率重试一次（默认 1280，填 0 关闭）。',
      },
      {
        fullKey: 'processing.no_detection_policy',
        label: 'YOLO 未检出鸟类处理方式',
        kind: 'select',
        options: [
          { value: 'record_with_hint', label: 'record_with_hint（推荐：原图入库 + 中心区域参考候选，不污染图鉴）' },
          { value: 'record_only', label: 'record_only（仅原图入库待标注，跳过识别）' },
          { value: 'skip', label: 'skip（旧行为：直接跳过不入库）' },
        ],
      },
      {
        fullKey: 'processing.quality_mode',
        label: '质量处理模式',
        kind: 'select',
        options: [
          { value: 'score_only', label: 'score_only（推荐：全部入库，仅记录质量分供排序筛选）' },
          { value: 'legacy_reject', label: 'legacy_reject（旧行为：低于模糊阈值则跳过）' },
          { value: 'disabled', label: 'disabled（关闭质量计算）' },
        ],
      },
      {
        fullKey: 'processing.blur_threshold',
        label: '模糊过滤阈值（拉普拉斯方差）',
        kind: 'number',
        valueType: 'float',
      },
      {
        fullKey: 'processing.target_size',
        label: '裁切图目标尺寸（像素）',
        kind: 'number',
        valueType: 'int',
      },
      {
        fullKey: 'processing.crop_padding',
        label: '检测框扩展边距（像素）',
        kind: 'number',
        valueType: 'int',
      },
    ]);

    renderFieldsGroup('advanced-recognition-fields', [
      {
        fullKey: 'recognition.local.inference_batch_size',
        label: '本地推理批大小',
        kind: 'number',
        valueType: 'int',
        help: '单次前向推理的图片裁切数量（默认 16），显存或内存不足时可调小。',
      },
      {
        fullKey: 'recognition.region_filter',
        label: '地域物种过滤',
        kind: 'select',
        options: [
          { value: 'auto', label: 'auto（命中国外词典用全球，其余含未知用中国）' },
          { value: 'china', label: 'china（固定使用 Avibase 中国 1,539 种）' },
          { value: 'global', label: 'global（AviList v2026 全球 11,172 种）' },
          { value: 'null', label: 'null（同全球名录，不限制）' },
        ],
        help: '中国候选基于 Avibase 中国并集（1,539 种）且与 AviList v2026 绑定；仅支持 local 模式。',
      },
      {
        fullKey: 'paths.china_list_taxonomy_version',
        label: '旧版中国名单兼容字段',
        help: '历史兼容字段，当前中国范围以内置 china-avilist-v2026 或自定义 china_catalogue_path 为准。',
      },
      {
        fullKey: 'recognition.top_k',
        label: '保存候选物种数 (Top-K)',
        kind: 'number',
        valueType: 'int',
      },
      {
        fullKey: 'recognition.alternatives_threshold',
        label: '高置信度隐藏备选阈值 (%)',
        kind: 'number',
        valueType: 'int',
      },
      {
        fullKey: 'recognition.low_confidence_threshold',
        label: '低置信度待确认阈值 (%)',
        kind: 'number',
        valueType: 'int',
      },
    ]);

    renderFieldsGroup('advanced-system-fields', [
      {
        fullKey: 'web.host',
        label: 'Web 监听地址（改后需重启）',
        help: '127.0.0.1 仅允许本机访问（推荐）；0.0.0.0 允许局域网访问。',
      },
      {
        fullKey: 'web.port',
        label: 'Web 服务端口（改后需重启）',
        kind: 'number',
        valueType: 'int',
      },
      {
        fullKey: 'web.log_level',
        label: '日志级别',
        kind: 'select',
        options: [
          { value: 'info', label: 'info（常规摘要）' },
          { value: 'debug', label: 'debug（逐图详细日志）' },
        ],
      },
      {
        fullKey: 'paths.taxonomy_catalogue_path',
        label: 'AviList 物种名录 CSV',
        browse: 'file',
        fileTypes: 'csv',
        help: '留空使用内置 AviList v2026 CSV；自定义文件需附带同名 JSON 校验文件。',
      },
      {
        fullKey: 'paths.china_catalogue_path',
        label: '中国候选名录 CSV',
        browse: 'file',
        fileTypes: 'csv',
        help: '留空使用内置 Avibase 中国并集（1,539 种）；自定义 CSV 需附同名 JSON。',
      },
      {
        fullKey: 'paths.references_path',
        label: '参考数据目录',
        browse: 'directory',
      },
      {
        fullKey: 'paths.model_cache_dir',
        label: '模型缓存目录',
        browse: 'directory',
      },
    ]);

    const dnUrlEl = document.getElementById('dn-url');
    const dnKeyEl = document.getElementById('dn-key');
    const dnClearEl = document.getElementById('dn-clear-key');
    const dnStatusEl = document.getElementById('dn-key-status');

    dnUrlEl.value = state.draft.secrets.dongniao.url;
    dnKeyEl.value = state.draft.secrets.dongniao.key;
    dnClearEl.checked = state.draft.secrets.dongniao.clear_key;
    dnStatusEl.textContent = state.secretsMeta.dongniao.has_key
      ? `已保存密钥：${state.secretsMeta.dongniao.key_masked}（留空则保留）`
      : '尚未配置懂鸟密钥';

    updateRecognitionVisibility();
  }

  function buildSavePayload() {
    const typeMap = {
      'paths.output.write_back_to_source': 'bool',
      'processing.confidence_threshold': 'float',
      'processing.fallback_detect_imgsz': 'int',
      'processing.blur_threshold': 'float',
      'processing.target_size': 'int',
      'processing.crop_padding': 'int',
      'recognition.local.inference_batch_size': 'int',
      'recognition.top_k': 'int',
      'recognition.alternatives_threshold': 'int',
      'recognition.low_confidence_threshold': 'int',
      'web.port': 'int',
    };

    const configs = [];
    for (const [fullKey, val] of Object.entries(state.draft.values)) {
      const dotIdx = fullKey.indexOf('.');
      const section = fullKey.slice(0, dotIdx);
      const key = fullKey.slice(dotIdx + 1);
      const itemType = typeMap[fullKey] || 'string';
      configs.push({
        section,
        key,
        value: itemType === 'bool' ? (val ? 'true' : 'false') : String(val ?? ''),
        type: itemType,
      });
    }

    const sources = state.draft.sources.map((s) => ({
      path: String(s.path || '').trim(),
      enabled: Boolean(s.enabled),
      recursive: Boolean(s.recursive),
      structure_pattern: String(s.structure_pattern || '').trim(),
    }));

    const secrets = {
      dongniao: {
        url: String(state.draft.secrets.dongniao.url || '').trim(),
        key: String(state.draft.secrets.dongniao.key || '').trim(),
        clear_key: Boolean(state.draft.secrets.dongniao.clear_key),
      },
    };

    return { configs, sources, secrets, restart: false };
  }

  async function loadConfig() {
    try {
      const data = await fetchJson('/api/config');
      state.isFirstRun = Boolean(data.is_first_run);
      state.initialConfig = data.config || {};
      state.secretsMeta = data.secrets_meta || { dongniao: { url: '', has_key: false, key_masked: '' } };

      const errBanner = document.getElementById('config-error-banner');
      if (data.error) {
        errBanner.textContent = data.error;
        errBanner.classList.remove('d-none');
      } else {
        errBanner.classList.add('d-none');
      }

      state.draft.sources = cloneSources(state.initialConfig);
      state.draft.values = buildInitialValues(state.initialConfig);
      state.draft.secrets = {
        dongniao: {
          url: state.secretsMeta.dongniao.url || String(getPath(state.initialConfig, 'recognition.dongniao.url', '')),
          key: '',
          clear_key: false,
        },
      };

      renderAllForms();
    } catch (err) {
      toast(`加载配置失败：${err.message}`, 'danger');
    }
  }

  async function saveSettings() {
    if (state.saving) return;
    const activeSources = state.draft.sources.filter((s) => s.enabled && s.path.trim());
    if (activeSources.length === 0) {
      toast('请至少填写一个已启用的照片源绝对路径', 'warning');
      switchTab('basic');
      return;
    }
    if (!String(state.draft.values['paths.output.root_dir'] || '').trim()) {
      toast('请填写输出归档目录的绝对路径', 'warning');
      switchTab('basic');
      return;
    }

    const saveBtn = document.getElementById('save-btn');
    state.saving = true;
    saveBtn.disabled = true;
    saveBtn.textContent = '保存中…';

    try {
      const payload = buildSavePayload();
      const result = await fetchJson('/api/config/save', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });

      if (result.status !== 'saved') {
        toast(result.error || '保存失败', 'danger');
        return;
      }

      if (result.restart_required) {
        document.getElementById('restart-banner').classList.remove('d-none');
        toast('配置已保存，请点击上方“立即重启服务”使端口或数据库改动生效', 'warning');
      } else {
        document.getElementById('restart-banner').classList.add('d-none');
        toast('配置已保存并即时生效', 'success');
        document.getElementById('first-run-banner').classList.add('d-none');
        document.getElementById('back-gallery-link').classList.remove('d-none');
        document.getElementById('go-culling-link').classList.remove('d-none');
        const navLinks = document.getElementById('ws-nav-links');
        if (navLinks) navLinks.classList.remove('d-none');
      }

      await loadConfig();
    } catch (err) {
      toast(`保存失败：${err.message}`, 'danger');
    } finally {
      state.saving = false;
      saveBtn.disabled = false;
      saveBtn.textContent = '保存配置';
    }
  }

  async function restartServer() {
    if (!confirm('确认立即重启 Web 服务？正在查看的页面会在几秒后自动重新连接。')) {
      return;
    }
    const btn = document.getElementById('restart-now-btn');
    btn.disabled = true;
    btn.textContent = '正在重启…';
    try {
      const result = await fetchJson('/api/config/restart', { method: 'POST' });
      if (result.error) {
        toast(`重启失败：${result.error}`, 'danger');
        btn.disabled = false;
        btn.textContent = '立即重启服务';
        return;
      }
      toast('服务正在重启，请稍候…', 'info');
      setTimeout(() => {
        const timer = setInterval(async () => {
          try {
            const probe = await fetch('/api/config');
            if (probe.ok) {
              clearInterval(timer);
              window.location.href = '/';
            }
          } catch (_) {
            // waiting for restarted server
          }
        }, 1000);
      }, 2200);
    } catch (err) {
      toast(`重启失败：${err.message}`, 'danger');
      btn.disabled = false;
      btn.textContent = '立即重启服务';
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    document.getElementById('tab-basic-btn').addEventListener('click', () => switchTab('basic'));
    document.getElementById('tab-advanced-btn').addEventListener('click', () => switchTab('advanced'));
    document.getElementById('add-source-btn').addEventListener('click', () => {
      state.draft.sources.push({ path: '', recursive: true, enabled: true, structure_pattern: '' });
      renderSources();
    });
    document.getElementById('dn-url').addEventListener('input', (e) => {
      state.draft.secrets.dongniao.url = e.target.value;
    });
    document.getElementById('dn-key').addEventListener('input', (e) => {
      state.draft.secrets.dongniao.key = e.target.value;
    });
    document.getElementById('dn-clear-key').addEventListener('change', (e) => {
      state.draft.secrets.dongniao.clear_key = e.target.checked;
    });
    document.getElementById('discard-btn').addEventListener('click', () => {
      if (confirm('放弃当前未保存的所有修改并重新加载？')) {
        loadConfig();
      }
    });
    document.getElementById('save-btn').addEventListener('click', saveSettings);
    document.getElementById('restart-now-btn').addEventListener('click', restartServer);

    loadConfig();
  });
})();
