/* 截问 SnapAsk · 截图预览窗口（Web） */
(() => {
  'use strict';
  const img = document.getElementById('previewImage');
  const loading = document.getElementById('previewLoading');
  const hint = document.getElementById('previewHint');
  const S = { booted: false, hintTimer: 0, token: null };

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
      S.token = data.token ?? null;
      const loaded = new Promise((resolve) => {
        img.onload = resolve;
        img.onerror = resolve;
        img.src = data.image;
      });
      await loaded;
      if (!img.naturalWidth) {
        close();
        return;
      }
      try {
        await img.decode();
      } catch (_) {
        // 解码失败时交给 ready 前的绘制兜底
      }
      img.hidden = false;
      if (loading) loading.hidden = true;
      await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      const ready = await window.Snap.call('ready', S.token);
      if (!ready || !ready.ok) {
        close();
        return;
      }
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
