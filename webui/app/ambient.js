// Draw two transparent ribbons once per size. Only their transforms animate.
(() => {
  const host = document.querySelector('.window');
  const field = document.createElement('div');
  field.className = 'sky';
  field.setAttribute('aria-hidden', 'true');
  host.prepend(field);

  function paint(canvas, layer) {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (!w || !h) return;
    const ratio = Math.min(devicePixelRatio, 2, Math.sqrt(2400000 / (w*h)));
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    canvas.width = Math.round(w * ratio);
    canvas.height = Math.round(h * ratio);
    ctx.scale(ratio, ratio);
    const palette = ctx.createLinearGradient(0, 0, w, 0);
    palette.addColorStop(0, '#24c3eb');
    palette.addColorStop(.36, '#488cff');
    palette.addColorStop(.65, '#9675ff');
    palette.addColorStop(1, '#ef86ca');
    ctx.fillStyle = palette;
    // Stable grain prevents shimmering when the WebView resizes.
    let seed = 193 + layer;
    function random() {
      seed = Math.imul(1664525, seed) + 1013904223 | 0;
      return (seed >>> 0) / 4294967296;
    }
    const columns = Math.ceil(w / 4.8);
    for (let i = 0; i < columns; i++) {
      const u = i / columns;
      const a = 6.8 * u + layer * 1.8;
      for (let j = -11; j <= 11; j++) {
        const v = j / 11;
        const x = u * w + v * 14 + random();
        const y = h * (.5 + .18 * Math.sin(a + v) + .09 * Math.cos(2 * a)
          + v * (.13 + .08 * Math.cos(a)) + .018 * random());
        ctx.globalAlpha = (.32 + .68 * random()) * (1 - v * v);
        ctx.beginPath();
        ctx.arc(x, y, .45 + random() ** 3 * 1.05, 0, Math.PI * 2);
        ctx.fill();
      }
    }
  }

  const layers = [0, 1].map(() => field.appendChild(document.createElement('canvas')));
  const observer = new ResizeObserver(() => layers.forEach(paint));
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  function sync() {
    const motion = document.documentElement.dataset.motion;
    const off = motion ? motion === 'off' : reduced.matches;
    field.hidden = off;
    if (off) observer.disconnect();
    else observer.observe(field);
  }
  let lastDpi = devicePixelRatio;
  window.addEventListener('resize', () => {
    if (lastDpi === devicePixelRatio) return;
    lastDpi = devicePixelRatio;
    if (!field.hidden) layers.forEach(paint);
  });
  reduced.addEventListener('change', sync);
  new MutationObserver(sync).observe(document.documentElement, { attributeFilter: ['data-motion'] });
  sync();
})();
