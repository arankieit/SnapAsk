/* 截问 SnapAsk · Web UI 原型
 * 负责：渲染伪流式 markdown、主题/字号/动效、选中引用、代码块复制、设置抽屉。
 * 与 Python 后端通过 window.pywebview.api 通信；后端通过 evaluate_js 调用 window.__stream*。
 */
(() => {
  'use strict';

  const $ = (sel) => document.querySelector(sel);
  const root = document.documentElement;
  const content = $('#content');
  const answer = $('#answer');
  const statusDot = $('#statusDot');
  const statusText = $('#statusText');
  const input = $('#input');
  const btnSend = $('#btnSend');
  const toastEl = $('#toast');
  const selbar = $('#selbar');
  const drawer = $('#drawer');
  const scrim = $('#drawerScrim');
  const turnHeader = $('#turnHeader');
  const turnQuestion = $('#turnQuestion');
  const quoteBar = $('#quoteBar');
  const quoteText = $('#quoteText');

  const store = {
    get(key, fallback) {
      try {
        const v = localStorage.getItem(key);
        return v === null ? fallback : v;
      } catch (e) {
        return fallback;
      }
    },
    set(key, val) {
      try { localStorage.setItem(key, val); } catch (e) { /* ignore */ }
    },
  };

  const state = {
    md: '',
    streaming: false,
    done: false,
    stopped: false,
    startedAt: 0,
    elapsed: 0,
    usage: null,
    turn: 0,
    readySent: false,
    quote: '',
    selText: '',
    theme: store.get('snapask-web-theme', 'dark') === 'light' ? 'light' : 'dark',
    scale: 1,
    motion: true,
    clock: null,
    renderQueued: false,
  };

  // ---------------- pywebview 桥 ----------------
  async function callApi(name, ...args) {
    try {
      const api = window.pywebview && window.pywebview.api;
      if (api && typeof api[name] === 'function') {
        return await api[name](...args);
      }
    } catch (e) {
      console.error('api call failed:', name, e);
    }
    return null;
  }

  async function copyToClipboard(text) {
    const api = window.pywebview && window.pywebview.api;
    if (api && typeof api.copy_text === 'function') {
      try {
        const ok = await api.copy_text(text);
        if (ok !== false) return true;
      } catch (e) { /* fall through */ }
    }
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (e) {
      return false;
    }
  }

  function markReady() {
    if (state.readySent) return;
    state.readySent = true;
    window.__ready = true;
    callApi('ready');
  }
  window.addEventListener('pywebviewready', markReady);
  if (window.pywebview && window.pywebview.api) markReady();

  // ---------------- markdown 渲染 ----------------
  if (window.marked && window.marked.setOptions) {
    window.marked.setOptions({ gfm: true, breaks: true });
  }

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, (c) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[c]);
  }

  function isNearBottom() {
    return content.scrollHeight - content.scrollTop - content.clientHeight < 110;
  }

  function highlightCode() {
    if (!window.hljs) return;
    answer.querySelectorAll('pre code').forEach((el) => {
      try { window.hljs.highlightElement(el); } catch (e) { /* ignore */ }
    });
  }

  function decorateCodeBlocks() {
    // 每次重排 innerHTML 都会重新生成 <pre>，所以按钮也在这里重建；
    // 点击通过 answer 上的事件委托处理。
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

  function renderAnswer(final) {
    const near = isNearBottom();
    const raw = state.md || '';
    let html;
    try {
      html = window.marked ? window.marked.parse(raw) : escapeHtml(raw).replace(/\n/g, '<br>');
    } catch (e) {
      html = escapeHtml(raw).replace(/\n/g, '<br>');
    }
    answer.innerHTML = html;
    if (final) highlightCode();
    decorateCodeBlocks();
    if (state.streaming) appendCaret();
    if (near) content.scrollTop = content.scrollHeight;
  }

  function scheduleRender() {
    if (state.renderQueued) return;
    state.renderQueued = true;
    requestAnimationFrame(() => {
      state.renderQueued = false;
      if (!state.streaming) return;
      renderAnswer(false);
    });
  }

  // ---------------- 后端流式入口（由 prototype.py 调用） ----------------
  window.__streamStart = (meta = {}) => {
    state.md = '';
    state.streaming = true;
    state.done = false;
    state.stopped = false;
    state.usage = null;
    state.turn += 1;
    state.startedAt = performance.now();

    answer.classList.add('streaming');
    if (meta && meta.followup) {
      turnHeader.hidden = false;
      turnQuestion.textContent = meta.question || '';
      content.scrollTop = content.scrollHeight;
    } else {
      turnHeader.hidden = true;
      turnQuestion.textContent = '';
      content.scrollTop = 0;
    }
    setStatus('streaming');
    btnSend.classList.add('streaming');
    btnSend.title = '停止生成';
    renderAnswer(false);
    startClock();
  };

  window.__streamDelta = (chunk) => {
    if (!state.streaming || typeof chunk !== 'string') return;
    state.md += chunk;
    scheduleRender();
  };

  window.__streamEnd = (meta = {}) => {
    state.streaming = false;
    state.done = true;
    state.stopped = !!meta.stopped;
    state.usage = meta.usage || null;
    state.elapsed = meta.elapsed != null
      ? Number(meta.elapsed)
      : (performance.now() - state.startedAt) / 1000;
    stopClock();
    answer.classList.remove('streaming');
    btnSend.classList.remove('streaming');
    btnSend.title = '发送（Enter）';
    renderAnswer(true);
    if (state.stopped) {
      setStatus('stopped');
    } else {
      setStatus('done', meta);
    }
  };

  window.__state = () => ({
    theme: root.dataset.theme,
    streaming: state.streaming,
    done: state.done,
    stopped: state.stopped,
    turn: state.turn,
    mdLength: state.md.length,
    status: statusText.textContent,
    scale: state.scale,
    motion: state.motion,
  });

  // ---------------- 状态栏 ----------------
  function setStatus(mode, meta) {
    statusDot.className = 'status-dot';
    if (mode === 'streaming') {
      statusDot.classList.add('pulse');
      statusText.textContent = '正在分析';
      statusText.title = '正在分析…';
    } else if (mode === 'done') {
      const u = (meta && meta.usage) || state.usage || {};
      statusDot.classList.add('ok');
      const pt = u.prompt_tokens != null ? u.prompt_tokens : '?';
      const ct = u.completion_tokens != null ? u.completion_tokens : '?';
      const full = `完成 · ${Number(state.elapsed).toFixed(1)}s   输入 ${pt} · 输出 ${ct} tokens`;
      statusText.textContent = full;
      statusText.title = full;
    } else {
      statusDot.classList.add('err');
      statusText.textContent = '已停止';
      statusText.title = '已停止';
    }
  }

  function startClock() {
    stopClock();
    state.clock = setInterval(() => {
      if (!state.streaming) return;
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

  // ---------------- Toast ----------------
  let toastTimer = null;
  function showToast(msg) {
    toastEl.textContent = msg;
    toastEl.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastEl.classList.remove('show'), 1900);
  }

  // ---------------- 代码复制 / 全文复制 ----------------
  answer.addEventListener('click', async (e) => {
    const btn = e.target.closest('.copy-btn');
    if (!btn) return;
    const ok = await copyToClipboard(btn.dataset.code || '');
    if (!ok) {
      showToast('复制失败');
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
    if (!state.md) {
      showToast('还没有内容');
      return;
    }
    const ok = await copyToClipboard(state.md);
    showToast(ok ? `已复制全文 · ${state.md.length} 字` : '复制失败');
  });

  // ---------------- 输入 / 发送 / 停止 ----------------
  function sendFollowup() {
    if (state.streaming || !state.readySent) return;
    let q = input.value.trim();
    if (state.quote) {
      q = `> ${state.quote}\n\n${q || '请解释这段内容。'}`;
    }
    if (!q) {
      showToast('先输入问题');
      input.focus();
      return;
    }
    input.value = '';
    clearQuote();
    callApi('send', q);
  }

  btnSend.addEventListener('click', () => {
    if (state.streaming) {
      callApi('stop');
      return;
    }
    sendFollowup();
  });

  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      if (!state.streaming) sendFollowup();
    }
  });

  // ---------------- 选中文字 -> 引用 ----------------
  function hideSelbar() {
    selbar.classList.remove('show');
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
    const rect = range.getBoundingClientRect();
    if (!rect.width && !rect.height) {
      hideSelbar();
      return;
    }
    state.selText = text;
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
  content.addEventListener('scroll', hideSelbar, { passive: true });
  window.addEventListener('resize', hideSelbar);
  document.addEventListener('mousedown', (e) => {
    if (e.target !== selbar && !selbar.contains(e.target)) hideSelbar();
  });

  function setQuote(text) {
    state.quote = text;
    quoteText.textContent = text;
    quoteBar.hidden = false;
    input.focus();
  }

  function clearQuote() {
    state.quote = '';
    quoteText.textContent = '';
    quoteBar.hidden = true;
  }

  selbar.addEventListener('mousedown', (e) => e.preventDefault());
  selbar.addEventListener('click', () => {
    if (!state.selText) return;
    setQuote(state.selText);
    try { window.getSelection().removeAllRanges(); } catch (e) { /* ignore */ }
    hideSelbar();
  });
  $('#quoteClose').addEventListener('click', clearQuote);

  // ---------------- 主题 ----------------
  function applyTheme(theme, animate = true) {
    state.theme = theme === 'dark' ? 'dark' : 'light';
    const apply = () => {
      root.dataset.theme = state.theme;
      store.set('snapask-web-theme', state.theme);
      $('#themeLight').classList.toggle('active', state.theme === 'light');
      $('#themeDark').classList.toggle('active', state.theme === 'dark');
      $('#btnTheme').title = state.theme === 'dark' ? '切换到浅色主题' : '切换到深色主题';
    };
    if (animate && state.motion && document.startViewTransition) {
      try {
        document.startViewTransition(apply);
        return;
      } catch (e) { /* fall through */ }
    }
    apply();
  }

  $('#btnTheme').addEventListener('click', () => {
    applyTheme(state.theme === 'dark' ? 'light' : 'dark');
  });
  $('#themeLight').addEventListener('click', () => applyTheme('light'));
  $('#themeDark').addEventListener('click', () => applyTheme('dark'));

  // ---------------- 字号 / 动效 ----------------
  function setScale(value, save = true) {
    state.scale = Math.max(.8, Math.min(1.4, Math.round(Number(value) * 100) / 100));
    root.style.setProperty('--scale', String(state.scale));
    $('#fontLabel').textContent = `${Math.round(state.scale * 100)}%`;
    if (save) store.set('snapask-web-scale', String(state.scale));
  }
  $('#fontMinus').addEventListener('click', () => setScale(state.scale - .05));
  $('#fontPlus').addEventListener('click', () => setScale(state.scale + .05));

  function setMotion(on, save = true) {
    state.motion = !!on;
    root.dataset.motion = state.motion ? 'on' : 'off';
    const sw = $('#motionToggle');
    sw.classList.toggle('on', state.motion);
    sw.setAttribute('aria-checked', state.motion ? 'true' : 'false');
    if (save) store.set('snapask-web-motion', state.motion ? '1' : '0');
  }
  $('#motionToggle').addEventListener('click', () => setMotion(!state.motion));

  // 初始化外观设置
  applyTheme(state.theme, false);
  const savedScale = parseFloat(store.get('snapask-web-scale', '1'));
  setScale(Number.isFinite(savedScale) ? savedScale : 1, false);
  setMotion(store.get('snapask-web-motion', '1') !== '0', false);

  // ---------------- 设置抽屉 ----------------
  function openDrawer() {
    drawer.classList.add('open');
    scrim.classList.add('open');
    hideSelbar();
  }
  function closeDrawer() {
    drawer.classList.remove('open');
    scrim.classList.remove('open');
  }
  $('#btnSettings').addEventListener('click', openDrawer);
  $('#btnDrawerClose').addEventListener('click', closeDrawer);
  scrim.addEventListener('click', closeDrawer);
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      closeDrawer();
      hideSelbar();
    }
  });

  // ---------------- 窗口按钮 / 占位按钮 ----------------
  const titleActions = [
    ['#btnMin', 'minimize'],
    ['#btnMax', 'toggle_maximize'],
    ['#btnClose', 'close'],
  ];
  titleActions.forEach(([sel, action]) => {
    $(sel).addEventListener('click', () => {
      const api = window.pywebview && window.pywebview.api;
      if (api && typeof api[action] === 'function') {
        callApi(action);
      } else {
        showToast('该按钮需要在桌面窗口中使用');
      }
    });
  });

  $('#btnAchv').addEventListener('click', () => showToast('成就面板（原型占位）'));
  $('#btnHistory').addEventListener('click', () => showToast('对话历史（原型占位）'));
  $('#btnSpeak').addEventListener('click', () => showToast('朗读回答（原型占位）'));
  $('#btnAdd').addEventListener('click', () => showToast('附件选择（正式版接原生截图）'));

  // 首屏：等待 pywebviewready 后由后端开始推流；浏览器里直接打开时也给出占位提示
  if (!window.pywebview) {
    window.__ready = true;
    setTimeout(() => {
      statusText.textContent = '请在 pywebview 窗口中运行';
      statusText.title = '请在 pywebview 窗口中运行';
    }, 200);
  }
})();
