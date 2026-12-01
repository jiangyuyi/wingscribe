'use strict';

(function () {
  const THEME_KEY = 'ws-theme';
  const SVG_NS = 'http://www.w3.org/2000/svg';

  const ICONS = {
    sun: [
      ['circle', { cx: '12', cy: '12', r: '4' }],
      ['path', { d: 'M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41' }],
    ],
    moon: [
      ['path', { d: 'M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z' }],
    ],
    folder: [
      ['path', { d: 'M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z' }],
    ],
    file: [
      ['path', { d: 'M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z' }],
      ['path', { d: 'M14 2v4a2 2 0 0 0 2 2h4' }],
    ],
    play: [
      ['polygon', { points: '6 3 20 12 6 21 6 3' }],
    ],
    stop: [
      ['rect', { x: '5', y: '5', width: '14', height: '14', rx: '2' }],
    ],
    plus: [
      ['path', { d: 'M5 12h14M12 5v14' }],
    ],
    trash: [
      ['path', { d: 'M3 6h18M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2' }],
    ],
    refresh: [
      ['path', { d: 'M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8' }],
      ['path', { d: 'M21 3v5h-5' }],
      ['path', { d: 'M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16' }],
      ['path', { d: 'M8 16H3v5' }],
    ],
    check: [
      ['path', { d: 'M20 6 9 17l-5-5' }],
    ],
    alert: [
      ['circle', { cx: '12', cy: '12', r: '10' }],
      ['path', { d: 'M12 8v4M12 16h.01' }],
    ],
    gear: [
      ['circle', { cx: '12', cy: '12', r: '3' }],
      ['path', { d: 'M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z' }],
    ],
    gallery: [
      ['rect', { x: '3', y: '3', width: '18', height: '18', rx: '2' }],
      ['circle', { cx: '9', cy: '9', r: '2' }],
      ['path', { d: 'm21 15-3.086-3.086a2 2 0 0 0-2.828 0L6 21' }],
    ],
    cull: [
      ['path', { d: 'M12 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7' }],
      ['path', { d: 'M18.375 2.625a2.121 2.121 0 1 1 3 3L12 15l-4 1 1-4Z' }],
    ],
    tasks: [
      ['path', { d: 'M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01' }],
    ],
  };

  function icon(name, extraClass = '') {
    const svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('class', extraClass ? `ws-icon ${extraClass}` : 'ws-icon');
    const shapes = ICONS[name] || ICONS.alert;
    for (const [tag, attrs] of shapes) {
      const node = document.createElementNS(SVG_NS, tag);
      for (const [k, v] of Object.entries(attrs)) {
        node.setAttribute(k, v);
      }
      svg.appendChild(node);
    }
    return svg;
  }

  function el(tag, attrs = null, ...children) {
    const node = document.createElement(tag);
    if (attrs) {
      for (const [key, value] of Object.entries(attrs)) {
        if (value === undefined || value === null || value === false) continue;
        if (key === 'className') {
          node.className = value;
        } else if (key === 'textContent') {
          node.textContent = String(value);
        } else if (key === 'dataset' && typeof value === 'object') {
          for (const [dk, dv] of Object.entries(value)) {
            node.dataset[dk] = String(dv);
          }
        } else if (key.startsWith('on') && typeof value === 'function') {
          node.addEventListener(key.slice(2).toLowerCase(), value);
        } else if (value === true) {
          node.setAttribute(key, '');
        } else {
          node.setAttribute(key, String(value));
        }
      }
    }
    for (const child of children) {
      if (child === undefined || child === null || child === false) continue;
      if (Array.isArray(child)) {
        for (const nested of child) {
          if (nested !== undefined && nested !== null && nested !== false) {
            node.appendChild(typeof nested === 'string' || typeof nested === 'number'
              ? document.createTextNode(String(nested))
              : nested);
          }
        }
      } else if (typeof child === 'string' || typeof child === 'number') {
        node.appendChild(document.createTextNode(String(child)));
      } else {
        node.appendChild(child);
      }
    }
    return node;
  }

  function getTheme() {
    return localStorage.getItem(THEME_KEY) || 'dark';
  }

  function updateThemeButton(theme) {
    const btn = document.getElementById('ws-theme-toggle');
    if (!btn) return;
    btn.replaceChildren(
      icon(theme === 'dark' ? 'sun' : 'moon'),
      el('span', { className: 'ms-1 d-none d-sm-inline' }, theme === 'dark' ? '浅色' : '深色')
    );
    btn.setAttribute('title', theme === 'dark' ? '切换到浅色模式' : '切换到深色暗房模式');
  }

  function setTheme(theme) {
    const normalized = theme === 'light' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-bs-theme', normalized);
    localStorage.setItem(THEME_KEY, normalized);
    updateThemeButton(normalized);
  }

  function toggleTheme() {
    setTheme(getTheme() === 'dark' ? 'light' : 'dark');
  }

  function toast(message, variant = 'info', title = '') {
    const container = document.getElementById('ws-toast-container');
    if (!container) return;

    const badgeColors = {
      success: 'text-bg-success',
      danger: 'text-bg-danger',
      warning: 'text-bg-warning',
      info: 'text-bg-primary',
    };
    const defaultTitles = {
      success: '操作成功',
      danger: '操作失败',
      warning: '提示',
      info: '通知',
    };

    const closeBtn = el('button', {
      type: 'button',
      className: 'btn-close btn-close-white me-2 m-auto',
      'data-bs-dismiss': 'toast',
      'aria-label': '关闭',
    });

    const toastEl = el(
      'div',
      {
        className: `toast align-items-center border-0 ${badgeColors[variant] || 'text-bg-primary'}`,
        role: 'alert',
        'aria-live': 'assertive',
        'aria-atomic': 'true',
      },
      el(
        'div',
        { className: 'd-flex' },
        el(
          'div',
          { className: 'toast-body' },
          title ? el('strong', { className: 'me-2' }, title) : el('strong', { className: 'me-2' }, defaultTitles[variant] || '通知'),
          String(message)
        ),
        closeBtn
      )
    );

    container.appendChild(toastEl);
    if (window.bootstrap && window.bootstrap.Toast) {
      const instance = new window.bootstrap.Toast(toastEl, { delay: 4000 });
      toastEl.addEventListener('hidden.bs.toast', () => toastEl.remove());
      instance.show();
    }
  }

  async function fetchJson(url, options = {}) {
    const resp = await fetch(url, options);
    let data = null;
    try {
      data = await resp.json();
    } catch (_) {
      data = null;
    }
    if (!resp.ok) {
      const msg = (data && (data.detail || data.error || data.message)) || `请求失败 (${resp.status})`;
      throw new Error(typeof msg === 'string' ? msg : JSON.stringify(msg));
    }
    return data;
  }

  document.addEventListener('DOMContentLoaded', () => {
    setTheme(getTheme());
    const toggleBtn = document.getElementById('ws-theme-toggle');
    if (toggleBtn) {
      toggleBtn.addEventListener('click', toggleTheme);
    }
  });

  window.WS = {
    el,
    icon,
    toast,
    fetchJson,
    getTheme,
    setTheme,
    toggleTheme,
  };
})();
