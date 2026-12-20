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

  let zoom = 1, panX = 0, panY = 0, slide = 0, count = 1, request = 0, closeTimer;
  function transform() {
    const limitX = (zoom-1)*innerWidth/2;
    const limitY = (zoom-1)*innerHeight/2;
    panX = Math.max(-limitX,Math.min(limitX,panX));
    panY = Math.max(-limitY,Math.min(limitY,panY));
    img.style.transform = 'translate('+panX+'px,'+panY+'px) scale('+zoom+')';
  }
  function reset() {
    zoom=1;
    panX=panY=0;
    transform();
  }
  async function changeSlide(step) {
    if (count < 2) return;
    const token=++request;
    const next=(slide+step+count)%count;
    const data=await window.Snap.call('slide',next);
    if (!data?.ok || token!==request || data.token!==S.token) return;
    const image=new Image();
    image.src=data.image;
    try { await image.decode(); } catch { return; }
    if (token!==request) return;
    slide=next;
    img.src=data.image;
    reset();
    hint.textContent=(slide+1)+' / '+count;
    hint.classList.remove('hide');
    clearTimeout(S.hintTimer);
    S.hintTimer=setTimeout(()=>hint.classList.add('hide'),1600);
  }
  function bind() {
    document.addEventListener('wheel',e=>{
      e.preventDefault();
      const before=zoom;
      zoom=Math.min(8,Math.max(1,zoom*Math.exp(-e.deltaY*.0018)));
      const factor=zoom/before;
      panX=panX*factor+(e.clientX-innerWidth/2)*(1-factor);
      panY=panY*factor+(e.clientY-innerHeight/2)*(1-factor);
      transform();
    },{passive:false});
    document.addEventListener('dblclick',()=>{ clearTimeout(closeTimer); reset(); });
    document.addEventListener('keydown',e=>{
      if (e.key==='ArrowLeft') changeSlide(-1);
      if (e.key==='ArrowRight') changeSlide(1);
    });
    const surface = document.body;
    let gesture = null;
    let moving = false;
    let pending = null;

    async function moveWindow() {
      if (moving) return;
      moving = true;
      try {
        while (pending) {
          const { x, y } = pending;
          pending = null;
          await window.Snap.call('drag', x, y);
        }
      } finally {
        moving = false;
      }
    }

    surface.addEventListener('pointerdown', (e) => {
      if (e.button !== 0 || !e.isPrimary) return;
      clearTimeout(closeTimer);
      surface.setPointerCapture(e.pointerId);
      gesture = {
        panX, panY, id: e.pointerId, startX: e.screenX, startY: e.screenY, dragged: false,
        x: Math.round(e.clientX * window.devicePixelRatio),
        y: Math.round(e.clientY * window.devicePixelRatio),
      };
    });
    surface.addEventListener('pointermove', (e) => {
      if (!gesture || gesture.id !== e.pointerId) return;
      if (!gesture.dragged &&
          Math.hypot(e.screenX - gesture.startX, e.screenY - gesture.startY) < 5) return;
      gesture.dragged = true;
      if (zoom>1) {
        panX=gesture.panX+e.screenX-gesture.startX;
        panY=gesture.panY+e.screenY-gesture.startY;
        transform();
        return;
      }
      pending = gesture;
      moveWindow();
    });
    surface.addEventListener('pointerup', (e) => {
      if (!gesture || gesture.id !== e.pointerId) return;
      if (!gesture.dragged && e.detail < 2) closeTimer=setTimeout(close,300);
      gesture = null;
    });
    surface.addEventListener('lostpointercapture', () => { gesture = null; });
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
      slide=data.index || 0;
      count=data.count || 1;
      hint.textContent='滚轮缩放 · 拖动移动 · 双击复位 · 单击关闭'+(count>1?' · ← → 切换':'');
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
        // 图片加载成功时仍可交给浏览器绘制。
      }
      img.hidden = false;
      if (loading) loading.hidden = true;
      // 隐藏的 WebView 不一定执行动画帧回调。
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
