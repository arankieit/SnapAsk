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
  const setFlowBusy = window.attachPromptFlow(input);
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
  const findBar = $('#findBar');
  const findInput = $('#findInput');
  const findCount = $('#findCount');
  const ctxMenu = $('#ctxMenu');
  const settingsLayer = $('#settingsLayer');
  const settingsScrim = $('#settingsScrim');
  const settingsFrame = $('#settingsFrame');
  const settingsDrawer = $('#settingsDrawer');
  const settingsMesh = $('#settingsMesh');
  const settingsGlow = $('#settingsGlow');
  const achvLayer = $('#achvLayer');
  const achvScrim = $('#achvScrim');
  const achvList = $('#achvList');
  const achvHint = $('#achvHint');
  const achvChip = $('#btnAchv');
  const statusWaveEl = $('#statusWave');
  const statusWaveCanvas = $('#statusWaveCanvas');

  const state = {
    doc: '',
    turns: [{start:0, body:0}],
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
    sending: false,
    error: null,
    autoFit: false,
    fitTimer: null,
    search: { open: false, query: '', hits: [], index: -1 },
    ctxSel: '',
    motion: true,
    mesh: null,
    siri: null,
    siriTimer: null,
    achvSeq: 0,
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

  function highlightCode(section) {
    if (!window.hljs) return;
    section.querySelectorAll('pre code').forEach((el) => {
      try { window.hljs.highlightElement(el); } catch (e) { /* ignore */ }
    });
  }

  function autoGrow() {
    input.style.height = '0px';
    input.style.height = Math.min(126, Math.max(21, input.scrollHeight)) + 'px';
  }
  input.addEventListener('input', autoGrow);
  let inputWidth;
  new ResizeObserver(([entry]) => {
    if (inputWidth === entry.contentRect.width) return;
    inputWidth = entry.contentRect.width;
    autoGrow();
  }).observe(input.parentElement);

  function toolButton(parent, label, handler) {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = label;
    button.addEventListener('click', handler);
    parent.append(button);
    return button;
  }

  function blockHeader(node, kind, caption) {
    const shell = document.createElement('div');
    shell.className = kind;
    const tools = document.createElement('div');
    tools.className = 'block-tools';
    const title = document.createElement('span');
    title.textContent = caption;
    tools.append(title);
    node.replaceWith(shell);
    shell.append(tools, node);
    return tools;
  }

  function decorateCodeBlocks(section) {
    for (const pre of section.querySelectorAll('pre')) {
      const code = pre.querySelector('code');
      if (!code) continue;
      const raw = code.textContent.replace(/\n$/, '');
      const lang = code.className.match(/language-([\w#+.-]+)/)?.[1] || '代码';
      const tools = blockHeader(pre, 'snippet', lang);
      const gutter = document.createElement('span');
      gutter.className = 'gutter';
      gutter.setAttribute('aria-hidden','true');
      gutter.textContent = raw.split('\n').map((_,i)=>i+1).join('\n');
      pre.prepend(gutter);
      const fold = toolButton(tools, '折叠', () => {
        pre.hidden = !pre.hidden;
        fold.textContent = pre.hidden ? '展开' : '折叠';
        fold.setAttribute('aria-expanded',String(!pre.hidden));
      });
      const copy = toolButton(tools, '复制', async () => {
        if (await copyWithToast(raw,'已复制代码')) {
          copy.textContent='已复制';
          setTimeout(()=>{ copy.textContent='复制'; },1200);
        }
      });
    }
    for (const table of section.querySelectorAll('table')) {
      const tools = blockHeader(table, 'data-grid', '表格');
      const scroll = document.createElement('div');
      scroll.className = 'grid-scroll';
      table.replaceWith(scroll);
      scroll.append(table);
      const rows = () => Array.from(table.rows, row => Array.from(row.cells, cell=>cell.innerText));
      toolButton(tools, '复制表格', ()=>copyWithToast(rows().map(r=>r.join('\t')).join('\n'),'已复制表格'));
      toolButton(tools, '导出 CSV', async ()=>{
        const res = await call('export_table', rows());
        showToast(res?.message || '导出失败',!res?.ok);
      });
    }
  }

  function addReplyTools(section, markdown, latest) {
    const tools = document.createElement('div');
    tools.className='reply-tools';
    section.append(tools);
    toolButton(tools,'复制',()=>copyWithToast(plainAnswer(markdown),'已复制回答'));
    toolButton(tools,'朗读', async ()=>{
      const on=await call('speak',markdown);
      if (typeof on==='boolean') window.__rsSpeak(on);
      else showToast(on?.message || '朗读失败', true);
    });
    toolButton(tools,'导出',async ()=>{
      const res=await call('export_reply', markdown);
      showToast(res?.message || '导出失败', !res?.ok);
    });
    if (latest && !state.error) toolButton(tools,'重新生成',()=>btnRetry.click());
  }

  // Tokenize math before Markdown consumes TeX escapes. Code spans and fences stay literal.
  if (window.marked && window.katex) {
    for (const block of [true,false]) {
      const pattern = block ? /^(?:\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\])/
        : /^(?:\$(?!\s|\$)((?:\\.|[^\n$\\])+?)\$(?!\d)|\\\((.+?)\\\))/;
      const name = block ? 'displayMath' : 'inlineMath';
      marked.use({extensions:[{
        name, level:block?'block':'inline',
        start(src) { return src.search(block ? /\$\$|\\\[/ : /\$|\\\(/); },
        tokenizer(src) {
          const match=src.match(pattern);
          if (match) return {type:name,raw:match[0],text:match[1]||match[2]};
        },
        renderer(token) {
          return katex.renderToString(token.text,{displayMode:block,throwOnError:false,trust:false,maxSize:15,output:'html'});
        }
      }]});
    }
  }

  function parseReply(section, source) {
    try {
      section.innerHTML=DOMPurify.sanitize(marked.parse(source),{
        USE_PROFILES:{html:true,svg:true},FORBID_TAGS:['style','form','button','iframe'],SANITIZE_NAMED_PROPS:true
      });
    } catch {
      section.textContent=source;
    }
  }

  // Keep finished top-level blocks mounted. Reparse the whole reply on
  // completion so late reference definitions and list continuations resolve.
  function updateStream(section, source) {
    if (!section.stream || !source.startsWith(section.stream.prefix)) {
      section.replaceChildren();
      section.stream = {prefix:'', count:0, lastBreak:-1};
    }
    const cache = section.stream;
    while (section.childNodes.length > cache.count) section.lastChild.remove();
    const fragment = document.createElement('div');
    const split = source.lastIndexOf('\n\n', source.length - 3);
    if (split > cache.lastBreak && !source.includes('\r')) {
      cache.lastBreak = split;
      let boundary = 0;
      try {
        let offset = 0;
        for (const token of marked.lexer(source)) {
          if (!source.startsWith(token.raw, offset)) break;
          offset += token.raw.length;
          if (offset < source.length && source.slice(offset-2, offset) === '\n\n') boundary = offset;
        }
      } catch { /* Incomplete Markdown can stay in the live block. */ }
      if (boundary > cache.prefix.length) {
        parseReply(fragment, source.slice(cache.prefix.length, boundary));
        decorateCodeBlocks(fragment);
        section.append(...fragment.childNodes);
        cache.prefix = source.slice(0, boundary);
        cache.count = section.childNodes.length;
      }
    }
    parseReply(fragment, source.slice(cache.prefix.length));
    decorateCodeBlocks(fragment);
    section.append(...fragment.childNodes);
  }

  function renderReplies(final) {
    // Reuse completed messages, including their collapsed blocks and scroll positions.
    answer.querySelector(':scope > .caret')?.remove();
    while (answer.children.length > state.turns.length) answer.lastElementChild.remove();
    for (const [i, turn] of state.turns.entries()) {
      const latest = i === state.turns.length - 1;
      const complete = !latest || final;
      const old = answer.children[i];
      if (old && old.turn === turn && old.complete && !latest && !old.latest) continue;
      const end = state.turns[i+1]?.start ?? state.doc.length;
      const section = document.createElement('section');
      section.turn = turn;
      section.complete = complete;
      section.latest = latest;
      const source = state.doc.slice(turn.start, end);
      const body = state.doc.slice(turn.body, end);
      if (!complete && !state.search.query) {
        const live = old?.turn === turn && old.stream ? old : section;
        updateStream(live, source);
        if (live === old) continue;
      } else {
        parseReply(section, source);
      }
      if (complete) highlightCode(section);
      if (complete || state.search.query) decorateCodeBlocks(section);
      if (complete && body.trim()) addReplyTools(section,body,latest);
      if (old) old.replaceWith(section);
      else answer.append(section);
    }
    if (state.busy && state.fresh && root.dataset.motion==='on') {
      const node=answer.lastElementChild?.lastElementChild?.lastChild;
      if (node?.nodeType===Node.TEXT_NODE && !node.parentElement.closest('pre,code,.katex')) {
        const tail=node.splitText(Math.max(0,node.length-state.fresh));
        const span=document.createElement('span');
        span.className='fresh-chunk';
        tail.replaceWith(span);
        span.append(tail);
      }
    }
    state.fresh=0;
  }

  function appendCaret() {
    const caret = document.createElement('span');
    caret.className = 'caret';
    caret.setAttribute('aria-hidden', 'true');
    const last = answer.lastElementChild?.lastElementChild;
    if (last && /^(P|LI|H1|H2|H3|H4|BLOCKQUOTE|TD|TH)$/.test(last.tagName)) {
      last.appendChild(caret);
    } else {
      answer.appendChild(caret);
    }
  }

  function render(final = false) {
    state.renderQueued = false;
    final = final || !state.busy;
    renderReplies(final);
    if (state.busy) appendCaret();
    if (state.follow) content.scrollTo({top:content.scrollHeight, behavior:'instant'});
    updateBottomButton();
    if (state.search.open && state.search.query) applySearchHighlights(false, state.search.index);
    if (state.busy) scheduleLiveFit();
  }

  function scheduleRender() {
    if (state.renderQueued) return;
    state.renderQueued = true;
    requestAnimationFrame(() => {
      if (state.renderQueued) render(false);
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
    hideCtxMenu();
  }, { passive: true });

  // ---------------- 后端推送 ----------------
  window.__rsStart = (meta = {}) => {
    state.busy = true;
    state.started = true;
    state.error = null;
    state.follow = true;
    hideError();
    if (typeof meta.doc === "string") state.doc = meta.doc;
    else if (meta.marker) {
      state.doc += meta.marker;
    }
    if (meta.marker) {
      const start = state.doc.length - meta.marker.length;
      state.turns = state.turns.filter(turn => turn.start < start);
      state.turns.push({start,body:state.doc.length});
    } else if (typeof meta.doc === 'string' && !meta.doc) {
      state.turns = [{start:0, body:0}];
    }
    state.startedAt = performance.now();
    updateStatus('busy');
    updateSendButton();
    updatePlaceholder();
    render(false);
    startClock();
    startStatusWave();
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
    state.fresh = (state.fresh || 0) + chunk.length;
    state.doc += chunk;
    scheduleRender();
  };

  window.__rsEnd = (meta = {}) => {
    state.busy = false;
    stopClock();
    updateSendButton();
    updatePlaceholder();
    render(true);
    if (state.follow) content.scrollTo({top:content.scrollHeight, behavior:'instant'});
    updateBottomButton();
    state.error = null;
    hideError();
    scheduleFinalFit();
    if (meta.stopped) {
      setStatus(meta.status || '已停止', 'err');
    } else {
      setStatus(meta.status || '完成', 'ok');
    }
    finishStatusWave();
  };

  window.__rsError = (meta = {}) => {
    state.busy = false;
    stopClock();
    if (typeof meta.doc === 'string') {
      state.doc = meta.doc;
      state.turns = state.turns.filter((turn,i)=>!i || turn.body<=state.doc.length);
    }
    updateSendButton();
    updatePlaceholder();
    state.error = meta;
    render(true);
    setStatus('出错', 'err');
    showError(meta);
    scheduleFinalFit();
    finishStatusWave();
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

  window.__rsConfig = (meta = {}) => {
    if (typeof meta.auto_fit === 'boolean') {
      state.autoFit = meta.auto_fit;
      if (!state.autoFit && state.fitTimer) {
        clearTimeout(state.fitTimer);
        state.fitTimer = null;
      }
    }
  };

  window.__uiToast = showToast;
  window.__uiAchv = (meta = {}) => {
    window.__rsAchv(meta);
    if (achvLayer && !achvLayer.hidden) loadAchievements(true);
  };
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
    refreshSettingsMeshColors();
    notifySettingsFrame({ type: 'snapask-settings-theme', theme });
  };
  window.__setScale = (scale) => {
    if (scale) {
      root.style.setProperty('--scale', String(scale));
      notifySettingsFrame({ type: 'snapask-settings-scale', scale });
    }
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
    setFlowBusy(state.busy);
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
    if (!list.length) window.__resetTint();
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
      const preview = document.createElement('button');
      preview.type = 'button';
      preview.className = 'thumb-preview';
      preview.title = '放大截图';
      preview.setAttribute('aria-label', '放大截图');
      preview.addEventListener('click', async () => {
        const res = await call('preview_image', t.index);
        if (!res || !res.ok) showToast((res && res.error) || '打开截图预览失败', true);
      });
      const img = document.createElement('img');
      img.src = t.src || '';
      img.alt = '';
      img.draggable = false;
      preview.appendChild(img);
      box.appendChild(preview);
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
    if (state.busy || state.sending) return;
    hideError();
    state.follow = true;
    state.sending = true;
    try {
      const res = await call('retry');
      if (!res?.ok) showToast(res?.error || '重试失败', true);
    } finally {
      state.sending = false;
    }
  });
  btnNeedKey.addEventListener('click', () => openSettingsDrawer('account'));
  $('#btnErrorClose').addEventListener('click', hideError);

  // ---------------- 发送 / 停止 ----------------
  function clearQuote() {
    state.quote = '';
    quoteText.textContent = '';
    quoteBar.hidden = true;
  }

  function openConfirm(hits, draft) {
    state.pendingConfirm = draft;
    $('#window').inert = true;
    modalText.textContent =
      '这段内容里好像有：' + hits.join('、') +
      '\n\n仍要发送给模型吗？';
    modalScrim.hidden = false;
    $('#modalCancel').focus();
  }

  function closeConfirm() {
    modalScrim.hidden = true;
    state.pendingConfirm = null;
    $('#window').inert = false;
    input.focus();
  }

  $('#modalCancel').addEventListener('click', closeConfirm);
  modalScrim.addEventListener('click', (e) => {
    if (e.target === modalScrim) closeConfirm();
  });
  $('#modalOk').addEventListener('click', () => {
    const pending = state.pendingConfirm;
    closeConfirm();
    if (pending) sendDraft(pending, true);
  });

  async function sendDraft(draft, force) {
    if (state.sending || state.busy) return;
    state.sending = true;
    state.follow = true;
    hideError();
    try {
      const res = await call('send', draft.text.trim(), draft.quote, force);
      if (res && res.confirm && Array.isArray(res.confirm.hits)) {
        openConfirm(res.confirm.hits, draft);
      } else if (res && res.ok) {
        // The bridge can return after the user has started the next question.
        if (input.value === draft.text) { input.value = ''; autoGrow(); }
        if (state.quote === draft.quote) clearQuote();
      } else {
        showToast((res && res.error) || '发送失败，请重试', true);
      }
    } finally {
      state.sending = false;
    }
  }

  function submit() {
    if (!state.ready || state.pendingConfirm) return;
    if (state.busy) {
      call('stop');
      return;
    }
    if (!input.value.trim() && !state.quote && !hasPending()) {
      showToast('先输入问题');
      input.focus();
      return;
    }
    sendDraft({ text: input.value, quote: state.quote }, false);
  }

  btnSend.addEventListener('click', submit);
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      if (!state.busy && !e.repeat) submit();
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

  answer.addEventListener('mouseup', (e) => {
    if (e.button === 2) return;
    setTimeout(showSelbar, 0);
  });
  window.addEventListener('resize', () => {
    hideSelbar();
    hideCtxMenu();
  });
  document.addEventListener('mousedown', (e) => {
    if (!selbar.contains(e.target)) hideSelbar();
    if (e.button === 2) return;
    if (!ctxMenu.contains(e.target)) hideCtxMenu();
  });

  function setQuote(text) {
    if (!text) return;
    state.quote = text;
    quoteText.textContent = text;
    quoteBar.hidden = false;
    try { window.getSelection().removeAllRanges(); } catch (e) { /* ignore */ }
    hideSelbar();
    input.focus();
  }

  $('#selQuote').addEventListener('click', () => {
    setQuote(state.selText);
  });

  $('#selCopy').addEventListener('click', async () => {
    if (!state.selText) return;
    if (!await copyWithToast(state.selText, '已复制选中文字')) return;
    hideSelbar();
  });

  $('#quoteClose').addEventListener('click', clearQuote);

  // ---------------- 自动适应窗口高度 ----------------
  function desiredPageHeight() {
    const chrome = window.innerHeight - content.clientHeight;
    return Math.ceil(chrome + Math.max(0, content.scrollHeight));
  }

  function requestFit(growOnly) {
    if (!state.autoFit || !state.ready) return;
    const want = desiredPageHeight();
    if (!Number.isFinite(want)) return;
    if (growOnly && want <= window.innerHeight + 4) return;
    call('fit_window', window.innerHeight, want, !!growOnly);
  }

  function scheduleLiveFit() {
    if (!state.autoFit || state.fitTimer) return;
    state.fitTimer = setTimeout(() => {
      state.fitTimer = null;
      requestFit(true);
    }, 350);
  }

  function scheduleFinalFit() {
    if (!state.autoFit) return;
    if (state.fitTimer) {
      clearTimeout(state.fitTimer);
      state.fitTimer = null;
    }
    state.fitTimer = setTimeout(() => {
      state.fitTimer = null;
      requestFit(false);
    }, 150);
  }

  // ---------------- 动效：SiriWave 与设置抽屉 mesh ----------------
  function motionAllowed() {
    return state.motion !== false;
  }

  function ensureSiriWave() {
    if (state.siri) return state.siri;
    if (!window.SiriWave) return null;
    try {
      const siri = new window.SiriWave({
        container: statusWaveCanvas,
        width: 58,
        height: 26,
        style: 'ios',
        color: '#6b86ff',
        amplitude: 0.02,
        speed: 0.15,
        autostart: false,
        pixelDepth: 0.04,
        lerpSpeed: 0.15,
        globalCompositeOperation: 'source-over',
        curveDefinition: [
          { attenuation: 1.8, lineWidth: 1, opacity: 0.5 },
          { attenuation: 1, lineWidth: 1.3, opacity: 0.95 },
        ],
      });
      siri.stop();
      state.siri = siri;
      return siri;
    } catch (err) {
      console.warn('SiriWave init failed:', err);
      return null;
    }
  }

  function startStatusWave() {
    if (!motionAllowed()) return;
    const siri = ensureSiriWave();
    if (!siri) return;
    if (state.siriTimer) {
      clearTimeout(state.siriTimer);
      state.siriTimer = null;
    }
    statusWaveEl.classList.add('siri-on');
    siri.start();
    siri.setSpeed(0.28);
    siri.setAmplitude(0.9);
  }

  function finishStatusWave() {
    const siri = state.siri;
    if (!siri) {
      statusWaveEl.classList.remove('siri-on');
      return;
    }
    siri.setSpeed(0.05);
    siri.setAmplitude(0.015);
    if (state.siriTimer) clearTimeout(state.siriTimer);
    state.siriTimer = setTimeout(() => {
      state.siriTimer = null;
      statusWaveEl.classList.remove('siri-on');
      try {
        if (state.siri) state.siri.stop();
      } catch (err) { /* ignore */ }
    }, 900);
  }

  function stopStatusWave() {
    if (state.siriTimer) {
      clearTimeout(state.siriTimer);
      state.siriTimer = null;
    }
    statusWaveEl.classList.remove('siri-on');
    try {
      if (state.siri) state.siri.stop();
    } catch (err) { /* ignore */ }
  }

  function meshPalette() {
    return root.dataset.theme === 'dark'
      ? ['#3f55ff', '#995cff', '#25b8ff', '#ff5c9c']
      : ['#8ba4ff', '#c2a6ff', '#8fe0ff', '#ffc2d3'];
  }

  function ensureSettingsMesh() {
    if (state.mesh) return state.mesh;
    const lib = window.MeshGradientLib;
    if (!lib || !lib.MeshGradient) return null;
    if (typeof lib.MeshGradient.isSupported === 'function'
        && !lib.MeshGradient.isSupported()) return null;
    try {
      const mg = new lib.MeshGradient();
      mg.init(settingsMesh, {
        colors: meshPalette(),
        pixelRatio: Math.min(window.devicePixelRatio || 1, 1.35),
        targetFps: 30,
        animationSpeed: 0.35,
        frequency: 1,
        appearance: 'smooth',
        appearanceDuration: 450,
        pauseOnOutsideViewport: false,
        reducedMotion: 'ignore',
        useLegacyLoadedClassBehavior: false,
        callbacks: {
          onError: (err) => console.warn('MeshGradient failed:', err),
        },
      });
      state.mesh = mg;
      return mg;
    } catch (err) {
      console.warn('MeshGradient init failed:', err);
      settingsDrawer.classList.remove('mesh-on');
      return null;
    }
  }

  function startSettingsMesh() {
    if (settingsLayer.hidden || !motionAllowed()) {
      stopSettingsMesh();
      return;
    }
    const setup = () => {
      if (settingsLayer.hidden || !motionAllowed()) return;
      const mg = ensureSettingsMesh();
      if (!mg) return;
      settingsDrawer.classList.add('mesh-on');
      try { mg.play(); } catch (err) { /* ignore */ }
    };
    if (state.mesh) {
      setup();
    } else {
      // 等抽屉完成布局后再创建 WebGL 上下文
      requestAnimationFrame(() => requestAnimationFrame(setup));
    }
  }

  function stopSettingsMesh() {
    settingsDrawer.classList.remove('mesh-on');
    if (state.mesh) {
      try { state.mesh.pause(); } catch (err) { /* ignore */ }
    }
  }

  function refreshSettingsMeshColors() {
    if (!state.mesh) return;
    try {
      if (typeof state.mesh.setColors === 'function') state.mesh.setColors(meshPalette());
      else if (typeof state.mesh.update === 'function') state.mesh.update({ colors: meshPalette() });
    } catch (err) { /* ignore */ }
  }

  function updateMeshPointer(xPercent, yPercent) {
    if (!settingsDrawer) return;
    const xPercentClamped = Math.max(0, Math.min(100, Number(xPercent) || 0));
    const yPercentClamped = Math.max(0, Math.min(100, Number(yPercent) || 0));
    const x = (xPercentClamped / 100) * 2 - 1;
    const y = (yPercentClamped / 100) * 2 - 1;
    settingsDrawer.style.setProperty('--mesh-x', `${(x * 6).toFixed(2)}px`);
    settingsDrawer.style.setProperty('--mesh-y', `${(y * 4).toFixed(2)}px`);
    settingsDrawer.style.setProperty('--glow-x', `${xPercentClamped.toFixed(1)}%`);
    settingsDrawer.style.setProperty('--glow-y', `${yPercentClamped.toFixed(1)}%`);
  }

  function updateMeshPointerFromFrame(nx, ny) {
    if (!settingsFrame || !settingsDrawer) return;
    const frame = settingsFrame.getBoundingClientRect();
    const drawer = settingsDrawer.getBoundingClientRect();
    if (!frame.width || !frame.height || !drawer.width || !drawer.height) return;
    const fx = Math.max(-1, Math.min(1, Number(nx) || 0));
    const fy = Math.max(-1, Math.min(1, Number(ny) || 0));
    const x = frame.left - drawer.left + ((fx + 1) / 2) * frame.width;
    const y = frame.top - drawer.top + ((fy + 1) / 2) * frame.height;
    updateMeshPointer((x / drawer.width) * 100, (y / drawer.height) * 100);
  }

  function syncEffectsAfterMotionChange() {
    if (motionAllowed()) {
      if (!settingsLayer.hidden) startSettingsMesh();
      if (state.busy) startStatusWave();
    } else {
      stopSettingsMesh();
      stopStatusWave();
    }
  }

  function applyMotionState(on) {
    state.motion = on !== false;
    root.dataset.motion = state.motion ? 'on' : 'off';
    notifySettingsFrame({ type: 'snapask-settings-motion', motion: state.motion });
    syncEffectsAfterMotionChange();
  }
  window.__setMotion = applyMotionState;

  settingsDrawer.addEventListener('pointermove', (event) => {
    if (!motionAllowed() || settingsLayer.hidden) return;
    const rect = settingsDrawer.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    updateMeshPointer(
      ((event.clientX - rect.left) / rect.width) * 100,
      ((event.clientY - rect.top) / rect.height) * 100,
    );
  }, { passive: true });
  settingsDrawer.addEventListener('pointerleave', () => updateMeshPointer(50, 50));

  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      stopSettingsMesh();
    } else if (!settingsLayer.hidden && motionAllowed()) {
      startSettingsMesh();
    }
  });

  // ---------------- 设置抽屉（结果窗内嵌完整设置页） ----------------
  function notifySettingsFrame(message) {
    try {
      if (settingsFrame && settingsFrame.contentWindow) {
        settingsFrame.contentWindow.postMessage(message, '*');
      }
    } catch (err) { /* ignore */ }
  }

  function closeSettingsDrawer() {
    stopSettingsMesh();
    updateMeshPointer(50, 50);
    settingsLayer.hidden = true;
  }

  function openSettingsDrawer(page = 'look') {
    closeAchievementsDrawer();
    closeSearch();
    hideCtxMenu();
    hideSelbar();
    exportMenu.hidden = true;
    const safe = ['account', 'look', 'behave', 'other'].includes(page) ? page : 'look';
    try {
      settingsFrame.src = `settings.html?embed=1&page=${encodeURIComponent(safe)}&_=${Date.now()}`;
    } catch (err) { /* ignore */ }
    settingsLayer.hidden = false;
    startSettingsMesh();
  }

  window.__openSettingsDrawer = (page) => openSettingsDrawer(page || 'look');
  settingsScrim.addEventListener('click', closeSettingsDrawer);
  $('#settingsClose').addEventListener('click', closeSettingsDrawer);

  window.addEventListener('message', async (event) => {
    const source = settingsFrame.contentWindow;
    if (source && event.source !== source) return;
    const data = event.data || {};
    if (data.type === 'snapask-settings-close') {
      closeSettingsDrawer();
      return;
    }
    if (data.type === 'snapask-settings-pointer') {
      if (motionAllowed() && !settingsLayer.hidden) {
        if (data.leave) updateMeshPointer(50, 50);
        else updateMeshPointerFromFrame(data.nx, data.ny);
      }
      return;
    }
    if (data.type !== 'snapask-settings-call') return;
    let value = null;
    try {
      value = await call('settings_rpc', String(data.name || ''),
        Array.isArray(data.args) ? data.args : []);
    } catch (err) {
      console.error('settings bridge failed:', err);
    }
    try {
      if (event.source) {
        event.source.postMessage({ type: 'snapask-settings-result', id: data.id, value }, '*');
      }
    } catch (err) { /* ignore */ }
  });

  // ---------------- 成就侧边抽屉 ----------------
  function closeAchievementsDrawer() {
    if (!achvLayer || achvLayer.hidden) return;
    state.achvSeq += 1;
    achvLayer.hidden = true;
    if (achvChip) achvChip.setAttribute('aria-expanded', 'false');
  }

  function makeAchvCard(item) {
    const card = document.createElement('div');
    card.className = 'achv-card' + (item.unlocked ? ' unlocked' : '');
    const icon = document.createElement('div');
    icon.className = 'achv-icon';
    icon.innerHTML = '<svg viewBox="0 0 24 24" class="icon" aria-hidden="true">'
      + '<use href="#i-star"></use></svg>';
    const main = document.createElement('div');
    main.className = 'achv-main';
    const row = document.createElement('div');
    row.className = 'achv-row';
    const name = document.createElement('div');
    name.className = 'achv-name';
    name.textContent = item.title || '';
    const status = document.createElement('div');
    status.className = 'achv-state';
    status.textContent = item.unlocked ? '已解锁' : '未解锁';
    row.appendChild(name);
    row.appendChild(status);
    const desc = document.createElement('div');
    desc.className = 'achv-desc';
    desc.textContent = item.desc || '';
    main.appendChild(row);
    main.appendChild(desc);
    const target = Math.max(1, Number(item.target || 1));
    const cur = Math.min(Number(item.current || 0), target);
    const bar = document.createElement('div');
    bar.className = 'achv-bar';
    const fill = document.createElement('i');
    fill.className = 'achv-fill';
    fill.style.width = `${Math.min(100, Math.round(cur / target * 100))}%`;
    bar.appendChild(fill);
    main.appendChild(bar);
    const progress = document.createElement('div');
    progress.className = 'achv-progress';
    const left = document.createElement('span');
    left.textContent = item.unlocked ? '已完成' : '进度';
    const right = document.createElement('span');
    right.textContent = `${cur} / ${target}`;
    progress.appendChild(left);
    progress.appendChild(right);
    main.appendChild(progress);
    card.appendChild(icon);
    card.appendChild(main);
    return card;
  }

  function renderAchievements(data) {
    const items = Array.isArray(data && data.items) ? data.items : [];
    const achv = (data && data.achv) || {};
    if (achvHint) {
      achvHint.textContent = achv.total
        ? `已解锁 ${achv.unlocked}/${achv.total} · 继续加油`
        : '';
    }
    if (data && data.achv) window.__rsAchv(data.achv);
    if (!achvList) return;
    achvList.innerHTML = '';
    if (!items.length) {
      achvList.innerHTML = '<div class="achv-empty">还没有成就数据。</div>';
      return;
    }
    for (const item of items) achvList.appendChild(makeAchvCard(item));
  }

  async function loadAchievements(silent = false) {
    if (!achvLayer || achvLayer.hidden) return;
    const seq = ++state.achvSeq;
    if (!silent) {
      if (achvHint) achvHint.textContent = '加载中…';
      if (achvList) achvList.innerHTML = '<div class="achv-empty">正在加载成就…</div>';
    }
    const data = await call('achievements_state');
    if (seq !== state.achvSeq || !achvLayer || achvLayer.hidden) return;
    if (!data || !Array.isArray(data.items)) {
      if (achvHint) achvHint.textContent = '';
      if (achvList) achvList.innerHTML = '<div class="achv-empty">暂时无法读取成就。</div>';
      return;
    }
    renderAchievements(data);
  }

  function openAchievementsDrawer() {
    if (!achvLayer) return;
    if (!achvLayer.hidden) {
      loadAchievements(true);
      return;
    }
    closeSettingsDrawer();
    closeSearch();
    hideCtxMenu();
    hideSelbar();
    exportMenu.hidden = true;
    achvLayer.hidden = false;
    if (achvChip) achvChip.setAttribute('aria-expanded', 'true');
    loadAchievements();
  }

  window.__openAchievementsDrawer = () => openAchievementsDrawer();
  if (achvScrim) achvScrim.addEventListener('click', closeAchievementsDrawer);
  if ($('#achvClose')) $('#achvClose').addEventListener('click', closeAchievementsDrawer);

  // ---------------- 回答内查找 ----------------
  function clearSearchHighlights() {
    answer.querySelectorAll('mark.search-hit').forEach((mark) => {
      const parent = mark.parentNode;
      if (!parent) return;
      parent.replaceChild(document.createTextNode(mark.textContent || ''), mark);
      parent.normalize();
    });
    state.search.hits = [];
    state.search.index = -1;
  }

  function updateFindCount() {
    const q = state.search.query;
    if (!q) {
      findCount.textContent = '';
    } else if (!state.search.hits.length) {
      findCount.textContent = '无';
    } else {
      findCount.textContent = `${state.search.index + 1}/${state.search.hits.length}`;
    }
  }

  function markSearchIndex(index, scroll) {
    const hits = state.search.hits;
    if (!hits.length) {
      updateFindCount();
      return;
    }
    const idx = ((index % hits.length) + hits.length) % hits.length;
    hits.forEach((h) => h.classList.remove('current'));
    state.search.index = idx;
    const hit = hits[idx];
    hit.classList.add('current');
    if (scroll) {
      state.follow = false;
      try {
        hit.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'smooth' });
      } catch (err) { /* ignore */ }
    }
    updateFindCount();
  }

  function applySearchHighlights(scroll, index = 0) {
    clearSearchHighlights();
    const q = state.search.query;
    const hits = [];
    if (q) {
      const rq = q.toLowerCase();
      const walker = document.createTreeWalker(answer, NodeFilter.SHOW_TEXT, {
        acceptNode(node) {
          const parent = node.parentElement;
          if (!parent) return NodeFilter.FILTER_REJECT;
          if (parent.closest('.block-tools, .reply-tools, .gutter, .caret, .katex')) return NodeFilter.FILTER_REJECT;
          if (!node.nodeValue) return NodeFilter.FILTER_REJECT;
          return NodeFilter.FILTER_ACCEPT;
        },
      });
      const nodes = [];
      while (walker.nextNode()) nodes.push(walker.currentNode);
      for (const node of nodes) {
        const text = node.nodeValue;
        const lower = text.toLowerCase();
        let idx = lower.indexOf(rq);
        if (idx < 0) continue;
        let pos = 0;
        const frag = document.createDocumentFragment();
        while (idx >= 0) {
          if (idx > pos) frag.appendChild(document.createTextNode(text.slice(pos, idx)));
          const mark = document.createElement('mark');
          mark.className = 'search-hit';
          mark.textContent = text.slice(idx, idx + q.length);
          frag.appendChild(mark);
          hits.push(mark);
          pos = idx + q.length;
          idx = lower.indexOf(rq, pos);
        }
        if (pos < text.length) frag.appendChild(document.createTextNode(text.slice(pos)));
        node.parentNode.replaceChild(frag, node);
      }
    }
    state.search.hits = hits;
    state.search.index = hits.length ? 0 : -1;
    if (hits.length) markSearchIndex(Math.max(0, Math.min(index, hits.length - 1)), !!scroll);
    else updateFindCount();
  }

  function openSearch() {
    state.search.open = true;
    findBar.hidden = false;
    findInput.focus();
    findInput.select();
    if (state.search.query) applySearchHighlights(true);
    else updateFindCount();
  }

  function closeSearch() {
    if (!state.search.open) return;
    state.search.open = false;
    state.search.query = '';
    findInput.value = '';
    findCount.textContent = '';
    findBar.hidden = true;
    clearSearchHighlights();
    findInput.blur();
  }

  function stepSearch(delta) {
    if (!state.search.hits.length) return;
    markSearchIndex(state.search.index + delta, true);
  }

  findInput.addEventListener('input', () => {
    state.search.query = findInput.value;
    applySearchHighlights(true);
  });
  findInput.addEventListener('keydown', (e) => {
    e.stopPropagation();
    if (e.key === 'Enter') {
      e.preventDefault();
      if (!state.search.hits.length && findInput.value) {
        state.search.query = findInput.value;
        applySearchHighlights(false);
      }
      stepSearch(e.shiftKey ? -1 : 1);
    } else if (e.key === 'Escape') {
      e.preventDefault();
      closeSearch();
    }
  });
  $('#findPrev').addEventListener('click', () => stepSearch(-1));
  $('#findNext').addEventListener('click', () => stepSearch(1));
  $('#findClose').addEventListener('click', closeSearch);

  // ---------------- 正文右键菜单 ----------------
  function answerSelectionText() {
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed || !sel.rangeCount) return '';
    const range = sel.getRangeAt(0);
    if (!answer.contains(range.commonAncestorContainer)) return '';
    return sel.toString().trim();
  }

  function hideCtxMenu() {
    ctxMenu.hidden = true;
  }

  function openCtxMenu(x, y) {
    const quoteSelBtn = ctxMenu.querySelector('[data-ctx="quoteSel"]');
    const quoteRegionBtn = ctxMenu.querySelector('[data-ctx="quoteRegion"]');
    if (quoteSelBtn) quoteSelBtn.disabled = !state.ctxSel;
    if (quoteRegionBtn) quoteRegionBtn.disabled = !state.thumbs.length;
    ctxMenu.hidden = false;
    const w = ctxMenu.offsetWidth;
    const h = ctxMenu.offsetHeight;
    const left = Math.max(6, Math.min(x, window.innerWidth - w - 6));
    const top = Math.max(6, Math.min(y, window.innerHeight - h - 6));
    ctxMenu.style.left = `${left}px`;
    ctxMenu.style.top = `${top}px`;
  }

  answer.addEventListener('mousedown', (e) => {
    if (!state.ready) return;
    if (e.button !== 2) return;
    e.preventDefault();
    hideSelbar();
    state.ctxSel = answerSelectionText();
    openCtxMenu(e.clientX, e.clientY);
  });
  document.addEventListener('contextmenu', (e) => {
    if (!state.ready) return;
    if (!answer.contains(e.target)) return;
    e.preventDefault();
  });

  ctxMenu.addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-ctx]');
    if (!btn || btn.disabled) return;
    const kind = btn.dataset.ctx;
    if (kind === 'quoteSel') {
      const text = state.ctxSel || answerSelectionText();
      hideCtxMenu();
      if (!text) {
        showToast('先在回答里选中文字');
        return;
      }
      setQuote(text);
      return;
    }
    if (kind === 'quoteRegion') {
      hideCtxMenu();
      const res = await call('quote_region');
      if (res && res.error) showToast(res.error, true);
      return;
    }
    hideCtxMenu();
    if (kind === 'copyAll') await copyAllPlain();
    else if (kind === 'copyCode') await copyAllCode();
  });

  // ---------------- 代码复制 / 工具栏 ----------------
  function plainAnswer(md) {
    const lines = [];
    let inCode = false;
    for (const raw of String(md || '').split(/\r?\n/)) {
      if (raw.trim().startsWith('```')) {
        inCode = !inCode;
        continue;
      }
      if (inCode) {
        lines.push(raw);
        continue;
      }
      let line = raw;
      if (line.startsWith('>')) line = line.replace(/^>+\s?/, '').replace(/\s+$/, '');
      line = line.replace(/^#{1,6}\s+/, '')
        .replace(/\*\*/g, '')
        .replace(/`/g, '')
        .replace(/~~/g, '');
      lines.push(line);
    }
    return lines.join('\n').replace(/\n{3,}/g, '\n\n').trim();
  }

  async function copyWithToast(text, message) {
    const ok = await call('copy_text', text);
    showToast(ok ? message : '复制失败，请重试', !ok);
    return ok;
  }

  async function copyAllPlain() {
    if (!state.doc) {
      showToast('还没有内容');
      return;
    }
    const text = plainAnswer(state.doc);
    await copyWithToast(text, `已复制全文 · ${text.length} 字`);
  }

  async function copyAllCode() {
    const blocks = [];
    const re = /```[^\n]*\n([\s\S]*?)```/g;
    let m;
    while ((m = re.exec(state.doc)) !== null) {
      const body = m[1].replace(/\n+$/, '');
      if (body.trim()) blocks.push(body);
    }
    if (!blocks.length) {
      showToast('回答里没有代码块');
      return;
    }
    const text = blocks.join('\n\n');
    await copyWithToast(text, `已复制 ${blocks.length} 段代码 · ${text.length} 字`);
  }

  $('#btnCopyAll').addEventListener('click', () => copyAllPlain());

  $('#btnHistory').addEventListener('click', () => call('open_history'));
  $('#btnSettings').addEventListener('click', () => openSettingsDrawer('look'));
  $('#btnAchv').addEventListener('click', () => {
    if (achvLayer && !achvLayer.hidden) closeAchievementsDrawer();
    else openAchievementsDrawer();
  });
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
  $('#btnClose').addEventListener('click', () => window.closeWithMotion(() => call('close')));
  const titlebarEl = document.querySelector('.titlebar');
  if (titlebarEl) {
    titlebarEl.addEventListener('dblclick', (e) => {
      if (e.target.closest('button')) return;
      call('toggle_maximize');
    });
  }
  // 键盘快捷键
  document.addEventListener('keydown', (e) => {
    if (e.isComposing) return;
    if (state.pendingConfirm) {
      if (e.key === 'Escape') closeConfirm();
      return;
    }
    if (!achvLayer.hidden) {
      if (e.key === 'Escape') {
        e.preventDefault();
        closeAchievementsDrawer();
      }
      return;
    }
    if (!settingsLayer.hidden) {
      if (e.key === 'Escape') {
        e.preventDefault();
        closeSettingsDrawer();
      }
      return;
    }
    const mod = e.ctrlKey || e.metaKey;
    if (e.key === 'Escape') {
      if (!ctxMenu.hidden) {
        hideCtxMenu();
        return;
      }
      if (state.search.open) {
        closeSearch();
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
      window.closeWithMotion(() => call('close'));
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
    if (key === 'f') {
      e.preventDefault();
      openSearch();
    } else if (key === 'h') {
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
      call('export_card').then((res) => {
        if (res && res.message) showToast(res.message, !res.ok);
      });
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
    if (typeof a.motion === 'boolean') applyMotionState(a.motion);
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
    if (typeof info.auto_fit === 'boolean') state.autoFit = info.auto_fit;
    updateSendButton();
    render(false);
    if (state.busy) startStatusWave();
  }

  async function boot() {
    if (state.booted) return;
    state.booted = true;
    const appearance = await call('appearance');
    applyAppearance(appearance);
    window.__visual(appearance);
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
