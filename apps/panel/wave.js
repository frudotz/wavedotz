// Dot display under the header. It moves only while a run is working, at a low frame rate: FL needs the machine.
const PITCH = 5;
const FRAME_MS = 80;

const SHAPES = {
  idle: (x) => 0.5 + 0.24 * Math.sin(x * 9 + 1) + 0.14 * Math.sin(x * 15 + 2),
  work: (x, t) => 0.5 + 0.24 * Math.sin(x * 6 - t * 2.2) + 0.15 * Math.sin(x * 13 - t * 3.7),
  wait: (x) => (Math.floor(x * 8) % 2 ? 0.34 : 0.66),
  off: () => 0.5,
};

export function createWave(canvas) {
  const ctx = canvas.getContext("2d");
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  let mode = "off";
  let timer = 0;

  function draw() {
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    if (!w || !h) return;
    const dpr = window.devicePixelRatio || 1;
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    const css = getComputedStyle(canvas);
    const lit = css.color;
    const dark = css.getPropertyValue("--dot-off");
    const cols = Math.floor((w - 12) / PITCH);
    const rows = Math.floor((h - 10) / PITCH);
    const left = (w - (cols - 1) * PITCH) / 2;
    const top = (h - (rows - 1) * PITCH) / 2;
    const t = performance.now() / 1000;
    for (let c = 0; c < cols; c += 1) {
      const mid = SHAPES[mode](c / cols, t) * (rows - 1);
      for (let r = 0; r < rows; r += 1) {
        const on = Math.abs(r - mid) < 1.3;
        const size = on ? 3.4 : 1.2;
        ctx.fillStyle = on ? lit : dark;
        ctx.fillRect(left + c * PITCH - size / 2, top + r * PITCH - size / 2, size, size);
      }
    }
  }

  function schedule() {
    clearInterval(timer);
    timer = mode === "work" && !still.matches && !document.hidden ? setInterval(draw, FRAME_MS) : 0;
    draw();
  }

  new ResizeObserver(draw).observe(canvas);
  addEventListener("themechange", draw);
  document.addEventListener("visibilitychange", schedule);
  still.addEventListener("change", schedule);
  return {
    set(next) {
      if (next === mode) return;
      mode = next;
      schedule();
    },
    draw,
  };
}
