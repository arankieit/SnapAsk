/* 截问 SnapAsk · 结果窗口（Web UI 正式版）
 * Python 后端通过 window.__rs* 推送流式内容；页面通过 pywebview.api 调用动作。
 */
(() => {
  'use strict';

  const $ = (sel) => document.querySelector(sel);
  const root = document.documentElement;
  const content = $('#content');
  const answer = $('#answer');
  const statusDot = $('#statusDot');
  const statusText = $('#statusText');
  const btnSend = $('#btnSend');
  const input = $('#input');
  const thumbsEl = $('#thumbs');
  const quoteBar = $('#quoteBar');
  const quoteText = $('#quoteText');
  const selbar = $('#selbar');
  const exportMenu = $('#exportMenu');
  const errorBanner = $('#errorBanner');
  const errorText = $('#errorText');
  const btnRetry = $('#btnRetry');
  const btnNeedKey = $('#btnNeedKey');
  const modalScrim = $('#modalScrim');
  const modalText = $('#modalText');
  const toastEl = $('#toast');

  const state = {
    doc: '',
    busy: false,
    started: false,
    booted: false,
    ready: false,
    quote: '',
    selText: '',
    thumbs: [],
    follow: true,
    speakOn: false,
    clock: null,
    startedAt: 0,
    renderQueued: false,
    pendingConfirm: null,
    error: null,
  };

  function pyApi() {
    return (window.pywebview && window.pywebview.api) || {};
  }

  async function call(name, ...args) {
    try {
      const fn = pyApi()[name];
      if (typeof fn !== 'function') return null;
      return await fn(...args);
    } catch (err) {
      console.error('api call failed:', name, err);
      return null;
    }
  }

  function showToast(text, error = false) {
    if (!text) return;
    toastEl.textContent = text;
    toastEl.classList.toggle('error', !!error);
    toastEl.classList.add('show');
    clearTimeout(showToast._timer);
    showToast._timer = setTimeout(() => toastEl.classList.remove('show'), 2100);
  }
  window.__rsToast = showToast;

  // ---------------- markdown 渲染 ----------------
  if (window.marked && window.marked.setOptions) {
    window.marked.setOptions({ gfm: true, breaks: true });
  }

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, (c) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[c]);
  }

  function highlightCode() {
    if (!window.hljs) return;
    answer.querySelectorAll('pre code').forEach((el) => {
      try { window.hljs.highlightElement(el); } catch (e) { /* ignore */ }
    });
  }

  function decorateCodeBlocks() {
    answer.querySelectorAll('pre').forEach((pre) => {
      const code = pre.querySelector('code');
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'copy-btn';
      btn.title = '复制代码';
      btn.dataset.code = code ? code.textContent : pre.textContent;
      btn.innerHTML =
        '<svg viewBox="0 0 24 24" class="icon icon-copy"><use href="#i-copy"></use></svg>' +
        '<svg viewBox="0 0 24 24" class="icon icon-check"><use href="#i-check"></use></svg>';
      pre.appendChild(btn);
    });
  }

  function appendCaret() {
    const caret = document.createElement('span');
    caret.className = 'caret';
    caret.setAttribute('aria-hidden', 'true');
    const last = answer.lastElementChild;
    if (last && /^(P|LI|H1|H2|H3|H4|BLOCKQUOTE|TD|TH)$/.test(last.tagName)) {
      last.appendChild(caret);
    } else {
      answer.appendChild(caret);
    }
  }

  function render(final = false) {
    let html;
    try {
      html = window.marked ? window.marked.parse(state.doc) : escapeHtml(state.doc).replace(/\n/g, '<br>');
    } catch (e) {
      html = escapeHtml(state.doc).replace(/\n/g, '<br>');
    }
    answer.innerHTML = html;
    if (final) highlightCode();
    decorateCodeBlocks();
    if (state.busy) appendCaret();
    if (state.follow) content.scrollTop = content.scrollHeight;
    updateBottomButton();
  }

  function scheduleRender() {
    if (state.renderQueued) return;
    state.renderQueued = true;
    requestAnimationFrame(() => {
      state.renderQueued = false;
      render(false);
    });
  }

  function atBottom() {
    return content.scrollHeight - content.scrollTop - content.clientHeight < 80;
  }

  function updateBottomButton() {
    const btn = $('#btnBottom');
    btn.hidden = atBottom();
  }

  content.addEventListener('scroll', () => {
    state.follow = atBottom();
    updateBottomButton();
    hideSelbar();
  }, { passive: true });

  // ---------------- 后端推送 ----------------
  window.__rsStart = (meta = {}) => {
    state.busy = true;
    state.started = true;
    state.error = null;
    state.follow = true;
    hideError();
    if (meta.marker) {
      state.doc += meta.marker;
    }
    state.startedAt = performance.now();
    updateStatus('busy');
    updateSendButton();
    updatePlaceholder();
    render(false);
    startClock();
  };

  window.__rsAppend = (md) => {
    if (typeof md !== 'string') return;
    state.doc += md;
    if (state.follow) {
      render(false);
    } else {
      scheduleRender();
    }
  };

  window.__rsDelta = (chunk) => {
    if (typeof chunk !== 'string' || !chunk) return;
    state.doc += chunk;
    scheduleRender();
  };

  window.__rsEnd = (meta = {}) => {
    state.busy = false;
    stopClock();
    updateSendButton();
    updatePlaceholder();
    state.follow = true;
    render(true);
    content.scrollTop = content.scrollHeight;
    updateBottomButton();
    state.error = null;
    hideError();
    if (meta.stopped) {
      setStatus(meta.status || '已停止', 'err');
    } else {
      setStatus(meta.status || '完成', 'ok');
    }
  };

  window.__rsError = (meta = {}) => {
    state.busy = false;
    stopClock();
    if (typeof meta.doc === 'string') state.doc = meta.doc;
    updateSendButton();
    updatePlaceholder();
    render(true);
    setStatus('出错', 'err');
    state.error = meta;
    showError(meta);
  };

  window.__rsThumbs = (tt = []) => {
    state.thumbs = Array.isArray(tt) ? tt : [];
    renderThumbs();
    updatePlaceholder();
  };

  window.__rsAchv = (meta = {}) => {
    const el = $('#achvText');
    if (el && meta.text) el.textContent = meta.text;
    const btn = $('#btnAchv');
    if (btn && meta.tip) btn.title = meta.tip;
  };

  window.__rsSpeak = (on) => {
    state.speakOn = !!on;
    $('#btnSpeak').classList.toggle('active', state.speakOn);
  };

  window.__uiToast = showToast;
  window.__uiAchv = (meta = {}) => window.__rsAchv(meta);
  window.__ready = false;
  window.__state = () => ({
    busy: state.busy,
    done: !state.busy && state.doc.length >= 0,
    mdLength: state.doc.length,
    theme: root.dataset.theme,
    turns: 0,
  });

  window.__setTheme = (theme) => {
    if (theme !== 'dark' && theme !== 'light') return;
    root.dataset.theme = theme;
    $('#btnTheme').title = theme === 'dark' ? '切换到浅色主题' : '切换到深色主题';
  };
  window.__setScale = (scale) => {
    if (scale) root.style.setProperty('--scale', String(scale));
  };

  // ---------------- 状态 / 输入区 ----------------
  function setStatus(text, kind) {
    statusText.textContent = text;
    statusText.title = text;
    statusDot.className = 'status-dot';
    if (kind === 'ok') statusDot.classList.add('ok');
    else if (kind === 'err') statusDot.classList.add('err');
  }

  function updateStatus(mode) {
    statusDot.className = 'status-dot';
    if (mode === 'busy') {
      statusDot.classList.add('pulse');
      statusText.textContent = '正在分析';
      statusText.title = '正在分析';
    }
  }

  function startClock() {
    stopClock();
    state.clock = setInterval(() => {
      if (!state.busy) return;
      const s = (performance.now() - state.startedAt) / 1000;
      const t = `正在分析 · ${s.toFixed(1)}s`;
      statusText.textContent = t;
      statusText.title = t;
    }, 100);
  }

  function stopClock() {
    if (state.clock) {
      clearInterval(state.clock);
      state.clock = null;
    }
  }

  function updateSendButton() {
    btnSend.classList.toggle('streaming', state.busy);
    btnSend.title = state.busy ? '停止生成' : '发送（Enter）';
  }

  function hasPending() {
    return state.thumbs.some((t) => t.pending);
  }

  function updatePlaceholder() {
    if (state.busy) {
      input.placeholder = '正在生成…（可以继续输入，发送键会先停止）';
    } else if (hasPending()) {
      input.placeholder = '继续追问…（留空则使用默认附件问法）';
    } else {
      input.placeholder = '继续追问…';
    }
  }

  function renderThumbs() {
    thumbsEl.innerHTML = '';
    const list = state.thumbs;
    const start = Math.max(0, list.length - 3);
    if (start > 0) {
      const more = document.createElement('span');
      more.className = 'more';
      more.textContent = `+${start}`;
      thumbsEl.appendChild(more);
    }
    for (const t of list.slice(start)) {
      const box = document.createElement('div');
      box.className = 'thumb' + (t.pending ? ' pending' : '');
      box.title = '当前截图';
      const img = document.createElement('img');
      img.src = t.src || '';
      img.alt = '';
      img.draggable = false;
      box.appendChild(img);
      if (t.pending) {
        const dot = document.createElement('span');
        dot.className = 'dot';
        box.appendChild(dot);
      }
      const x = document.createElement('button');
      x.type = 'button';
      x.className = 'thumb-x';
      x.title = '删除这张图';
      x.innerHTML = '<svg viewBox="0 0 24 24" class="icon"><use href="#i-x"></use></svg>';
      x.addEventListener('click', async (e) => {
        e.stopPropagation();
        if (state.busy) {
          showToast('正在分析，完成后再删');
          return;
        }
        await call('remove_image', t.index);
      });
      box.appendChild(x);
      thumbsEl.appendChild(box);
    }
  }

  // ---------------- 错误横幅 ----------------
  function hideError() {
    errorBanner.hidden = true;
    btnRetry.hidden = true;
    btnNeedKey.hidden = true;
  }

  function showError(meta) {
    errorBanner.hidden = false;
    errorText.textContent = meta.message || '请求失败';
    btnRetry.hidden = !meta.retryable;
    btnNeedKey.hidden = !meta.need_key;
  }

  btnRetry.addEventListener('click', async () => {
    if (state.busy) return;
    hideError();
    state.follow = true;
    const res = await call('retry');
    if (res && res.error) showToast(res.error, true);
  });
  btnNeedKey.addEventListener('click', () => call('open_settings'));
  $('#btnErrorClose').addEventListener('click', hideError);

  // ---------------- 发送 / 停止 ----------------
  function clearQuote() {
    state.quote = '';
    quoteText.textContent = '';
    quoteBar.hidden = true;
  }

  function openConfirm(hits, q, quote) {
    state.pendingConfirm = { q, quote };
    modalText.textContent =
      '这段内容里好像有：' + hits.join('、') +
      '\n\n仍要发送给模型吗？';
    modalScrim.hidden = false;
    $('#modalCancel').focus();
  }

  function closeConfirm() {
    modalScrim.hidden = true;
    state.pendingConfirm = null;
  }

  $('#modalCancel').addEventListener('click', closeConfirm);
  modalScrim.addEventListener('click', (e) => {
    if (e.target === modalScrim) closeConfirm();
  });
  $('#modalOk').addEventListener('click', async () => {
    const pending = state.pendingConfirm;
    closeConfirm();
    if (!pending) return;
    state.follow = true;
    const res = await call('send', pending.q, pending.quote, true);
    if (res && res.ok) {
      input.value = '';
      clearQuote();
    } else if (res && res.error) {
      showToast(res.error, true);
    }
  });

  async function submit(force = false) {
    if (!state.ready) return;
    if (state.busy) {
      await call('stop');
      return;
    }
    const q = input.value.trim();
    const quote = state.quote;
    if (!q && !quote && !hasPending()) {
      showToast('先输入问题');
      input.focus();
      return;
    }
    hideError();
    state.follow = true;
    const res = await call('send', q, quote, !!force);
    if (!res) return;
    if (res.confirm && Array.isArray(res.confirm.hits)) {
      openConfirm(res.confirm.hits, q, quote);
      return;
    }
    if (res.ok) {
      input.value = '';
      clearQuote();
    } else if (res.error) {
      showToast(res.error, true);
    }
  }

  btnSend.addEventListener('click', () => submit(false));
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      if (!state.busy) submit(false);
    }
  });

  // ---------------- 引用 / 选择条 ----------------
  function hideSelbar() {
    selbar.classList.remove('show');
    selbar.hidden = true;
  }

  function showSelbar() {
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed || !sel.rangeCount) {
      hideSelbar();
      return;
    }
    const text = sel.toString().trim();
    if (!text) {
      hideSelbar();
      return;
    }
    const range = sel.getRangeAt(0);
    if (!answer.contains(range.commonAncestorContainer)) {
      hideSelbar();
      return;
    }
    const rect = range.getBoundingClientRect();
    if (!rect.width && !rect.height) {
      hideSelbar();
      return;
    }
    state.selText = text;
    selbar.hidden = false;
    selbar.classList.add('show');
    const w = selbar.offsetWidth;
    const h = selbar.offsetHeight;
    let left = rect.left + rect.width / 2 - w / 2;
    let top = rect.bottom + 8;
    left = Math.max(6, Math.min(left, window.innerWidth - w - 6));
    if (top + h > window.innerHeight - 80) top = rect.top - h - 8;
    selbar.style.left = `${left}px`;
    selbar.style.top = `${Math.max(6, top)}px`;
  }

  answer.addEventListener('mouseup', () => setTimeout(showSelbar, 0));
  window.addEventListener('resize', hideSelbar);
  document.addEventListener('mousedown', (e) => {
    if (!selbar.contains(e.target)) hideSelbar();
  });

  $('#selQuote').addEventListener('click', () => {
    if (!state.selText) return;
    state.quote = state.selText;
    quoteText.textContent = state.selText;
    quoteBar.hidden = false;
    try { window.getSelection().removeAllRanges(); } catch (e) { /* ignore */ }
    hideSelbar();
    input.focus();
  });

  $('#selCopy').addEventListener('click', async () => {
    if (!state.selText) return;
    await call('copy_text', state.selText);
    showToast('已复制选中文字');
    hideSelbar();
  });

  $('#quoteClose').addEventListener('click', clearQuote);

  // ---------------- 代码复制 / 工具栏 ----------------
  answer.addEventListener('click', async (e) => {
    const btn = e.target.closest('.copy-btn');
    if (!btn) return;
    const ok = await call('copy_text', btn.dataset.code || '');
    if (ok === false || ok == null) {
      showToast('复制失败', true);
      return;
    }
    btn.classList.add('copied');
    btn.title = '已复制';
    clearTimeout(btn._resetTimer);
    btn._resetTimer = setTimeout(() => {
      btn.classList.remove('copied');
      btn.title = '复制代码';
    }, 1100);
    showToast('已复制代码');
  });

  $('#btnCopyAll').addEventListener('click', async () => {
    if (!state.doc) {
      showToast('还没有内容');
      return;
    }
    await call('copy_text', state.doc);
    showToast(`已复制全文 · ${state.doc.length} 字`);
  });

  $('#btnHistory').addEventListener('click', () => call('open_history'));
  $('#btnSettings').addEventListener('click', () => call('open_settings'));
  $('#btnAchv').addEventListener('click', () => call('open_achievements'));
  $('#btnSpeak').addEventListener('click', async () => {
    const on = await call('speak');
    if (typeof on === 'boolean') {
      state.speakOn = on;
      $('#btnSpeak').classList.toggle('active', on);
      showToast(on ? '开始朗读' : '已停止朗读');
    } else if (on && on.message) {
      showToast(on.message, true);
    }
  });
  $('#btnPin').addEventListener('click', async () => {
    const res = await call('pin');
    if (res && res.message) showToast(res.message, !res.ok);
  });
  $('#btnAdd').addEventListener('click', async () => {
    const res = await call('attach');
    if (res && res.error) showToast(res.error, true);
  });

  // 导出菜单
  const closeExport = () => { exportMenu.hidden = true; };
  $('#btnExport').addEventListener('click', (e) => {
    e.stopPropagation();
    exportMenu.hidden = !exportMenu.hidden;
  });
  document.addEventListener('click', (e) => {
    if (!exportMenu.hidden && !e.target.closest('.menu-anchor')) closeExport();
  });
  exportMenu.addEventListener('click', async (e) => {
    const item = e.target.closest('[data-export]');
    if (!item) return;
    closeExport();
    const kind = item.dataset.export;
    const name = { markdown: 'export_markdown', card: 'export_card', csv: 'export_csv' }[kind];
    if (!name) return;
    const res = await call(name);
    if (res && res.message) showToast(res.message, !res.ok);
  });

  // 选中文字（保持 macOS 风格的 Ctrl+C 不够，这里提供按钮）
  window.__rsRefresh = () => { render(false); };

  // 滚到底部
  $('#btnBottom').addEventListener('click', () => {
    state.follow = true;
    content.scrollTop = content.scrollHeight;
    updateBottomButton();
  });

  // ---------------- 窗口按钮 ----------------
  $('#btnMin').addEventListener('click', () => call('minimize'));
  $('#btnMax').addEventListener('click', () => call('toggle_maximize'));
  $('#btnClose').addEventListener('click', () => call('close'));
  $('#btnTheme').addEventListener('click', async () => {
    const theme = await call('toggle_theme');
    if (typeof theme === 'string') window.__setTheme(theme);
  });

  // 键盘快捷键
  document.addEventListener('keydown', (e) => {
    const mod = e.ctrlKey || e.metaKey;
    if (e.key === 'Escape') {
      if (!modalScrim.hidden) {
        closeConfirm();
        return;
      }
      if (!exportMenu.hidden) {
        closeExport();
        return;
      }
      if (selbar.classList.contains('show')) {
        hideSelbar();
        return;
      }
      call('close');
      return;
    }
    if (!mod) {
      if (e.key === 'F2') {
        e.preventDefault();
        $('#btnAdd').click();
      }
      return;
    }
    const key = e.key.toLowerCase();
    if (key === 'h') {
      e.preventDefault();
      call('open_history');
    } else if (key === 'r') {
      e.preventDefault();
      $('#btnSpeak').click();
    } else if (key === 'p') {
      e.preventDefault();
      $('#btnPin').click();
    } else if (key === 's' && e.shiftKey) {
      e.preventDefault();
      $('#btnExport').click();
    } else if (key === 's') {
      e.preventDefault();
      call('export_markdown').then((res) => {
        if (res && res.message) showToast(res.message, !res.ok);
      });
    } else if (key === 't') {
      e.preventDefault();
      call('export_csv').then((res) => {
        if (res && res.message) showToast(res.message, !res.ok);
      });
    }
  });

  // ---------------- 启动 ----------------
  function applyAppearance(a) {
    if (!a) return;
    if (a.theme) window.__setTheme(a.theme);
    if (a.scale) window.__setScale(a.scale);
  }

  function applyInit(info) {
    if (!info) return;
    if (info.model) {
      const el = $('#modelLabel');
      el.textContent = info.model;
      el.title = `当前模型：${info.model}（在设置里切换）`;
    }
    if (info.achv) window.__rsAchv(info.achv);
    state.thumbs = Array.isArray(info.thumbs) ? info.thumbs : [];
    renderThumbs();
    if (info.doc) state.doc = info.doc;
    if (info.busy) state.busy = true;
    updateSendButton();
    render(false);
  }

  async function boot() {
    if (state.booted) return;
    state.booted = true;
    const appearance = await call('appearance');
    applyAppearance(appearance);
    const info = await call('init');
    if (info) applyInit(info);
    state.ready = true;
    input.disabled = false;
    window.__ready = true;
    updatePlaceholder();
    await call('start');
    input.focus();
  }

  window.addEventListener('pywebviewready', boot);
  if (window.pywebview && window.pywebview.api) boot();

  // 浏览器直接打开（无后端）时给出提示
  if (!window.pywebview) {
    setTimeout(() => {
      setStatus('请在应用窗口中运行', 'err');
    }, 100);
  }
})();
