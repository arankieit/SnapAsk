/* 截问 SnapAsk · 对话历史（Web） */
(() => {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const listEl = $('list');
  const searchEl = $('search');
  const detailBody = $('detailBody');
  const emptyEl = $('empty');
  const S = {
    records: [],
    selected: null,
    booted: false,
    shown: [],
  };

  async function call(name, ...args) {
    return window.Snap.call(name, ...args);
  }

  function toast(text, error = false) {
    window.Snap.toast(text, error);
  }

  function filtered() {
    const key = (searchEl.value || '').trim().toLowerCase();
    const out = [];
    for (let i = 0; i < S.records.length; i++) {
      const rec = S.records[i];
      if (!key || (rec.question || '').toLowerCase().includes(key) ||
          (rec.answer || '').toLowerCase().includes(key)) {
        out.push(i);
      }
    }
    return out;
  }

  function timeOf(rec) {
    const ts = String(rec.ts || '');
    return ts.length >= 5 ? ts.slice(-5) : ts;
  }

  function dateOf(rec) {
    const ts = String(rec.ts || '');
    return ts.length >= 10 ? ts.slice(0, 10) : (ts || '未知日期');
  }

  function renderList() {
    listEl.innerHTML = '';
    const idxs = filtered();
    S.shown = idxs;
    const favs = idxs.filter((i) => S.records[i].fav);
    const rest = idxs.filter((i) => !S.records[i].fav);

    const addGroup = (text) => {
      const el = document.createElement('div');
      el.className = 'group';
      el.textContent = text;
      listEl.appendChild(el);
    };
    const addItem = (index) => {
      const rec = S.records[index];
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'item' + (S.selected === index ? ' selected' : '');
      btn.title = rec.question || '';
      if (rec.fav) {
        const star = document.createElement('span');
        star.className = 'star';
        star.innerHTML = '<svg viewBox="0 0 24 24" class="icon"><use href="#i-star"></use></svg>';
        btn.appendChild(star);
      }
      const time = document.createElement('span');
      time.className = 'time';
      time.textContent = timeOf(rec);
      const q = document.createElement('span');
      q.className = 'q';
      q.textContent = rec.question || '（无问题）';
      btn.appendChild(time);
      btn.appendChild(q);
      btn.addEventListener('click', () => {
        S.selected = index;
        renderList();
        renderDetail();
      });
      listEl.appendChild(btn);
    };

    if (favs.length) {
      addGroup('收藏');
      favs.forEach(addItem);
    }
    let date = null;
    for (const index of rest) {
      const d = dateOf(S.records[index]);
      if (d !== date) {
        addGroup(d);
        date = d;
      }
      addItem(index);
    }
    if (!idxs.length) {
      const empty = document.createElement('div');
      empty.className = 'empty';
      empty.textContent = S.records.length ? '没有匹配的记录' : '还没有历史记录';
      listEl.appendChild(empty);
    }
    const newSelected = (S.selected === null || !idxs.includes(S.selected))
      ? (idxs.length ? idxs[0] : null)
      : S.selected;
    if (newSelected !== S.selected) {
      S.selected = newSelected;
      renderList();
      renderDetail();
      return;
    }
    const total = S.records.length;
    $('count').textContent = idxs.length === total
      ? `${total} 条`
      : `${idxs.length} / ${total} 条`;
  }

  function renderDetail() {
    const rec = (S.selected !== null && S.records[S.selected]) || null;
    if (!rec) {
      detailBody.hidden = true;
      emptyEl.hidden = false;
      emptyEl.textContent = S.records.length ? '选择左侧一条记录' : '还没有历史记录，去框选一次试试吧';
      return;
    }
    emptyEl.hidden = true;
    detailBody.hidden = false;
    $('detailQuestion').textContent = rec.question || '（无问题）';
    const bits = [rec.ts || '', rec.model || ''];
    if (rec.persona) bits.push(rec.persona);
    if (rec.images) bits.push(`附 ${rec.images} 张图`);
    $('detailMeta').textContent = bits.filter(Boolean).join('　·　');
    $('detailAnswer').textContent = rec.answer || '';
    $('detailAnswer').scrollTop = 0;
    $('btnFav').textContent = rec.fav ? '★ 已收藏' : '☆ 收藏';
  }

  function applyState(state) {
    if (!state) return;
    S.records = Array.isArray(state.records) ? state.records : [];
    renderList();
    renderDetail();
  }

  async function refresh() {
    const state = await call('init');
    applyState(state);
  }

  async function copy(text, label) {
    if (!text) {
      toast('没有可复制的内容');
      return;
    }
    const ok = await window.Snap.copy(text);
    toast(ok ? `已复制${label}` : '复制失败', !ok);
  }

  function currentRecord() {
    return S.selected !== null ? S.records[S.selected] : null;
  }

  function bind() {
    searchEl.addEventListener('input', () => {
      S.selected = null;
      renderList();
      renderDetail();
    });
    $('btnClose').addEventListener('click', () => call('close'));
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        call('close');
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'f') {
        e.preventDefault();
        searchEl.focus();
        searchEl.select();
      }
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        if (document.activeElement === searchEl) return;
        if (!S.shown.length) return;
        e.preventDefault();
        let pos = S.shown.indexOf(S.selected);
        pos += e.key === 'ArrowDown' ? 1 : -1;
        pos = Math.max(0, Math.min(S.shown.length - 1, pos));
        S.selected = S.shown[pos];
        renderList();
        renderDetail();
      }
    });

    $('btnCopyAnswer').addEventListener('click', () => {
      const rec = currentRecord();
      if (rec) copy(rec.answer || '', '回答');
    });
    $('btnCopyQuestion').addEventListener('click', () => {
      const rec = currentRecord();
      if (rec) copy(rec.question || '', '问题');
    });
    $('btnFav').addEventListener('click', async () => {
      if (S.selected === null) return;
      const res = await call('toggle_favorite', S.selected);
      if (!res || !res.ok) {
        toast((res && res.error) || '操作失败', true);
        return;
      }
      S.records = res.records || S.records;
      renderList();
      renderDetail();
      toast(res.message || '已更新');
    });
    $('btnDelete').addEventListener('click', async () => {
      if (S.selected === null) return;
      const idx = S.selected;
      const res = await call('delete', idx);
      if (!res || !res.ok) {
        toast((res && res.error) || '删除失败', true);
        return;
      }
      S.records = res.records || [];
      S.selected = S.records.length ? Math.min(idx, S.records.length - 1) : null;
      renderList();
      renderDetail();
      toast(res.message || '已删除');
    });
    $('btnExport').addEventListener('click', async () => {
      if (!S.shown.length) {
        toast('没有可导出的记录');
        return;
      }
      const res = await call('export_all', S.shown);
      if (!res) return;
      toast(res.message || res.error || '', !res.ok);
    });
  }

  window.__uiRefresh = () => refresh();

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
