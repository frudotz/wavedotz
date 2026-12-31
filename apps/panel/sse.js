/**
 * Incremental Server-Sent Events (SSE) parser and authenticated fetch() streamer.
 * Pure ES module with no DOM dependencies so it can be tested directly in Node.
 */

export function createSseParser(onFrame) {
  let lineBuffer = "";
  let pendingCR = false;
  let eventType = "";
  let dataLines = [];
  let lastEventId = "";
  let retryMs = null;

  function dispatch() {
    const hasData = dataLines.length > 0;
    const isEnd = eventType === "end";
    if (!hasData && !isEnd) {
      eventType = "";
      retryMs = null;
      return;
    }
    const frame = {
      event: eventType || "message",
      data: dataLines.join("\n"),
      id: lastEventId,
      retry: retryMs,
    };
    eventType = "";
    dataLines = [];
    retryMs = null;
    onFrame(frame);
  }

  function processLine(line) {
    if (line === "") {
      dispatch();
      return;
    }
    if (line.startsWith(":")) return;

    const colon = line.indexOf(":");
    let field;
    let value;
    if (colon === -1) {
      field = line;
      value = "";
    } else {
      field = line.slice(0, colon);
      value = line.slice(colon + 1);
      if (value.startsWith(" ")) value = value.slice(1);
    }

    if (field === "event") {
      eventType = value;
    } else if (field === "data") {
      dataLines.push(value);
    } else if (field === "id") {
      if (!value.includes("\u0000")) lastEventId = value;
    } else if (field === "retry") {
      if (/^\d+$/.test(value)) retryMs = Number(value);
    }
  }

  function feed(chunk) {
    if (!chunk) return;
    let text = String(chunk);
    if (pendingCR) {
      pendingCR = false;
      if (text.startsWith("\n")) {
        text = text.slice(1);
      }
    }

    let start = 0;
    for (let i = 0; i < text.length; i += 1) {
      const ch = text[i];
      if (ch === "\r" || ch === "\n") {
        lineBuffer += text.slice(start, i);
        processLine(lineBuffer);
        lineBuffer = "";
        if (ch === "\r") {
          if (i + 1 < text.length) {
            if (text[i + 1] === "\n") i += 1;
          } else {
            pendingCR = true;
          }
        }
        start = i + 1;
      }
    }
    if (start < text.length) {
      lineBuffer += text.slice(start);
    }
  }

  function end() {
    pendingCR = false;
    if (lineBuffer.length > 0) {
      processLine(lineBuffer);
      lineBuffer = "";
    }
    // Dispatch trailing frame if stream closed without trailing blank line (e.g., final event: end).
    if (dataLines.length > 0 || eventType === "end") {
      dispatch();
    }
  }

  return { feed, end };
}

function sleep(ms, signal) {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(Object.assign(new Error("Aborted"), { name: "AbortError" }));
      return;
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    function onAbort() {
      clearTimeout(timer);
      reject(Object.assign(new Error("Aborted"), { name: "AbortError" }));
    }
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

function parseSeq(frameId, parsedData) {
  if (parsedData && typeof parsedData.seq === "number" && Number.isFinite(parsedData.seq)) {
    return parsedData.seq;
  }
  if (frameId && /^\d+$/.test(frameId.trim())) {
    return Number(frameId.trim());
  }
  return null;
}

/**
 * Streams a run's SSE endpoint using fetch() so X-Wavedotz-Token can be sent.
 * Handles chunked UTF-8 boundaries, duplicate seq filtering, event: end termination,
 * and exponential backoff reconnection using ?after=<lastSeq>.
 */
export async function streamRunEvents({
  baseUrl,
  token = "",
  after = 0,
  signal,
  fetchImpl = globalThis.fetch,
  onEvent,
  onEnd,
  onError,
  onReconnect,
  initialBackoffMs = 500,
  maxBackoffMs = 10000,
  maxRetries = 12,
}) {
  let lastSeq = Number.isFinite(after) ? after : 0;
  const seenSeqs = new Set();
  let attempt = 0;
  let serverRetryMs = null;

  while (!signal?.aborted) {
    let ended = false;
    try {
      const sep = baseUrl.includes("?") ? "&" : "?";
      const url = `${baseUrl}${sep}after=${encodeURIComponent(String(lastSeq))}`;
      const headers = { Accept: "text/event-stream" };
      if (token) headers["X-Wavedotz-Token"] = token;

      const response = await fetchImpl(url, { method: "GET", headers, signal });
      if (!response.ok) {
        const fatal = response.status === 401 || response.status === 403 || response.status === 404;
        const err = Object.assign(new Error(`Akış hatası (HTTP ${response.status})`), {
          status: response.status,
          fatal,
        });
        throw err;
      }
      if (!response.body || typeof response.body.getReader !== "function") {
        throw new Error("Tarayıcı akış yanıtını desteklemiyor.");
      }

      attempt = 0;
      const reader = response.body.getReader();
      const decoder = new TextDecoder("utf-8");

      const parser = createSseParser((frame) => {
        if (frame.retry != null) serverRetryMs = frame.retry;

        if (frame.event === "end") {
          ended = true;
          return;
        }

        let parsed = null;
        if (frame.data) {
          try {
            parsed = JSON.parse(frame.data);
          } catch {
            // Ignore malformed non-JSON frames rather than crashing the stream.
            return;
          }
        }

        const seq = parseSeq(frame.id, parsed);
        if (seq !== null) {
          if (seenSeqs.has(seq) || seq <= lastSeq) {
            return;
          }
          seenSeqs.add(seq);
          if (seq > lastSeq) lastSeq = seq;
        }

        if (parsed && onEvent) {
          onEvent(parsed, frame);
        }
      });

      try {
        while (!ended && !signal?.aborted) {
          const { value, done } = await reader.read();
          if (done) break;
          parser.feed(decoder.decode(value, { stream: true }));
        }
        const tail = decoder.decode();
        if (tail) parser.feed(tail);
        parser.end();
      } finally {
        reader.cancel().catch(() => {});
      }

      if (ended) {
        if (onEnd) onEnd({ lastSeq });
        return { lastSeq, ended: true };
      }

      if (signal?.aborted) {
        return { lastSeq, ended: false, aborted: true };
      }

      // Stream closed without event: end -> reconnect from lastSeq.
      attempt += 1;
      if (attempt > maxRetries) {
        const err = new Error("Olay akışı beklenmedik biçimde kesildi.");
        if (onError) onError(err);
        return { lastSeq, ended: false, error: err };
      }
      const delay = Math.min(serverRetryMs ?? initialBackoffMs * 2 ** (attempt - 1), maxBackoffMs);
      if (onReconnect) onReconnect({ attempt, delayMs: delay, after: lastSeq });
      await sleep(delay, signal);
    } catch (err) {
      if (signal?.aborted || (err && err.name === "AbortError")) {
        return { lastSeq, ended: false, aborted: true };
      }
      if (err && err.fatal) {
        if (onError) onError(err);
        return { lastSeq, ended: false, error: err };
      }
      attempt += 1;
      if (attempt > maxRetries) {
        if (onError) onError(err);
        return { lastSeq, ended: false, error: err };
      }
      const delay = Math.min(serverRetryMs ?? initialBackoffMs * 2 ** (attempt - 1), maxBackoffMs);
      if (onReconnect) onReconnect({ attempt, delayMs: delay, after: lastSeq, error: err });
      try {
        await sleep(delay, signal);
      } catch {
        return { lastSeq, ended: false, aborted: true };
      }
    }
  }

  return { lastSeq, ended: false, aborted: true };
}
