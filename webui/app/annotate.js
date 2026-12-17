/* 截问 SnapAsk · 标注窗口（Fabric.js） */
(() => {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const INK = '#000000';
  const MIN_ZOOM = 0.25;
  const MAX_ZOOM = 8;
  const ZOOM_HINT = '滚轮缩放 · 中键平移 · Ctrl+0 复位';
  const HINTS = {
    rect: '拖动矩形框；点击已有图形可拖动位置',
    arrow: '拖动箭头；点击已有图形可拖动位置',
    mosaic: '拖动要打码的区域；结果直接作用在原图上',
    blur: '拖动要模糊的区域；结果直接作用在原图上',
    pen: '按住拖动自由绘制；松开鼠标结束',
    eraser: '按住拖动擦掉标注',
    crop: '拖出保留区域；裁切会清空已有标注',
    text: '点击画面输入文字，回车确认',
  };

  const S = {
    booted: false,
    busy: false,
    restoring: false,
    base: null,
    baseCtx: null,
    canvas: null,
    bg: null,
    baseRev: 0,
    baseCache: new Map(),
    undo: [],
    toNative: 1,
    dpr: 1,
    tool: 'rect',
    live: null,
    drawing: null,
    panning: null,
    erasing: false,
    erased: false,
    textOpen: false,
    textPoint: null,
  };

  async function call(name, ...args) {
    return window.Snap.call(name, ...args);
  }

  function toast(text, error = false) {
    window.Snap.toast(text, error);
  }

  // ------------------------------------------------------------------
  // 画布 / 背景 / 快照
  // ------------------------------------------------------------------
  function makeBg() {
    const c = S.canvas;
    return new fabric.Image(S.base, {
      left: 0,
      top: 0,
      scaleX: c.getWidth() / S.base.width,
      scaleY: c.getHeight() / S.base.height,
      selectable: false,
      evented: false,
      objectCaching: false,
      lockMovementX: true,
      lockMovementY: true,
    });
  }

  function ensureBg() {
    if (S.bg) {
      S.bg.set({
        scaleX: S.canvas.getWidth() / S.base.width,
        scaleY: S.canvas.getHeight() / S.base.height,
      });
      S.bg.setCoords();
      return S.bg;
    }
    S.bg = makeBg();
    S.canvas.add(S.bg);
    S.bg.sendToBack();
    return S.bg;
  }

  function refreshBackground() {
    if (S.bg) {
      const old = S.bg;
      S.bg = null;
      S.canvas.remove(old);
    }
    ensureBg();
    S.canvas.requestRenderAll();
  }

  function bumpBase() {
    S.baseRev += 1;
    S.baseCache.set(S.baseRev, {
      data: S.base.toDataURL('image/png'),
      w: S.base.width,
      h: S.base.height,
    });
  }

  function pruneBaseCache() {
    const used = new Set(S.undo.map((x) => x.rev));
    used.add(S.baseRev);
    for (const rev of [...S.baseCache.keys()]) {
      if (!used.has(rev)) S.baseCache.delete(rev);
    }
  }

  function pushSnapshot(force = false) {
    if (!S.canvas || S.restoring) return;
    const bg = S.bg;
    if (bg) S.canvas.remove(bg);
    let shapes = '';
    try {
      shapes = JSON.stringify(S.canvas.toJSON());
    } catch (e) {
      shapes = '';
    }
    if (bg) {
      S.canvas.add(bg);
      bg.sendToBack();
      S.canvas.requestRenderAll();
    }
    const top = S.undo[S.undo.length - 1];
    if (!force && top && top.rev === S.baseRev && top.shapes === shapes &&
        top.w === S.canvas.getWidth() && top.h === S.canvas.getHeight()) {
      return;
    }
    S.undo.push({ rev: S.baseRev, shapes, w: S.canvas.getWidth(), h: S.canvas.getHeight() });
    if (S.undo.length > 20) S.undo.shift();
    pruneBaseCache();
    updateUndoButton();
  }

  function updateUndoButton() {
    const btn = $('btnUndo');
    if (btn) btn.disabled = S.restoring || S.undo.length <= 1;
  }

  function restoreSnapshot(snap) {
    const base = S.baseCache.get(snap.rev);
    if (!base) {
      toast('撤销失败：找不到历史图像', true);
      return;
    }
    S.restoring = true;
    removeLive();
    closeTextInput(false);
    if (S.canvas) S.canvas.discardActiveObject();
    updateUndoButton();
    const img = new Image();
    img.onload = () => {
      try {
        if (S.base.width !== base.w || S.base.height !== base.h) {
          S.base.width = base.w;
          S.base.height = base.h;
        }
        S.baseCtx = S.base.getContext('2d');
        S.baseCtx.clearRect(0, 0, base.w, base.h);
        S.baseCtx.drawImage(img, 0, 0);
        S.baseRev = snap.rev;
        S.canvas.setDimensions({ width: snap.w, height: snap.h });
        S.bg = null;
        S.canvas.clear();
        S.canvas.loadFromJSON(snap.shapes, () => {
          S.canvas.selection = false;
          S.canvas.preserveObjectStacking = true;
          ensureBg();
          S.canvas.renderAll();
          S.toNative = S.base.width / Math.max(1, S.canvas.getWidth());
          applyToolSettings();
          S.restoring = false;
          updateUndoButton();
        });
      } catch (e) {
        S.restoring = false;
        updateUndoButton();
        toast('撤销失败', true);
      }
    };
    img.onerror = () => {
      S.restoring = false;
      updateUndoButton();
      toast('撤销失败', true);
    };
    img.src = base.data;
  }

  function undo() {
    if (S.restoring || S.busy || S.undo.length <= 1) return;
    removeLive();
    closeTextInput(false);
    S.undo.pop();
    restoreSnapshot(S.undo[S.undo.length - 1]);
  }

  // ------------------------------------------------------------------
  // 显示尺寸
  // ------------------------------------------------------------------
  function fitCanvasToBase() {
    const frame = $('frame');
    const fw = Math.max(1, frame.clientWidth);
    const fh = Math.max(1, frame.clientHeight);
    const dpr = window.devicePixelRatio || 1;
    const fit = Math.min(1, fw / Math.max(1, S.base.width / dpr),
                         fh / Math.max(1, S.base.height / dpr));
    const dw = Math.max(1, Math.round(S.base.width * fit / dpr));
    const dh = Math.max(1, Math.round(S.base.height * fit / dpr));
    S.canvas.setDimensions({ width: dw, height: dh });
    S.toNative = S.base.width / Math.max(1, S.canvas.getWidth());
    resetZoom();
  }

  function resetZoom() {
    if (!S.canvas) return;
    S.panning = null;
    S.canvas.setViewportTransform([1, 0, 0, 1, 0, 0]);
    S.canvas.requestRenderAll();
  }

  function setZoomAt(screenX, screenY, nextZoom) {
    if (!S.canvas) return;
    const c = S.canvas;
    const zoom = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, nextZoom));
    const vpt = c.viewportTransform.slice();
    const oldZoom = vpt[0] || 1;
    const sceneX = (screenX - vpt[4]) / oldZoom;
    const sceneY = (screenY - vpt[5]) / oldZoom;
    vpt[0] = zoom;
    vpt[3] = zoom;
    vpt[4] = screenX - sceneX * zoom;
    vpt[5] = screenY - sceneY * zoom;
    c.setViewportTransform(vpt);
    c.requestRenderAll();
  }

  function initCanvas(img) {
    S.base = document.createElement('canvas');
    S.base.width = img.naturalWidth;
    S.base.height = img.naturalHeight;
    S.baseCtx = S.base.getContext('2d');
    S.baseCtx.drawImage(img, 0, 0);
    S.baseRev = 0;
    S.baseCache.set(0, {
      data: S.base.toDataURL('image/png'),
      w: S.base.width,
      h: S.base.height,
    });
    S.dpr = window.devicePixelRatio || 1;
    S.canvas = new fabric.Canvas('c', {
      selection: false,
      preserveObjectStacking: true,
      backgroundColor: null,
      enableRetinaScaling: true,
    });
    S.canvas.selection = false;
    S.canvas.preserveObjectStacking = true;
    fitCanvasToBase();
    ensureBg();
    S.canvas.upperCanvasEl.addEventListener('contextmenu', (e) => e.preventDefault());
    bindCanvasEvents();
    $('canvasWrap').classList.add('ready');
    pushSnapshot(true);
    applyToolSettings();
    updateUndoButton();
  }

  // ------------------------------------------------------------------
  // 工具
  // ------------------------------------------------------------------
  function setTool(tool) {
    if (S.busy) return;
    removeLive();
    closeTextInput(true);
    S.tool = tool;
    if (S.canvas) {
      S.canvas.discardActiveObject();
      S.canvas.requestRenderAll();
    }
    applyToolSettings();
  }

  function applyToolSettings() {
    const c = S.canvas;
    if (!c) return;
    c.isDrawingMode = S.tool === 'pen';
    c.skipTargetFind = S.tool === 'eraser';
    if (c.isDrawingMode) {
      const brush = new fabric.PencilBrush(c);
      brush.color = INK;
      brush.width = 3;
      c.freeDrawingBrush = brush;
    }
    const cursor = S.tool === 'eraser' ? 'not-allowed'
      : (S.tool === 'text' ? 'text' : 'crosshair');
    c.defaultCursor = cursor;
    if (c.upperCanvasEl) c.upperCanvasEl.style.cursor = cursor;
    if (c.lowerCanvasEl) c.lowerCanvasEl.style.cursor = cursor;
    document.querySelectorAll('.tool-btn[data-tool]').forEach((b) => {
      b.classList.toggle('active', b.dataset.tool === S.tool);
    });
    const hint = HINTS[S.tool] || '';
    $('toolHint').textContent = hint ? `${hint} · ${ZOOM_HINT}` : ZOOM_HINT;
  }

  // ------------------------------------------------------------------
  // 绘制
  // ------------------------------------------------------------------
  function pointerOf(opt) {
    try {
      return S.canvas.getPointer(opt.e);
    } catch (e) {
      return { x: 0, y: 0 };
    }
  }

  function removeLive() {
    if (S.live && S.canvas) {
      try { S.canvas.remove(S.live); } catch (e) { /* ignore */ }
    }
    S.live = null;
    S.drawing = null;
    if (S.canvas) S.canvas.requestRenderAll();
  }

  function startLive(tool, p) {
    S.drawing = { tool, start: { x: p.x, y: p.y } };
    let obj;
    if (tool === 'arrow') {
      obj = new fabric.Line([p.x, p.y, p.x, p.y], {
        stroke: INK, strokeWidth: 2, selectable: false, evented: false,
        objectCaching: false,
      });
    } else {
      obj = new fabric.Rect({
        left: p.x, top: p.y, width: 0, height: 0,
        fill: 'rgba(0,0,0,0)',
        stroke: INK, strokeWidth: 2,
        strokeDashArray: tool === 'rect' ? null : [4, 3],
        selectable: false, evented: false, objectCaching: false,
      });
    }
    obj.excludeFromExport = true;
    S.live = obj;
    S.canvas.add(obj);
    S.canvas.requestRenderAll();
  }

  function updateLive(p) {
    if (!S.live || !S.drawing) return;
    const s = S.drawing.start;
    if (S.drawing.tool === 'arrow') {
      S.live.set({ x1: s.x, y1: s.y, x2: p.x, y2: p.y });
    } else {
      S.live.set({
        left: Math.min(s.x, p.x),
        top: Math.min(s.y, p.y),
        width: Math.abs(p.x - s.x),
        height: Math.abs(p.y - s.y),
      });
    }
    S.live.setCoords();
    S.canvas.requestRenderAll();
  }

  function addRect(rect) {
    const left = Math.min(rect.x1, rect.x2);
    const top = Math.min(rect.y1, rect.y2);
    const width = Math.abs(rect.x2 - rect.x1);
    const height = Math.abs(rect.y2 - rect.y1);
    const obj = new fabric.Rect({
      left, top, width, height,
      fill: 'rgba(0,0,0,0)',
      stroke: INK, strokeWidth: 2.6,
      selectable: true, evented: true,
      objectCaching: false,
    });
    S.canvas.add(obj);
    pushSnapshot();
  }

  function addArrow(x1, y1, x2, y2) {
    const dx = x2 - x1;
    const dy = y2 - y1;
    const len = Math.hypot(dx, dy);
    if (len < 6) return;
    const angle = Math.atan2(dy, dx) * 180 / Math.PI;
    const headLen = Math.min(18, Math.max(10, len * 0.3));
    const headW = Math.max(9, headLen * 0.62);
    const cx = x2 - (dx / len) * (headLen / 2);
    const cy = y2 - (dy / len) * (headLen / 2);
    const line = new fabric.Line([x1, y1, x2, y2], {
      stroke: INK, strokeWidth: 3, strokeLineCap: 'round',
      selectable: false, evented: false,
    });
    const head = new fabric.Triangle({
      left: cx, top: cy, width: headW, height: headLen,
      fill: INK, originX: 'center', originY: 'center', angle: angle + 90,
      selectable: false, evented: false,
    });
    const obj = new fabric.Group([line, head], {
      selectable: true, evented: true, objectCaching: false,
    });
    S.canvas.add(obj);
    pushSnapshot();
  }

  function addText(point, text) {
    const obj = new fabric.IText(text, {
      left: point.x, top: point.y,
      fill: INK,
      fontSize: 20,
      fontFamily: 'Microsoft YaHei UI, Segoe UI, sans-serif',
      fontWeight: '500',
      selectable: true, evented: true,
      objectCaching: false,
    });
    S.canvas.add(obj);
    pushSnapshot();
  }

  // ---- 马赛克 / 模糊 ----
  function nativeRect(rect) {
    const k = S.toNative;
    let x0 = Math.round(Math.min(rect.x1, rect.x2) * k);
    let y0 = Math.round(Math.min(rect.y1, rect.y2) * k);
    let x1 = Math.round(Math.max(rect.x1, rect.x2) * k);
    let y1 = Math.round(Math.max(rect.y1, rect.y2) * k);
    x0 = Math.max(0, Math.min(x0, S.base.width));
    y0 = Math.max(0, Math.min(y0, S.base.height));
    x1 = Math.max(0, Math.min(x1, S.base.width));
    y1 = Math.max(0, Math.min(y1, S.base.height));
    return { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
  }

  function pixelate(rect, mode) {
    const r = nativeRect(rect);
    if (r.w < 2 || r.h < 2) return;
    const base = S.base;
    const ctx = S.baseCtx;
    if (mode === 'mosaic') {
      const sw = Math.max(1, Math.floor(r.w / 12));
      const sh = Math.max(1, Math.floor(r.h / 12));
      const small = document.createElement('canvas');
      small.width = sw;
      small.height = sh;
      const sctx = small.getContext('2d');
      sctx.imageSmoothingEnabled = true;
      sctx.drawImage(base, r.x, r.y, r.w, r.h, 0, 0, sw, sh);
      ctx.save();
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(small, 0, 0, sw, sh, r.x, r.y, r.w, r.h);
      ctx.restore();
    } else {
      const radius = 7;
      const margin = radius * 2;
      const sx = Math.max(0, r.x - margin);
      const sy = Math.max(0, r.y - margin);
      const ex = Math.min(base.width, r.x + r.w + margin);
      const ey = Math.min(base.height, r.y + r.h + margin);
      const ew = ex - sx;
      const eh = ey - sy;
      const tmp = document.createElement('canvas');
      tmp.width = ew;
      tmp.height = eh;
      const tctx = tmp.getContext('2d');
      try {
        tctx.filter = `blur(${radius}px)`;
      } catch (e) { /* ignore */ }
      tctx.drawImage(base, sx, sy, ew, eh, 0, 0, ew, eh);
      tctx.filter = 'none';
      ctx.drawImage(tmp, r.x - sx, r.y - sy, r.w, r.h, r.x, r.y, r.w, r.h);
    }
    bumpBase();
    refreshBackground();
    pushSnapshot();
  }

  function cropBase(rect) {
    const r = nativeRect(rect);
    if (r.w < 12 || r.h < 12) return;
    const tmp = document.createElement('canvas');
    tmp.width = r.w;
    tmp.height = r.h;
    tmp.getContext('2d').drawImage(S.base, r.x, r.y, r.w, r.h, 0, 0, r.w, r.h);
    S.base.width = r.w;
    S.base.height = r.h;
    S.baseCtx = S.base.getContext('2d');
    S.baseCtx.drawImage(tmp, 0, 0);
    // 裁切清空已有标注（与原版一致）
    if (S.bg) {
      S.canvas.remove(S.bg);
      S.bg = null;
    }
    for (const obj of [...S.canvas.getObjects()]) S.canvas.remove(obj);
    S.canvas.discardActiveObject();
    fitCanvasToBase();
    ensureBg();
    bumpBase();
    S.canvas.requestRenderAll();
    pushSnapshot();
  }

  function eraseAt(p) {
    if (!S.canvas) return;
    const list = S.canvas.getObjects().filter((o) => o !== S.bg && o !== S.live);
    for (const obj of list) {
      try {
        if (obj.containsPoint(p)) {
          S.canvas.remove(obj);
          S.erased = true;
        }
      } catch (e) { /* ignore */ }
    }
    if (S.erased) S.canvas.requestRenderAll();
  }

  // ---- 文字输入 ----
  function openTextInput(point, ev) {
    if (S.textOpen) return;
    S.textOpen = true;
    S.textPoint = { x: point.x, y: point.y };
    const input = $('textInput');
    const frame = $('frame');
    const rect = frame.getBoundingClientRect();
    const left = Math.max(4, Math.min((ev.clientX - rect.left), rect.width - 210));
    const top = Math.max(4, Math.min((ev.clientY - rect.top), rect.height - 38));
    input.style.left = `${left}px`;
    input.style.top = `${top}px`;
    input.value = '';
    input.hidden = false;
    // Fabric 处理完这次 mousedown 后可能重新抢焦点，延后一拍再聚焦。
    setTimeout(() => {
      if (S.textOpen && !input.hidden) input.focus();
    }, 0);
  }

  function closeTextInput(commit) {
    if (!S.textOpen) return;
    const input = $('textInput');
    const val = input.value.trim();
    const point = S.textPoint;
    S.textOpen = false;
    S.textPoint = null;
    input.hidden = true;
    input.value = '';
    if (commit && val && point) addText(point, val);
  }

  // ------------------------------------------------------------------
  // Fabric 事件
  // ------------------------------------------------------------------
  function bindCanvasEvents() {
    const wrap = $('canvasWrap');
    wrap.addEventListener('wheel', (e) => {
      e.preventDefault();
      e.stopPropagation();
      if (!S.canvas || S.busy || S.restoring) return;
      const rect = S.canvas.upperCanvasEl.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const y = e.clientY - rect.top;
      const unit = e.deltaMode === 1 ? 16
        : (e.deltaMode === 2 ? S.canvas.getHeight() : 1);
      const factor = Math.exp(-e.deltaY * unit * 0.0015);
      setZoomAt(x, y, S.canvas.getZoom() * factor);
    }, { passive: false, capture: true });

    wrap.addEventListener('mousedown', (e) => {
      if (e.button !== 1 || !S.canvas || S.busy || S.restoring) return;
      e.preventDefault();
      e.stopPropagation();
      S.panning = { x: e.clientX, y: e.clientY };
      if (S.canvas.upperCanvasEl) S.canvas.upperCanvasEl.style.cursor = 'grabbing';
      if (S.canvas.lowerCanvasEl) S.canvas.lowerCanvasEl.style.cursor = 'grabbing';
    }, true);

    const onPanMove = (e) => {
      if (!S.panning || !S.canvas) return;
      const dx = e.clientX - S.panning.x;
      const dy = e.clientY - S.panning.y;
      if (!dx && !dy) return;
      S.panning.x = e.clientX;
      S.panning.y = e.clientY;
      const vpt = S.canvas.viewportTransform.slice();
      vpt[4] += dx;
      vpt[5] += dy;
      S.canvas.setViewportTransform(vpt);
      S.canvas.requestRenderAll();
    };
    const onPanEnd = (e) => {
      if (!S.panning) return;
      if (e && e.type === 'mouseup' && e.button !== 1) return;
      S.panning = null;
      if (S.canvas) applyToolSettings();
    };
    window.addEventListener('mousemove', onPanMove);
    window.addEventListener('mouseup', onPanEnd);
    window.addEventListener('blur', () => onPanEnd({ type: 'blur' }));

    S.canvas.on('mouse:down', (opt) => {
      if (S.restoring || S.busy) return;
      const ev = opt.e || {};
      if (ev.button !== undefined && ev.button !== 0) return;
      if (S.textOpen) closeTextInput(true);
      const p = pointerOf(opt);
      if (S.tool === 'eraser') {
        S.erasing = true;
        S.erased = false;
        eraseAt(p);
        return;
      }
      if (opt.target) return; // 点到已有标注，交给 Fabric 拖动 / 编辑
      if (S.tool === 'pen') return;
      if (S.tool === 'text') {
        if (ev.preventDefault) ev.preventDefault();
        openTextInput(p, ev);
        return;
      }
      S.canvas.discardActiveObject();
      startLive(S.tool, p);
    });

    S.canvas.on('mouse:move', (opt) => {
      if (S.restoring || S.busy) return;
      const p = pointerOf(opt);
      if (S.erasing) {
        eraseAt(p);
        return;
      }
      if (S.live) {
        const ev = opt.e || {};
        if (ev.buttons !== undefined && (ev.buttons & 1) === 0) return;
        updateLive(p);
      }
    });

    S.canvas.on('mouse:up', () => {
      if (S.erasing) {
        S.erasing = false;
        if (S.erased) {
          S.erased = false;
          pushSnapshot();
        }
        return;
      }
      if (!S.live || !S.drawing) return;
      const live = S.live;
      const drawing = S.drawing;
      const tool = drawing.tool;
      const s = drawing.start;
      const r = {
        x1: live.left,
        y1: live.top,
        x2: live.left + (live.width || 0),
        y2: live.top + (live.height || 0),
      };
      const dx = Math.abs(live.width || 0);
      const dy = Math.abs(live.height || 0);
      const arrowLen = tool === 'arrow'
        ? Math.hypot((live.x2 || 0) - (live.x1 || 0), (live.y2 || 0) - (live.y1 || 0))
        : 0;
      const arrowStart = { x: live.x1, y: live.y1 };
      const arrowEnd = { x: live.x2, y: live.y2 };
      S.live = null;
      S.drawing = null;
      S.canvas.remove(live);
      if (tool === 'rect') {
        if (dx >= 4 && dy >= 4) addRect(r);
      } else if (tool === 'arrow') {
        if (arrowLen >= 6) addArrow(arrowStart.x, arrowStart.y, arrowEnd.x, arrowEnd.y);
      } else if (tool === 'mosaic' || tool === 'blur') {
        if (dx >= 4 && dy >= 4) pixelate(r, tool);
      } else if (tool === 'crop') {
        if (dx >= 4 && dy >= 4) cropBase(r);
      }
      S.canvas.requestRenderAll();
    });

    S.canvas.on('path:created', (opt) => {
      if (opt && opt.path) {
        opt.path.selectable = true;
        opt.path.evented = true;
        opt.path.objectCaching = false;
      }
      pushSnapshot();
    });
    S.canvas.on('object:modified', () => pushSnapshot());
    S.canvas.on('text:editing:exited', () => pushSnapshot());
  }

  // ------------------------------------------------------------------
  // 底部按钮 / 快捷键
  // ------------------------------------------------------------------
  async function applyAnnotation() {
    if (S.busy || S.restoring || !S.canvas) return;
    S.busy = true;
    removeLive();
    closeTextInput(true);
    const active = S.canvas.getActiveObject();
    if (active && active.exitEditing) {
      try { active.exitEditing(); } catch (e) { /* ignore */ }
    }
    S.canvas.discardActiveObject();
    S.canvas.requestRenderAll();
    $('btnApply').disabled = true;
    $('btnCancel').disabled = true;
    let data = '';
    const vpt = S.canvas.viewportTransform
      ? S.canvas.viewportTransform.slice() : null;
    try {
      if (vpt) S.canvas.setViewportTransform([1, 0, 0, 1, 0, 0]);
      data = S.canvas.toDataURL({ format: 'png', multiplier: S.toNative });
    } catch (e) {
      toast('导出图片失败', true);
      S.busy = false;
      $('btnApply').disabled = false;
      $('btnCancel').disabled = false;
      return;
    } finally {
      if (vpt) {
        S.canvas.setViewportTransform(vpt);
        S.canvas.requestRenderAll();
      }
    }
    const res = await call('apply', data, 'apply');
    if (!res || res.ok === false) {
      toast((res && res.error) || '应用标注失败', true);
      S.busy = false;
      $('btnApply').disabled = false;
      $('btnCancel').disabled = false;
    }
  }

  function cancelAnnotation() {
    closeTextInput(false);
    call('cancel');
  }

  function bindUi() {
    $('btnClose').addEventListener('click', cancelAnnotation);
    $('btnCancel').addEventListener('click', cancelAnnotation);
    $('btnApply').addEventListener('click', applyAnnotation);
    $('btnUndo').addEventListener('click', undo);
    document.querySelectorAll('.tool-btn[data-tool]').forEach((btn) => {
      btn.addEventListener('click', () => setTool(btn.dataset.tool));
    });

    const input = $('textInput');
    input.addEventListener('keydown', (e) => {
      e.stopPropagation();
      if (e.key === 'Enter') {
        e.preventDefault();
        closeTextInput(true);
      } else if (e.key === 'Escape') {
        e.preventDefault();
        closeTextInput(false);
      }
    });
    document.addEventListener('keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === '0' && !S.textOpen) {
        e.preventDefault();
        resetZoom();
      } else if (e.key === 'Escape' && !S.textOpen) {
        e.preventDefault();
        cancelAnnotation();
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z' && !S.textOpen) {
        e.preventDefault();
        undo();
      } else if ((e.key === 'Delete' || e.key === 'Backspace') && !S.textOpen && S.canvas) {
        const obj = S.canvas.getActiveObject();
        if (obj && obj !== S.bg && !obj.isEditing) {
          e.preventDefault();
          S.canvas.remove(obj);
          S.canvas.discardActiveObject();
          S.canvas.requestRenderAll();
          pushSnapshot();
        }
      }
    });
  }

  // ------------------------------------------------------------------
  // 启动
  // ------------------------------------------------------------------
  async function boot() {
    if (S.booted) return;
    S.booted = true;
    await window.Snap.initAppearance();
    bindUi();
    const info = await call('init');
    if (!info || info.ok === false || !info.image) {
      toast('没有可标注的图片', true);
      call('cancel');
      return;
    }
    if (info.tool && Object.prototype.hasOwnProperty.call(HINTS, info.tool)) {
      S.tool = info.tool;
    }
    if (info.hint) $('footHint').textContent = info.hint;
    await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    const img = new Image();
    img.onload = () => initCanvas(img);
    img.onerror = () => {
      toast('标注图片加载失败', true);
      call('cancel');
    };
    img.src = info.image;
  }

  window.addEventListener('pywebviewready', boot);
  if (window.pywebview && window.pywebview.api) boot();
})();
