// What a run did, in order: the peaks on the stage and the list under "Ayrıntılar".
import { el } from "./dom.js";
import { peak, peakHeight } from "./crystal.js";

export const laneOf = (role) => (role === "listener" ? "ear" : "maker");

export function stepsOf(item, { providerLabel, roleLabel, opLabel, change }) {
  const steps = [];
  for (const { task, op } of item.steps) {
    if (task) {
      const seconds = task.end && task.start ? (task.end - task.start) / 1000 : 0;
      steps.push({
        lane: laneOf(task.role),
        who: task.provider ? providerLabel(task.provider) : "Yapay zekâ",
        label: roleLabel(task.role),
        lines: [task.message, seconds >= 1 ? `${Math.round(seconds)} sn` : ""].filter(Boolean),
        state: task.state,
        seconds,
      });
      continue;
    }
    const label = opLabel(op.op);
    const state = op.ok ? "done" : "failed";
    const last = steps[steps.length - 1];
    const same = last?.lane === "daw" && last.label === label && last.state === state;
    const step = same ? last : { lane: "daw", who: "FL Studio", label, lines: [], state, seconds: 0 };
    step.lines.push(change(op));
    if (!same) steps.push(step);
  }
  return steps;
}

export function renderSteps(list, steps) {
  const sig = JSON.stringify(steps);
  if (list.dataset.sig === sig) return;
  list.dataset.sig = sig;
  list.hidden = !steps.length;
  list.replaceChildren(
    ...steps.map((step) => {
      const li = el("li", `step lane-${step.lane}${step.state === "failed" ? " peak-failed" : ""}`);
      // The stage's peak, turned: the line runs downwards here
      const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      svg.setAttribute("viewBox", "-24 -13 48 26");
      svg.setAttribute("aria-hidden", "true");
      const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
      path.setAttribute("d", peak(0, 0, peakHeight(step) * 0.62));
      path.setAttribute("transform", "rotate(90)");
      svg.append(path);
      const body = el("div");
      const state = step.state === "failed" ? "hata" : step.state === "running" ? "çalışıyor" : "";
      body.append(el("strong", "step-who", state ? `${step.who}, ${state}` : step.who), el("div", "", step.label));
      for (const line of step.lines) body.append(el("div", "step-line", line));
      li.append(svg, body);
      return li;
    }),
  );
}
