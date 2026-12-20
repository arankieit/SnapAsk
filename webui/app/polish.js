(() => {
  const root = document.documentElement;
  const host = document.querySelector('.window, #bar') || document.body;
  let prefs = {};
  let tint;
  function updateColor() {
    const accent = prefs.tint && tint || prefs.accent;
    if (!/^#[a-f0-9]{6}$/i.test(accent || '')) return;
    const dark = root.dataset.theme === 'dark';
    root.style.setProperty('--accent', 'color-mix(in srgb,' + accent + ' 74%,' + (dark ? 'white' : '#10142d') + ')');
    root.style.setProperty('--accent-soft', 'color-mix(in srgb,' + accent + ' 15%, var(--window))');
    root.style.setProperty('--glint', accent);
  }
  window.__visual = data => {
    prefs = data || {};
    if (document.getElementById('accentPicker')) {
      document.getElementById('accentPicker').value=prefs.accent || '#5275ed';
      document.getElementById('motionLevel').value=String(prefs.intensity ?? 100);
      document.getElementById('tint').checked=!!prefs.tint;
    }
    root.style.setProperty('--energy', (prefs.intensity ?? 100) / 100);
    updateColor();
    const frame = document.getElementById('settingsFrame');
    frame?.contentWindow?.postMessage({type:'visual', prefs}, '*');
  };
  window.addEventListener('message', e => {
    if (e.source === parent && parent !== window && e.data?.type === 'visual') window.__visual(e.data.prefs);
  });
  new MutationObserver(updateColor).observe(root,{attributeFilter:['data-theme']});
  document.addEventListener('load', e => {
    const img = e.target;
    if (!(img instanceof HTMLImageElement) || !img.matches('.thumb img,#previewImg')) return;
    const ctx = document.createElement('canvas').getContext('2d');
    ctx.drawImage(img,0,0,10,10);
    const pixels = ctx.getImageData(0,0,10,10).data;
    let x=0, y=0, weight=0;
    for (let i=0;i<pixels.length;i+=4) {
      const [r,g,b] = pixels.subarray(i,i+3);
      x += 2*r-g-b;
      y += Math.sqrt(3)*(g-b);
      weight += Math.max(r,g,b)-Math.min(r,g,b);
    }
    tint = null;
    if (weight>900) {
      ctx.fillStyle = 'hsl(' + Math.atan2(y,x)*180/Math.PI + ' 78% 55%)';
      tint = ctx.fillStyle;
    }
    updateColor();
  },true);
  const sky = host.querySelector('.sky');
  let last;
  host.addEventListener('pointermove', e => {
    if (root.dataset.motion === 'off') return;
    const button = e.target.closest('button');
    if (button) {
      const box = button.getBoundingClientRect();
      button.style.setProperty('--mx', e.clientX-box.left+'px');
      button.style.setProperty('--my', e.clientY-box.top+'px');
    }
    if (sky && !last) {
      last = requestAnimationFrame(()=>{
        sky.style.translate = (e.clientX/innerWidth-.5)*12+'px '+(e.clientY/innerHeight-.5)*9+'px';
        last = null;
      });
    }
  },{passive:true});
  host.addEventListener('pointerleave',()=>{ if (sky) sky.style.translate=''; });
  window.__resetTint = () => { tint=null; updateColor(); };
  window.closeWithMotion = async close => {
    if (root.dataset.motion === 'on') {
      const fade=host.animate([{opacity:1},{opacity:0,transform:'scale(.985)'}],{duration:130,fill:'forwards'});
      await fade.finished.catch(()=>{});
      await close();
      fade.cancel();
    } else await close();
  };
  const tip = document.createElement('div');
  tip.className='snap-tip';
  tip.setAttribute('role','tooltip');
  document.body.append(tip);
  let timer, anchor;
  function hide() {
    clearTimeout(timer);
    if (anchor && !anchor.title) anchor.title=anchor.dataset.hint;
    anchor=null;
    tip.hidden=true;
  }
  hide();
  document.addEventListener('pointerover',e=>{
    const b=e.target.closest('button[title]');
    if (!b || b===anchor || !b.title) return;
    hide();
    anchor=b;
    if (!b.textContent.trim() && !b.hasAttribute('aria-label')) b.setAttribute('aria-label',b.title);
    b.dataset.hint=b.title;
    b.title='';
    timer=setTimeout(()=>{
      if (!b.isConnected || !b.matches(':hover')) return hide();
      tip.textContent=b.dataset.hint;
      tip.hidden=false;
      const r=b.getBoundingClientRect();
      tip.style.left=Math.max(4,Math.min(innerWidth-tip.offsetWidth-4,r.left+(r.width-tip.offsetWidth)/2))+'px';
      tip.style.top=(r.top>tip.offsetHeight+8?r.top-tip.offsetHeight-6:r.bottom+6)+'px';
    },500);
  });
  document.addEventListener('pointerout',e=>{if(anchor&&!anchor.contains(e.relatedTarget)) hide();});
  for (const name of ['pointerdown','keydown','scroll','blur']) window.addEventListener(name,hide,true);
  window.__celebrate=()=>{
    if (!document.hidden && root.dataset.motion!=='off' && window.confetti)
      window.confetti({particleCount:Math.round(54*(prefs.intensity??100)/100),spread:95,origin:{y:.34},ticks:90,shapes:['star'],colors:['#619aff','#b088ff','#ffbd52']});
  };
})();