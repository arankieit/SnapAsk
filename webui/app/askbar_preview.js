/* 截问 SnapAsk · 截图预览窗口（Web） */
(() => {
  'use strict';
  const img = document.getElementById('previewImage');
  const loading = document.getElementById('previewLoading');
  const hint = document.getElementById('previewHint');
  const S = { booted: false, hintTimer: 0 };

  function close() {
    try {
      window.Snap.call('close');
    } catch (_) {
      // 窗口不可用时无操作
    }
  }

  function bind() {
    document.addEventListener('click', (e) => {
      e.preventDefault();
      close();
    });
    document.addEventListener('contextmenu', (e) => e.preventDefault());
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
    bind();
    try {
      const data = await window.Snap.call('init');
      if (!data || !data.ok || !data.image) {
        close();
        return;
      }
      img.src = data.image;
      img.hidden = false;
      if (loading) loading.hidden = true;
      S.hintTimer = window.setTimeout(() => {
        if (hint) hint.classList.add('hide');
      }, 2600);
    } catch (_) {
      close();
    }
  }

  window.addEventListener('pywebviewready', boot);
  if (window.pywebview && window.pywebview.api) boot();
})();
