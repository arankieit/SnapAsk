/* 截问 SnapAsk · 框选浮层（Web） */
(() => {
  'use strict';

  const S = {
    img: null,
    imageUrl: '',
    w: 1,
    h: 1,
    dpr: 1,
    magnifier: true,
    hint: '拖动框选区域　·　双击整屏　·　Ctrl+Shift+L 滚动长截图　·　右键 / Esc 取消',
    attach: false,
    hover: null,
    hoverAtPress: null,
    dragging: false,
    dragStart: null,
    lastMouse: { x: 0, y: 0 },
    done: false,
    clickTimer: null,
    pendingSecondClick: false,
    hoverBusy: false,
    hoverSeq: 0,
    hoverLastAt: 0,
    booted: false,
  };

  const cv = document.getElementById('shot');
  const ctx = cv.getContext('2d');
  const loupe = document.getElementById('loupe');
  const lctx = loupe.getContext('2d');
  const hintEl = document.getElementById('hint');
  const loadingEl = document.getElementById('loading');

  function apiCall(name, ...args) {
    try {
      const api = window.pywebview && window.pywebview.api;
      if (!api || typeof api[name] !== 'function') return Promise.resolve(null);
      return Promise.resolve(api[name](...args)).catch(() => null);
    } catch (e) {
      return Promise.resolve(null);
    }
  }

  function resize() {
    const w = Math.max(1, window.innerWidth || 1);
    const h = Math.max(1, window.innerHeight || 1);
    const dpr = window.devicePixelRatio || 1;
    S.w = w;
    S.h = h;
    S.dpr = dpr;
    const pw = Math.round(w * dpr);
    const ph = Math.round(h * dpr);
    if (cv.width !== pw || cv.height !== ph) {
      cv.width = pw;
      cv.height = ph;
    }
    draw();
  }

  function setHint(text) {
    hintEl.textContent = text;
  }

  function updateHint() {
    setHint(S.attach
      ? '框选要添加的图片　·　双击整屏　·　右键 / Esc 取消'
      : S.hint);
  }

  function hoverCss() {
    const h = S.hover;
    if (!h || !h.found || !Array.isArray(h.rect)) return null;
    const r = h.rect;
    return { x1: r[0] * S.w, y1: r[1] * S.h, x2: r[2] * S.w, y2: r[3] * S.h, physical: true };
  }

  function dragCss() {
    if (!S.dragStart) return null;
    const x1 = Math.min(S.dragStart.x, S.lastMouse.x);
    const y1 = Math.min(S.dragStart.y, S.lastMouse.y);
    const x2 = Math.max(S.dragStart.x, S.lastMouse.x);
    const y2 = Math.max(S.dragStart.y, S.lastMouse.y);
    return { x1, y1, x2, y2 };
  }

  function drawLabel(text, x, y, color) {
    ctx.save();
    ctx.font = '12px "Microsoft YaHei UI", "Segoe UI", sans-serif';
    const padX = 7;
    const padY = 4;
    const tw = ctx.measureText(text).width;
    const th = 18;
    let bx = x;
    let by = y;
    bx = Math.max(4, Math.min(bx, S.w - tw - padX * 2 - 4));
    by = Math.max(4, Math.min(by, S.h - th - padY * 2 - 4));
    const bw = tw + padX * 2;
    const bh = th + padY * 2;
    ctx.fillStyle = 'rgba(15, 17, 21, .86)';
    ctx.beginPath();
    const r = 6;
    ctx.moveTo(bx + r, by);
    ctx.arcTo(bx + bw, by, bx + bw, by + bh, r);
    ctx.arcTo(bx + bw, by + bh, bx, by + bh, r);
    ctx.arcTo(bx, by + bh, bx, by, r);
    ctx.arcTo(bx, by, bx + bw, by, r);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = color || '#ffffff';
    ctx.textBaseline = 'top';
    ctx.fillText(text, bx + padX, by + padY);
    ctx.restore();
  }

  function draw() {
    const w = S.w;
    const h = S.h;
    const dpr = S.dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = '#0b0d11';
    ctx.fillRect(0, 0, w, h);
    if (!S.img || !S.img.complete || !S.img.naturalWidth) return;

    // 底图 + 45% 压暗
    ctx.drawImage(S.img, 0, 0, w, h);
    ctx.fillStyle = 'rgba(8, 10, 14, 0.46)';
    ctx.fillRect(0, 0, w, h);

    const region = S.dragging ? dragCss() : hoverCss();
    if (region) {
      const x1 = Math.max(0, Math.min(region.x1, region.x2));
      const x2 = Math.min(w, Math.max(region.x1, region.x2));
      const y1 = Math.max(0, Math.min(region.y1, region.y2));
      const y2 = Math.min(h, Math.max(region.y1, region.y2));
      if (x2 - x1 > 0 && y2 - y1 > 0) {
        // 选区内部恢复原亮度
        ctx.save();
        ctx.beginPath();
        ctx.rect(x1, y1, x2 - x1, y2 - y1);
        ctx.clip();
        ctx.drawImage(S.img, 0, 0, w, h);
        ctx.restore();

        // 边框：白底 + 蓝线
        ctx.lineWidth = 1;
        ctx.strokeStyle = 'rgba(255,255,255,.9)';
        ctx.strokeRect(x1 + 0.5, y1 + 0.5, x2 - x1 - 1, y2 - y1 - 1);
        ctx.lineWidth = 1;
        ctx.strokeStyle = 'rgba(77, 107, 254, .95)';
        ctx.strokeRect(x1 - 0.5, y1 - 0.5, x2 - x1 + 1, y2 - y1 + 1);

        let label = '';
        if (S.dragging) {
          const natW = S.img.naturalWidth || w;
          const natH = S.img.naturalHeight || h;
          const pw = Math.round((x2 - x1) / w * natW);
          const ph = Math.round((y2 - y1) / h * natH);
          label = `${pw} × ${ph}`;
        } else if (S.hover && S.hover.w && S.hover.h) {
          label = `${S.hover.w} × ${S.hover.h}`;
        }
        if (label) drawLabel(label, x1 + 7, y1 + 7);
      }
    }
  }

  function hideLoupe() {
    loupe.hidden = true;
  }

  function updateLoupe(mx, my) {
    if (!S.magnifier || !S.img || S.dragging || S.done || !S.img.naturalWidth) {
      hideLoupe();
      return;
    }
    const size = 124;
    const dpr = S.dpr;
    const pw = Math.round(size * dpr);
    if (loupe.width !== pw || loupe.height !== pw) {
      loupe.width = pw;
      loupe.height = pw;
    }
    const zoom = 3.1;
    lctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    lctx.clearRect(0, 0, size, size);
    lctx.save();
    lctx.beginPath();
    lctx.arc(size / 2, size / 2, size / 2 - 1.5, 0, Math.PI * 2);
    lctx.clip();
    const natW = S.img.naturalWidth;
    const natH = S.img.naturalHeight;
    const sx = mx / S.w * natW;
    const sy = my / S.h * natH;
    const sw = (size / zoom) * (natW / S.w);
    const sh = (size / zoom) * (natH / S.h);
    lctx.fillStyle = '#0b0d11';
    lctx.fillRect(0, 0, size, size);
    lctx.drawImage(S.img, sx - sw / 2, sy - sh / 2, sw, sh, 0, 0, size, size);
    lctx.restore();

    lctx.strokeStyle = 'rgba(255,255,255,.92)';
    lctx.lineWidth = 1.6;
    lctx.beginPath();
    lctx.arc(size / 2, size / 2, size / 2 - 1.2, 0, Math.PI * 2);
    lctx.stroke();
    lctx.strokeStyle = 'rgba(77, 107, 254, .92)';
    lctx.lineWidth = 1;
    lctx.beginPath();
    lctx.moveTo(size / 2, 8);
    lctx.lineTo(size / 2, size - 8);
    lctx.moveTo(8, size / 2);
    lctx.lineTo(size - 8, size / 2);
    lctx.stroke();

    const lw = size;
    const left = Math.max(8, Math.min(S.w - lw - 8, mx + 18));
    let top = my + 18;
    if (top + lw > S.h - 8) top = my - lw - 18;
    top = Math.max(8, Math.min(S.h - lw - 8, top));
    loupe.style.left = `${left}px`;
    loupe.style.top = `${top}px`;
    loupe.hidden = false;
  }

  function requestHover(fx, fy) {
    if (S.done || S.dragging) return;
    const now = performance.now();
    if (S.hoverBusy || now - S.hoverLastAt < 55) return;
    S.hoverLastAt = now;
    S.hoverBusy = true;
    const seq = ++S.hoverSeq;
    apiCall('hover', fx, fy).then((res) => {
      S.hoverBusy = false;
      if (seq !== S.hoverSeq || S.dragging || S.done) return;
      S.hover = res && res.found ? res : null;
      draw();
    });
  }

  function normalizedRect(x1, y1, x2, y2) {
    const w = Math.max(1, S.w);
    const h = Math.max(1, S.h);
    const a = Math.max(0, Math.min(1, x1 / w));
    const b = Math.max(0, Math.min(1, y1 / h));
    const c = Math.max(0, Math.min(1, x2 / w));
    const d = Math.max(0, Math.min(1, y2 / h));
    return [Math.min(a, c), Math.min(b, d), Math.max(a, c), Math.max(b, d)];
  }

  function finish(kind, rect) {
    if (S.done) return;
    S.done = true;
    clearTimeout(S.clickTimer);
    S.clickTimer = null;
    S.dragging = false;
    S.hover = null;
    hideLoupe();
    hintEl.style.display = 'none';
    if (kind === 'select') apiCall('select', rect);
    else if (kind === 'longshot') apiCall('longshot', rect);
    else apiCall('cancel');
  }

  function isClickSize(rect) {
    return (rect.x2 - rect.x1) < 6 || (rect.y2 - rect.y1) < 6;
  }

  function onMouseDown(e) {
    if (S.done || e.button !== 0) return;
    // 第二次点击：可能是双击整屏
    if (S.clickTimer) {
      clearTimeout(S.clickTimer);
      S.clickTimer = null;
      S.pendingSecondClick = true;
    }
    S.hoverAtPress = S.hover ? { ...S.hover, rect: [...S.hover.rect] } : null;
    S.hover = null;
    S.dragging = true;
    S.dragStart = { x: e.clientX, y: e.clientY };
    S.lastMouse = { x: e.clientX, y: e.clientY };
    hideLoupe();
    e.preventDefault();
  }

  function onMouseMove(e) {
    if (S.done) return;
    const mx = e.clientX;
    const my = e.clientY;
    S.lastMouse = { x: mx, y: my };
    if (S.dragging) {
      draw();
      return;
    }
    updateLoupe(mx, my);
    requestHover(mx / Math.max(1, S.w), my / Math.max(1, S.h));
  }

  function onMouseUp(e) {
    if (S.done || e.button !== 0 || !S.dragging) return;
    const rect = dragCss();
    S.dragging = false;
    if (rect && !isClickSize(rect)) {
      S.pendingSecondClick = false;
      finish('select', normalizedRect(rect.x1, rect.y1, rect.x2, rect.y2));
      return;
    }
    // 小点击
    if (S.pendingSecondClick) {
      S.pendingSecondClick = false;
      finish('select', [0, 0, 1, 1]);
      return;
    }
    const hov = S.hoverAtPress;
    S.hoverAtPress = null;
    if (hov && hov.found && Array.isArray(hov.rect)) {
      finish('select', [...hov.rect]);
      return;
    }
    S.clickTimer = setTimeout(() => {
      S.clickTimer = null;
      if (!S.done) finish('cancel');
    }, 260);
  }

  function onKeyDown(e) {
    if (S.done) return;
    if (e.key === 'Escape') {
      e.preventDefault();
      finish('cancel');
    } else if (e.ctrlKey && e.shiftKey && (e.key === 'l' || e.key === 'L')) {
      e.preventDefault();
      let rect = null;
      if (S.dragging && S.dragStart) {
        const r = dragCss();
        if (r && r.x2 - r.x1 > 20 && r.y2 - r.y1 > 20) rect = r;
      }
      if (rect) {
        finish('longshot', normalizedRect(rect.x1, rect.y1, rect.x2, rect.y2));
      } else if (S.hover && S.hover.found && Array.isArray(S.hover.rect)) {
        finish('longshot', [...S.hover.rect]);
      } else {
        finish('longshot', [0, 0, 1, 1]);
      }
    }
  }

  window.__ovSetImage = (payload) => {
    payload = payload || {};
    S.done = false;
    S.dragging = false;
    S.hover = null;
    S.hoverAtPress = null;
    S.hover_seq = 0;
    S.pendingSecondClick = false;
    clearTimeout(S.clickTimer);
    S.clickTimer = null;
    S.attach = !!payload.attach;
    updateHint();
    hintEl.style.display = '';
    S.imageUrl = payload.image || '';
    S.img = null;
    draw();
    if (!S.imageUrl) {
      loadingEl.hidden = true;
      apiCall('image_loaded');
      return;
    }
    loadingEl.hidden = false;
    const img = new Image();
    img.onload = () => {
      if (S.imageUrl !== img.src) return;
      S.img = img;
      loadingEl.hidden = true;
      resize();
      apiCall('image_loaded');
    };
    img.onerror = () => {
      loadingEl.hidden = true;
      apiCall('image_loaded');
    };
    img.src = S.imageUrl;
  };

  window.addEventListener('resize', resize);
  window.addEventListener('mousemove', onMouseMove);
  window.addEventListener('mousedown', onMouseDown);
  window.addEventListener('mouseup', onMouseUp);
  window.addEventListener('keydown', onKeyDown);
  window.addEventListener('contextmenu', (e) => {
    e.preventDefault();
    if (!S.done) finish('cancel');
  });
  window.addEventListener('blur', () => hideLoupe());

  async function boot() {
    if (S.booted) return;
    S.booted = true;
    await window.Snap.initAppearance();
    const info = await apiCall('init');
    if (info) {
      S.magnifier = !!info.magnifier;
      S.hint = info.hint || S.hint;
      updateHint();
    }
    resize();
    await apiCall('ready');
  }

  window.addEventListener('pywebviewready', boot);
  if (window.pywebview && window.pywebview.api) boot();
})();
