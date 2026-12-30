// The run drawn like a small playlist: who worked, in which order, for how long.
import { el } from "./dom.js";

const LANES = [
  ["maker", "Yapan"],
  ["ear", "Dinleyen"],
  ["daw", "FL Studio"],
];

export const laneOf = (role) => (role === "listener" ? "ear" : "maker");

const width = (label, seconds) => Math.round(24 + label.length * 7 + 12 * Math.sqrt(Math.min(60, Math.max(0, seconds))));

export function stepsOf(item, { providerLabel, opLabel }) {
  const steps = [];
  for (const s of item.steps) {
    if (s.task) {
      steps.push({
        lane: laneOf(s.task.role),
        label: s.task.provider ? providerLabel(s.task.provider) : "Yapay zekâ",
        state: s.task.state,
        seconds: s.task.end && s.task.start ? (s.task.end - s.task.start) / 1000 : 0,
        count: 1,
      });
      continue;
    }
    const label = opLabel(s.op.op);
    const state = s.op.ok ? "done" : "failed";
    const last = steps[steps.length - 1];
    if (last?.lane === "daw" && last.label === label && last.state === state) last.count += 1;
    else steps.push({ lane: "daw", label, state, seconds: 0, count: 1 });
  }
  return steps;
}

export function renderStrip(slot, steps) {
  const sig = JSON.stringify(steps);
  if (slot.dataset.sig === sig) return;
  slot.dataset.sig = sig;
  slot.hidden = !steps.length;
  if (!steps.length) return slot.replaceChildren();

  const text = (s) => (s.count > 1 ? `${s.label} ×${s.count}` : s.label);
  const strip = el("div", "strip");
  strip.setAttribute("role", "img");
  strip.setAttribute(
    "aria-label",
    `Adımlar: ${steps.map((s) => `${LANES.find(([id]) => id === s.lane)[1]}, ${text(s)}`).join("; ")}`,
  );
  const heads = el("div", "strip-heads");
  for (const [id, name] of LANES) {
    const knob = el("span", `strip-knob lane-${id}`);
    knob.title = name;
    if (!steps.some((s) => s.lane === id)) knob.classList.add("off");
    heads.append(knob);
  }
  const grid = el("div", "strip-grid");
  grid.style.gridTemplateColumns = steps.map((s) => `${width(text(s), s.seconds)}px`).join(" ");
  steps.forEach((s, i) => {
    const clip = el("span", `clip lane-${s.lane} clip-${s.state}`, text(s));
    clip.style.gridArea = `${LANES.findIndex(([id]) => id === s.lane) + 1} / ${i + 1}`;
    clip.title = s.seconds ? `${text(s)}, ${Math.round(s.seconds)} sn` : text(s);
    grid.append(clip);
  });
  const view = el("div", "strip-view");
  view.append(grid);
  strip.append(heads, view);
  slot.replaceChildren(strip);
  requestAnimationFrame(() => {
    view.scrollLeft = view.scrollWidth;
  });
}
