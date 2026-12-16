/* 截问 SnapAsk · 贴图窗口（Web） */
(() => {
  'use strict';
  const img = document.getElementById('pinImage');
  const S = { booted: false };

  async function call(name, ...args) {
    return window.Snap.call(name, ...args);
  }

  function close() {
    call('close');
  }

  function bind() {
    document.addEventListener('contextmenu', (e) => {
      e.preventDefault();
      close();
    });
    document.addEventListener('dblclick', (e) => {
      e.preventDefault();
      close();
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        close();
      }
    });
  }

  async function boot() {
    if (S.booted) return;
    S.booted = true;
    await window.Snap.initAppearance();
    bind();
    const data = await call('init');
    if (data && data.ok && data.image) {
      img.src = data.image;
    } else {
      close();
    }
  }

  window.addEventListener('pywebviewready', boot);
  if (window.pywebview && window.pywebview.api) boot();
})();
