/* 截问 SnapAsk · 提问条（Web） */
(() => {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const q = $('q');
  const btnAsk = $('btnAsk');
  const presetsEl = $('presets');
  const presetsRow = $('presetsRow');
  const personaSel = $('persona');
  const targetSel = $('target');
  const personaField = $('personaField');
  const targetField = $('targetField');
  const personaText = $('personaText');
  const targetText = $('targetText');
  const panel = $('panel');
  const previewBox = $('previewBox');
  const previewImg = $('previewImg');
  const previewText = $('previewText');
  const srcTag = $('srcTag');

  const S = {
    st: null,
    booted: false,
    panelBusy: false,
    panelSeq: 0,
    asking: false,
    panelKind: null,
    seq: 0,
    idleTimer: null,
    lastActivity: performance.now(),
    pointerInside: false,
    popover: null,
    previewOpen: false,
    menuTicket: 0,
    menuClosedAt: 0,
    menuClosedKind: '',
  };

  const SOURCE_LABEL = {
    capture: '截图', clip_image: '剪贴板图片', clip_text: '剪贴板文字', text: '文字',
  };

  async function call(name, ...args) {
    return window.Snap.call(name, ...args);
  }

  function toast(text, error = false) {
    window.Snap.toast(text, error);
  }

  function make(tag, cls, text) {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text !== undefined) el.textContent = text;
    return el;
  }

  function fieldFor(kind) {
    if (kind === 'persona') {
      return { select: personaSel, button: personaField, text: personaText, label: '人格' };
    }
    if (kind === 'target') {
      return { select: targetSel, button: targetField, text: targetText, label: '译至' };
    }
    return null;
  }

  function syncMiniFields() {
    for (const kind of ['persona', 'target']) {
      const f = fieldFor(kind);
      if (!f || !f.button) continue;
      const sel = f.select;
      const opt = sel && sel.selectedIndex >= 0 ? sel.options[sel.selectedIndex] : null;
      if (f.text) f.text.textContent = (opt && opt.textContent) || (sel && sel.value) || '';
      f.button.disabled = !!(sel && sel.disabled);
      f.button.setAttribute('aria-expanded', S.popover === kind ? 'true' : 'false');
    }
  }

  function recentBlurMenuClose(kind) {
    if (S.menuClosedKind !== kind) return false;
    if (performance.now() - S.menuClosedAt > 220) return false;
    S.menuClosedKind = '';
    return true;
  }

  async function closeSelectMenu(opts = {}) {
    if (!S.popover) return;
    const kind = S.popover;
    S.popover = null;
    S.menuTicket++;
    syncMiniFields();
    touch();
    const f = fieldFor(kind);
    if (opts.focusTrigger && f && f.button) f.button.focus({ preventScroll: true });
    await call('close_menu', opts.reason || 'askbar');
  }

  async function openSelectMenu(kind) {
    const f = fieldFor(kind);
    if (!f || !f.select || !f.button || f.select.disabled) return;
    if (S.popover === kind) {
      await closeSelectMenu({ focusTrigger: true, reason: 'toggle' });
      return;
    }
    if (S.popover) await closeSelectMenu({ reason: 'switch' });
    const ticket = ++S.menuTicket;
    S.popover = kind;
    syncMiniFields();
    touch();
    const rect = f.button.getBoundingClientRect();
    const res = await call('open_menu', kind, {
      left: rect.left, top: rect.top, right: rect.right, bottom: rect.bottom,
    });
    if (ticket !== S.menuTicket) return;
    if (!res || !res.ok) {
      if (S.popover === kind) {
        S.popover = null;
        syncMiniFields();
      }
      if (res && res.error) toast(res.error, true);
    }
  }

  function applyMenuClosed(kind, reason) {
    if (reason === 'blur' && kind) {
      S.menuClosedKind = kind;
      S.menuClosedAt = performance.now();
    }
    if (!S.popover) return;
    if (kind && S.popover !== kind) return;
    const f = fieldFor(S.popover);
    S.popover = null;
    S.menuTicket++;
    syncMiniFields();
    touch();
    if ((reason === 'escape' || reason === 'tab') && f && f.button) {
      f.button.focus({ preventScroll: true });
    }
  }

  function applyMenuChoose(kind, value) {
    if (S.popover && S.popover !== kind) return;
    const f = fieldFor(kind);
    if (!f || !f.select) return;
    S.popover = null;
    S.menuTicket++;
    syncMiniFields();
    touch();
    if (f.select.value !== value) {
      f.select.value = value;
      f.select.dispatchEvent(new Event('change', { bubbles: true }));
    }
    if (f.button) f.button.focus({ preventScroll: true });
  }

  function touch() {
    S.lastActivity = performance.now();
  }

  async function resizeWindow() {
    await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    const bar = $('bar');
    if (!bar || !S.st) return;
    const h = Math.ceil(bar.getBoundingClientRect().height);
    if (h > 40) await call('resize', h);
  }

  function showLongshotMenu() {
    if (S.panelBusy || S.asking) return;
    if (S.panelKind === 'longshot') {
      closePanel();
      return;
    }
    const wrap = make('div');
    const head = make('div', 'panel-head');
    const kind = make('span', 'panel-kind', '滚动长截图');
    kind.appendChild(make('span', 'dim', '选择最多截几屏'));
    head.appendChild(kind);
    wrap.appendChild(head);
    const row = make('div', 'ls-options');
    const cur = Number((S.st && S.st.longshot_max) || 8);
    for (const [label, frames] of [['3 屏', 3], ['6 屏', 6],
                                    ['8 屏', 8], ['到底为止', 24]]) {
      const btn = make('button', 'panel-btn' + (frames === cur ? ' accent' : ''), label);
      btn.type = 'button';
      btn.addEventListener('click', async () => {
        closePanel();
        const res = await call('longshot', frames);
        if (res && res.error) toast(res.error, true);
      });
      row.appendChild(btn);
    }
    wrap.appendChild(row);
    openPanel(wrap, 'longshot');
  }

  function waitImage(img, src, timeout = 1200) {
    return new Promise((resolve) => {
      let done = false;
      const finish = () => {
        if (done) return;
        done = true;
        resolve();
      };
      img.onload = finish;
      img.onerror = finish;
      const timer = setTimeout(finish, timeout);
      img.onload = () => { clearTimeout(timer); finish(); };
      img.onerror = () => { clearTimeout(timer); finish(); };
      img.src = src || '';
    });
  }

  const setFlowBusy = window.attachPromptFlow(q);

  function setPanelBusy(on) {
    setFlowBusy(!!on);
    S.panelBusy = !!on;
    for (const id of ['btnTranslate', 'btnOcr']) {
      const el = $(id);
      if (el && !el.hidden) el.disabled = S.panelBusy;
    }
    targetSel.disabled = S.panelBusy;
    if (S.panelBusy && S.popover === 'target') closeSelectMenu({ reason: 'busy' });
    syncMiniFields();
    q.disabled = S.panelBusy || !S.st;
    btnAsk.disabled = S.panelBusy || !S.st || S.asking;
  }

  function closePanel() {
    ++S.panelSeq;
    if (S.panelBusy) {
      setPanelBusy(false);
      touch();
      q.focus();
    }
    panel.hidden = true;
    panel.innerHTML = '';
    S.panelKind = null;
    syncToolActive();
    if (S.st) resizeWindow();
  }

  function openPanel(node, kind) {
    closeSelectMenu({ reason: 'panel' });
    panel.innerHTML = '';
    panel.appendChild(node);
    panel.hidden = false;
    S.panelKind = kind;
    syncToolActive();
    resizeWindow();
  }

  function syncToolActive() {
    const active = S.panelKind === 'translate' ? 'btnTranslate'
      : (S.panelKind === 'ocr' ? 'btnOcr'
        : (S.panelKind === 'longshot' ? 'btnLongshot' : ''));
    for (const id of ['btnTranslate', 'btnOcr', 'btnLongshot']) {
      const btn = $(id);
      if (btn) btn.classList.toggle('active', id === active);
    }
  }

  function footerActions(extra) {
    const actions = make('div', 'panel-actions');
    for (const item of extra || []) {
      const btn = make('button', 'panel-btn' + (item.accent ? ' accent' : ''), item.label);
      btn.type = 'button';
      btn.addEventListener('click', item.onClick);
      actions.appendChild(btn);
    }
    return actions;
  }

  function explainQuestion() {
    const textMode = S.st && S.st.mode === 'text';
    return textMode
      ? '请结合这段文字进一步解释：它的背景、出处、可能的问题或相关知识点。'
      : '请结合这张截图进一步解释：它的背景、出处、可能的问题或相关知识点。';
  }

  function copyAsync(text, okMessage) {
    window.Snap.copy(text).then((ok) => {
      if (ok) toast(okMessage || '已复制');
      else toast('复制失败', true);
    });
  }

  function showLoading(kind, text) {
    const wrap = make('div');
    const head = make('div', 'panel-head');
    const title = make('span', 'panel-kind', text);
    head.appendChild(title);
    head.appendChild(footerActions([{ label: '取消', onClick: closePanel }]));
    const row = make('div', 'panel-loading');
    row.appendChild(make('span', 'spinner'));
    row.appendChild(make('span', '', text));
    wrap.appendChild(head);
    wrap.appendChild(row);
    openPanel(wrap, kind);
  }

  function showPanelError(kind, text) {
    const wrap = make('div');
    const head = make('div', 'panel-head');
    head.appendChild(make('span', 'panel-kind', kind === 'translate' ? '翻译' : '识别文字'));
    head.appendChild(footerActions([{ label: '关闭', onClick: closePanel }]));
    wrap.appendChild(head);
    wrap.appendChild(make('div', 'panel-error', text || '请求失败'));
    openPanel(wrap, kind);
  }

  function showTranslation(res) {
    const wrap = make('div');
    const head = make('div', 'panel-head');
    const kind = make('span', 'panel-kind');
    kind.appendChild(document.createTextNode('翻译'));
    const dim = make('span', 'dim', res.lang || '');
    kind.appendChild(dim);
    head.appendChild(kind);
    head.appendChild(footerActions([
      { label: '复制原文', onClick: () => copyAsync(res.original || '', '已复制原文') },
      { label: '复制译文', accent: true, onClick: () => copyAsync(res.translation || '', '已复制译文') },
      { label: '继续解释', onClick: () => call('explain', explainQuestion()) },
      { label: '关闭', onClick: closePanel },
    ]));
    const body = make('div', 'panel-body');
    const c1 = make('div', 'panel-col');
    c1.appendChild(make('div', 'panel-label', '原文'));
    c1.appendChild(make('pre', 'panel-text', res.original || '（没有识别到原文）'));
    const c2 = make('div', 'panel-col');
    c2.appendChild(make('div', 'panel-label', '译文'));
    c2.appendChild(make('pre', 'panel-text', res.translation || ''));
    body.appendChild(c1);
    body.appendChild(c2);
    wrap.appendChild(head);
    wrap.appendChild(body);
    openPanel(wrap, 'translate');
  }

  function showOcr(res) {
    const wrap = make('div');
    const head = make('div', 'panel-head');
    head.appendChild(make('span', 'panel-kind', '识别文字'));
    const formulas = Array.isArray(res.formulas) ? res.formulas.filter(Boolean) : [];
    const actions = [
      { label: '复制文字', accent: true, onClick: () => copyAsync(res.text || '', '已复制文字') },
      { label: '继续解释', onClick: () => call('explain', explainQuestion()) },
      { label: '关闭', onClick: closePanel },
    ];
    head.appendChild(footerActions(actions));
    const body = make('div', 'panel-body');
    const col = make('div', 'panel-col single');
    col.appendChild(make('div', 'panel-label', formulas.length ? '文字（公式位置为占位符）' : '文字'));
    col.appendChild(make('pre', 'panel-text', res.text || ''));
    if (formulas.length) {
      col.appendChild(make('div', 'panel-label', '公式 LaTeX'));
      formulas.forEach((latex, i) => {
        const row = make('div', 'latex-row');
        row.appendChild(make('code', '', latex));
        const btn = make('button', 'panel-btn', '复制');
        btn.type = 'button';
        btn.addEventListener('click', () => copyAsync(latex, `已复制公式 ${i + 1}`));
        row.appendChild(btn);
        col.appendChild(row);
      });
    }
    body.appendChild(col);
    wrap.appendChild(head);
    wrap.appendChild(body);
    openPanel(wrap, 'ocr');
  }

  async function runPanel(kind) {
    if (!S.st || S.panelBusy || S.asking) return;
    const token = ++S.panelSeq;
    const translate = kind === 'translate';
    touch();
    panel.classList.remove('stale');
    showLoading(kind, translate ? '正在翻译…' : '正在识别文字…');
    setPanelBusy(true);
    const res = await (translate ? call('translate', targetSel.value) : call('ocr'));
    // Cancel and item replacement both invalidate a pending response.
    if (token !== S.panelSeq) return;
    setPanelBusy(false);
    touch();
    if (!res || res.error) {
      showPanelError(kind, (res && res.error) || (translate ? '翻译失败' : '识别失败'));
    } else if (translate) {
      showTranslation(res);
    } else {
      showOcr(res);
    }
  }

  function doTranslate() { return runPanel('translate'); }
  function doOcr() { return runPanel('ocr'); }

  async function ask(text) {
    if (!S.st || S.asking || S.panelBusy) return;
    S.asking = true;
    q.disabled = true;
    btnAsk.disabled = true;
    const token = S.seq;
    const res = await call('ask', text !== undefined ? text : q.value);
    if (token !== S.seq) return;
    S.asking = false;
    q.disabled = false;
    btnAsk.disabled = false;
    if (res && res.error) {
      toast(res.error, true);
      q.focus();
    } else if (res && res.ok) {
      q.value = '';
    }
    touch();
  }

  async function applyState(st) {
    const token = ++S.seq;
    S.st = st || null;
    window.__resetTint();
    setFlowBusy(false);
    S.panelBusy = false;
    S.asking = false;
    closeSelectMenu({ reason: 'state' });
    closePanel();
    touch();
    if (!S.st) {
      q.value = '';
      q.disabled = true;
      previewImg.removeAttribute('src');
      previewText.textContent = '';
      btnAsk.disabled = true;
      if (presetsRow) presetsRow.hidden = true;
      syncPreviewBox(false);
      return;
    }
    const mode = st.mode || 'image';
    syncPreviewBox(mode === 'image' && !!st.image);
    srcTag.textContent = SOURCE_LABEL[st.source] || (mode === 'text' ? '文字' : '截图');
    q.value = '';
    q.disabled = false;
    btnAsk.disabled = false;
    q.placeholder = '问点什么…（留空则用默认问题）';

    // 预设
    presetsEl.innerHTML = '';
    for (const p of st.presets || []) {
      if (!p) continue;
      const btn = make('button', 'preset', p);
      btn.type = 'button';
      btn.title = p;
      btn.addEventListener('click', () => {
        q.value = p;
        ask(p);
      });
      presetsEl.appendChild(btn);
    }
    if (presetsRow) presetsRow.hidden = presetsEl.childElementCount === 0;

    // 人格 / 译文语言
    personaSel.innerHTML = '';
    for (const name of st.personas || []) {
      const opt = document.createElement('option');
      opt.value = name;
      opt.textContent = name;
      personaSel.appendChild(opt);
    }
    personaSel.value = st.persona || '';
    targetSel.innerHTML = '';
    for (const t of st.targets || []) {
      const opt = document.createElement('option');
      opt.value = t;
      opt.textContent = t;
      targetSel.appendChild(opt);
    }
    targetSel.value = st.target || '自动';
    personaSel.disabled = false;
    targetSel.disabled = false;
    syncMiniFields();

    // 按钮可用性
    $('btnOcr').hidden = !st.can_ocr;
    $('btnAnnotate').hidden = !st.can_annotate;
    $('btnPin').hidden = !st.can_pin;
    $('btnLongshot').hidden = !st.can_longshot;
    for (const id of ['btnTranslate', 'btnOcr', 'btnAnnotate', 'btnPin', 'btnLongshot']) {
      $(id).disabled = S.panelBusy;
    }

    // 预览
    if (mode === 'image' && st.image) {
      previewBox.classList.remove('text');
      previewText.hidden = true;
      previewImg.hidden = false;
      await waitImage(previewImg, st.image);
    } else {
      previewBox.classList.add('text');
      previewImg.hidden = true;
      previewText.hidden = false;
      previewText.textContent = st.text || '';
    }
    if (token !== S.seq) return;
    await resizeWindow();
    if (token !== S.seq) return;
    if (!S.panelBusy && !S.asking) q.focus();
    await call('image_loaded');
  }

  function syncPreviewBox(enabled) {
    if (!previewBox) return;
    previewBox.classList.toggle('zoomable', !!enabled);
    if (enabled) {
      previewBox.tabIndex = 0;
      previewBox.setAttribute('role', 'button');
      previewBox.setAttribute('aria-label', '查看截图大图');
      previewBox.title = '点击查看大图';
    } else {
      previewBox.removeAttribute('tabindex');
      previewBox.removeAttribute('role');
      previewBox.removeAttribute('aria-label');
      previewBox.removeAttribute('title');
    }
  }

  async function openImagePreview() {
    if (!S.st || S.st.mode !== 'image' || !S.st.image) return;
    touch();
    const res = await call('preview');
    if (res && res.error) toast(res.error, true);
  }

  function bind() {
    btnAsk.addEventListener('click', () => ask());
    q.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.isComposing) {
        e.preventDefault();
        ask();
      }
    });

    $('btnTranslate').addEventListener('click', doTranslate);
    $('btnOcr').addEventListener('click', doOcr);
    $('btnClose').addEventListener('click', () => window.closeWithMotion(() => call('close')));
    $('btnRecapture').addEventListener('click', () => call('recapture'));
    $('btnAnnotate').addEventListener('click', async () => {
      const res = await call('annotate');
      if (res && res.error) toast(res.error, true);
    });
    $('btnPin').addEventListener('click', async () => {
      const res = await call('pin');
      if (res && res.message) toast(res.message, !res.ok);
    });
    $('btnLongshot').addEventListener('click', () => showLongshotMenu());

    if (previewBox) {
      previewBox.addEventListener('click', openImagePreview);
      previewBox.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          openImagePreview();
        }
      });
    }

    for (const kind of ['persona', 'target']) {
      const f = fieldFor(kind);
      if (!f || !f.button) continue;
      f.button.addEventListener('click', () => {
        if (recentBlurMenuClose(kind)) return;
        if (S.popover === kind) closeSelectMenu({ focusTrigger: true, reason: 'toggle' });
        else openSelectMenu(kind);
      });
      f.button.addEventListener('keydown', (e) => {
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
          e.preventDefault();
          e.stopPropagation();
          if (S.popover !== kind) openSelectMenu(kind);
        }
      });
    }

    document.addEventListener('pointerdown', (e) => {
      if (!S.popover) return;
      const f = fieldFor(S.popover);
      const target = e.target;
      if (f && f.button && target && target.closest &&
          target.closest('.mini-field') === f.button) return;
      closeSelectMenu({ reason: 'outside' });
    }, true);

    personaSel.addEventListener('change', async () => {
      const token = S.seq;
      const res = await call('set_persona', personaSel.value);
      if (token !== S.seq) return;
      if (res && res.persona) personaSel.value = res.persona;
      syncMiniFields();
      touch();
    });
    targetSel.addEventListener('change', async () => {
      const val = targetSel.value;
      const token = S.seq;
      await call('set_target', val);
      if (token !== S.seq) return;
      syncMiniFields();
      touch();
      if (S.panelKind === 'translate' && !S.panelBusy) {
        doTranslate();
      }
    });

    document.addEventListener('keydown', (e) => {
      if (S.popover && e.key === 'Escape') {
        e.preventDefault();
        closeSelectMenu({ focusTrigger: true, reason: 'escape' });
        return;
      }
      if (e.key === 'Escape') {
        e.preventDefault();
        if (S.panelKind === 'longshot') {
          closePanel();
          return;
        }
        call('close');
      } else if ((e.ctrlKey || e.metaKey) && !e.shiftKey) {
        const key = e.key.toLowerCase();
        if (key === 'o') { e.preventDefault(); doOcr(); }
        else if (key === 'e') { e.preventDefault(); $('btnAnnotate').click(); }
        else if (key === 'p') { e.preventDefault(); $('btnPin').click(); }
      }
    });

    window.addEventListener('pointermove', touch, { passive: true });
    window.addEventListener('pointerdown', touch, { passive: true });
    window.addEventListener('pointerenter', () => { S.pointerInside = true; touch(); });
    window.addEventListener('pointerleave', () => { S.pointerInside = false; touch(); });
    window.addEventListener('wheel', touch, { passive: true });

    let resizeTimer = null;
    window.addEventListener('resize', () => {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(() => {
        if (S.st) resizeWindow();
      }, 70);
    });
  }

  function startIdleTimer() {
    if (S.idleTimer) return;
    S.idleTimer = setInterval(() => {
      if (!S.st || S.panelBusy || S.asking || S.pointerInside || S.popover || S.previewOpen) return;
      const idle = Number(S.st.idle_sec || 0);
      if (idle <= 0) return;
      if (performance.now() - S.lastActivity > idle * 1000) {
        call('close');
      }
    }, 1000);
  }

  window.__abSetState = (st) => { applyState(st); };
  window.__abShow = () => { q.focus(); };
  window.__abFocus = () => { q.focus(); };
  window.__abPreview = (open) => {
    S.previewOpen = !!open;
    touch();
  };
  window.__abMenuClosed = (kind, reason) => { applyMenuClosed(kind, reason); };
  window.__abMenuChoose = (kind, value) => { applyMenuChoose(kind, value); };

  async function boot() {
    if (S.booted) return;
    S.booted = true;
    await window.Snap.initAppearance();
    bind();
    startIdleTimer();
    const st = await call('init');
    if (st) applyState(st);
    await call('ready');
  }

  window.addEventListener('pywebviewready', boot);
  if (window.pywebview && window.pywebview.api) boot();
})();
