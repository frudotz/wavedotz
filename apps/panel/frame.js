// The small window has no title bar: the header moves it, the corner resizes it, the button hides it.
// widget.py watches the title for HIDE.
import { $ } from "./dom.js";

const HIDE = "Auralith gizle";

function follow(handle, begin) {
  handle.addEventListener("pointerdown", (ev) => {
    if (ev.button || ev.target.closest("button")) return;
    const move = begin(ev);
    const onMove = (e) => move(e.screenX - ev.screenX, e.screenY - ev.screenY);
    const stop = () => {
      handle.removeEventListener("pointermove", onMove);
      handle.removeEventListener("pointerup", stop);
      handle.removeEventListener("pointercancel", stop);
    };
    handle.setPointerCapture(ev.pointerId);
    handle.addEventListener("pointermove", onMove);
    handle.addEventListener("pointerup", stop);
    handle.addEventListener("pointercancel", stop);
  });
}

export function setupFrame() {
  if (new URLSearchParams(location.hash.slice(1)).get("w") !== "1") return;
  document.documentElement.classList.add("framed");
  $("hideBtn").hidden = $("resizeGrip").hidden = false;
  follow(document.querySelector("header"), () => {
    const [x, y] = [window.screenX, window.screenY];
    return (dx, dy) => window.moveTo(x + dx, y + dy);
  });
  follow($("resizeGrip"), () => {
    const [w, h] = [window.outerWidth, window.outerHeight];
    return (dx, dy) => window.resizeTo(Math.max(360, w + dx), Math.max(420, h + dy));
  });
  $("hideBtn").addEventListener("click", () => {
    document.title = HIDE;
    setTimeout(() => {
      document.title = "Auralith";
    }, 1000);
  });
}
