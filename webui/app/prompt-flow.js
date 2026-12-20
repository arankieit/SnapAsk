// Thin particle stream along the lower rim of the prompt field.
window.attachPromptFlow = function (input) {
  const host = input.parentElement;
  const canvas = document.createElement('canvas');
  canvas.setAttribute('aria-hidden', 'true');
  canvas.className = 'prompt-flow';
  const ctx = canvas.getContext('2d');
  if (!ctx) return () => {};
  host.append(canvas);

  const root = document.documentElement;
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const { sin, cos, PI } = Math;
  const tau = 2 * PI;
  const dots = Array.from({ length: 760 }, () => ({
    offset: Math.random(), speed: 16 + Math.random() * 29,
    phase: Math.random() * tau, depth: Math.random(),
    spread: (Math.random() - Math.random()) * 7,
  }));
  const light = ['#00a6cc', '#2479ff', '#6654fa', '#b04dea', '#ef629e'];
  const dark = ['#67f4ff', '#69adff', '#9992ff', '#d598ff', '#ff9ccc'];
  let width = 0, frame = 0, last = 0, time = 0;
  let busy = false, target = 0, intensity = 0, pulse = 0;

  let pointer = -1000;
  host.addEventListener('pointermove', event => {
    pointer = event.clientX - host.getBoundingClientRect().left;
  }, { passive: true });
  host.addEventListener('pointerleave', () => { pointer = -1000; });

  const batches = Array.from({length:12}, () => new Float32Array(dots.length * 3));
  const sizes = new Uint16Array(batches.length);
  function draw(now) {
    frame = 0;
    const dt = Math.min((now - last) / 1000, .06);
    if (dt < .015) {
      frame = requestAnimationFrame(draw);
      return;
    }
    last = now;
    intensity += (target - intensity) * (1 - Math.exp(-dt * 7));
    pulse *= Math.exp(-dt * 3);
    time += dt * (.7 + intensity + pulse) * (Number(root.style.getPropertyValue("--energy")) || 1);
    ctx.clearRect(0, 0, width, 20);
    if (!target && intensity < .01) return;

    const night = root.dataset.theme === 'dark';
    const colors = night ? dark : light;
    const gradient = ctx.createLinearGradient(0, 0, width, 0);
    colors.forEach((color, i) => gradient.addColorStop(
      i / 4 + (i && i < 4 ? .09 * sin(time + i) : 0), color));
    const strength = intensity + pulse * .32;
    // Overlapping pools of light travel under the finer grains.
    ctx.save();
    ctx.scale(1, 10 / width);
    for (let i = 0; i < 3; i++) {
      const x = width * (.2 + .3 * i + .13 * sin(time * .8 + i * 2));
      const y = width * 1.4;
      const glow = ctx.createRadialGradient(x, y, 0, x, y, width * .58);
      glow.addColorStop(0, colors[1 + i]);
      glow.addColorStop(1, colors[1 + i] + '00');
      ctx.globalAlpha = strength * .37;
      ctx.fillStyle = glow;
      ctx.fillRect(0, 0, width, width * 2);
    }
    ctx.restore();
    ctx.fillStyle = gradient;
    sizes.fill(0);
    const count = Math.min(dots.length, Math.round(width * 1.35));
    for (let i = 0; i < count; i++) {
      const p = dots[i];
      const u = (p.offset + time * p.speed / width) % 1;
      const edge = Math.min(1, u * 12, (1 - u) * 12);
      const crest = sin(tau * u - time * 1.6 + p.depth * 2);
      const lift = 2.6 + 1.9 * crest + 1.2 * cos(13 * u + time);
      const distance = width * u - pointer;
      const influence = Math.max(0, 1 - Math.abs(distance) / 76) ** 2;
      const y = 14 - strength * (lift + p.spread + sin(p.phase + time * 2))
        - influence * (3 + 3 * cos(p.phase + time * 3));
      const shine = .5 + .5 * sin(time * 2.5 + p.phase);
      const alpha = Math.min(1, edge * Math.max(0, Math.min(1, y / 5, (20 - y) / 4)) * strength * (.22 + .78 * shine));
      const bin = Math.round(alpha * batches.length) - 1;
      if (bin < 0) continue;
      const batch = batches[bin];
      batch[sizes[bin]++] = width * u + influence * distance * .55;
      batch[sizes[bin]++] = y;
      batch[sizes[bin]++] = .38 + p.depth * .65 + shine ** 8 * .48;
    }
    for (let bin = 0; bin < batches.length; bin++) {
      if (!sizes[bin]) continue;
      ctx.globalAlpha = (bin + 1) / batches.length;
      ctx.beginPath();
      const batch = batches[bin];
      for (let j = 0; j < sizes[bin]; j += 3) {
        const x = batch[j], y = batch[j+1], r = batch[j+2];
        ctx.moveTo(x + r, y);
        ctx.arc(x, y, r, 0, tau);
      }
      ctx.fill();
    }
    frame = requestAnimationFrame(draw);
  }

  function sync() {
    const motion = root.dataset.motion;
    const enabled = width && !document.hidden && (motion ? motion === 'on' : !reduced.matches);
    target = busy ? 1 : document.activeElement === input && document.hasFocus() ? .64 : 0;
    if (!enabled) {
      cancelAnimationFrame(frame);
      frame = intensity = pulse = 0;
      ctx.clearRect(0, 0, width, 20);
    } else if (!frame && target) {
      last = performance.now();
      frame = requestAnimationFrame(draw);
    }
  }

  new ResizeObserver(() => {
    width = canvas.clientWidth;
    const scale = Math.min(2, devicePixelRatio);
    canvas.width = Math.round(width * scale);
    canvas.height = Math.round(20 * scale);
    ctx.setTransform(scale, 0, 0, scale, 0, 0);
    sync();
  }).observe(host);
  new MutationObserver(sync).observe(root, { attributeFilter: ['data-motion'] });
  reduced.addEventListener('change', sync);
  document.addEventListener('visibilitychange', sync);
  for (const el of [window, input]) {
    el.addEventListener('focus', sync);
    el.addEventListener('blur', sync);
  }
  input.addEventListener('input', () => { if (frame) pulse = 1; });
  return active => { busy = active; sync(); };
};
