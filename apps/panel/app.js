import {
  ApiError,
  PROTOCOL_VERSION,
  api,
  configTag,
  getAuthToken,
  readTokenFromHash,
  setAuthToken,
} from "./api.js";
import { $, btn, el } from "./dom.js";
import {
  MODE_LABELS,
  TERMINAL_STATUSES,
  applyRunEvent,
  createRunState,
  mountOrUpdateRun,
  runSteps,
  stageOf,
} from "./run-view.js";
import {
  createMemoryController,
  createRevisionsController,
  createSettingsController,
  createSheetManager,
  formatVersionTag,
} from "./sheets.js";
import { setupFrame } from "./frame.js";
import { streamRunEvents } from "./sse.js";
import { applyTheme, assistantTitle, renderWelcome, restoreTheme } from "./theme.js";
import { createStage, mountSend } from "./crystal.js";

restoreTheme();

const EXAMPLES = [
  "Projenin temposunu ve kanallarını özetle",
  "Davul kanallarını miksere yönlendir",
  "Seçili pattern için 4 barlık bas hattı yaz",
];

const SEEN_UPDATE_RESULT_KEY = "auralith.updateResultSeenAt";

const state = {
  booting: true,
  installingUpdate: false,
  protocolMismatch: null,
  offline: false,
  health: null,
  bridge: { name: "", connected: false },
  project: null,
  providers: [],
  capabilities: null,
  config: null,
  updateInfo: null,
  selectedMode: "collaborative",
  selectedProvider: "",
  activeRunId: null,
  sending: false,
  cancelling: false,
  loginBusy: false,
  syncBusy: false,
};

const runItems = new Map(); // runId -> runItemState
const runOrder = []; // chronological runIds (oldest -> newest)
const runNodes = new Map(); // runId -> DOM node
let streamController = null;
const stage = createStage($("crystal"), () => showSteps());
mountSend($("sendBtn"));
const tempo = { key: "", bpm: null };

// Single shared audio preview player for recommended kit samples
const sampleAudioEl = new Audio();
const sampleAudio = {
  playingId: "",
  loadingId: "",
  blobUrl: null,
  abort: null,
  errorRunId: "",
  error: "",
};

function stopSampleAudio() {
  if (sampleAudio.abort) {
    sampleAudio.abort.abort();
    sampleAudio.abort = null;
  }
  sampleAudioEl.pause();
  sampleAudioEl.removeAttribute("src");
  sampleAudioEl.load();
  if (sampleAudio.blobUrl) {
    try {
      URL.revokeObjectURL(sampleAudio.blobUrl);
    } catch {
      // Ignore
    }
    sampleAudio.blobUrl = null;
  }
  sampleAudio.playingId = "";
  sampleAudio.loadingId = "";
}

sampleAudioEl.addEventListener("ended", () => {
  stopSampleAudio();
  renderLog();
});

window.addEventListener("pagehide", stopSampleAudio);
window.addEventListener("beforeunload", stopSampleAudio);

async function handlePlaySample(item, sample) {
  if (sampleAudio.playingId === sample.id) {
    stopSampleAudio();
    renderLog();
    return;
  }
  stopSampleAudio();
  sampleAudio.loadingId = sample.id;
  sampleAudio.errorRunId = "";
  sampleAudio.error = "";
  const ac = new AbortController();
  sampleAudio.abort = ac;
  renderLog();

  try {
    const blob = await (sample.take ? api.artifactAudioBlob : api.librarySampleAudioBlob)(sample.id, ac.signal);
    if (ac.signal.aborted) return;
    const url = URL.createObjectURL(blob);
    sampleAudio.blobUrl = url;
    sampleAudio.loadingId = "";
    sampleAudio.playingId = sample.id;
    sampleAudioEl.src = url;
    await sampleAudioEl.play();
  } catch (err) {
    if (err?.name === "AbortError") return;
    stopSampleAudio();
    sampleAudio.errorRunId = item.run.id;
    sampleAudio.error = err.message || "Ses oynatılamadı.";
  } finally {
    if (sampleAudio.abort === ac) sampleAudio.abort = null;
    if (sampleAudio.loadingId === sample.id) sampleAudio.loadingId = "";
    renderLog();
  }
}

async function handleOpenKit(item) {
  if (item.kit.busy) return;
  item.kit.busy = true;
  item.kit.error = "";
  renderLog();
  try {
    const res = await api.openRunKit(item.run.id);
    item.kit.path = res?.path || "";
    item.kit.files = Array.isArray(res?.files) ? res.files : [];
  } catch (err) {
    item.kit.error = err.message || "Kit klasörü açılamadı.";
  } finally {
    item.kit.busy = false;
    renderLog();
  }
}

function isActiveRunRunning() {
  if (!state.activeRunId) return false;
  const item = runItems.get(state.activeRunId);
  return Boolean(item && !TERMINAL_STATUSES.has(item.run.status));
}

function setAlert(message, { offline = false, retry = false } = {}) {
  state.offline = offline;
  const bar = $("alertBar");
  const textEl = $("alertText");
  const retryBtn = $("alertRetryBtn");
  if (!message) {
    bar.hidden = true;
    textEl.textContent = "";
    retryBtn.hidden = true;
    return;
  }
  bar.hidden = false;
  textEl.textContent = message;
  retryBtn.hidden = !retry;
}

function isNewerUpdateResult(result) {
  if (!result || !result.at) return false;
  let seen = "";
  try {
    seen = localStorage.getItem(SEEN_UPDATE_RESULT_KEY) || "";
  } catch {
    return true;
  }
  if (!seen) return true;
  const curMs = Date.parse(result.at);
  const seenMs = Date.parse(seen);
  if (Number.isFinite(curMs) && Number.isFinite(seenMs)) {
    return curMs > seenMs;
  }
  return result.at !== seen;
}

function markUpdateResultSeen(at) {
  if (!at) return;
  try {
    localStorage.setItem(SEEN_UPDATE_RESULT_KEY, at);
  } catch {
    // Ignore storage quota/privacy blocks
  }
}

function renderUpdateBanners(info, { checkResultOnce = false } = {}) {
  state.updateInfo = info || null;

  // Quiet "vX hazır" link opening Settings when available is true
  const availBar = $("updateAvailBar");
  if (info?.available && info?.latest) {
    availBar.hidden = false;
    availBar.replaceChildren(
      btn(
        `${formatVersionTag(info.latest)} hazır`,
        () => {
          sheetManager.open("settings", $("settingsBtn"));
          requestAnimationFrame(() => {
            $("settingsVersionCard")?.scrollIntoView({ block: "nearest" });
          });
        },
        "btn-link-quiet",
      ),
    );
  } else {
    availBar.hidden = true;
    availBar.replaceChildren();
  }

  // On panel load, show unseen update result once as a dismissible top line
  if (checkResultOnce && isNewerUpdateResult(info?.result)) {
    const res = info.result;
    markUpdateResultSeen(res.at);
    const bar = $("updateResultBanner");
    bar.className = res.ok === false ? "banner banner-error" : "banner banner-info";
    bar.setAttribute("role", res.ok === false ? "alert" : "status");
    bar.hidden = false;
    bar.replaceChildren(
      el("span", "", res.message || ""),
      btn(
        "Kapat",
        () => {
          bar.hidden = true;
          bar.replaceChildren();
        },
        "btn-secondary btn-compact",
        { "aria-label": "Güncelleme bildirimini kapat" },
      ),
    );
  }
}

function enterUpdatingState(installRes) {
  state.installingUpdate = true;
  stopActiveStream();
  sheetManager.close({ restoreFocus: false });
  setAlert("");
  const overlay = $("updatingOverlay");
  overlay.hidden = false;
  const card = el("div", "updating-card");
  card.append(
    el(
      "p",
      "updating-msg",
      "Güncelleniyor. Auralith yeni sekmede açılacak, bu sekmeyi kapatabilirsin.",
    ),
  );
  if (installRes?.backup) {
    const backupLine = el("p", "dim small selectable-msg");
    backupLine.append(
      document.createTextNode("Yedek konumu: "),
      el("code", "", String(installRes.backup)),
    );
    card.append(backupLine);
  }
  overlay.replaceChildren(card);
}

function updateProtocolBanner() {
  const banner = $("protocolBanner");
  if (!state.protocolMismatch) {
    banner.hidden = true;
    banner.replaceChildren();
    return;
  }
  banner.hidden = false;
  banner.replaceChildren(
    el("span", "", state.protocolMismatch),
    btn("Yeniden dene", () => bootstrap(), "btn-secondary"),
  );
}

function updateHeader() {
  const connected = Boolean(state.bridge?.connected);
  const bridgeName = state.bridge?.name || "";

  const statusText = connected
    ? bridgeName
      ? `Köprü bağlı (${bridgeName})`
      : "Köprü bağlı"
    : "Köprü bağlı değil";
  if ($("bridgeStatus").textContent !== statusText) $("bridgeStatus").textContent = statusText;

  $("assistantName").textContent = assistantTitle(state.config?.ui?.producer_name);
  const titleEl = $("projectTitle");
  if (state.project) {
    const title = state.project.title;
    titleEl.textContent = !title ? "Adsız proje" : /projesi$/i.test(title) ? title : `${title} projesi`;
    titleEl.title = `${title || "Adsız proje"}, revizyon ${state.project.active_revision ?? 0}`;
  } else {
    titleEl.textContent = state.booting ? "Bağlanıyor…" : "Proje yok";
  }

  // Requirement 2: permanent line when bridge.name is "fake"
  const fakeBanner = $("fakeBanner");
  const isFake = (state.health?.bridge?.name || state.bridge?.name) === "fake";
  fakeBanner.hidden = !isFake;
  if (isFake) {
    fakeBanner.textContent = "Deneme modu: gerçek FL Studio bağlı değil";
  }

  $("syncBtn").disabled = state.syncBusy || Boolean(state.protocolMismatch);
  updateStage();
  refreshTempo();
}

const providerLabel = (id) => state.providers.find((p) => p.id === id)?.label || id;

const lastRun = () => runItems.get(state.activeRunId || runOrder[runOrder.length - 1]);

function updateStage() {
  const connected = state.bridge?.connected && !state.offline;
  const bpm = state.project ? tempo.bpm : null;
  const note = bpm ? `${bpm} BPM` : "";
  if (!connected) return stage({ mode: "off", label: state.booting ? "Bağlanıyor" : "FL bağlı değil", note: "", steps: [], bpm });
  const item = lastRun();
  stage({ ...stageOf(item), note, bpm, steps: item ? runSteps(item, providerLabel) : [] });
}

function showSteps() {
  const details = runNodes.get(lastRun()?.run.id)?.querySelector(".run-details");
  if (!details) return;
  sheetManager.close({ restoreFocus: false });
  details.open = true;
  details.scrollIntoView({ block: "nearest" });
}

async function refreshTempo() {
  const key = state.project ? `${state.project.id}/${state.project.active_revision}` : "";
  if (key === tempo.key) return;
  tempo.key = key;
  const got = key ? await api.getSnapshot(state.project.id).catch(() => null) : null;
  if (tempo.key !== key) return; // another project opened meanwhile
  const bpm = got?.snapshot?.tempo_bpm;
  tempo.bpm = bpm ? Math.round(bpm * 10) / 10 : null;
  updateHeader();
}

function autonomousDisabledReason(caps) {
  if (!caps || caps.autonomous_allowed !== false) return "";
  const map = caps.capabilities && typeof caps.capabilities === "object" ? caps.capabilities : {};
  const missing = [];
  for (const key of ["checkpoint", "restore", "manual_change_detection"]) {
    const info = map[key];
    if (info && info.support && info.support !== "SUPPORTED") {
      missing.push(key);
    }
  }
  if (missing.length) {
    return `Otonom mod kapalı: bu köprüde ${missing.join(", ")} tam desteklenmiyor.`;
  }
  return "Otonom mod kapalı: mevcut köprü otonom çalışmaya izin vermiyor.";
}

function updateModeControl() {
  const sel = $("modeSelect");
  const hint = $("modeHint");
  const autonomousAllowed = state.capabilities?.autonomous_allowed !== false;

  if (!sel.options.length) {
    for (const [value, label] of Object.entries(MODE_LABELS)) {
      sel.append(new Option(label, value));
    }
  }

  const autoOpt = Array.from(sel.options).find((o) => o.value === "autonomous");
  if (autoOpt) {
    autoOpt.disabled = !autonomousAllowed;
    autoOpt.textContent = autonomousAllowed ? "Otonom" : "Otonom (kapalı)";
  }

  if (!autonomousAllowed && state.selectedMode === "autonomous") {
    state.selectedMode = "collaborative";
  }
  sel.value = state.selectedMode;
  sel.disabled = isActiveRunRunning() || Boolean(state.protocolMismatch);

  const reason = autonomousDisabledReason(state.capabilities);
  if (reason) {
    hint.textContent = reason;
    hint.hidden = false;
    sel.setAttribute("aria-describedby", "modeHint");
  } else {
    hint.textContent = "";
    hint.hidden = true;
    sel.removeAttribute("aria-describedby");
  }
}

function updateProviderControl() {
  const sel = $("providerSelect");
  const loginBtn = $("providerLoginBtn");
  const running = isActiveRunRunning();

  sel.replaceChildren();
  if (!state.providers.length) {
    sel.append(new Option("Sağlayıcı yok", ""));
    sel.disabled = true;
    loginBtn.hidden = true;
    return;
  }

  for (const p of state.providers) {
    const suffix =
      p.installed === false
        ? " (kurulu değil)"
        : p.signed_in === false
          ? " (giriş yok)"
          : "";
    sel.append(new Option(`${p.label || p.id}${suffix}`, p.id));
  }

  if (!state.providers.some((p) => p.id === state.selectedProvider)) {
    const configured = state.config?.models?.producer?.provider;
    const preferred =
      state.providers.find((p) => p.id === configured) ||
      state.providers.find((p) => p.installed && p.signed_in) ||
      state.providers[0];
    state.selectedProvider = preferred ? preferred.id : "";
  }

  sel.value = state.selectedProvider;
  sel.disabled = running || Boolean(state.protocolMismatch);

  const current = state.providers.find((p) => p.id === state.selectedProvider);
  const needsLogin = Boolean(current && current.installed !== false && current.signed_in === false);
  loginBtn.hidden = !needsLogin;
  loginBtn.disabled = state.loginBusy || running || Boolean(state.protocolMismatch);
  loginBtn.textContent = state.loginBusy ? "Açılıyor…" : "Giriş yap";
}

function updateComposerState() {
  const running = isActiveRunRunning();
  const blocked = Boolean(state.protocolMismatch);
  const sendBtn = $("sendBtn");

  sendBtn.classList.toggle("running", running);
  sendBtn.disabled = blocked || state.sending || state.cancelling;
  const label = running ? "Durdur" : "Gönder";
  sendBtn.title = label;
  sendBtn.setAttribute("aria-label", label);

  $("promptInput").disabled = blocked;
  updateStage();
  updateModeControl();
  updateProviderControl();
}

function syncGrowWrap() {
  const input = $("promptInput");
  $("growWrap").dataset.value = input.value;
}

function renderLog({ forceScroll = false } = {}) {
  const log = $("log");
  const sticky = forceScroll || log.scrollHeight - log.scrollTop - log.clientHeight < 64;

  if (state.booting && !runOrder.length) {
    log.replaceChildren(el("div", "state-box", "Oturum yükleniyor…"));
    return;
  }

  if (!runOrder.length) {
    runNodes.clear();
    const empty = el("div", "empty");
    empty.append(el("h2", "", "Projede ne yapalım?"));
    if (!state.project && !state.protocolMismatch) {
      empty.append(
        el("p", "dim small empty-note", "Açık bir proje bağlı değilse önce projeyi eşitleyin."),
        btn(
          state.syncBusy ? "Eşitleniyor…" : "Projeyi eşitle",
          () => syncActiveProject(),
          "btn-primary",
          { disabled: state.syncBusy },
        ),
      );
    }
    for (const example of EXAMPLES) {
      empty.append(
        btn(
          example,
          () => {
            const input = $("promptInput");
            input.value = example;
            syncGrowWrap();
            input.focus();
          },
          "btn-example",
        ),
      );
    }
    log.replaceChildren(empty);
    return;
  }

  updateStage();
  const emptyEl = log.querySelector(".empty, .state-box");
  if (emptyEl) emptyEl.remove();

  let latestFinishedId = null;
  for (let i = runOrder.length - 1; i >= 0; i -= 1) {
    const it = runItems.get(runOrder[i]);
    if (it && it.run.status === "done") {
      latestFinishedId = it.run.id;
      break;
    }
  }

  const handlers = {
    onPlanDecision: handlePlanDecision,
    onSubmitFeedback: handleSubmitFeedback,
    onOpenMemory: () => sheetManager.open("memory", $("memoryBtn")),
    onPlaySample: handlePlaySample,
    onOpenKit: handleOpenKit,
  };

  for (const id of runOrder) {
    const item = runItems.get(id);
    if (!item) continue;
    const node = mountOrUpdateRun(
      log,
      runNodes.get(id) || null,
      item,
      {
        isLatestFinished: id === latestFinishedId,
        activeRevisionId: state.project?.active_revision_id || null,
        providerLabel,
        sampleAudio,
      },
      handlers,
    );
    runNodes.set(id, node);
  }

  if (sticky) {
    log.scrollTop = log.scrollHeight;
  }
}

function upsertRun(run) {
  let item = runItems.get(run.id);
  if (item) {
    item.run = { ...item.run, ...run };
  } else {
    item = createRunState(run);
    runItems.set(run.id, item);
    runOrder.push(run.id);
  }
  return item;
}

function stopActiveStream() {
  if (streamController) {
    streamController.abort();
    streamController = null;
  }
}

async function refreshRunAndStatus(runId) {
  try {
    const [freshRun, freshStatus] = await Promise.all([
      api.getRun(runId).catch(() => null),
      api.status().catch(() => null),
    ]);
    if (freshStatus) {
      state.bridge = freshStatus.bridge || state.bridge;
      state.providers = Array.isArray(freshStatus.providers) ? freshStatus.providers : state.providers;
      if (freshStatus.project) state.project = freshStatus.project;
      updateHeader();
    }
    if (freshRun) {
      const prevStatus = runItems.get(runId)?.run.status;
      const item = upsertRun(freshRun);
      if (freshRun.status === "done" && freshRun.result_revision_id) {
        if (prevStatus && prevStatus !== "done" && !item.feedback.submitted) {
          item.feedback.open = true;
        }
      }
      if (TERMINAL_STATUSES.has(freshRun.status) && state.activeRunId === runId) {
        state.activeRunId = null;
      }
    }
  } catch {
    // Keep existing state if refresh fails transiently
  }
  updateComposerState();
  renderLog();
}

function attachRunStream(runId, after = 0) {
  stopActiveStream();
  streamController = new AbortController();
  const { signal } = streamController;
  state.activeRunId = runId;
  updateComposerState();

  streamRunEvents({
    baseUrl: `/v1/runs/${encodeURIComponent(runId)}/events`,
    token: getAuthToken(),
    after,
    signal,
    onEvent: (event) => {
      setAlert("");
      const item = runItems.get(runId);
      if (!item) return;
      applyRunEvent(item, event);
      if (
        event.type === "plan.ready" ||
        event.type === "approval.requested" ||
        event.type === "checkpoint.created"
      ) {
        // Hydrate full Run/Project state (e.g., plan diff or new revision number)
        api.getRun(runId)
          .then((r) => {
            if (r) upsertRun(r);
            updateComposerState();
            renderLog();
          })
          .catch(() => {});
        if (event.type === "checkpoint.created") {
          api.status()
            .then((st) => {
              if (st?.project) {
                state.project = st.project;
                updateHeader();
              }
            })
            .catch(() => {});
        }
      }
      updateComposerState();
      renderLog();
    },
    onEnd: () => {
      if (streamController?.signal === signal) {
        streamController = null;
      }
      refreshRunAndStatus(runId);
    },
    onReconnect: ({ attempt }) => {
      if (attempt >= 2) {
        setAlert("Olay akışı kesildi, yeniden bağlanılıyor…", { offline: true });
      }
    },
    onError: (err) => {
      setAlert(err.message || "Olay akışı hatası.", { offline: true, retry: true });
      refreshRunAndStatus(runId);
    },
  });
}

async function handlePlanDecision(item, decision) {
  if (!item.run.plan || item.planBusy) return;
  item.planBusy = true;
  item.planError = "";
  renderLog();

  try {
    const updatedRun = await api.approveRun(item.run.id, {
      plan_id: item.run.plan.id,
      revision: item.run.plan.base_revision,
      decision,
    });
    item.run = { ...item.run, ...updatedRun };
    item.planResolved = decision === "approve" ? "approved" : "rejected";
    item.planStale = false;
    setAlert("");
    if (!TERMINAL_STATUSES.has(item.run.status) && !streamController) {
      attachRunStream(item.run.id, 0);
    }
  } catch (err) {
    if (err instanceof ApiError && err.status === 409) {
      item.planStale = true;
      item.planError =
        err.message && err.message !== "Proje durumu değişti; işlem çakışması oluştu."
          ? `Proje değişti; yeni bir plan gerekiyor. (${err.message})`
          : "Proje değişti; bu plan artık geçerli değil. Yeni bir plan oluşturmanız gerekiyor.";
    } else {
      item.planError = err.message || "Onay isteği başarısız oldu.";
    }
  } finally {
    item.planBusy = false;
    updateComposerState();
    renderLog();
  }
}

async function handleSubmitFeedback(item, revisionId, decision) {
  const fb = item.feedback;
  if (fb.busy) return;
  fb.busy = true;
  fb.error = "";
  renderLog();

  // FeedbackIn validator forbids any non-null rating when decision === "skip".
  const ratings =
    decision === "skip"
      ? {
          melody: null,
          groove: null,
          sound: null,
          arrangement: null,
          mix: null,
          master: null,
          originality: null,
        }
      : { ...fb.ratings };

  try {
    const res = await api.submitFeedback({
      revision_id: revisionId,
      decision,
      ratings,
      comment: fb.comment.trim(),
      target: fb.target.trim(),
      genre: fb.genre.trim(),
    });
    fb.submitted = true;
    fb.decision = decision;
    fb.candidate = res?.candidate || null;
    fb.saved = res?.saved || "";
  } catch (err) {
    fb.error = err.message || "Değerlendirme gönderilemedi.";
  } finally {
    fb.busy = false;
    renderLog();
  }
}

async function loadProjectHistory(project) {
  stopActiveStream();
  runItems.clear();
  runOrder.length = 0;
  runNodes.clear();
  $("log").replaceChildren();

  if (!project) {
    renderLog();
    return;
  }

  try {
    const list = await api.listRuns(project.id);
    const ordered = Array.isArray(list) ? [...list].reverse() : [];
    for (const r of ordered) {
      upsertRun(r);
    }
  } catch (err) {
    setAlert(err.message || "Geçmiş çalıştırmalar yüklenemedi.");
  }
  renderLog({ forceScroll: true });
  replayLastRun();
}

// The strip and the details come from events; the last finished run gets them back after a restart.
async function replayLastRun() {
  const item = runItems.get(runOrder[runOrder.length - 1]);
  if (!item || !TERMINAL_STATUSES.has(item.run.status) || item.steps.length) return;
  const events = [];
  await streamRunEvents({
    baseUrl: `/v1/runs/${encodeURIComponent(item.run.id)}/events`,
    token: getAuthToken(),
    maxRetries: 0,
    onEvent: (e) => events.push(e),
  });
  if (item.steps.length || runItems.get(item.run.id) !== item) return;
  const stored = item.run;
  for (const e of events) applyRunEvent(item, e);
  item.run = stored;
  renderLog({ forceScroll: true });
}

async function syncActiveProject() {
  if (state.syncBusy) return;
  state.syncBusy = true;
  updateHeader();
  renderLog();
  try {
    const project = await api.syncProject();
    const changed = !state.project || state.project.id !== project.id;
    state.project = project;
    setAlert("");
    updateHeader();
    if (changed) {
      await loadProjectHistory(project);
    }
  } catch (err) {
    setAlert(err.message || "Proje eşitlenemedi.", { offline: Boolean(err.network), retry: Boolean(err.network) });
  } finally {
    state.syncBusy = false;
    updateHeader();
    renderLog();
  }
}

async function loginProvider(providerId) {
  if (!providerId) return;
  state.loginBusy = true;
  updateProviderControl();
  try {
    await api.loginProvider(providerId);
    const st = await api.status();
    if (st) {
      state.providers = Array.isArray(st.providers) ? st.providers : state.providers;
      state.bridge = st.bridge || state.bridge;
      if (st.project) state.project = st.project;
    }
    setAlert("");
  } catch (err) {
    setAlert(err.message || "Giriş penceresi açılamadı.");
    throw err;
  } finally {
    state.loginBusy = false;
    updateHeader();
    updateProviderControl();
  }
}

async function handleSendOrStop(ev) {
  ev.preventDefault();
  if (state.protocolMismatch) return;

  if (isActiveRunRunning()) {
    if (state.cancelling) return;
    state.cancelling = true;
    updateComposerState();
    try {
      const updated = await api.cancelRun(state.activeRunId);
      if (updated) upsertRun(updated);
      setAlert("");
    } catch (err) {
      setAlert(err.message || "Çalıştırma durdurulamadı.");
    } finally {
      state.cancelling = false;
      updateComposerState();
      renderLog();
    }
    return;
  }

  const input = $("promptInput");
  const prompt = input.value.trim();
  if (!prompt || state.sending) return;

  sheetManager.close({ restoreFocus: false });
  state.sending = true;
  updateComposerState();

  try {
    const run = await api.createRun({
      prompt,
      project_id: state.project?.id ?? null,
      mode: state.selectedMode,
      provider: state.selectedProvider || null,
    });
    input.value = "";
    syncGrowWrap();
    setAlert("");

    upsertRun(run);
    if (!state.project && run.project_id) {
      api.status()
        .then((st) => {
          if (st?.project) {
            state.project = st.project;
            updateHeader();
          }
        })
        .catch(() => {});
    }
    renderLog({ forceScroll: true });
    if (!TERMINAL_STATUSES.has(run.status)) {
      attachRunStream(run.id, 0);
    } else {
      refreshRunAndStatus(run.id);
    }
  } catch (err) {
    setAlert(err.message || "İstek gönderilemedi.", {
      offline: Boolean(err.network),
      retry: Boolean(err.network),
    });
  } finally {
    state.sending = false;
    updateComposerState();
  }
}

// Sunucu CLI durumlarını arka planda denetler; ilk yanıtta henüz bilinmezler.
async function refreshPendingProviders() {
  for (let i = 0; i < 10 && state.providers.some((p) => p.installed == null); i++) {
    await new Promise((r) => setTimeout(r, 2000));
    const st = await api.status().catch(() => null);
    if (Array.isArray(st?.providers)) state.providers = st.providers;
  }
  updateProviderControl();
}

function showWelcome(config) {
  const section = $("welcome");
  const close = () => {
    section.close();
    $("promptInput").focus();
  };
  section.addEventListener("cancel", () => applyTheme(state.config?.ui?.theme));
  renderWelcome(section, {
    config,
    onSkip: () => {
      applyTheme(config.ui?.theme);
      close();
    },
    onSave: async (ui) => {
      // Read again: the version tag travels with the object the API returned
      const fresh = await api.getConfig();
      const saved = await api.saveConfig({ ...fresh, ui: { ...fresh.ui, ...ui } }, configTag(fresh));
      state.config = saved;
      settingsCtrl.setConfig(saved);
      updateHeader();
      close();
    },
  });
}

async function bootstrap() {
  state.booting = true;
  state.protocolMismatch = null;
  setAlert("");
  updateProtocolBanner();
  updateHeader();
  renderLog();

  try {
    const health = await api.health();
    state.health = health;
    state.bridge = health?.bridge || { name: "", connected: false };
    if (health?.protocol !== PROTOCOL_VERSION) {
      state.protocolMismatch = `Protokol sürümü uyumsuz (panel: ${PROTOCOL_VERSION}, sunucu: ${health?.protocol ?? "bilinmiyor"}). Uygulamayı ve paneli aynı sürüme getirin.`;
      state.booting = false;
      updateProtocolBanner();
      updateHeader();
      updateComposerState();
      renderLog();
      return;
    }

    const [status, caps, config, updateInfo] = await Promise.all([
      api.status(),
      api.capabilities().catch(() => null),
      api.getConfig().catch(() => null),
      api.getUpdateStatus().catch(() => null),
    ]);

    state.bridge = status?.bridge || state.bridge;
    state.providers = Array.isArray(status?.providers) ? status.providers : [];
    state.project = status?.project || null;
    state.capabilities = caps;
    state.config = config;
    if (config) {
      applyTheme(config.ui?.theme);
      settingsCtrl.setConfig(config);
      if (!config.ui?.producer_name) showWelcome(config);
      if (config.execution?.default_mode && MODE_LABELS[config.execution.default_mode]) {
        state.selectedMode = config.execution.default_mode;
      }
    }
    if (updateInfo) {
      settingsCtrl.setUpdateInfo(updateInfo);
      renderUpdateBanners(updateInfo, { checkResultOnce: true });
    }

    state.booting = false;
    updateHeader();
    updateComposerState();

    if (state.project) {
      await loadProjectHistory(state.project);
    } else if (state.bridge.connected) {
      await syncActiveProject();
    } else {
      renderLog();
    }
    refreshPendingProviders();

    // Restore active run from /v1/status if present
    if (status?.active_run) {
      const active = upsertRun(status.active_run);
      renderLog({ forceScroll: true });
      if (!TERMINAL_STATUSES.has(active.run.status)) {
        attachRunStream(active.run.id, 0);
      }
    }
  } catch (err) {
    state.booting = false;
    setAlert(err.message || "Bağlantı kurulamadı.", {
      offline: Boolean(err.network),
      retry: true,
    });
    updateHeader();
    updateComposerState();
    renderLog();
  }
}

// --- Sheet controllers ---
let sheetManager;

const revisionsCtrl = createRevisionsController({
  section: $("revisionsSheet"),
  getState: () => state,
  onProjectUpdated: async (project) => {
    const changed = !state.project || state.project.id !== project.id;
    state.project = project;
    updateHeader();
    if (changed) {
      await loadProjectHistory(project);
    }
  },
  onOpenSettings: () => sheetManager.open("settings", $("settingsBtn")),
  onClose: () => sheetManager.close({ restoreFocus: true }),
});

const memoryCtrl = createMemoryController({
  section: $("memorySheet"),
  onOpenSettings: () => sheetManager.open("settings", $("settingsBtn")),
  onClose: () => sheetManager.close({ restoreFocus: true }),
});

const settingsCtrl = createSettingsController({
  section: $("settingsSheet"),
  getState: () => state,
  onConfigSaved: async (cfg) => {
    state.config = cfg;
    applyTheme(cfg.ui?.theme);
    const [health, st, caps] = await Promise.all([
      api.health().catch(() => null),
      api.status().catch(() => null),
      api.capabilities().catch(() => null),
    ]);
    if (health) state.health = health;
    if (st) {
      state.bridge = st.bridge || state.bridge;
      state.providers = Array.isArray(st.providers) ? st.providers : state.providers;
      if (st.project) state.project = st.project;
    }
    if (caps) state.capabilities = caps;
    updateHeader();
    updateComposerState();
  },
  onLoginProvider: loginProvider,
  onUpdateStatusChanged: (info) => renderUpdateBanners(info, { checkResultOnce: false }),
  onUpdateInstalling: (res) => enterUpdatingState(res),
  onProjectDeleted: async () => {
    sheetManager.close({ restoreFocus: false });
    stopActiveStream();
    state.project = null;
    state.activeRunId = null;
    runItems.clear();
    runOrder.length = 0;
    runNodes.clear();
    $("log").replaceChildren();
    setAlert("");
    updateHeader();
    updateComposerState();
    renderLog();
  },
  onClose: () => sheetManager.close({ restoreFocus: true }),
});

sheetManager = createSheetManager({
  sheets: {
    revisions: {
      section: $("revisionsSheet"),
      button: $("revisionsBtn"),
      onOpen: () => revisionsCtrl.open(),
      onClose: () => revisionsCtrl.close(),
    },
    memory: {
      section: $("memorySheet"),
      button: $("memoryBtn"),
      onOpen: () => memoryCtrl.open(),
    },
    settings: {
      section: $("settingsSheet"),
      button: $("settingsBtn"),
      onOpen: () => settingsCtrl.open(),
      onClose: () => settingsCtrl.close(),
    },
  },
});

// --- Event wiring ---
setAuthToken(readTokenFromHash());
setupFrame();

$("syncBtn").addEventListener("click", () => syncActiveProject());
$("revisionsBtn").addEventListener("click", () => sheetManager.open("revisions", $("revisionsBtn")));
$("memoryBtn").addEventListener("click", () => sheetManager.open("memory", $("memoryBtn")));
$("settingsBtn").addEventListener("click", () => sheetManager.open("settings", $("settingsBtn")));
$("alertRetryBtn").addEventListener("click", () => bootstrap());

$("modeSelect").addEventListener("change", () => {
  state.selectedMode = $("modeSelect").value;
});

$("providerSelect").addEventListener("change", () => {
  state.selectedProvider = $("providerSelect").value;
  updateProviderControl();
});

$("providerLoginBtn").addEventListener("click", () => {
  loginProvider(state.selectedProvider).catch(() => {});
});

$("composer").addEventListener("submit", handleSendOrStop);

$("promptInput").addEventListener("input", syncGrowWrap);
$("promptInput").addEventListener("keydown", (ev) => {
  if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) {
    ev.preventDefault();
    if (!isActiveRunRunning()) {
      $("composer").requestSubmit();
    }
  }
});

window.addEventListener("online", () => {
  if (state.offline && !state.installingUpdate) bootstrap();
});

window.addEventListener("offline", () => {
  if (state.installingUpdate) return;
  setAlert("Çevrimdışı görünüyorsunuz. Bağlantı geri geldiğinde yeniden deneyin.", {
    offline: true,
    retry: true,
  });
});

bootstrap();
