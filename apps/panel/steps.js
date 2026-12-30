// What a run did, in order, along the pulse line.
import { el } from "./dom.js";
import { peak } from "./facets.js";

const laneOf = (role) => (role === "listener" ? "ear" : "maker");

export function stepsOf(item, { providerLabel, roleLabel, opLabel, change }) {
  const steps = [];
  for (const { task, op } of item.steps) {
    if (task) {
      const seconds = task.end && task.start ? (task.end - task.start) / 1000 : 0;
      steps.push({
        lane: laneOf(task.role),
        who: task.provider ? providerLabel(task.provider) : "Yapay zekâ",
        label: roleLabel(task.role),
        text: task.message,
        seconds,
        lines: [],
        state: task.state,
      });
      continue;
    }
    const label = opLabel(op.op);
    const state = op.ok ? "done" : "failed";
    const last = steps[steps.length - 1];
    const same = last?.lane === "daw" && last.label === label && last.state === state;
    const step = same ? last : { lane: "daw", who: "FL Studio", label, text: "", seconds: 0, lines: [], state };
    step.lines.push(change(op));
    if (!same) steps.push(step);
  }
  return steps;
}

const SHOWN = 3; // lines of one step before the rest folds

function fold(title, rows) {
  const box = el("details");
  box.append(el("summary", "", title), ...rows);
  return box;
}

function row(step) {
  const failed = step.state === "failed" ? " step-failed" : "";
  const li = el("li", `step lane-${step.lane} step-${step.state}${failed}`);
  const body = el("div");
  const how = step.state === "failed" ? "hata" : step.state === "running" ? "çalışıyor" : step.seconds >= 1 ? `${Math.round(step.seconds)} sn` : "";
  const head = el("div", "step-head");
  head.append(el("strong", "step-who", step.who), el("span", "step-line", [step.label, how].filter(Boolean).join(", ")));
  body.append(head);
  const [text, ...more] = (step.text || "").split("\n").filter((x) => x.trim());
  if (text) body.append(el("div", "step-text", text));
  if (more.length) body.append(fold("Devamı", more.map((x) => el("div", "step-text", x))));
  const lines = step.lines.filter(Boolean).map((x) => el("div", "step-line", x));
  body.append(...lines.slice(0, SHOWN));
  if (lines.length > SHOWN) body.append(fold(`${lines.length - SHOWN} işlem daha`, lines.slice(SHOWN)));
  li.append(peak(step.seconds), body);
  return li;
}

export function renderSteps(list, steps) {
  const sig = JSON.stringify(steps);
  if (list.dataset.sig === sig) return;
  list.dataset.sig = sig;
  list.hidden = !steps.length;
  // Finished rows stay in place, so an opened list is not closed by the next event
  steps.forEach((step, i) => {
    const mine = JSON.stringify(step);
    const old = list.children[i];
    if (old?.dataset.sig === mine) return;
    const li = row(step);
    li.dataset.sig = mine;
    if (old) old.replaceWith(li);
    else list.append(li);
  });
  while (list.children.length > steps.length) list.lastChild.remove();
}
