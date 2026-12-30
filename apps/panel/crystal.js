// The crystal of the logo: a stage under the header and the send button.
// The pulse line comes in from the left; every step of the run is a peak and lights one face.
const NS = "http://www.w3.org/2000/svg";
const FACES = [
  ["333,40 139,188 340,275", 1],
  ["333,40 527,188 340,275", 2],
  ["527,188 482,480 340,275", 3],
  ["482,480 298,625 340,275", 4],
  ["298,625 120,417 340,275", 5],
  ["120,417 139,188 340,275", 6],
];
const PULSE = "M172 322h66l43-109 52 217 48-151 33 48h61";
const Y = 84; // height of the pulse line in the stage
const GAP = 40;

function s(tag, attrs = {}, text = null) {
  const node = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  if (text !== null) node.textContent = text;
  return node;
}

function crystal(attrs, lit, next = false) {
  const root = s("svg", { viewBox: "100 30 445 605", ...attrs });
  FACES.forEach(([points, n], i) => {
    const cls = i < lit ? `face face-${n}` : next && i === lit ? `face face-${n} face-next` : "face";
    root.append(s("polygon", { points, class: cls }));
  });
  return root;
}

export function peak(x, y, h) {
  return `M${x - 11} ${y}l6 ${-h}l9 ${h * 1.7}l6 ${-h * 0.7}h1`;
}

export const peakHeight = (step) => Math.round(14 + 3 * Math.sqrt(Math.min(60, step.seconds)));

export function mountSend(button) {
  const root = crystal({ "aria-hidden": "true", class: "send-crystal" }, 6);
  for (const cls of ["mark mark-back", "mark"]) {
    root.append(s("path", { d: "M322 446V236M236 322l86-86 86 86", class: `go ${cls}` }));
    root.append(s("path", { d: "M278 292h92v92h-92z", class: `halt ${cls}` }));
  }
  button.replaceChildren(root);
}

/** mode: off | idle | work | wait | done | failed; steps as in steps.js */
export function createStage(root, onPick) {
  let sig = "";
  let view = { mode: "off", label: "", note: "", steps: [], bpm: null };

  function draw() {
    const w = root.clientWidth;
    if (!w) return;
    const next = JSON.stringify([w, view]);
    if (next === sig) return;
    sig = next;
    const { mode, label, note, bpm } = view;
    const mid = Math.round(w * 0.47);
    const left = mid - 66;
    const steps = view.steps.slice(-Math.max(1, Math.floor((left - 8) / GAP)));
    const done = steps.filter((x) => x.state !== "running").length;
    const lit = mode === "off" ? 0 : mode === "work" || mode === "wait" ? Math.min(5, done) : 6;

    const svg = s("svg", { width: w, height: 168, "aria-hidden": "true" });
    let x = 0;
    const from = left - steps.length * GAP + GAP / 2 - 6;
    steps.forEach((step, i) => {
      const at = from + i * GAP;
      svg.append(s("path", { d: `M${x} ${Y}H${at - 11}`, class: "line" }));
      const g = s("g", { class: `peak lane-${step.lane}${step.state === "failed" ? " peak-failed" : ""}` });
      g.append(
        s("title", {}, `${step.who}: ${step.label}`),
        s("rect", { x: at - 18, y: Y - 40, width: GAP - 4, height: 80, fill: "transparent" }),
        s("path", { d: peak(at, Y, peakHeight(step)) }),
      );
      g.addEventListener("click", onPick);
      svg.append(g);
      x = at + 11;
    });
    svg.append(
      s("path", { d: `M${x} ${Y}H${left}`, class: "line" }),
      s("path", { d: `M${mid + 66} ${Y}H${w}`, class: mode === "done" || mode === "idle" ? "line line-lit" : "line" }),
    );
    const gem = crystal({ x: mid - 58, y: 14, width: 116, height: 140, class: `gem gem-${mode}` }, lit, mode === "wait");
    gem.append(s("path", { d: PULSE, class: "beat beat-back" }), s("path", { d: PULSE, class: "beat" }));
    if (bpm) gem.style.setProperty("--beat", `${(60 / bpm).toFixed(3)}s`);
    svg.append(
      gem,
      s("text", { x: mid + 78, y: Y - 12, class: "stage-label" }, label),
      s("text", { x: mid + 78, y: Y + 24, class: "stage-note" }, note),
    );
    root.replaceChildren(svg);
  }

  new ResizeObserver(draw).observe(root);
  return (next) => {
    view = { ...view, ...next };
    draw();
  };
}
