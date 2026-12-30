// The faces of the logo's crystal, cut close: the header and the send button. And the pulse line's peak.
const NS = "http://www.w3.org/2000/svg";

// 450 x 148; the last number picks the shade (--m1 light … --m5 dark)
const HEADER = [
  ["0,0 120,0 58,92", 2], ["120,0 214,70 58,92", 3], ["0,0 58,92 0,148", 4], ["58,92 214,70 176,148", 4],
  ["58,92 176,148 0,148", 5], ["120,0 286,0 214,70", 1], ["286,0 340,96 214,70", 2], ["214,70 340,96 176,148", 4],
  ["340,96 300,148 176,148", 5], ["286,0 450,0 340,96", 3], ["450,0 450,84 340,96", 2], ["450,84 450,148 300,148 340,96", 4],
];

function s(tag, attrs = {}) {
  const node = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  return node;
}

function faces(list, box) {
  const root = s("svg", { viewBox: box, preserveAspectRatio: "none", "aria-hidden": "true", class: "faces" });
  for (const [points, n] of list) root.append(s("polygon", { points, class: `m${n}` }));
  return root;
}

export const mountHeader = (header) => header.prepend(faces(HEADER, "0 0 450 148"));

export function mountSend(button) {
  const icon = s("svg", { viewBox: "0 0 40 40", "aria-hidden": "true", class: "send-icon" });
  for (const cls of ["mark mark-back", "mark"]) {
    icon.append(s("path", { d: "M20 32V9M9 19L20 8l11 11", class: `go ${cls}` }));
    icon.append(s("path", { d: "M13 13h14v14H13z", class: `halt ${cls}` }));
  }
  button.replaceChildren(
    faces([["30,0 104,0 104,74 0,74", 2], ["30,0 104,0 66,38", 1], ["104,0 104,74 66,38", 3]], "0 0 104 74"),
    icon,
  );
}

/** A peak on the line that runs down; longer work beats higher. */
export function peak(seconds = 0) {
  const h = 9 + 1.9 * Math.sqrt(Math.min(60, seconds));
  const svg = s("svg", { viewBox: "-24 -15 48 30", "aria-hidden": "true", class: "peak" });
  svg.append(s("path", { d: `M0 -14l${-h} 8l${h * 2} 9l${-h} 7v4` }));
  return svg;
}
