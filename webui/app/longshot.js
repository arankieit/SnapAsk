/* 截问 SnapAsk · 长截图 HUD / 预览（Web） */
(() => {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const S = {
    booted: false,
    mode: '',
    busy: false,
    img: null,
    imgReady: false,
    origW: 0,
    origH: 0,
    screenH: 1,
    top: 0,
    bottom: 0,
    drawQueued: false,
  };

  async function call(name, ...args) {
    return window.Snap.call(name, ...args);
  }

  function toast(text, error = false) {
    window.Snap.toast(text, error);
  }

  async function boot() {
    if (S.booted) return;
    S.booted = true;
    await window.Snap.initAppearance();
    bind();
    const info = await call('init');
    if (!info || info.ok === false) {
      toast('长截图状态已失效', true);
      call('cancel');
      return;
    }
    if (info.mode === 'hud') {
      S.mode = 'hud';
      $('hud').hidden = false;
      $('preview').hidden = true;
      if (info.status) $('hudStatus').textContent = info.status;
      updateHud(info.frames || 0, info.height || 0);
      await call('ready');
    } else if (info.mode === 'preview') {
      showPreview(info);
    }
  }

  function updateHud(frames, height) {
    $('hudInfo').textContent = `已拼接 ${frames} 屏 · ${height}px`;
  }

  window.__lsProgress = (data) => {
    if (S.mode !== 'hud' || !data) return;
    updateHud(Number(data.frames || 0), Number(data.height || 0));
  };
  window.__lsStatus = (text) => {
    if (S.mode !== 'hud') return;
    $('hudStatus').textContent = text || '长截图中…';
  };

  function getCropH() {
    return S.origH - (S.top + S.bottom) * S.screenH;
  }

  function updatePreviewLabels() {
    $('preSize').textContent = `${S.origW} × ${Math.max(0, getCropH())}`;
    $('preTrim').textContent = (S.top || S.bottom)
      ? `已裁 上 ${S.top} 屏，下 ${S.bottom} 屏`
      : '';
  }

  function showPreview(info) {
    S.mode = 'preview';
    S.origW = Number(info.width || 0);
    S.origH = Number(info.height || 0);
    S.screenH = Math.max(1, Number(info.screen_h || 1));
    S.top = 0;
    S.bottom = 0;
    S.imgReady = false;
    $('hud').hidden = true;
    $('preview').hidden = false;
    updatePreviewLabels();
    $('btnRetry').disabled = false;
    $('btnDone').disabled = false;
    const img = new Image();
    img.onload = () => {
      S.img = img;
      S.imgReady = true;
      drawPreview();
    };
    img.onerror = () => toast('长截图预览加载失败', true);
    img.src = info.image || '';
  }

  function drawPreview() {
    if (S.mode !== 'preview' || !S.imgReady || !S.img) return;
    const frame = $('frame');
    const cw = Math.max(1, frame.clientWidth);
    const ch = Math.max(1, frame.clientHeight);
    const dpr = window.devicePixelRatio || 1;
    const canvas = $('previewCanvas');
    const pw = Math.max(1, Math.round(cw * dpr));
    const ph = Math.max(1, Math.round(ch * dpr));
    if (canvas.width !== pw || canvas.height !== ph) {
      canvas.width = pw;
      canvas.height = ph;
    }
    const ctx = canvas.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cw, ch);
    const cropH = getCropH();
    if (cropH < 1) return;
    const dropTop = S.top * S.screenH;
    const u = S.img.naturalHeight / Math.max(1, S.origH);
    const sy = dropTop * u;
    const sh = Math.max(1, cropH * u);
    const sw = S.img.naturalWidth;
    const scale = Math.min(cw / S.origW, ch / cropH);
    const dw = S.origW * scale;
    const dh = cropH * scale;
    const dx = (cw - dw) / 2;
    const dy = (ch - dh) / 2;
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = 'high';
    ctx.drawImage(S.img, 0, sy, sw, sh, dx, dy, dw, dh);
    updatePreviewLabels();
  }

  function scheduleDraw() {
    if (S.mode !== 'preview') return;
    if (S.drawQueued) return;
    S.drawQueued = true;
    requestAnimationFrame(() => {
      S.drawQueued = false;
      drawPreview();
    });
  }

  function trim(dt, db) {
    if (S.mode !== 'preview' || S.busy) return;
    const nt = Math.max(0, S.top + dt);
    const nb = Math.max(0, S.bottom + db);
    const newH = S.origH - (nt + nb) * S.screenH;
    if (newH < 40) {
      toast('裁掉太多了，请减少屏数', true);
      return;
    }
    S.top = nt;
    S.bottom = nb;
    scheduleDraw();
  }

  function disableButtons() {
    for (const id of ['topMinus', 'topPlus', 'bottomMinus', 'bottomPlus',
                      'btnRetry', 'btnDone', 'btnHudStop', 'btnHudDone']) {
      const el = $(id);
      if (el) el.disabled = true;
    }
  }

  async function hudAction(kind) {
    if (S.busy) return;
    S.busy = true;
    $('hudStatus').textContent = '正在收尾…';
    $('btnHudStop').disabled = true;
    $('btnHudDone').disabled = true;
    await call(kind === 'done' ? 'finish' : 'stop');
  }

  async function previewDone() {
    if (S.busy) return;
    S.busy = true;
    disableButtons();
    const res = await call('done', S.top, S.bottom);
    if (!res || res.ok === false) {
      toast((res && res.error) || '完成失败', true);
      S.busy = false;
      disableButtons();
      $('btnRetry').disabled = false;
      $('btnDone').disabled = false;
      for (const id of ['topMinus', 'topPlus', 'bottomMinus', 'bottomPlus']) {
        $(id).disabled = false;
      }
    }
  }

  async function previewRetry() {
    if (S.busy) return;
    S.busy = true;
    disableButtons();
    const res = await call('retry', 0);
    if (!res || res.ok === false) {
      toast((res && res.error) || '重截失败', true);
      S.busy = false;
      $('btnRetry').disabled = false;
      $('btnDone').disabled = false;
    }
  }

  function bind() {
    $('btnHudStop').addEventListener('click', () => hudAction('stop'));
    $('btnHudDone').addEventListener('click', () => hudAction('done'));
    $('topMinus').addEventListener('click', () => trim(-1, 0));
    $('topPlus').addEventListener('click', () => trim(1, 0));
    $('bottomMinus').addEventListener('click', () => trim(0, -1));
    $('bottomPlus').addEventListener('click', () => trim(0, 1));
    $('btnRetry').addEventListener('click', previewRetry);
    $('btnDone').addEventListener('click', previewDone);
    $('btnPreviewClose').addEventListener('click', () => call('cancel'));
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        call('cancel');
      }
    });
    window.addEventListener('resize', scheduleDraw);
    try {
      new ResizeObserver(scheduleDraw).observe($('frame'));
    } catch (e) {
      /* ignore */
    }
  }

  window.addEventListener('pywebviewready', boot);
  if (window.pywebview && window.pywebview.api) boot();
})();
