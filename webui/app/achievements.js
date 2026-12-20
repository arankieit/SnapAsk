/* 截问 SnapAsk · 成就（Web） */
(() => {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const S = { booted: false, busy: false };

  async function call(name, ...args) {
    return window.Snap.call(name, ...args);
  }

  function render(state) {
    const items = (state && state.items) || [];
    const achv = (state && state.achv) || {};
    $('achSummary').textContent = achv.total
      ? `已解锁 ${achv.unlocked}/${achv.total} · 继续加油`
      : '—';
    const list = $('achList');
    list.innerHTML = '';
    for (const item of items) {
      const card = document.createElement('div');
      card.className = 'ach-card' + (item.unlocked ? ' unlocked' : '');
      const icon = document.createElement('div');
      icon.className = 'ach-icon';
      icon.innerHTML = item.unlocked
        ? '<svg viewBox="0 0 24 24" class="icon"><use href="#i-star"></use></svg>'
        : '<svg viewBox="0 0 24 24" class="icon"><use href="#i-star"></use></svg>';
      const main = document.createElement('div');
      main.className = 'ach-main';
      const row = document.createElement('div');
      row.className = 'ach-row';
      const name = document.createElement('div');
      name.className = 'ach-name';
      name.textContent = item.title;
      const st = document.createElement('div');
      st.className = 'ach-state';
      st.textContent = item.unlocked ? '已解锁' : '未解锁';
      row.appendChild(name);
      row.appendChild(st);
      const desc = document.createElement('div');
      desc.className = 'ach-desc';
      desc.textContent = item.desc || '';
      main.appendChild(row);
      main.appendChild(desc);
      const cur = Math.min(Number(item.current || 0), Number(item.target || 1));
      const target = Math.max(1, Number(item.target || 1));
      const bar = document.createElement('div');
      bar.className = 'bar';
      const fill = document.createElement('i');
      fill.style.width = `${Math.min(100, Math.round(cur / target * 100))}%`;
      bar.appendChild(fill);
      main.appendChild(bar);
      const prog = document.createElement('div');
      prog.className = 'ach-progress';
      const left = document.createElement('span');
      left.textContent = item.unlocked ? '已完成' : '进度';
      const right = document.createElement('span');
      right.textContent = `${cur} / ${target}`;
      prog.appendChild(left);
      prog.appendChild(right);
      main.appendChild(prog);
      card.appendChild(icon);
      card.appendChild(main);
      list.appendChild(card);
    }
    if (!items.length) {
      list.innerHTML = '<div class="ach-desc">还没有成就数据。</div>';
    }
  }

  async function refresh() {
    const state = await call('init');
    if (state) render(state);
  }

  window.__uiRefresh = () => refresh();

  function bind() {
    $('btnClose').addEventListener('click', () => window.closeWithMotion(() => call('close')));
    $('btnHistory').addEventListener('click', () => call('open_history'));
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') window.closeWithMotion(() => call('close'));
    });
    window.addEventListener('snapask-achv', () => refresh());
  }

  async function boot() {
    if (S.booted) return;
    S.booted = true;
    await window.Snap.initAppearance();
    bind();
    await refresh();
  }

  window.addEventListener('pywebviewready', boot);
  if (window.pywebview && window.pywebview.api) boot();
})();
