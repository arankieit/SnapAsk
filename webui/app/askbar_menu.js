/* 截问 SnapAsk · 提问条二级菜单（Web） */
(() => {
  'use strict';
  const head = document.getElementById('menuHead');
  const list = document.getElementById('menuList');
  const S = {
    booted: false,
    kind: '',
    options: [],
    value: null,
    token: null,
    ready: false,
    closing: false,
  };

  async function call(name, ...args) {
    return window.Snap.call(name, ...args);
  }

  function dismiss(reason) {
    if (S.closing) return;
    S.closing = true;
    call('dismiss', reason);
  }

  function choose(value) {
    if (S.closing) return;
    S.closing = true;
    call('choose', S.kind, value);
  }

  function optionButtons() {
    return Array.from(list.querySelectorAll('.select-option'));
  }

  function focusOption(index) {
    const buttons = optionButtons();
    if (!buttons.length) return;
    const next = (index + buttons.length) % buttons.length;
    const button = buttons[next];
    button.focus({ preventScroll: false });
    button.scrollIntoView({ block: 'nearest' });
  }

  function bind() {
    window.addEventListener('blur', () => {
      if (S.ready) dismiss('blur');
    });
    window.addEventListener('focus', () => {
      const selected = list.querySelector('.select-option.selected')
        || list.querySelector('.select-option');
      if (selected) selected.focus({ preventScroll: true });
    });
    document.addEventListener('contextmenu', (e) => e.preventDefault());
    document.addEventListener('keydown', (e) => {
      const buttons = optionButtons();
      if (!buttons.length) return;
      const active = buttons.indexOf(document.activeElement);
      if (e.key === 'Escape') {
        e.preventDefault();
        dismiss('escape');
      } else if (e.key === 'Tab') {
        e.preventDefault();
        dismiss('tab');
      } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp' ||
                 e.key === 'Home' || e.key === 'End') {
        e.preventDefault();
        let next;
        if (e.key === 'Home') next = 0;
        else if (e.key === 'End') next = buttons.length - 1;
        else if (e.key === 'ArrowDown') next = active < 0 ? 0 : active + 1;
        else next = active < 0 ? buttons.length - 1 : active - 1;
        focusOption(next);
      }
    });
  }

  function render(data) {
    S.kind = data.kind || '';
    S.options = Array.isArray(data.options) ? data.options : [];
    S.value = data.value ?? null;
    S.token = data.token ?? null;
    head.textContent = data.title || '';
    list.setAttribute('aria-label', data.title || '选项');
    list.innerHTML = '';
    for (const name of S.options) {
      const item = document.createElement('button');
      item.type = 'button';
      item.className = 'select-option' + (name === S.value ? ' selected' : '');
      item.setAttribute('role', 'option');
      item.setAttribute('aria-selected', name === S.value ? 'true' : 'false');
      item.tabIndex = -1;
      const text = document.createElement('span');
      text.className = 'select-option-text';
      text.textContent = name;
      const check = document.createElement('span');
      check.className = 'select-check';
      check.innerHTML = '<svg class="icon" aria-hidden="true" viewBox="0 0 24 24">' +
        '<path d="M5 12.6l4.3 4.2L19 7.4"/></svg>';
      item.appendChild(text);
      item.appendChild(check);
      item.addEventListener('click', () => choose(name));
      list.appendChild(item);
    }
    const selected = list.querySelector('.select-option.selected')
      || list.querySelector('.select-option');
    if (selected) {
      selected.focus({ preventScroll: true });
      selected.scrollIntoView({ block: 'nearest' });
    }
  }

  async function boot() {
    if (S.booted) return;
    S.booted = true;
    await window.Snap.initAppearance();
    const data = await call('init');
    if (!data || !data.ok) {
      dismiss('error');
      return;
    }
    render(data);
    bind();
    await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    await call('ready', S.token);
    S.ready = true;
    const selected = list.querySelector('.select-option.selected')
      || list.querySelector('.select-option');
    if (selected) selected.focus({ preventScroll: true });
  }

  window.addEventListener('pywebviewready', boot);
  if (window.pywebview && window.pywebview.api) boot();
})();
