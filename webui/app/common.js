/* 截问 SnapAsk · Web UI 公共脚本 */
(() => {
  'use strict';

  function api() {
    return (window.pywebview && window.pywebview.api) || {};
  }

  async function call(name, ...args) {
    // 嵌入到结果窗设置抽屉时，通过 postMessage 桥接到宿主窗口的 pywebview API。
    if (typeof window.__SnapCallBridge === 'function') {
      try {
        return await window.__SnapCallBridge(name, ...args);
      } catch (err) {
        console.error('bridge failed:', name, err);
        return null;
      }
    }
    try {
      const fn = api()[name];
      if (typeof fn !== 'function') return null;
      return await fn(...args);
    } catch (err) {
      console.error('api failed:', name, err);
      return null;
    }
  }

  function toast(text, error = false) {
    if (!text) return;
    let el = document.getElementById('toast');
    if (!el) {
      el = document.createElement('div');
      el.id = 'toast';
      el.className = 'toast';
      el.setAttribute('role', 'status');
      document.body.appendChild(el);
    }
    el.textContent = text;
    el.classList.toggle('error', !!error);
    el.classList.add('show');
    clearTimeout(toast._timer);
    toast._timer = setTimeout(() => el.classList.remove('show'), 2200);
  }

  function applyTheme(theme) {
    if (theme !== 'dark' && theme !== 'light') return;
    document.documentElement.dataset.theme = theme;
    const btn = document.getElementById('btnTheme');
    if (btn) btn.title = theme === 'dark' ? '切换到浅色主题' : '切换到深色主题';
  }

  function applyScale(scale) {
    const n = Number(scale);
    if (Number.isFinite(n) && n > 0) {
      document.documentElement.style.setProperty('--scale', String(n));
    }
  }

  function applyMotion(on) {
    document.documentElement.dataset.motion = on ? 'on' : 'off';
  }

  async function initAppearance() {
    const a = await call('appearance');
    if (a) {
      applyTheme(a.theme);
      applyScale(a.scale);
      if (typeof a.motion === 'boolean') applyMotion(a.motion);
    }
    return a;
  }

  async function copy(text) {
    const ok = await call('copy_text', text);
    if (ok === false) {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch (e) {
        return false;
      }
    }
    return ok !== null;
  }

  window.Snap = { api, call, toast, applyTheme, applyScale, applyMotion, initAppearance, copy };

  window.__setTheme = applyTheme;
  window.__setScale = applyScale;
  window.__setMotion = applyMotion;
  window.__uiToast = (text, error) => toast(text, error);
  window.__uiAchv = (state) => {
    const el = document.querySelector('[data-achv-text]');
    if (el && state && state.text) el.textContent = state.text;
    window.dispatchEvent(new CustomEvent('snapask-achv', { detail: state }));
  };
})();
