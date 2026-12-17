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
  const selectPop = $('selectPop');
  const selectPopHead = $('selectPopHead');
  const selectPopList = $('selectPopList');
  const barEl = $('bar');
  const panel = $('panel');
  const previewBox = $('previewBox');
  const previewImg = $('previewImg');
  const previewText = $('previewText');
  const srcTag = $('srcTag');

  const S = {
    st: null,
    booted: false,
    panelBusy: false,
    asking: false,
    panelKind: null,
    seq: 0,
    idleTimer: null,
    lastActivity: performance.now(),
    pointerInside: false,
    popover: null,
    previewOpen: false,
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

  function closeSelectMenu(opts = {}) {
    if (!S.popover) return;
    const kind = S.popover;
    S.popover = null;
    if (selectPop) selectPop.hidden = true;
    if (barEl) barEl.style.minHeight = '';
    syncMiniFields();
    touch();
    const f = fieldFor(kind);
    if (opts.focusTrigger && f && f.button) f.button.focus({ preventScroll: true });
    if (opts.resize !== false) resizeWindow();
  }

  function openSelectMenu(kind) {
    const f = fieldFor(kind);
    if (!f || !f.select || !f.button || f.select.disabled || !selectPop || !selectPopList) return;
    if (S.popover === kind) {
      closeSelectMenu({ resize: true, focusTrigger: true });
      return;
    }
    if (S.popover) closeSelectMenu({ resize: false });

    selectPopList.innerHTML = '';
    selectPopList.setAttribute('aria-label', f.label);
    if (selectPopHead) selectPopHead.textContent = f.label;
    for (const opt of Array.from(f.select.options)) {
      const item = make('button', 'select-option' + (opt.value === f.select.value ? ' selected' : ''));
      item.type = 'button';
      item.setAttribute('role', 'option');
      item.setAttribute('aria-selected', opt.value === f.select.value ? 'true' : 'false');
      item.tabIndex = -1;
      item.appendChild(make('span', 'select-option-text', opt.textContent));
      const check = make('span', 'select-check');
      check.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-check"></use></svg>';
      item.appendChild(check);
      item.addEventListener('click', () => chooseSelect(kind, opt.value));
      selectPopList.appendChild(item);
    }

    S.popover = kind;
    syncMiniFields();
    selectPop.style.visibility = 'hidden';
    selectPop.hidden = false;
    const barRect = barEl.getBoundingClientRect();
    const trigRect = f.button.getBoundingClientRect();
    const margin = 8;
    const maxLeft = Math.max(margin, barRect.width - selectPop.offsetWidth - margin);
    const left = Math.min(Math.max(margin, trigRect.left - barRect.left), maxLeft);
    const top = trigRect.bottom - barRect.top + 6;
    selectPop.style.left = `${Math.round(left)}px`;
    selectPop.style.top = `${Math.round(top)}px`;
    const required = top + selectPop.offsetHeight + 10;
    barEl.style.minHeight = `${Math.ceil(Math.max(barRect.height, required))}px`;
    selectPop.style.visibility = '';
    resizeWindow();
    touch();

    const selected = selectPopList.querySelector('.select-option.selected')
      || selectPopList.querySelector('.select-option');
    if (selected) {
      selected.focus({ preventScroll: true });
      selected.scrollIntoView({ block: 'nearest' });
    }
  }

  function chooseSelect(kind, value) {
    const f = fieldFor(kind);
    if (!f || !f.select || f.select.disabled) return;
    const changed = f.select.value !== value;
    if (changed) f.select.value = value;
    closeSelectMenu({ resize: true, focusTrigger: true });
    if (changed) f.select.dispatchEvent(new Event('change', { bubbles: true }));
    touch();
  }

  function touch() {
    S.lastActivity = performance.now();
  }

  async function resizeWindow() {
    await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    const bar = $('bar');
    if (!bar) return;
    const h = Math.ceil(bar.getBoundingClientRect().height);
    if (h > 40) await call('resize', h);
  }

  function showLongshotMenu() {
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

  function setPanelBusy(on) {
    S.panelBusy = !!on;
    for (const id of ['btnTranslate', 'btnOcr']) {
      const el = $(id);
      if (el && !el.hidden) el.disabled = S.panelBusy;
    }
    targetSel.disabled = S.panelBusy;
    if (S.panelBusy && S.popover === 'target') closeSelectMenu({ resize: false });
    syncMiniFields();
    q.disabled = S.panelBusy || !S.st;
    btnAsk.disabled = S.panelBusy || !S.st || S.asking;
  }

  function closePanel() {
    panel.hidden = true;
    panel.innerHTML = '';
    S.panelKind = null;
    syncToolActive();
    resizeWindow();
  }

  function openPanel(node, kind) {
    closeSelectMenu({ resize: false });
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

  async function doTranslate() {
    if (!S.st || S.panelBusy) return;
    touch();
    S.panelBusy = true;
    panel.classList.remove('stale');
    showLoading('translate', '正在翻译…');
    setPanelBusy(true);
    const res = await call('translate', targetSel.value);
    S.panelBusy = false;
    setPanelBusy(false);
    if (!S.st) return;
    if (!res || res.error) {
      showPanelError('translate', (res && res.error) || '翻译失败');
      return;
    }
    showTranslation(res);
    touch();
  }

  async function doOcr() {
    if (!S.st || S.panelBusy) return;
    touch();
    S.panelBusy = true;
    showLoading('ocr', '正在识别文字…');
    setPanelBusy(true);
    const res = await call('ocr');
    S.panelBusy = false;
    setPanelBusy(false);
    if (!S.st) return;
    if (!res || res.error) {
      showPanelError('ocr', (res && res.error) || '识别失败');
      return;
    }
    showOcr(res);
    touch();
  }

  async function ask(text) {
    if (!S.st || S.asking || S.panelBusy) return;
    S.asking = true;
    q.disabled = true;
    btnAsk.disabled = true;
    const res = await call('ask', text !== undefined ? text : q.value);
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
    S.panelBusy = false;
    S.asking = false;
    closeSelectMenu({ resize: false });
    closePanel();
    touch();
    if (!S.st) {
      q.disabled = true;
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
    setPanelBusy(false);
    await resizeWindow();
    if (token !== S.seq) return;
    q.disabled = false;
    btnAsk.disabled = false;
    setPanelBusy(false);
    q.focus();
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
    $('btnClose').addEventListener('click', () => call('close'));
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
        if (S.popover === kind) closeSelectMenu({ resize: true, focusTrigger: true });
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
      const target = e.target;
      if (selectPop && target && selectPop.contains(target)) return;
      if (target && target.closest && target.closest('.mini-field')) return;
      closeSelectMenu();
    });
    window.addEventListener('blur', () => closeSelectMenu());

    personaSel.addEventListener('change', async () => {
      const res = await call('set_persona', personaSel.value);
      if (res && res.persona) personaSel.value = res.persona;
      syncMiniFields();
      touch();
    });
    targetSel.addEventListener('change', async () => {
      const val = targetSel.value;
      await call('set_target', val);
      syncMiniFields();
      touch();
      if (S.panelKind === 'translate' && !S.panelBusy) {
        doTranslate();
      }
    });

    document.addEventListener('keydown', (e) => {
      if (S.popover) {
        const options = Array.from(selectPopList.querySelectorAll('.select-option'));
        if (e.key === 'Escape') {
          e.preventDefault();
          closeSelectMenu({ resize: true, focusTrigger: true });
          return;
        }
        if (e.key === 'Tab') {
          closeSelectMenu({ resize: true, focusTrigger: true });
          return;
        }
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp' || e.key === 'Home' || e.key === 'End') {
          if (!options.length) return;
          e.preventDefault();
          const active = options.indexOf(document.activeElement);
          let next;
          if (e.key === 'End') next = options.length - 1;
          else if (e.key === 'Home') next = 0;
          else if (e.key === 'ArrowDown') next = active < 0 ? 0 : (active + 1) % options.length;
          else next = active < 0 ? options.length - 1 : (active - 1 + options.length) % options.length;
          options[next].focus();
          options[next].scrollIntoView({ block: 'nearest' });
          return;
        }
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
