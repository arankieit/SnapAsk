/* 截问 SnapAsk · 设置（Web） */
(() => {
  'use strict';

  const EMBED = window.self !== window.top;
  const rpcPending = new Map();
  let rpcSeq = 0;
  if (EMBED) {
    document.documentElement.classList.add('embed');
    window.__SnapCallBridge = (name, ...args) => new Promise((resolve) => {
      const id = ++rpcSeq;
      rpcPending.set(id, resolve);
      window.parent.postMessage({ type: 'snapask-settings-call', id, name, args }, '*');
    });
    window.addEventListener('message', (event) => {
      const data = event.data || {};
      if (data.type === 'snapask-settings-result') {
        const resolve = rpcPending.get(data.id);
        if (resolve) {
          rpcPending.delete(data.id);
          resolve(data.value === undefined ? null : data.value);
        }
      } else if (data.type === 'snapask-settings-theme') {
        window.Snap.applyTheme(data.theme);
      } else if (data.type === 'snapask-settings-scale') {
        window.Snap.applyScale(data.scale);
      } else if (data.type === 'snapask-settings-motion') {
        window.Snap.applyMotion(data.motion);
      }
    });

    let pointerQueued = false;
    let pointerLast = null;
    window.addEventListener('pointermove', (event) => {
      pointerLast = event;
      if (pointerQueued) return;
      pointerQueued = true;
      requestAnimationFrame(() => {
        pointerQueued = false;
        if (!pointerLast) return;
        const nx = (pointerLast.clientX / Math.max(1, window.innerWidth)) * 2 - 1;
        const ny = (pointerLast.clientY / Math.max(1, window.innerHeight)) * 2 - 1;
        window.parent.postMessage({ type: 'snapask-settings-pointer', nx, ny }, '*');
      });
    }, { passive: true });
    window.addEventListener('mouseleave', () => {
      window.parent.postMessage({ type: 'snapask-settings-pointer', nx: 0, ny: 0, leave: true }, '*');
    });
  }

  const $ = (id) => document.getElementById(id);
  const S = {
    st: null,
    page: 'account',
    booted: false,
    busy: false,
    ollamaOk: null,
  };

  const BEHAVIOR_TOGGLES = [
    ['copy_image', '截图入剪贴板', '框选成功后，把这一帧图片也放进剪贴板'],
    ['ask_before_analyze', '框选后先问再分析', '关闭后，框选完直接开始分析'],
    ['auto_fit', '窗口高度自适应', '流式回答时窗口随内容长高，结束后按内容调整'],
    ['typing_sound', '打字音效', '流式回答时播放极轻的敲击声'],
    ['clipboard_watch', '剪贴板接管', '别的程序复制图片后自动弹出提问条'],
    ['clipboard_text_watch', '剪贴板文字也接管', '复制一段文字后也能直接提问'],
    ['privacy_mask', '敏感信息自动打码', '发送前替换手机号、邮箱、API Key、身份证、银行卡'],
    ['history_enabled', '记录对话历史', '每轮问答自动写入 history.jsonl'],
  ];

  const HOTKEY_LABELS = {
    capture: '截图并提问', fullscreen: '全屏截图', attach: '追加截图',
    save: '保存当前截图', quit: '退出程序',
  };
  const ROLE_CONFIG = {
    capture: 'hotkey', fullscreen: 'fullscreen_hotkey', attach: 'attach_hotkey',
    save: 'save_hotkey', quit: 'quit_hotkey',
  };

  async function call(name, ...args) {
    return window.Snap.call(name, ...args);
  }

  function toast(text, error = false) {
    window.Snap.toast(text, error);
  }

  function setSwitch(el, on) {
    if (!el) return;
    el.classList.toggle('on', !!on);
    el.setAttribute('aria-checked', on ? 'true' : 'false');
  }

  function modelOptions(models, current) {
    const sel = $('modelSelect');
    sel.innerHTML = '';
    const seen = new Set();
    for (const m of models || []) {
      if (!m || seen.has(m)) continue;
      seen.add(m);
      const opt = document.createElement('option');
      opt.value = m;
      opt.textContent = m;
      sel.appendChild(opt);
    }
    if (current && !seen.has(current)) {
      const opt = document.createElement('option');
      opt.value = current;
      opt.textContent = current;
      sel.appendChild(opt);
    }
    if (current) sel.value = current;
  }

  // Keep unsaved fields intact when other controls refresh the whole settings state.
  const savedFields = new Map();
  function fieldValues(id) {
    const box = $(id);
    return JSON.stringify(box.matches('input') ? box.value :
      [...box.querySelectorAll('input')].map(input => input.value));
  }

  function refreshField(id, render, submitted) {
    const current = fieldValues(id);
    if (savedFields.has(id) && current !== (submitted[id] ?? savedFields.get(id))) return;
    render();
    savedFields.set(id, fieldValues(id));
  }

  function applyState(st, submitted = {}) {
    if (!st) return;
    S.st = st;
    const cfg = st.cfg || {};
    $('accentPicker').value = cfg.accent || '#5275ed';
    $('motionLevel').value = String(cfg.intensity || 100);
    $('tint').checked = !!cfg.tint;
    $('versionLabel').textContent = `v${st.version || ''}`;
    $('dataDir').textContent = st.data_dir || '';
    $('keyHint').textContent = st.key_set
      ? `已保存（${st.key_hint || '结尾隐藏'}）`
      : '尚未设置，填写后才能分析图片';
    $('keyInput').placeholder = st.key_set ? '粘贴新的 Key 以替换…' : '粘贴以 sk- 开头的 Key…';
    refreshField('apiBase', () => { $('apiBase').value = cfg.api_base || ''; }, submitted);
    modelOptions(st.models || [], cfg.model || '');
    $('serviceHint').textContent = st.mode === 'local'
      ? `本地模型 · ${cfg.ollama_model || ''}`
      : (st.key_set ? `DeepSeek · ${cfg.model || ''}` : '未配置 API Key');
    $('serviceHint').className = st.key_set || st.mode === 'local' ? 'hint ok' : 'hint warn';

    // 外观
    const scale = Number(cfg.font_scale || 1);
    $('fontValue').textContent = `${Math.round(scale * 100)}%`;
    setSwitch($('darkSwitch'), cfg.theme === 'dark');
    setSwitch($('motionSwitch'), cfg.motion !== false);
    const now = new Date();
    // 动效不随主题变化

    // 行为开关
    for (const [key] of BEHAVIOR_TOGGLES) {
      const el = document.querySelector(`.toggle-row[data-key="${key}"] .switch`);
      if (el) setSwitch(el, cfg[key] !== false);
    }

    // 其他
    setSwitch($('startupSwitch'), !!st.startup);
    $('achvHint').textContent = st.achv
      ? `已解锁 ${st.achv.unlocked}/${st.achv.total}`
      : '—';
    const achvHint = $('achvHint');

    // 快捷键
    refreshField('hotkeyRows', () => {
      const roles = st.hotkey_roles || [];
      const box = $('hotkeyRows');
      box.innerHTML = '';
      for (const [key, label] of roles) {
        const row = document.createElement('div');
        row.className = 'hotkey-row';
        const lab = document.createElement('div');
        lab.className = 'hlabel';
        lab.textContent = label;
        const input = document.createElement('input');
        input.type = 'text';
        input.value = cfg[key] || '';
        input.dataset.hotkey = key;
        input.spellcheck = false;
        input.autocomplete = 'off';
        input.placeholder = 'ctrl+alt+s';
        row.appendChild(lab);
        row.appendChild(input);
        box.appendChild(row);
      }
    }, submitted);
    const effective = st.hotkey_map || {};
    const parts = Object.entries(effective)
      .map(([k, v]) => `${HOTKEY_LABELS[k] || k} ${v}`);
    $('hotkeyHint').textContent = parts.length
      ? `当前生效：${parts.join('  ')}`
      : '改动后会立即重新注册';

    // 预设
    refreshField('presetRows', () => renderPresetRows(cfg.ask_presets || []), submitted);

    // 本地模型提示
    updateOllamaHint();

    // 服务模式
    S.mode = st.mode || 'deepseek';
  }

  function updateOllamaHint() {
    const el = $('ollamaHint');
    if (S.ollamaOk === true) {
      el.textContent = `检测到 Ollama · ${(S.st && S.st.ollama_model) || ''}`;
      el.className = 'hint ok';
    } else if (S.ollamaOk === false) {
      el.textContent = '未检测到本机 Ollama（需要 ollama serve 和视觉模型）';
      el.className = 'hint warn';
    } else {
      el.textContent = '检测中…';
      el.className = 'hint';
    }
  }

  async function refreshState() {
    const st = await call('init');
    if (st) {
      applyState(st);
      if (st.page) setPage(st.page, false);
    }
  }

  function setPage(page, fromUser = true) {
    if (!['account', 'look', 'behave', 'other'].includes(page)) page = 'account';
    S.page = page;
    document.querySelectorAll('.tabs .seg-btn').forEach((b, index) => {
      if (b.dataset.page === page) b.parentElement.style.setProperty('--tab', index);
      b.classList.toggle('active', b.dataset.page === page);
    });
    document.querySelectorAll('.settings-content .page').forEach((sec) => {
      sec.classList.toggle('active', sec.dataset.page === page);
    });
    if (!fromUser) return;
  }

  async function update(patch) {
    const submitted = Object.hasOwn(patch, 'api_base') ? { apiBase: fieldValues('apiBase') } : {};
    const res = await call('update', patch);
    if (!res || !res.ok) {
      toast((res && res.error) || '保存失败', true);
      return null;
    }
    if (res.state) applyState(res.state, submitted);
    return res;
  }

  function buildBehaviorToggles() {
    const box = $('toggleList');
    box.innerHTML = '';
    for (const [key, label, hint] of BEHAVIOR_TOGGLES) {
      const row = document.createElement('div');
      row.className = 'row toggle-row';
      row.dataset.key = key;
      const lab = document.createElement('div');
      lab.className = 'row-label';
      const name = document.createElement('div');
      name.className = 'label';
      name.textContent = label;
      const h = document.createElement('div');
      h.className = 'hint';
      h.textContent = hint;
      lab.appendChild(name);
      lab.appendChild(h);
      const sw = document.createElement('button');
      sw.type = 'button';
      sw.className = 'switch';
      sw.setAttribute('role', 'switch');
      sw.setAttribute('aria-checked', 'false');
      sw.title = label;
      sw.innerHTML = '<span class="switch-knob"></span>';
      sw.addEventListener('click', async () => {
        const on = !sw.classList.contains('on');
        setSwitch(sw, on);
        const res = await call('update', { [key]: on });
        if (!res || !res.ok) {
          setSwitch(sw, !on);
          toast((res && res.error) || '保存失败', true);
        }
      });
      row.appendChild(lab);
      row.appendChild(sw);
      box.appendChild(row);
    }
  }

  function renderPresetRows(presets) {
    const box = $('presetRows');
    box.innerHTML = '';
    presets.forEach((p) => addPresetRow(p || ''));
    if (!presets.length) addPresetRow('');
  }

  function addPresetRow(value = '') {
    const box = $('presetRows');
    const row = document.createElement('div');
    row.className = 'preset-row';
    const input = document.createElement('input');
    input.type = 'text';
    input.value = value;
    input.spellcheck = false;
    input.placeholder = '例如：解释一下这段报错';
    const del = document.createElement('button');
    del.type = 'button';
    del.className = 'icon-btn small';
    del.title = '删除这条预设';
    del.innerHTML = '<svg viewBox="0 0 24 24" class="icon"><use href="#i-close"></use></svg>';
    del.addEventListener('click', () => {
      const rows = box.querySelectorAll('.preset-row');
      if (rows.length <= 1) {
        input.value = '';
        return;
      }
      row.remove();
    });
    row.appendChild(input);
    row.appendChild(del);
    box.appendChild(row);
  }

  async function saveHotkeys() {
    const inputs = [...document.querySelectorAll('#hotkeyRows input[data-hotkey]')];
    const patch = {};
    for (const input of inputs) patch[input.dataset.hotkey] = input.value.trim();
    for (const [k, v] of Object.entries(patch)) {
      if (!v) {
        toast('快捷键不能为空', true);
        return;
      }
    }
    const before = S.st && S.st.hotkey_map ? { ...S.st.hotkey_map } : {};
    const submitted = { hotkeyRows: fieldValues('hotkeyRows') };
    const res = await call('update', patch);
    if (!res || !res.ok) {
      toast((res && res.error) || '快捷键保存失败', true);
      return;
    }
    if (res.state) applyState(res.state, submitted);
    else if (res.hotkey_map) {
      S.st.hotkey_map = res.hotkey_map;
    }
    const now = (res.hotkey_map || (res.state && res.state.hotkey_map) || {});
    const fallback = Object.entries(ROLE_CONFIG)
      .filter(([role, key]) => patch[key] && now[role] && now[role] !== patch[key])
      .map(([role]) => HOTKEY_LABELS[role] || role);
    toast(fallback.length
      ? `快捷键已保存；以下组合被占用，已自动改用备选：${fallback.join('、')}`
      : '快捷键已保存并重新注册');
    // 反馈行内提示
    const parts = Object.entries(now)
      .map(([k, v]) => `${HOTKEY_LABELS[k] || k} ${v}`);
    if (parts.length) $('hotkeyHint').textContent = `当前生效：${parts.join('  ')}`;
  }

  async function savePresets() {
    const values = [...document.querySelectorAll('#presetRows input')]
      .map((el) => el.value.trim()).filter(Boolean);
    if (!values.length) {
      toast('请至少填写一条预设问题', true);
      return;
    }
    const submitted = { presetRows: fieldValues('presetRows') };
    const res = await call('update', { ask_presets: values });
    if (!res || !res.ok) {
      toast((res && res.error) || '保存失败', true);
      return;
    }
    if (res.state) applyState(res.state, submitted);
    toast('预设问题已保存');
  }

  async function probeOllama() {
    S.ollamaOk = null;
    updateOllamaHint();
    const res = await call('probe_ollama');
    S.ollamaOk = !!(res && res.ok);
    updateOllamaHint();
    return res;
  }

  async function importTemplates() {
    const res = await call('import_templates');
    if (!res) return;
    if (res.cancelled) return;
    if (!res.ok) {
      toast(res.error || '导入失败', true);
      return;
    }
    if (res.state) applyState(res.state);
    toast(res.message || '已导入');
  }

  async function exportTemplates() {
    const res = await call('export_templates');
    if (!res) return;
    if (res.cancelled) return;
    toast(res.message || (res.error || '已导出'), !res.ok);
  }

  function bind() {
    for (const [id,key] of [['accentPicker','accent'],['motionLevel','intensity'],['tint','tint']]) {
      $(id).onchange = async () => {
        const el = $(id);
        const value = key === 'tint' ? el.checked : key === 'intensity' ? Number(el.value) : el.value;
        const res = await update({[key]:value});
        if (res) window.__visual(S.st.cfg);
        else applyState(S.st);
      };
    }
    let current = 0;
    const search = direction => {
      const term = $('filter').value.trim().toLowerCase();
      document.querySelectorAll('.search-match').forEach(el=>el.classList.remove('search-match'));
      $('filter').setCustomValidity('');
      if (!term) return;
      const hits = [...document.querySelectorAll('.page .row,.page .section-title,.hotkey-row,.preset-row')]
        .filter(el=>(el.textContent + ' ' + (el.querySelector('input[type=text]')?.value || '')).toLowerCase().includes(term));
      if (!hits.length) {
        $('filter').setCustomValidity('没有匹配项');
        if (direction) $('filter').reportValidity();
        return;
      }
      current = direction ? (current + direction + hits.length) % hits.length : 0;
      const item = hits[current];
      setPage(item.closest('.page').dataset.page);
      item.classList.add('search-match');
      item.scrollIntoView({block:'center'});
    };
    $('filter').oninput=()=>search(0);
    $('filter').onkeydown=e=>{
      if (e.isComposing) return;
      if (e.key==='Enter') search(e.shiftKey ? -1 : 1);
      if (e.key==='Escape' && e.target.value) {
        e.stopPropagation();
        e.preventDefault();
        e.target.value='';
        search(0);
      }
    };
    document.querySelectorAll('.tabs .seg-btn').forEach((b) => {
      b.addEventListener('click', () => setPage(b.dataset.page));
    });

    // 账户
    $('btnSaveKey').addEventListener('click', async () => {
      const val = $('keyInput').value.trim();
      if (!val) {
        toast('先粘贴 API Key', true);
        $('keyInput').focus();
        return;
      }
      const res = await call('edit_key', val);
      if (!res || !res.ok) {
        toast((res && res.error) || '保存失败', true);
        return;
      }
      if ($('keyInput').value.trim() === val) $('keyInput').value = '';
      S.st.key_set = true;
      S.st.key_hint = res.key_hint || '已保存';
      $('keyHint').textContent = `已保存（${S.st.key_hint}）`;
      $('keyInput').placeholder = '粘贴新的 Key 以替换…';
      $('serviceHint').textContent = `DeepSeek · ${S.st.cfg.model || ''}`;
      $('serviceHint').className = 'hint ok';
      S.mode = 'deepseek';
      toast('API Key 已保存');
    });
    $('keyInput').addEventListener('keydown', (e) => {
      if (e.key === 'Enter') $('btnSaveKey').click();
    });

    $('btnModels').addEventListener('click', async () => {
      $('btnModels').disabled = true;
      const res = await call('list_models');
      $('btnModels').disabled = false;
      if (!res) {
        toast('获取模型列表失败', true);
        return;
      }
      const models = res.models || [];
      modelOptions(models, S.st.cfg.model);
      if (S.st) S.st.models = models;
      toast(models.length ? `已刷新 ${models.length} 个模型` : '没有拿到模型列表，先用当前模型');
    });
    $('modelSelect').addEventListener('change', async () => {
      const model = $('modelSelect').value;
      const res = await update({ model });
      if (res) toast(`已切换到 ${model}`);
    });
    $('btnSaveBase').addEventListener('click', async () => {
      const base = $('apiBase').value.trim();
      if (!/^https?:\/\//i.test(base)) {
        toast('API 地址需要以 http:// 或 https:// 开头', true);
        return;
      }
      const res = await update({ api_base: base });
      if (res) toast('API 地址已保存');
    });

    // 外观
    $('fontMinus').addEventListener('click', async () => {
      const cur = Number(S.st.cfg.font_scale || 1);
      await changeScale(cur - 0.05);
    });
    $('fontPlus').addEventListener('click', async () => {
      const cur = Number(S.st.cfg.font_scale || 1);
      await changeScale(cur + 0.05);
    });
    $('fontReset').addEventListener('click', async () => { await changeScale(1); });
    $('darkSwitch').addEventListener('click', async () => {
      const want = S.st.cfg.theme !== 'dark' ? 'dark' : 'light';
      const theme = await call('set_theme', want);
      if (!theme) return;
      S.st.cfg.theme = theme;
      setSwitch($('darkSwitch'), theme === 'dark');
      window.Snap.applyTheme(theme);
    });
    let motionUpdating = false;
    $('motionSwitch').addEventListener('click', async () => {
      if (motionUpdating) return;
      motionUpdating = true;
      const want = !$('motionSwitch').classList.contains('on');
      setSwitch($('motionSwitch'), want);
      try {
        const res = await call('update', { motion: want });
        if (!res || !res.ok) {
          setSwitch($('motionSwitch'), !want);
          toast((res && res.error) || '保存失败', true);
          return;
        }
        if (res.state) applyState(res.state);
        window.Snap.applyMotion(want);
        toast(want ? '界面动效已开启' : '界面动效已关闭');
      } finally {
        motionUpdating = false;
      }
    });

    // 其他
    $('startupSwitch').addEventListener('click', async () => {
      const want = !$('startupSwitch').classList.contains('on');
      setSwitch($('startupSwitch'), want);
      const res = await call('set_startup', want);
      if (res) {
        setSwitch($('startupSwitch'), !!res.startup);
        toast(res.message || (res.ok ? '已保存' : '设置失败'), !res.ok);
      } else {
        setSwitch($('startupSwitch'), !want);
      }
    });
    $('btnAchievements').addEventListener('click', () => call('open_achievements'));
    $('btnSaveHotkeys').addEventListener('click', saveHotkeys);
    $('btnProbeOllama').addEventListener('click', probeOllama);
    $('btnUseLocal').addEventListener('click', async () => {
      const res = await call('use_local_model');
      if (!res || !res.ok) {
        toast((res && res.error) || '切换失败', true);
        return;
      }
      S.mode = 'local';
      $('serviceHint').textContent = `本地模型 · ${res.model || ''}`;
      $('serviceHint').className = 'hint ok';
      toast(`已切换到本地模型 ${res.model || ''}`);
    });
    $('btnExportTemplates').addEventListener('click', exportTemplates);
    $('btnImportTemplates').addEventListener('click', importTemplates);
    $('btnAddPreset').addEventListener('click', () => {
      if ($('presetRows').children.length >= 10) {
        toast('预设最多 10 条', true);
        return;
      }
      addPresetRow('');
      const inputs = $('presetRows').querySelectorAll('input');
      if (inputs.length) inputs[inputs.length - 1].focus();
    });
    $('btnSavePresets').addEventListener('click', savePresets);
    $('btnDiagnostic').addEventListener('click', async () => {
      const res = await call('export_diagnostic');
      if (!res) return;
      toast(res.message || res.error || '', !res.ok);
    });
    $('btnOpenFolder').addEventListener('click', async () => {
      const res = await call('open_data_folder');
      if (res && !res.ok) toast(res.error || '打开失败', true);
    });

    // 关闭
    const close = () => {
      if (EMBED) {
        window.parent.postMessage({ type: 'snapask-settings-close' }, '*');
        return;
      }
      window.closeWithMotion(() => call('close'));
    };
    $('btnClose').addEventListener('click', close);
    $('btnFootClose').addEventListener('click', close);
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') close();
    });
  }

  async function changeScale(value) {
    const scale = Math.max(0.8, Math.min(1.5, Math.round(value * 100) / 100));
    const res = await call('update', { font_scale: scale });
    if (!res || !res.ok) {
      toast((res && res.error) || '保存失败', true);
      return;
    }
    if (res.state) S.st = res.state;
    S.st.cfg.font_scale = scale;
    $('fontValue').textContent = `${Math.round(scale * 100)}%`;
    window.Snap.applyScale(scale);
  }

  window.__settingsGo = (page) => setPage(page);
  window.__uiRefresh = () => refreshState();

  window.addEventListener('snapask-achv', (e) => {
    const st = e.detail;
    if (st) {
      $('achvHint').textContent = `已解锁 ${st.unlocked}/${st.total}`;
    }
  });

  // 独立设置窗口和抽屉可以同时打开，同步两处的开关状态。
  new MutationObserver(() => {
    const on = document.documentElement.dataset.motion === 'on';
    setSwitch($('motionSwitch'), on);
    if (S.st && S.st.cfg) S.st.cfg.motion = on;
  }).observe(document.documentElement, { attributeFilter: ['data-motion'] });

  // 其他窗口改了主题时同步开关
  new MutationObserver(() => {
    if (!S.st) return;
    setSwitch($('darkSwitch'), document.documentElement.dataset.theme === 'dark');
    if (S.st.cfg) S.st.cfg.theme = document.documentElement.dataset.theme;
  }).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });

  async function boot() {
    if (S.booted) return;
    S.booted = true;
    await window.Snap.initAppearance();
    buildBehaviorToggles();
    bind();
    await refreshState();
    if (EMBED) {
      const page = new URLSearchParams(location.search).get('page');
      if (page) setPage(page, false);
    }
    await probeOllama();
  }

  window.addEventListener('pywebviewready', boot);
  if (window.pywebview && window.pywebview.api) boot();
  if (EMBED) boot();
})();
