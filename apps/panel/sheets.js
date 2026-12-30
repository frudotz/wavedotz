import { applyTheme, themePicker } from "./theme.js";
import { api, configTag } from "./api.js";
import { CREDITS } from "./credits.js";
import { btn, el, formatBytes, formatDuration, formatNumber, formatTime } from "./dom.js";

const PREF_STATUS_LABELS = {
  candidate: "Aday",
  validated: "Doğrulanmış",
  confirmed: "Onaylı",
  contradicted: "Çelişkili",
  deprecated: "Kullanımdan kaldırıldı",
};

const CONFIDENCE_LABELS = {
  low: "Düşük güven",
  medium: "Orta güven",
  high: "Yüksek güven",
};

const SEVERITY_LABELS = {
  error: "Hata",
  warn: "Uyarı",
  info: "Bilgi",
};

const CONFIG_ROLES = [
  { key: "producer", label: "Prodüktör" },
  { key: "mix_engineer", label: "Miksaj mühendisi" },
  { key: "critic", label: "Eleştirmen" },
];

const ADAPTER_OPTIONS = [
  { value: "fake", label: "Deneme adaptörü (fake)" },
  { value: "flmcp", label: "FL Studio köprüsü (flmcp)" },
];

const AUDIO_ARTIFACT_KINDS = new Set(["render", "master"]);

const ARTIFACT_KIND_LABELS = {
  render: "Render",
  master: "Master",
};

const DELIVERY_CHECK_LABELS = {
  sample_rate: "Örnekleme hızı",
  bit_depth: "Bit derinliği",
  true_peak: "Gerçek tepe",
  loudness: "Ses yüksekliği",
};

const BIT_DEPTH_OPTIONS = [
  { value: "16", label: "16-bit" },
  { value: "24", label: "24-bit" },
  { value: "32f", label: "32-bit float" },
];

const GENERATOR_ROLES = new Set([
  "synth",
  "sampler",
  "drums",
  "bass",
  "keys",
  "guitar",
  "orchestral",
  "unknown",
]);

export function rolesForPluginKind(kind, roleLabels) {
  const entries = Object.entries(roleLabels || {});
  if (kind === "generator") {
    return entries.filter(([k]) => GENERATOR_ROLES.has(k));
  }
  return entries.filter(([k]) => !GENERATOR_ROLES.has(k) || k === "unknown");
}

export function sortPluginsList(list) {
  return [...list].sort((a, b) => {
    if (Boolean(a.external) !== Boolean(b.external)) return a.external ? -1 : 1;
    const aUnk = a.source === "unknown";
    const bUnk = b.source === "unknown";
    if (aUnk !== bUnk) return aUnk ? -1 : 1;
    if (a.kind !== b.kind) return a.kind === "effect" ? -1 : 1;
    return String(a.name || "").localeCompare(String(b.name || ""), "tr");
  });
}

export function isAudioArtifact(artifact) {
  return Boolean(artifact && artifact.status !== "failed" && AUDIO_ARTIFACT_KINDS.has(artifact.kind));
}

export function gainsToVolumes(aGainDb, bGainDb) {
  const a = Number.isFinite(aGainDb) ? aGainDb : 0;
  const b = Number.isFinite(bGainDb) ? bGainDb : 0;
  const shift = Math.max(0, a, b);
  const clamp = (v) => Math.max(0, Math.min(1, v));
  return {
    a: clamp(10 ** ((a - shift) / 20)),
    b: clamp(10 ** ((b - shift) / 20)),
  };
}

function formatDeliveryValue(name, value) {
  if (value === null || value === undefined) return "—";
  if (name === "sample_rate") return `${value} Hz`;
  if (name === "bit_depth") return value === "32f" ? "32-bit float" : `${value}-bit`;
  if (name === "true_peak") return `${formatNumber(Number(value), 2)} dBTP`;
  if (name === "loudness") return `${formatNumber(Number(value), 1)} LUFS`;
  return String(value);
}

function extractAnalysis(artifact) {
  const raw = artifact?.analysis;
  if (!raw || typeof raw !== "object") return null;
  const metrics = raw.metrics && typeof raw.metrics === "object" ? raw.metrics : raw;
  const lufs =
    metrics.loudness?.integrated_lufs ??
    metrics.integrated_lufs ??
    metrics.lufs ??
    null;
  const truePeak =
    metrics.peaks?.true_peak_dbtp ??
    metrics.true_peak_dbtp ??
    metrics.true_peak ??
    null;
  const lra = metrics.loudness?.lra_lu ?? metrics.lra_lu ?? null;
  const problems = Array.isArray(raw.problems)
    ? raw.problems
    : Array.isArray(metrics.problems)
      ? metrics.problems
      : [];
  const delivery = metrics.delivery && typeof metrics.delivery === "object" ? metrics.delivery : null;
  const profile = metrics.profile && typeof metrics.profile === "object" ? metrics.profile : null;
  return { lufs, truePeak, lra, problems, delivery, profile };
}

function renderDeliveryBlock(delivery, profile) {
  if (!delivery) return null;
  const box = el("div", "delivery-box");
  const head = el("div", "row");
  const title = profile?.name ? `Teslimat kontrolü (${profile.name})` : "Teslimat kontrolü";
  head.append(
    el("strong", "small", title),
    el("span", delivery.ok ? "badge pref-confirmed" : "badge risk-r3", delivery.ok ? "Uygun" : "Eksik var"),
  );
  box.append(head);

  const metaParts = [];
  if (delivery.target_met === true) metaParts.push("Ses yüksekliği hedefine ulaşıldı");
  else if (delivery.target_met === false) metaParts.push("Ses yüksekliği hedefine ulaşılamadı");
  if (typeof delivery.gain_reduction_db === "number" && Number.isFinite(delivery.gain_reduction_db)) {
    metaParts.push(`Kazanç azaltma: ${formatNumber(delivery.gain_reduction_db, 1)} dB`);
  }
  if (metaParts.length) {
    box.append(el("p", "dim small delivery-meta", metaParts.join(" · ")));
  }

  if (delivery.message) {
    box.append(el("p", delivery.ok ? "small delivery-msg" : "small delivery-msg warn-text", delivery.message));
  }

  if (Array.isArray(delivery.checks) && delivery.checks.length) {
    // Failures first
    const ordered = [...delivery.checks].sort((a, b) => Number(Boolean(a.ok)) - Number(Boolean(b.ok)));
    const ul = el("ul", "delivery-checks");
    for (const c of ordered) {
      const li = el("li", c.ok ? "delivery-item check-ok" : "delivery-item check-fail");
      const label = DELIVERY_CHECK_LABELS[c.name] || c.name;
      const actual = formatDeliveryValue(c.name, c.value);
      const target = formatDeliveryValue(c.name, c.target);
      const targetText = c.name === "true_peak" ? `tavan ${target}` : `hedef ${target}`;
      li.append(
        el("span", c.ok ? "check-state good-text" : "check-state bad-text", c.ok ? "Geçti" : "Geçmedi"),
        el("span", "", `${label}: ${actual} (${targetText})`),
      );
      ul.append(li);
    }
    box.append(ul);
  }

  return box;
}

function renderAnalysisBlock(artifact) {
  const info = extractAnalysis(artifact);
  if (!info) return null;

  const box = el("div", "analysis-box");
  const metricsRow = el("div", "metrics-row");
  const metrics = artifact.analysis?.metrics;
  if (metrics?.kayıt) {
    // Captures are level-matched, so absolute loudness would mislead
    metricsRow.append(
      el("span", "metric-pill", `${formatNumber(metrics.kayıt.başlangıç_ölçüsü, 0)}. ölçüden ${formatNumber(metrics.kayıt.saniye, 0)} sn`),
      el("span", "metric-pill", `Dinamik: ${formatNumber(metrics.crest_factor_db, 1)} dB`),
    );
  } else metricsRow.append(
    el("span", "metric-pill", `Ses yüksekliği: ${formatNumber(info.lufs, 1)} LUFS`),
    el("span", "metric-pill", `Gerçek tepe: ${formatNumber(info.truePeak, 1)} dBTP`),
  );
  if (typeof info.lra === "number" && Number.isFinite(info.lra)) {
    metricsRow.append(el("span", "metric-pill", `LRA: ${formatNumber(info.lra, 1)} LU`));
  }
  box.append(metricsRow);

  const deliveryEl = renderDeliveryBlock(info.delivery, info.profile);
  if (deliveryEl) box.append(deliveryEl);

  if (info.problems.length) {
    const ul = el("ul", "problems-list");
    for (const p of info.problems) {
      const li = el("li", `problem-item sev-${p.severity || "info"}`);
      const sev = SEVERITY_LABELS[p.severity] || p.severity || "Bilgi";
      li.append(
        el("span", "problem-sev", sev),
        el("span", "", p.message || p.code || "Analiz uyarısı"),
      );
      ul.append(li);
    }
    box.append(ul);
  } else {
    box.append(el("p", "dim small", "Analizde sorun saptanmadı."));
  }
  const heard = artifact.analysis?.metrics?.dinleme;
  if (heard) {
    box.append(
      el("strong", "small", "Yapay zekânın dinleme yorumu"),
      el("p", "small listen-text", heard),
      el("p", "dim small", "Genel izlenim için; nota ve ton bilgisinde yanılabilir."),
    );
  }
  return box;
}

function buildSheetHeader(title, onClose, extraAction = null) {
  const head = el("div", "sheet-head");
  const h2 = el("h2", "", title);
  h2.tabIndex = -1;
  head.append(h2);
  const right = el("div", "row");
  if (extraAction) right.append(extraAction);
  right.append(
    btn("Kapat", onClose, "btn-secondary", { "aria-label": `${title} panelini kapat` }),
  );
  head.append(right);
  return { head, heading: h2 };
}

export function createSheetManager({ sheets, onCloseAny }) {
  let activeKey = null;
  let triggerEl = null;

  function close({ restoreFocus = true } = {}) {
    if (!activeKey) return;
    const current = sheets[activeKey];
    if (current) {
      current.section.hidden = true;
      current.button?.setAttribute("aria-expanded", "false");
      if (current.onClose) current.onClose();
    }
    const prevTrigger = triggerEl;
    activeKey = null;
    triggerEl = null;
    if (onCloseAny) onCloseAny();
    if (restoreFocus && prevTrigger && typeof prevTrigger.focus === "function") {
      prevTrigger.focus();
    }
  }

  function open(key, trigger = null) {
    if (activeKey === key) {
      close({ restoreFocus: true });
      return false;
    }
    if (activeKey) close({ restoreFocus: false });

    const target = sheets[key];
    if (!target) return false;
    activeKey = key;
    triggerEl = trigger || target.button || document.activeElement;
    target.section.hidden = false;
    target.button?.setAttribute("aria-expanded", "true");
    if (target.onOpen) target.onOpen();

    const focusTarget = target.section.querySelector("h2[tabindex='-1'], button, input, select");
    if (focusTarget && typeof focusTarget.focus === "function") {
      focusTarget.focus();
    }
    return true;
  }

  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape" && activeKey) {
      ev.preventDefault();
      close({ restoreFocus: true });
    }
  });

  return {
    open,
    close,
    getActive: () => activeKey,
  };
}

/**
 * Revisions & Level-Matched A/B Playback Sheet (Requirement 7)
 */
export function createRevisionsController({ section, getState, onProjectUpdated, onOpenSettings, onClose }) {
  let revisions = [];
  let artifacts = [];
  let projects = [];
  let masteringProfiles = [];
  let loading = false;
  let error = "";
  let confirmRestoreId = null;
  let busyRestoreId = null;
  let restoreErrorById = new Map(); // revId -> full error string (e.g. 503 prepared copy path)
  let busyRenderId = null;
  let syncBusy = false;

  // Attach WAV state (per revision)
  let attachPathByRev = new Map();
  let attachBusyId = null;
  let attachErrorByRev = new Map(); // revId -> { message, forbidden }

  // Mastering state
  let masterOpenArtifactId = null;
  let masterBusyArtifactId = null;
  let masterErrorByArtifact = new Map();
  let masterDraft = null; // { name, target_lufs, ceiling_dbtp, sample_rate, bit_depth, max_gain_reduction_db }

  // Audio playback state with strict blob URL lifecycle
  const audioA = new Audio();
  const audioB = new Audio();
  const previewAudio = new Audio();
  let urlA = null;
  let urlB = null;
  let previewUrl = null;
  let previewArtifactId = null;
  let abAbort = null;

  const ab = {
    aId: "",
    bId: "",
    active: "a",
    loading: false,
    loaded: false,
    playing: false,
    error: "",
    gains: null, // { a_gain_db, b_gain_db, target_lufs }
  };

  function revokeUrl(url) {
    if (url) {
      try {
        URL.revokeObjectURL(url);
      } catch {
        // Ignore already-revoked URLs
      }
    }
  }

  function stopAndCleanupAudio() {
    if (abAbort) {
      abAbort.abort();
      abAbort = null;
    }
    for (const a of [audioA, audioB, previewAudio]) {
      a.pause();
      a.removeAttribute("src");
      a.load();
    }
    revokeUrl(urlA);
    revokeUrl(urlB);
    revokeUrl(previewUrl);
    urlA = null;
    urlB = null;
    previewUrl = null;
    previewArtifactId = null;
    ab.loaded = false;
    ab.playing = false;
    ab.loading = false;
  }

  window.addEventListener("pagehide", stopAndCleanupAudio);
  window.addEventListener("beforeunload", stopAndCleanupAudio);

  function playableArtifacts() {
    return artifacts.filter(isAudioArtifact);
  }

  function artifactLabel(artifact) {
    const rev = revisions.find((r) => r.id === artifact.revision_id);
    const revTag = rev ? `r${rev.number}` : artifact.id;
    const kindTag = ARTIFACT_KIND_LABELS[artifact.kind] || artifact.kind;
    const time = formatTime(artifact.created_at);
    return time ? `${revTag} ${kindTag} (${time})` : `${revTag} ${kindTag}`;
  }

  function initMasterDraft(profile) {
    const base = profile ||
      masteringProfiles[0] || {
        name: "Arşiv",
        target_lufs: null,
        ceiling_dbtp: -1,
        sample_rate: 48000,
        bit_depth: "32f",
        max_gain_reduction_db: 4,
      };
    masterDraft = {
      name: base.name || "Master",
      target_lufs: base.target_lufs == null ? "" : String(base.target_lufs),
      ceiling_dbtp: String(base.ceiling_dbtp ?? -1),
      sample_rate: String(base.sample_rate ?? 48000),
      bit_depth: String(base.bit_depth ?? "32f"),
      max_gain_reduction_db: Number.isFinite(base.max_gain_reduction_db)
        ? base.max_gain_reduction_db
        : 4,
    };
  }

  async function loadData() {
    const { project } = getState();
    loading = true;
    error = "";
    render();
    try {
      const [projList, revList, artList, profList] = await Promise.all([
        api.listProjects().catch(() => (project ? [project] : [])),
        project ? api.listRevisions(project.id) : Promise.resolve([]),
        project ? api.listArtifacts(project.id) : Promise.resolve([]),
        masteringProfiles.length
          ? Promise.resolve(masteringProfiles)
          : api.listMasteringProfiles().catch(() => []),
      ]);
      projects = Array.isArray(projList) ? projList : [];
      revisions = Array.isArray(revList) ? revList : [];
      artifacts = Array.isArray(artList) ? artList : [];
      if (Array.isArray(profList) && profList.length) {
        masteringProfiles = profList;
      }

      const playable = playableArtifacts();
      if (!playable.some((a) => a.id === ab.aId)) {
        ab.aId = playable[0]?.id || "";
        ab.loaded = false;
      }
      if (!playable.some((a) => a.id === ab.bId)) {
        ab.bId = playable[1]?.id || "";
        ab.loaded = false;
      }
    } catch (err) {
      error = err.message || "Revizyonlar yüklenemedi.";
    } finally {
      loading = false;
      render();
    }
  }

  async function handleSync() {
    syncBusy = true;
    error = "";
    render();
    try {
      const project = await api.syncProject();
      await onProjectUpdated(project);
      await loadData();
    } catch (err) {
      error = err.message || "Proje eşitlenemedi.";
    } finally {
      syncBusy = false;
      render();
    }
  }

  async function handleRestore(rev) {
    busyRestoreId = rev.id;
    error = "";
    restoreErrorById.delete(rev.id);
    render();
    try {
      const project = await api.restoreRevision(rev.id);
      confirmRestoreId = null;
      await onProjectUpdated(project);
      await loadData();
    } catch (err) {
      // Preserve full selectable error message (e.g. 503 with prepared copy path on real bridge)
      if (err.status === 503) confirmRestoreId = null;
      restoreErrorById.set(rev.id, err.message || "Revizyon geri yüklenemedi.");
    } finally {
      busyRestoreId = null;
      render();
    }
  }

  async function handleRender(rev) {
    busyRenderId = rev.id;
    error = "";
    render();
    try {
      const artifact = await api.renderRevision(rev.id);
      artifacts = [artifact, ...artifacts.filter((a) => a.id !== artifact.id)];
      if (!ab.aId) ab.aId = artifact.id;
      else if (!ab.bId || ab.bId === ab.aId) ab.bId = artifact.id;
    } catch (err) {
      error = err.message || "Render alınamadı.";
    } finally {
      busyRenderId = null;
      render();
    }
  }

  async function handleAttachAudio(rev) {
    const rawPath = (attachPathByRev.get(rev.id) || "").trim();
    if (!rawPath) {
      attachErrorByRev.set(rev.id, { message: "Lütfen tam WAV dosya yolunu girin.", forbidden: false });
      render();
      return;
    }
    attachBusyId = rev.id;
    attachErrorByRev.delete(rev.id);
    render();
    try {
      const artifact = await api.attachRevisionAudio(rev.id, rawPath);
      attachPathByRev.set(rev.id, "");
      artifacts = [artifact, ...artifacts.filter((a) => a.id !== artifact.id)];
      if (!ab.aId) ab.aId = artifact.id;
      else if (!ab.bId || ab.bId === ab.aId) ab.bId = artifact.id;
    } catch (err) {
      attachErrorByRev.set(rev.id, {
        message: err.message || "Ses dosyası eklenemedi.",
        forbidden: err.status === 403,
      });
    } finally {
      attachBusyId = null;
      render();
    }
  }

  async function handleMasterArtifact(artifact) {
    if (!masterDraft) return;
    masterErrorByArtifact.delete(artifact.id);

    const targetRaw = masterDraft.target_lufs.trim();
    const targetLufs = targetRaw === "" ? null : Number(targetRaw);
    const ceiling = Number(masterDraft.ceiling_dbtp);
    const sampleRate = Number.parseInt(masterDraft.sample_rate, 10);
    const bitDepth = masterDraft.bit_depth === "32f" ? "32f" : Number.parseInt(masterDraft.bit_depth, 10);

    if (targetLufs !== null && !Number.isFinite(targetLufs)) {
      masterErrorByArtifact.set(artifact.id, "Hedef LUFS geçerli bir sayı olmalı veya boş bırakılmalı.");
      render();
      return;
    }
    if (!Number.isFinite(ceiling) || ceiling < -60 || ceiling > 0) {
      masterErrorByArtifact.set(artifact.id, "Tavan değeri -60 ile 0 dBTP arasında olmalı.");
      render();
      return;
    }
    if (!Number.isFinite(sampleRate) || sampleRate < 8000 || sampleRate > 384000) {
      masterErrorByArtifact.set(artifact.id, "Örnekleme hızı 8000 ile 384000 Hz arasında olmalı.");
      render();
      return;
    }
    if (bitDepth !== 16 && bitDepth !== 24 && bitDepth !== "32f") {
      masterErrorByArtifact.set(artifact.id, "Bit derinliği 16, 24 veya 32f olmalı.");
      render();
      return;
    }

    masterBusyArtifactId = artifact.id;
    render();
    try {
      const payload = {
        name: masterDraft.name || "Master",
        target_lufs: targetLufs,
        ceiling_dbtp: ceiling,
        sample_rate: sampleRate,
        bit_depth: bitDepth,
        max_gain_reduction_db: masterDraft.max_gain_reduction_db,
      };
      const mastered = await api.masterArtifact(artifact.id, payload);
      artifacts = [mastered, ...artifacts.filter((a) => a.id !== mastered.id)];
      masterOpenArtifactId = null;
      if (!ab.aId) ab.aId = artifact.id;
      ab.bId = mastered.id;
      ab.loaded = false;
    } catch (err) {
      masterErrorByArtifact.set(artifact.id, err.message || "Master oluşturulamadı.");
    } finally {
      masterBusyArtifactId = null;
      render();
    }
  }

  async function handlePreviewArtifact(artifact) {
    if (previewArtifactId === artifact.id && !previewAudio.paused) {
      previewAudio.pause();
      render();
      return;
    }
    audioA.pause();
    audioB.pause();
    ab.playing = false;
    error = "";
    try {
      if (previewArtifactId !== artifact.id || !previewUrl) {
        const blob = await api.artifactAudioBlob(artifact.id);
        revokeUrl(previewUrl);
        previewUrl = URL.createObjectURL(blob);
        previewArtifactId = artifact.id;
        previewAudio.src = previewUrl;
        previewAudio.volume = 1;
      }
      await previewAudio.play();
      render();
    } catch (err) {
      error = err.message || "Ses oynatılamadı.";
      render();
    }
  }

  previewAudio.addEventListener("ended", () => render());

  async function loadAbPair() {
    if (!ab.aId || !ab.bId) return;
    if (abAbort) abAbort.abort();
    abAbort = new AbortController();
    const { signal } = abAbort;

    ab.loading = true;
    ab.error = "";
    ab.playing = false;
    audioA.pause();
    audioB.pause();
    previewAudio.pause();
    render();

    try {
      const [gains, blobA, blobB] = await Promise.all([
        api.computeAb(ab.aId, ab.bId),
        api.artifactAudioBlob(ab.aId, signal),
        api.artifactAudioBlob(ab.bId, signal),
      ]);
      if (signal.aborted) return;

      revokeUrl(urlA);
      revokeUrl(urlB);
      urlA = URL.createObjectURL(blobA);
      urlB = URL.createObjectURL(blobB);

      const vols = gainsToVolumes(gains.a_gain_db, gains.b_gain_db);
      audioA.src = urlA;
      audioB.src = urlB;
      audioA.volume = vols.a;
      audioB.volume = vols.b;
      audioA.currentTime = 0;
      audioB.currentTime = 0;

      ab.gains = gains;
      ab.loaded = true;
      ab.active = "a";
    } catch (err) {
      if (err?.name === "AbortError") return;
      ab.error = err.message || "A/B karşılaştırması hazırlanamadı.";
      ab.loaded = false;
    } finally {
      ab.loading = false;
      render();
    }
  }

  function currentAbAudio() {
    return ab.active === "a" ? audioA : audioB;
  }

  async function toggleAbPlay() {
    if (!ab.loaded) return;
    previewAudio.pause();
    const current = currentAbAudio();
    if (ab.playing) {
      current.pause();
      ab.playing = false;
      render();
    } else {
      try {
        await current.play();
        ab.playing = true;
      } catch (err) {
        ab.error = err.message || "Oynatma başlatılamadı.";
      }
      render();
    }
  }

  async function switchAbSide(side) {
    if (ab.active === side || !ab.loaded) return;
    const from = ab.active === "a" ? audioA : audioB;
    const to = side === "a" ? audioA : audioB;
    const wasPlaying = !from.paused;
    const pos = from.currentTime || 0;
    from.pause();
    ab.active = side;
    if (Number.isFinite(to.duration) && to.duration > 0) {
      to.currentTime = Math.min(pos, to.duration);
    } else {
      to.currentTime = pos;
    }
    if (wasPlaying) {
      try {
        await to.play();
        ab.playing = true;
      } catch {
        ab.playing = false;
      }
    }
    render();
  }

  function renderAbSection() {
    const playable = playableArtifacts();
    if (playable.length < 2) {
      return el(
        "p",
        "dim small ab-empty",
        "A/B karşılaştırma için en az iki ses kaydı (render veya master) gerekir.",
      );
    }

    const card = el("div", "card ab-card");
    card.append(el("h3", "card-title", "Seviye eşitlenmiş A/B karşılaştırma"));

    const selectors = el("div", "ab-selects");
    const makeSelect = (labelText, value, onChange) => {
      const wrap = el("label", "field-col");
      wrap.append(el("span", "field-label", labelText));
      const sel = el("select", "field-select");
      for (const a of playable) {
        const opt = new Option(artifactLabel(a), a.id);
        sel.append(opt);
      }
      sel.value = value;
      sel.disabled = ab.loading;
      sel.addEventListener("change", () => onChange(sel.value));
      wrap.append(sel);
      return wrap;
    };

    selectors.append(
      makeSelect("Kayıt A", ab.aId, (v) => {
        ab.aId = v;
        ab.loaded = false;
        ab.playing = false;
        audioA.pause();
        audioB.pause();
        render();
      }),
      makeSelect("Kayıt B", ab.bId, (v) => {
        ab.bId = v;
        ab.loaded = false;
        ab.playing = false;
        audioA.pause();
        audioB.pause();
        render();
      }),
    );
    card.append(selectors);

    const loadRow = el("div", "row");
    loadRow.append(
      btn(
        ab.loading ? "Hazırlanıyor…" : ab.loaded ? "Yeniden yükle" : "A/B hazırla",
        loadAbPair,
        "btn-primary",
        { disabled: ab.loading || !ab.aId || !ab.bId },
      ),
    );
    if (ab.gains) {
      loadRow.append(
        el(
          "span",
          "dim small",
          `Hedef ${formatNumber(ab.gains.target_lufs, 1)} LUFS · A ${formatNumber(ab.gains.a_gain_db, 1)} dB · B ${formatNumber(ab.gains.b_gain_db, 1)} dB`,
        ),
      );
    }
    card.append(loadRow);

    if (ab.error) {
      const err = el("p", "inline-error", ab.error);
      err.setAttribute("role", "alert");
      card.append(err);
    }

    if (ab.loaded) {
      const controls = el("div", "ab-controls");
      controls.append(
        btn(ab.playing ? "Duraklat" : "Oynat", toggleAbPlay, "btn-primary"),
        btn("A", () => switchAbSide("a"), "btn-chip", {
          "aria-pressed": String(ab.active === "a"),
          "aria-label": "Kayıt A dinle",
        }),
        btn("B", () => switchAbSide("b"), "btn-chip", {
          "aria-pressed": String(ab.active === "b"),
          "aria-label": "Kayıt B dinle",
        }),
      );

      const timeLabel = el("span", "dim small ab-time", "0:00 / 0:00");
      const seeker = el("input", "ab-seek");
      seeker.type = "range";
      seeker.min = "0";
      seeker.max = "100";
      seeker.value = "0";
      seeker.setAttribute("aria-label", "Oynatma konumu");

      const syncUi = () => {
        const cur = currentAbAudio();
        const dur = Number.isFinite(cur.duration) ? cur.duration : 0;
        const pos = Number.isFinite(cur.currentTime) ? cur.currentTime : 0;
        seeker.max = String(Math.max(1, Math.floor(dur * 10)));
        seeker.value = String(Math.floor(pos * 10));
        timeLabel.textContent = `${formatDuration(pos)} / ${formatDuration(dur)}`;
      };
      seeker.addEventListener("input", () => {
        const targetTime = Number(seeker.value) / 10;
        audioA.currentTime = targetTime;
        audioB.currentTime = targetTime;
        syncUi();
      });

      audioA.ontimeupdate = syncUi;
      audioB.ontimeupdate = syncUi;
      audioA.onloadedmetadata = syncUi;
      audioB.onloadedmetadata = syncUi;
      audioA.onended = () => {
        ab.playing = false;
        render();
      };
      audioB.onended = () => {
        ab.playing = false;
        render();
      };
      syncUi();

      controls.append(timeLabel);
      card.append(controls, seeker);

      const artA = playable.find((a) => a.id === ab.aId);
      const artB = playable.find((a) => a.id === ab.bId);
      const compareGrid = el("div", "ab-compare");
      for (const [tag, art] of [
        ["A", artA],
        ["B", artB],
      ]) {
        if (!art) continue;
        const col = el("div", "ab-col");
        col.append(el("strong", "small", `${tag}: ${artifactLabel(art)}`));
        const block = renderAnalysisBlock(art);
        if (block) col.append(block);
        compareGrid.append(col);
      }
      card.append(compareGrid);
    }

    return card;
  }

  function renderMasterForm(artifact) {
    if (!masterDraft) initMasterDraft(masteringProfiles[0]);
    const busy = masterBusyArtifactId === artifact.id;
    const form = el("form", "master-form");
    form.addEventListener("submit", (ev) => {
      ev.preventDefault();
      handleMasterArtifact(artifact);
    });

    if (masteringProfiles.length) {
      const profWrap = el("label", "field-col");
      profWrap.append(el("span", "field-label", "Profil"));
      const profSel = el("select", "field-select");
      for (const p of masteringProfiles) {
        const suffix = p.target_lufs != null ? ` (${p.target_lufs} LUFS)` : "";
        profSel.append(new Option(`${p.name}${suffix}`, p.name));
      }
      profSel.value = masterDraft.name;
      profSel.disabled = busy;
      profSel.addEventListener("change", () => {
        const chosen = masteringProfiles.find((p) => p.name === profSel.value);
        if (chosen) {
          initMasterDraft(chosen);
          render();
        }
      });
      profWrap.append(profSel);
      form.append(profWrap);
    }

    const grid = el("div", "field-pair");

    const lufsWrap = el("label", "field-col");
    lufsWrap.append(el("span", "field-label", "Hedef LUFS (isteğe bağlı)"));
    const lufsInput = el("input", "field-input");
    lufsInput.type = "text";
    lufsInput.inputMode = "decimal";
    lufsInput.placeholder = "Boş bırakılabilir";
    lufsInput.value = masterDraft.target_lufs;
    lufsInput.disabled = busy;
    lufsInput.addEventListener("input", () => {
      masterDraft.target_lufs = lufsInput.value;
    });
    lufsWrap.append(lufsInput);

    const ceilWrap = el("label", "field-col");
    ceilWrap.append(el("span", "field-label", "Tavan (dBTP)"));
    const ceilInput = el("input", "field-input");
    ceilInput.type = "number";
    ceilInput.step = "0.1";
    ceilInput.min = "-60";
    ceilInput.max = "0";
    ceilInput.value = masterDraft.ceiling_dbtp;
    ceilInput.disabled = busy;
    ceilInput.addEventListener("input", () => {
      masterDraft.ceiling_dbtp = ceilInput.value;
    });
    ceilWrap.append(ceilInput);

    const srWrap = el("label", "field-col");
    srWrap.append(el("span", "field-label", "Örnekleme hızı (Hz)"));
    const srInput = el("input", "field-input");
    srInput.type = "number";
    srInput.min = "8000";
    srInput.max = "384000";
    srInput.step = "100";
    srInput.value = masterDraft.sample_rate;
    srInput.disabled = busy;
    srInput.addEventListener("input", () => {
      masterDraft.sample_rate = srInput.value;
    });
    srWrap.append(srInput);

    const bdWrap = el("label", "field-col");
    bdWrap.append(el("span", "field-label", "Bit derinliği"));
    const bdSel = el("select", "field-select");
    for (const opt of BIT_DEPTH_OPTIONS) {
      bdSel.append(new Option(opt.label, opt.value));
    }
    bdSel.value = masterDraft.bit_depth;
    bdSel.disabled = busy;
    bdSel.addEventListener("change", () => {
      masterDraft.bit_depth = bdSel.value;
    });
    bdWrap.append(bdSel);

    grid.append(lufsWrap, ceilWrap, srWrap, bdWrap);
    form.append(grid);

    const mErr = masterErrorByArtifact.get(artifact.id);
    if (mErr) {
      const errEl = el("p", "inline-error", mErr);
      errEl.setAttribute("role", "alert");
      form.append(errEl);
    }

    const actionRow = el("div", "row");
    actionRow.append(
      btn(busy ? "Master oluşturuluyor…" : "Master oluştur", null, "btn-primary", {
        type: "submit",
        disabled: busy,
      }),
      btn(
        "Vazgeç",
        () => {
          masterOpenArtifactId = null;
          render();
        },
        "btn-secondary",
        { disabled: busy },
      ),
    );
    form.append(actionRow);
    return form;
  }

  function render() {
    const { project, capabilities } = getState();
    const renderCap = capabilities?.capabilities?.render || null;
    const renderSupported =
      renderCap?.support === "SUPPORTED" || renderCap?.support === "PARTIAL";

    section.replaceChildren();

    const refreshBtn = btn("Yenile", loadData, "btn-secondary", { disabled: loading });
    const { head } = buildSheetHeader("Revizyonlar", onClose, refreshBtn);
    section.append(head);

    const toolbar = el("div", "sheet-toolbar");
    if (projects.length > 1) {
      const sel = el("select", "field-select");
      sel.setAttribute("aria-label", "Proje seç");
      for (const p of projects) {
        sel.append(new Option(`${p.title} (r${p.active_revision})`, p.id));
      }
      if (project) sel.value = project.id;
      sel.addEventListener("change", async () => {
        const chosen = projects.find((p) => p.id === sel.value);
        if (chosen) {
          stopAndCleanupAudio();
          await onProjectUpdated(chosen);
          await loadData();
        }
      });
      toolbar.append(sel);
    } else if (project) {
      toolbar.append(el("span", "dim small", `${project.title} · r${project.active_revision}`));
    }
    toolbar.append(
      btn(syncBusy ? "Eşitleniyor…" : "Projeyi eşitle", handleSync, "btn-secondary", {
        disabled: syncBusy,
      }),
    );
    section.append(toolbar);

    if (error) {
      const err = el("p", "inline-error", error);
      err.setAttribute("role", "alert");
      section.append(err);
    }

    if (loading && !revisions.length) {
      section.append(el("p", "state-box", "Revizyonlar yükleniyor…"));
      return;
    }

    if (!project) {
      section.append(
        el(
          "p",
          "state-box",
          "Etkin proje yok. Açık FL Studio projesini okumak için \"Projeyi eşitle\" düğmesine basın.",
        ),
      );
      return;
    }

    const abSection = renderAbSection();
    if (abSection) section.append(abSection);

    if (!revisions.length) {
      section.append(el("p", "state-box", "Bu proje için kayıtlı revizyon bulunamadı."));
      return;
    }

    const list = el("div", "card-list");
    for (const rev of revisions) {
      const isCurrent =
        rev.id === project.active_revision_id || rev.number === project.active_revision;
      const card = el("div", isCurrent ? "card rev-card current" : "card rev-card");

      const top = el("div", "card-head");
      const titleGroup = el("div", "row");
      titleGroup.append(el("strong", "", `Revizyon r${rev.number}`));
      if (isCurrent) titleGroup.append(el("span", "badge badge-accent", "Etkin"));
      top.append(titleGroup, el("span", "dim small", formatTime(rev.created_at)));
      card.append(top);

      if (rev.reason) {
        card.append(el("p", "rev-reason", rev.reason));
      }

      const actions = el("div", "row");
      if (isCurrent && renderSupported) {
        actions.append(
          btn(
            busyRenderId === rev.id ? "Render alınıyor…" : "Render al",
            () => handleRender(rev),
            "btn-secondary",
            { disabled: busyRenderId === rev.id || busyRestoreId !== null },
          ),
        );
      }

      if (rev.restorable) {
        actions.append(
          btn(
            "Geri yükle",
            () => {
              confirmRestoreId = confirmRestoreId === rev.id ? null : rev.id;
              restoreErrorById.delete(rev.id);
              render();
            },
            "btn-secondary",
            { disabled: busyRestoreId !== null || busyRenderId === rev.id },
          ),
        );
      } else {
        actions.append(el("span", "dim small", "Geri yüklenemez"));
      }
      card.append(actions);

      if (isCurrent && !renderSupported) {
        const attachBox = el("form", "attach-box");
        attachBox.addEventListener("submit", (ev) => {
          ev.preventDefault();
          handleAttachAudio(rev);
        });
        const fallbackText =
          renderCap?.fallback ||
          "Doğrudan render bu bağlantıda desteklenmiyor. FL Studio'dan dışa aktardığınız WAV dosyasını ekleyebilirsiniz.";
        attachBox.append(el("p", "dim small", fallbackText));

        const attachRow = el("div", "attach-row");
        const pathInput = el("input", "field-input");
        pathInput.type = "text";
        pathInput.placeholder = "Tam WAV dosya yolu";
        pathInput.setAttribute("aria-label", "Eklenecek WAV dosyasının tam yolu");
        pathInput.value = attachPathByRev.get(rev.id) || "";
        pathInput.disabled = attachBusyId === rev.id;
        pathInput.addEventListener("input", () => {
          attachPathByRev.set(rev.id, pathInput.value);
        });
        attachRow.append(
          pathInput,
          btn(
            attachBusyId === rev.id ? "Ekleniyor…" : "Ses dosyası ekle",
            null,
            "btn-secondary",
            { type: "submit", disabled: attachBusyId === rev.id },
          ),
        );
        attachBox.append(attachRow);

        const attachErr = attachErrorByRev.get(rev.id);
        if (attachErr) {
          const errWrap = el("div", "inline-error");
          errWrap.setAttribute("role", "alert");
          errWrap.append(el("span", "", attachErr.message));
          if (attachErr.forbidden && onOpenSettings) {
            const btnRow = el("div", "row error-actions");
            btnRow.append(btn("Ayarları aç", () => onOpenSettings(), "btn-secondary"));
            errWrap.append(btnRow);
          }
          attachBox.append(errWrap);
        }
        card.append(attachBox);
      }

      if (confirmRestoreId === rev.id) {
        const confirmBox = el("div", "confirm-box");
        confirmBox.setAttribute("role", "region");
        confirmBox.setAttribute("aria-label", `Revizyon r${rev.number} geri yükleme onayı`);
        confirmBox.append(
          el(
            "p",
            "small",
            `Revizyon r${rev.number} geri yüklensin mi? Mevcut proje durumu bu revizyonun kopyasına döndürülür.`,
          ),
        );
        const confirmRow = el("div", "row");
        confirmRow.append(
          btn(
            busyRestoreId === rev.id ? "Geri yükleniyor…" : "Evet, geri yükle",
            () => handleRestore(rev),
            "btn-primary",
            { disabled: busyRestoreId !== null },
          ),
          btn(
            "Vazgeç",
            () => {
              confirmRestoreId = null;
              render();
            },
            "btn-secondary",
            { disabled: busyRestoreId !== null },
          ),
        );
        confirmBox.append(confirmRow);
        card.append(confirmBox);
      }

      const restoreErr = restoreErrorById.get(rev.id);
      if (restoreErr) {
        const errEl = el("p", "inline-error selectable-msg", restoreErr);
        errEl.setAttribute("role", "alert");
        card.append(errEl);
      }

      const revArtifacts = artifacts.filter((a) => a.revision_id === rev.id && isAudioArtifact(a));
      for (const art of revArtifacts) {
        const artBox = el("div", "artifact-box");
        const artHead = el("div", "card-head");
        artHead.append(
          el("span", "badge", ARTIFACT_KIND_LABELS[art.kind] || art.kind),
          el("span", "dim small", formatTime(art.created_at)),
        );
        artBox.append(artHead);

        const artActions = el("div", "row");
        const playingThis = previewArtifactId === art.id && !previewAudio.paused;
        artActions.append(
          btn(
            playingThis ? "Duraklat" : "Dinle",
            () => handlePreviewArtifact(art),
            "btn-secondary",
          ),
          btn(
            "A seç",
            () => {
              ab.aId = art.id;
              ab.loaded = false;
              ab.playing = false;
              audioA.pause();
              audioB.pause();
              render();
            },
            "btn-chip",
            { "aria-pressed": String(ab.aId === art.id) },
          ),
          btn(
            "B seç",
            () => {
              ab.bId = art.id;
              ab.loaded = false;
              ab.playing = false;
              audioA.pause();
              audioB.pause();
              render();
            },
            "btn-chip",
            { "aria-pressed": String(ab.bId === art.id) },
          ),
        );

        if (art.kind === "render") {
          const isOpen = masterOpenArtifactId === art.id;
          artActions.append(
            btn(
              "Master al",
              () => {
                if (isOpen) {
                  masterOpenArtifactId = null;
                } else {
                  masterOpenArtifactId = art.id;
                  initMasterDraft(masteringProfiles[0]);
                  masterErrorByArtifact.delete(art.id);
                }
                render();
              },
              "btn-secondary",
              { disabled: masterBusyArtifactId !== null },
            ),
          );
        }

        artBox.append(artActions);

        if (masterOpenArtifactId === art.id) {
          artBox.append(renderMasterForm(art));
        }

        const analysisEl = renderAnalysisBlock(art);
        if (analysisEl) artBox.append(analysisEl);
        card.append(artBox);
      }

      list.append(card);
    }
    section.append(list);
  }

  return {
    open: loadData,
    close: stopAndCleanupAudio,
    refresh: loadData,
  };
}

/**
 * Memory Search, Archive Import & Preference Review Sheet (Requirement 9)
 */
export function createMemoryController({ section, onOpenSettings, onClose }) {
  let query = "";
  let genre = "";
  let hits = null;
  let searchLoading = false;
  let searchError = "";

  // Archive import state
  let scanPath = "";
  let scanBusy = false;
  let scanError = null; // { message, forbidden }
  let scanEntries = null; // null before scan, array after scan
  let cardOpenPath = null;
  let cardDraft = null;
  let cardBusyPath = null;
  let cardErrorByPath = new Map(); // path -> { message, forbidden }
  let cardResultByPath = new Map(); // path -> { note, conflict }

  let preferences = [];
  let prefLoading = false;
  let prefError = "";
  let busyPrefId = null;

  function fileBaseName(filePath) {
    const parts = String(filePath || "").split(/[/\\]/);
    return parts[parts.length - 1] || filePath;
  }

  function initCardDraft() {
    cardDraft = {
      genre: "",
      userAuthorized: false,
      comment: "",
      decisions: "",
    };
  }

  async function loadPreferences() {
    prefLoading = true;
    prefError = "";
    render();
    try {
      const list = await api.listPreferences();
      preferences = Array.isArray(list) ? list : [];
    } catch (err) {
      prefError = err.message || "Tercihler yüklenemedi.";
    } finally {
      prefLoading = false;
      render();
    }
  }

  async function runSearch(ev) {
    if (ev) ev.preventDefault();
    searchLoading = true;
    searchError = "";
    render();
    try {
      const list = await api.searchMemory(query.trim(), genre.trim());
      hits = Array.isArray(list) ? list : [];
    } catch (err) {
      searchError = err.message || "Hafıza araması başarısız oldu.";
    } finally {
      searchLoading = false;
      render();
    }
  }

  async function runScan(ev) {
    if (ev) ev.preventDefault();
    const trimmed = scanPath.trim();
    if (!trimmed) {
      scanError = { message: "Lütfen taranacak klasör yolunu girin.", forbidden: false };
      render();
      return;
    }
    scanBusy = true;
    scanError = null;
    render();
    try {
      const list = await api.importScan([trimmed]);
      scanEntries = Array.isArray(list) ? list : [];
      cardOpenPath = null;
    } catch (err) {
      scanError = {
        message: err.message || "Klasör taranamadı.",
        forbidden: err.status === 403,
      };
    } finally {
      scanBusy = false;
      render();
    }
  }

  async function submitCard(entry) {
    if (!cardDraft) return;
    cardBusyPath = entry.path;
    cardErrorByPath.delete(entry.path);
    render();
    try {
      const genres = cardDraft.genre
        .split(",")
        .map((g) => g.trim())
        .filter(Boolean)
        .slice(0, 10);
      const res = await api.importCard({
        path: entry.path,
        genre: genres,
        rights: cardDraft.userAuthorized ? "user_authorized" : "unknown",
        comment: cardDraft.comment.trim(),
        decisions: cardDraft.decisions.trim(),
      });
      cardResultByPath.set(entry.path, {
        note: res?.note || "",
        conflict: Boolean(res?.conflict),
      });
      cardOpenPath = null;
    } catch (err) {
      cardErrorByPath.set(entry.path, {
        message: err.message || "Not oluşturulamadı.",
        forbidden: err.status === 403,
      });
    } finally {
      cardBusyPath = null;
      render();
    }
  }

  async function handleReview(pref, decision) {
    busyPrefId = pref.id;
    prefError = "";
    render();
    try {
      const updated = await api.reviewPreference(pref.id, decision);
      preferences = preferences.map((p) => (p.id === updated.id ? updated : p));
    } catch (err) {
      prefError = err.message || "Tercih güncellenemedi.";
    } finally {
      busyPrefId = null;
      render();
    }
  }

  function renderImportSection() {
    const box = el("div", "card import-card");
    box.append(el("h3", "card-title", "Arşiv içe aktar"));

    const form = el("form", "attach-row");
    form.addEventListener("submit", runScan);
    const input = el("input", "field-input");
    input.type = "text";
    input.placeholder = "Klasör yolu (FLP, WAV, MIDI)";
    input.setAttribute("aria-label", "Taranacak arşiv klasör yolu");
    input.value = scanPath;
    input.disabled = scanBusy;
    input.addEventListener("input", () => {
      scanPath = input.value;
    });
    form.append(
      input,
      btn(scanBusy ? "Taranıyor…" : "Tara", null, "btn-secondary", {
        type: "submit",
        disabled: scanBusy,
      }),
    );
    box.append(form);

    if (scanError) {
      const errWrap = el("div", "inline-error");
      errWrap.setAttribute("role", "alert");
      errWrap.append(el("span", "", scanError.message));
      if (scanError.forbidden && onOpenSettings) {
        const btnRow = el("div", "row error-actions");
        btnRow.append(btn("Ayarları aç", () => onOpenSettings(), "btn-secondary"));
        errWrap.append(btnRow);
      }
      box.append(errWrap);
    }

    if (scanEntries !== null) {
      if (!scanEntries.length) {
        box.append(el("p", "dim small", "Bu klasörde FLP, WAV veya MIDI dosyası bulunamadı."));
      } else {
        const list = el("div", "import-list");
        for (const entry of scanEntries) {
          const item = el("div", "import-item");
          const top = el("div", "import-head");
          const info = el("div", "import-meta");
          const nameEl = el("span", "import-name", fileBaseName(entry.path));
          nameEl.title = entry.path;
          info.append(
            nameEl,
            el(
              "span",
              "dim small",
              `${String(entry.kind || "").toUpperCase()} · ${formatBytes(entry.size)}`,
            ),
          );
          const isOpen = cardOpenPath === entry.path;
          top.append(
            info,
            btn(
              isOpen ? "Gizle" : "Not oluştur",
              () => {
                if (isOpen) {
                  cardOpenPath = null;
                } else {
                  cardOpenPath = entry.path;
                  initCardDraft();
                  cardErrorByPath.delete(entry.path);
                }
                render();
              },
              "btn-secondary",
              { disabled: cardBusyPath !== null },
            ),
          );
          item.append(top);

          const res = cardResultByPath.get(entry.path);
          if (res) {
            const okBox = el("div", "inline-good selectable-msg");
            okBox.setAttribute("role", "status");
            const msg = res.conflict
              ? "Mevcut not korundu ve ikinci bir kopya yazıldı: "
              : "Not oluşturuldu: ";
            okBox.append(el("span", "", msg), el("code", "", res.note));
            item.append(okBox);
          }

          if (isOpen && cardDraft) {
            const busy = cardBusyPath === entry.path;
            const cForm = el("form", "master-form");
            cForm.addEventListener("submit", (ev) => {
              ev.preventDefault();
              submitCard(entry);
            });

            const gWrap = el("label", "field-col");
            gWrap.append(el("span", "field-label", "Türler (virgülle ayırın)"));
            const gIn = el("input", "field-input");
            gIn.type = "text";
            gIn.placeholder = "Örn. house, techno";
            gIn.value = cardDraft.genre;
            gIn.disabled = busy;
            gIn.addEventListener("input", () => {
              cardDraft.genre = gIn.value;
            });
            gWrap.append(gIn);

            const rRow = el("label", "checkbox-row");
            const rCheck = el("input");
            rCheck.type = "checkbox";
            rCheck.checked = cardDraft.userAuthorized;
            rCheck.disabled = busy;
            rCheck.addEventListener("change", () => {
              cardDraft.userAuthorized = rCheck.checked;
            });
            rRow.append(rCheck, el("span", "small", "Bu dosyayı kullanma hakkım var"));

            const cWrap = el("label", "field-col");
            cWrap.append(el("span", "field-label", "Neden başarılı ya da başarısız?"));
            const cIn = el("textarea", "field-input");
            cIn.rows = 2;
            cIn.value = cardDraft.comment;
            cIn.disabled = busy;
            cIn.addEventListener("input", () => {
              cardDraft.comment = cIn.value;
            });
            cWrap.append(cIn);

            const dWrap = el("label", "field-col");
            dWrap.append(el("span", "field-label", "Korunacak kararlar"));
            const dIn = el("textarea", "field-input");
            dIn.rows = 2;
            dIn.value = cardDraft.decisions;
            dIn.disabled = busy;
            dIn.addEventListener("input", () => {
              cardDraft.decisions = dIn.value;
            });
            dWrap.append(dIn);

            cForm.append(gWrap, rRow, cWrap, dWrap);

            const cErr = cardErrorByPath.get(entry.path);
            if (cErr) {
              const errWrap = el("div", "inline-error");
              errWrap.setAttribute("role", "alert");
              errWrap.append(el("span", "", cErr.message));
              if (cErr.forbidden && onOpenSettings) {
                const btnRow = el("div", "row error-actions");
                btnRow.append(btn("Ayarları aç", () => onOpenSettings(), "btn-secondary"));
                errWrap.append(btnRow);
              }
              cForm.append(errWrap);
            }

            const actRow = el("div", "row");
            actRow.append(
              btn(busy ? "Kaydediliyor…" : "Notu kaydet", null, "btn-primary", {
                type: "submit",
                disabled: busy,
              }),
              btn(
                "Vazgeç",
                () => {
                  cardOpenPath = null;
                  render();
                },
                "btn-secondary",
                { disabled: busy },
              ),
            );
            cForm.append(actRow);
            item.append(cForm);
          }

          list.append(item);
        }
        box.append(list);
      }
    }

    return box;
  }

  function render() {
    section.replaceChildren();
    const { head } = buildSheetHeader(
      "Hafıza",
      onClose,
      btn("Yenile", loadPreferences, "btn-secondary", { disabled: prefLoading }),
    );
    section.append(head);

    // Search form
    const searchForm = el("form", "card search-form");
    searchForm.addEventListener("submit", runSearch);
    searchForm.append(el("h3", "card-title", "Hafızada ara"));

    const row = el("div", "field-pair");
    const qInput = el("input", "field-input");
    qInput.type = "search";
    qInput.placeholder = "Aranacak terim…";
    qInput.setAttribute("aria-label", "Hafıza arama terimi");
    qInput.value = query;
    qInput.addEventListener("input", () => {
      query = qInput.value;
    });

    const gInput = el("input", "field-input");
    gInput.type = "text";
    gInput.placeholder = "Tür (isteğe bağlı)";
    gInput.setAttribute("aria-label", "Tür filtresi");
    gInput.value = genre;
    gInput.addEventListener("input", () => {
      genre = gInput.value;
    });

    row.append(qInput, gInput);
    const submitRow = el("div", "row");
    submitRow.append(
      btn(searchLoading ? "Aranıyor…" : "Ara", null, "btn-primary", {
        type: "submit",
        disabled: searchLoading,
      }),
    );
    searchForm.append(row, submitRow);
    section.append(searchForm);

    if (searchError) {
      const err = el("p", "inline-error", searchError);
      err.setAttribute("role", "alert");
      section.append(err);
    }

    if (hits !== null) {
      const resBox = el("div", "section-block");
      resBox.append(el("h3", "section-title", `Arama sonuçları (${hits.length})`));
      if (!hits.length) {
        resBox.append(el("p", "state-box", "Eşleşen hafıza kaydı bulunamadı."));
      } else {
        const list = el("div", "card-list");
        for (const h of hits) {
          const card = el("div", "card");
          const top = el("div", "card-head");
          top.append(
            el("span", "badge", `${h.kind || "not"} · ${PREF_STATUS_LABELS[h.status] || h.status}`),
            el("span", "dim small", `Skor: ${formatNumber(h.score, 2)}`),
          );
          card.append(top, el("p", "small", h.snippet || ""), el("p", "dim small mono", h.path || h.note_id));
          list.append(card);
        }
        resBox.append(list);
      }
      section.append(resBox);
    }

    // Preferences list
    const prefBox = el("div", "section-block");
    prefBox.append(el("h3", "section-title", "Tercihler"));

    if (prefError) {
      const err = el("p", "inline-error", prefError);
      err.setAttribute("role", "alert");
      prefBox.append(err);
    }

    if (prefLoading && !preferences.length) {
      prefBox.append(el("p", "state-box", "Tercihler yükleniyor…"));
    } else if (!preferences.length) {
      prefBox.append(el("p", "state-box", "Henüz kayıtlı tercih yok."));
    } else {
      const list = el("div", "card-list");
      for (const pref of preferences) {
        const card = el("div", "card pref-card");
        const top = el("div", "card-head");
        const statusLabel = PREF_STATUS_LABELS[pref.status] || pref.status;
        top.append(
          el("span", `badge pref-${pref.status}`, statusLabel),
          el(
            "span",
            "dim small",
            `${CONFIDENCE_LABELS[pref.confidence] || pref.confidence} · v${pref.version}`,
          ),
        );
        card.append(top);
        card.append(el("p", "pref-claim", pref.claim));

        const scopeParts = [];
        if (pref.scope?.genres?.length) scopeParts.push(`Türler: ${pref.scope.genres.join(", ")}`);
        if (pref.scope?.stage) scopeParts.push(`Aşama: ${pref.scope.stage}`);
        if (pref.evidence_ids?.length) scopeParts.push(`${pref.evidence_ids.length} kanıt`);
        if (scopeParts.length) {
          card.append(el("p", "dim small", scopeParts.join(" · ")));
        }

        const isBusy = busyPrefId === pref.id;
        const canConfirm = pref.status === "candidate" || pref.status === "validated" || pref.status === "contradicted";
        const canDeprecate = pref.status !== "deprecated";

        if (canConfirm || canDeprecate) {
          const actions = el("div", "row");
          if (canConfirm) {
            actions.append(
              btn("Onayla", () => handleReview(pref, "confirm"), "btn-primary", { disabled: isBusy }),
              btn("Reddet", () => handleReview(pref, "reject"), "btn-secondary", { disabled: isBusy }),
            );
          }
          if (canDeprecate) {
            actions.append(
              btn("Kullanımdan kaldır", () => handleReview(pref, "deprecate"), "btn-secondary", {
                disabled: isBusy,
              }),
            );
          }
          card.append(actions);
        }

        list.append(card);
      }
      prefBox.append(list);
    }

    section.append(prefBox);
    section.append(renderImportSection());
  }

  return {
    open: loadPreferences,
    refresh: loadPreferences,
  };
}

/**
 * Settings Sheet (Requirement 10)
 * Loads and saves the entire Config object without dropping unknown-to-UI fields.
 */
export function formatVersionTag(ver) {
  if (!ver) return "";
  const s = String(ver).trim();
  return s.startsWith("v") ? s : `v${s}`;
}

export function createSettingsController({
  section,
  getState,
  onConfigSaved,
  onLoginProvider,
  onProjectDeleted,
  onUpdateStatusChanged,
  onUpdateInstalling,
  onClose,
}) {
  let rawConfig = null;
  let draftConfig = null;
  let formTag = ""; // config version the open form was filled from
  let configQueue = Promise.resolve();
  let usage = [];
  let updateInfo = null;
  let updateCheckBusy = false;
  let updateInstallConfirm = false;
  let updateInstallBusy = false;
  let updateError = "";
  let updateToggleBusy = false;
  let loading = false;
  let saving = false;
  let error = "";
  let savedNotice = "";
  let loginBusyId = null;
  let backupBusy = false;
  let backupPath = "";
  let backupError = "";
  let deletePreview = null; // { projectId, revisions, runs, files, bytes, feedback, preferences_affected }
  let deleteBusy = false;
  let deleteError = "";

  // Sample library & plugins state
  let sheetOpen = false;
  let libraryInfo = null;
  let libraryPlugins = [];
  let sampleRootInput = "";
  let projectsRootInput = "";
  let librarySaving = false;
  let libraryScanBusy = false;
  let libraryError = "";
  let libraryNotice = "";
  let libraryPollTimer = null;
  let pluginQuery = "";
  let pluginBusyName = "";
  let pluginError = "";

  // Background refresh must not interrupt typing or move the scroll position
  function renderKeepingFocus() {
    const fields = () => [...section.querySelectorAll("input, select, textarea")];
    const active = document.activeElement;
    const index = fields().indexOf(active);
    const label = active?.placeholder || active?.getAttribute?.("aria-label");
    const caret = index >= 0 && active.type === "text" ? active.selectionStart : null;
    const top = section.scrollTop;
    render();
    section.scrollTop = top;
    const next = index >= 0 ? fields()[index] : null;
    if (!next || (next.placeholder || next.getAttribute("aria-label")) !== label) return;
    next.focus({ preventScroll: true });
    if (caret !== null) next.setSelectionRange(caret, caret);
  }

  function stopLibraryPoll() {
    if (libraryPollTimer !== null) {
      clearTimeout(libraryPollTimer);
      libraryPollTimer = null;
    }
  }

  function scheduleLibraryPoll() {
    stopLibraryPoll();
    if (!sheetOpen || !(libraryInfo?.scanning || libraryInfo?.projects?.scanning)) return;
    libraryPollTimer = setTimeout(async () => {
      libraryPollTimer = null;
      if (!sheetOpen) return;
      try {
        const info = await api.getLibrary();
        if (!sheetOpen) return;
        const changed = JSON.stringify(info) !== JSON.stringify(libraryInfo);
        libraryInfo = info;
        if (!info?.scanning && !info?.projects?.scanning) {
          const plugs = await api.listLibraryPlugins().catch(() => null);
          if (sheetOpen && Array.isArray(plugs)) libraryPlugins = plugs;
        }
        if (changed) renderKeepingFocus();
        if (sheetOpen && (libraryInfo?.scanning || libraryInfo?.projects?.scanning)) {
          scheduleLibraryPoll();
        }
      } catch (err) {
        if (!sheetOpen) return;
        libraryError = err.message || "Kütüphane durumu okunamadı.";
        render();
      }
    }, 1000);
  }

  function resetDraft(cfg) {
    formTag = cfg ? configTag(cfg) : "";
    if (!cfg) {
      draftConfig = null;
      return;
    }
    const copy = structuredClone(cfg);
    copy.models = copy.models || {};
    copy.execution = copy.execution || {};
    copy.execution.budget = copy.execution.budget || {
      max_calls: 12,
      max_revisions: 2,
      max_seconds: 900,
    };
    copy.execution.critic_review = Boolean(copy.execution.critic_review);
    copy.privacy = copy.privacy || { cloud_audio: false, allowed_asset_roots: [] };
    if (!Array.isArray(copy.privacy.allowed_asset_roots)) {
      copy.privacy.allowed_asset_roots = [];
    }
    copy.daw = copy.daw || { adapter: "fake", project_file: null };
    copy.updates = copy.updates || { check: true, auto_install: false };
    copy.updates.check = copy.updates.check !== false;
    copy.updates.auto_install = Boolean(copy.updates.auto_install);
    copy.library = copy.library || { sample_root: null, plugin_roles: {} };
    copy.library.plugin_roles = copy.library.plugin_roles || {};
    draftConfig = copy;
  }

  // One save at a time; each change is applied to the newest config, never to a stale copy
  function patchConfig(mutator) {
    const job = configQueue.then(async () => {
      for (let attempt = 1; ; attempt += 1) {
        const fresh = await api.getConfig();
        const next = structuredClone(fresh);
        mutator(next);
        try {
          const updated = await api.saveConfig(next, configTag(fresh));
          // The open form may be saved later only if nobody else changed the config meanwhile
          // or reloaded it; values and version move together
          if (formTag === configTag(fresh)) {
            formTag = configTag(updated);
            rawConfig = updated;
            if (draftConfig) mutator(draftConfig);
          }
          return updated;
        } catch (err) {
          if (err.code !== "config_changed" || attempt === 3) throw err;
        }
      }
    });
    configQueue = job.catch(() => {});
    return job;
  }

  async function saveLibraryConfig(mutator) {
    const updated = await patchConfig((next) => {
      next.library = next.library || { sample_root: null, plugin_roles: {} };
      next.library.plugin_roles = next.library.plugin_roles || {};
      mutator(next.library);
    });
    if (onConfigSaved) await onConfigSaved(updated);
    return updated;
  }

  async function handleSaveSampleRoot(ev) {
    if (ev) ev.preventDefault();
    librarySaving = true;
    libraryError = "";
    libraryNotice = "";
    render();
    try {
      const trimmed = sampleRootInput.trim();
      const updated = await saveLibraryConfig((lib) => {
        lib.sample_root = trimmed ? trimmed : null;
        lib.projects_root = projectsRootInput.trim() || null;
      });
      sampleRootInput = updated.library?.sample_root ?? "";
      projectsRootInput = updated.library?.projects_root ?? "";
      libraryInfo = await api.getLibrary().catch(() => libraryInfo);
      libraryNotice = "Klasörler kaydedildi.";
      if (libraryInfo?.scanning || libraryInfo?.projects?.scanning) scheduleLibraryPoll();
    } catch (err) {
      libraryError = err.message || "Klasörler kaydedilemedi.";
    } finally {
      librarySaving = false;
      render();
    }
  }

  async function handleScanLibrary() {
    libraryScanBusy = true;
    libraryError = "";
    libraryNotice = "";
    render();
    try {
      const info = await api.scanLibrary();
      libraryInfo = info;
      if (info?.scanning) {
        scheduleLibraryPoll();
      } else {
        const plugs = await api.listLibraryPlugins().catch(() => null);
        if (Array.isArray(plugs)) libraryPlugins = plugs;
      }
    } catch (err) {
      libraryError = err.message || "Kütüphane taraması başlatılamadı.";
    } finally {
      libraryScanBusy = false;
      render();
    }
  }

  async function handlePluginRoleChange(plugin, nextRole) {
    pluginBusyName = plugin.name;
    pluginError = "";
    render();
    try {
      await saveLibraryConfig((lib) => {
        const fold = plugin.name.toLowerCase();
        for (const key of Object.keys(lib.plugin_roles)) {
          if (key.toLowerCase() === fold) delete lib.plugin_roles[key];
        }
        if (nextRole && nextRole !== "__auto__") {
          lib.plugin_roles[plugin.name] = nextRole;
        }
      });
      const [plugs, info] = await Promise.all([
        api.listLibraryPlugins().catch(() => libraryPlugins),
        api.getLibrary().catch(() => libraryInfo),
      ]);
      if (Array.isArray(plugs)) libraryPlugins = plugs;
      if (info) libraryInfo = info;
    } catch (err) {
      pluginError = err.message || "Plugin işlevi kaydedilemedi.";
    } finally {
      pluginBusyName = "";
      render();
    }
  }

  async function saveUpdateToggle(key, value) {
    if (!rawConfig || !draftConfig) return;
    draftConfig.updates = draftConfig.updates || { check: true, auto_install: false };
    draftConfig.updates[key] = value;

    updateToggleBusy = true;
    updateError = "";
    render();
    try {
      const updated = await patchConfig((next) => {
        next.updates = { ...(next.updates || { check: true, auto_install: false }), [key]: value };
      });
      if (onConfigSaved) await onConfigSaved(updated);
    } catch (err) {
      updateError = err.message || "Güncelleme ayarı kaydedilemedi.";
      draftConfig.updates[key] = Boolean(rawConfig.updates?.[key]);
    } finally {
      updateToggleBusy = false;
      render();
    }
  }

  async function handleCheckUpdate() {
    updateCheckBusy = true;
    updateError = "";
    updateInstallConfirm = false;
    render();
    try {
      const res = await api.checkUpdate();
      updateInfo = res;
      if (onUpdateStatusChanged) onUpdateStatusChanged(res);
    } catch (err) {
      updateError = err.message || "Güncelleme denetlenemedi.";
    } finally {
      updateCheckBusy = false;
      render();
    }
  }

  async function handleInstallUpdate() {
    updateInstallBusy = true;
    updateError = "";
    render();
    try {
      const res = await api.installUpdate();
      if (onUpdateInstalling) onUpdateInstalling(res);
    } catch (err) {
      updateError = err.message || "Güncelleme başlatılamadı.";
      updateInstallBusy = false;
      render();
    }
  }

  async function handleBackup() {
    backupBusy = true;
    backupError = "";
    backupPath = "";
    render();
    try {
      const res = await api.createBackup();
      backupPath = res?.path || "";
    } catch (err) {
      backupError = err.message || "Yedek alınamadı.";
    } finally {
      backupBusy = false;
      render();
    }
  }

  async function handleDeletePreview(project) {
    deleteBusy = true;
    deleteError = "";
    render();
    try {
      const res = await api.deleteProject(project.id, false);
      deletePreview = { projectId: project.id, ...res };
    } catch (err) {
      deleteError = err.message || "Silme özeti alınamadı.";
    } finally {
      deleteBusy = false;
      render();
    }
  }

  async function handleDeleteConfirm(project) {
    deleteBusy = true;
    deleteError = "";
    render();
    try {
      const res = await api.deleteProject(project.id, true);
      if (res?.deleted) {
        deletePreview = null;
        if (onProjectDeleted) await onProjectDeleted();
      }
    } catch (err) {
      deleteError = err.message || "Proje kayıtları silinemedi.";
    } finally {
      deleteBusy = false;
      render();
    }
  }

  async function loadData() {
    sheetOpen = true;
    stopLibraryPoll();
    loading = true;
    error = "";
    savedNotice = "";
    deletePreview = null;
    deleteError = "";
    updateInstallConfirm = false;
    updateError = "";
    libraryError = "";
    libraryNotice = "";
    pluginError = "";
    render();
    try {
      const [cfg, usageList, upd, libInfo, plugs] = await Promise.all([
        api.getConfig(),
        api.getUsage().catch(() => []),
        api.getUpdateStatus().catch(() => updateInfo),
        api.getLibrary().catch(() => null),
        api.listLibraryPlugins().catch(() => []),
      ]);
      rawConfig = cfg;
      resetDraft(cfg);
      sampleRootInput = cfg?.library?.sample_root ?? "";
      projectsRootInput = cfg?.library?.projects_root ?? "";
      usage = Array.isArray(usageList) ? usageList : [];
      if (upd) {
        updateInfo = upd;
        if (onUpdateStatusChanged) onUpdateStatusChanged(upd);
      }
      if (libInfo) libraryInfo = libInfo;
      if (Array.isArray(plugs)) libraryPlugins = plugs;
    } catch (err) {
      error = err.message || "Ayarlar yüklenemedi.";
    } finally {
      loading = false;
      render();
      if (sheetOpen && (libraryInfo?.scanning || libraryInfo?.projects?.scanning)) {
        scheduleLibraryPoll();
      }
    }
  }

  async function handleProviderLogin(providerId) {
    loginBusyId = providerId;
    error = "";
    render();
    try {
      await onLoginProvider(providerId);
    } catch (err) {
      error = err.message || "Giriş başlatılamadı.";
    } finally {
      loginBusyId = null;
      render();
    }
  }

  function render() {
    const { providers, project, health } = getState();
    section.replaceChildren();
    const { head } = buildSheetHeader(
      "Ayarlar",
      onClose,
      btn("Yenile", loadData, "btn-secondary", { disabled: loading || saving }),
    );
    section.append(head);

    if (error) {
      const err = el("p", "inline-error", error);
      err.setAttribute("role", "alert");
      section.append(err);
    }
    if (savedNotice) {
      const note = el("p", "inline-good", savedNotice);
      note.setAttribute("role", "status");
      section.append(note);
    }

    // Provider status & login section
    if (providers.length) {
      const provBlock = el("div", "card");
      provBlock.append(el("h3", "card-title", "Sağlayıcılar"));
      for (const p of providers) {
        const row = el("div", "prov-row");
        const statusText =
          p.installed == null
            ? "Denetleniyor…"
            : !p.installed
              ? "Kurulu değil"
              : p.signed_in == null
                ? "Giriş durumu bilinmiyor"
                : p.signed_in
                  ? "Giriş yapılmış"
                  : "Giriş yapılmamış";
        const info = el("div", "prov-info");
        info.append(
          el("span", "", p.label || p.id),
          el("span", p.signed_in ? "good-text small" : "dim small", statusText),
        );
        row.append(info);
        if (p.installed && !p.signed_in) {
          row.append(
            btn(
              loginBusyId === p.id ? "Açılıyor…" : "Giriş yap",
              () => handleProviderLogin(p.id),
              "btn-secondary",
              { disabled: loginBusyId !== null },
            ),
          );
        }
        provBlock.append(row);
      }
      section.append(provBlock);
    }

    if (loading && !rawConfig) {
      section.append(el("p", "state-box", "Ayarlar yükleniyor…"));
      return;
    }

    if (!draftConfig) {
      section.append(el("p", "state-box", "Yapılandırma yüklenemedi."));
      return;
    }

    const form = el("form", "settings-form");
    const draft = draftConfig;

    // Identity & theme
    draft.ui = draft.ui || { producer_name: "", theme: "mor" };
    const uiCard = el("div", "card");
    const nameWrap = el("label", "field-col");
    const nameInput = el("input", "field-input");
    nameInput.maxLength = 60;
    nameInput.value = draft.ui.producer_name || "";
    nameInput.disabled = saving;
    nameInput.addEventListener("input", () => {
      draft.ui.producer_name = nameInput.value.trim();
    });
    nameWrap.append(el("span", "field-label", "Prodüktör adı"), nameInput);
    uiCard.append(
      el("h3", "card-title", "Görünüm"),
      nameWrap,
      themePicker(draft.ui.theme, (id) => {
        draft.ui.theme = id;
        applyTheme(id);
      }, saving),
    );
    const openWrap = el("label", "checkbox-row");
    const openInput = el("input");
    openInput.type = "checkbox";
    openInput.checked = draft.ui.open_with_fl !== false;
    openInput.disabled = saving;
    openInput.addEventListener("change", () => {
      draft.ui.open_with_fl = openInput.checked;
    });
    openWrap.append(openInput, el("span", "", "FL Studio açılınca sohbet balonunu göster"));
    uiCard.append(openWrap);
    form.append(uiCard);

    // 1. Budget
    const budgetCard = el("div", "card");
    budgetCard.append(el("h3", "card-title", "Çalıştırma bütçesi"));
    const budgetGrid = el("div", "field-triple");

    const numField = (labelText, value, min, max, onChange) => {
      const wrap = el("label", "field-col");
      wrap.append(el("span", "field-label", labelText));
      const input = el("input", "field-input");
      input.type = "number";
      input.min = String(min);
      input.max = String(max);
      input.step = "1";
      input.value = String(value ?? min);
      input.disabled = saving;
      input.addEventListener("input", () => {
        const parsed = Number.parseInt(input.value, 10);
        if (Number.isFinite(parsed)) onChange(parsed);
      });
      wrap.append(input);
      return wrap;
    };

    budgetGrid.append(
      numField("En çok çağrı", draft.execution.budget.max_calls, 1, 100, (v) => {
        draft.execution.budget.max_calls = v;
      }),
      numField("En çok revizyon", draft.execution.budget.max_revisions, 0, 10, (v) => {
        draft.execution.budget.max_revisions = v;
      }),
      numField("Süre sınırı (sn)", draft.execution.budget.max_seconds, 5, 7200, (v) => {
        draft.execution.budget.max_seconds = v;
      }),
    );
    budgetCard.append(budgetGrid);
    form.append(budgetCard);

    // 2. Role -> provider & model + critic_review toggle
    const modelsCard = el("div", "card");
    modelsCard.append(el("h3", "card-title", "Roller ve modeller"));

    const criticRow = el("label", "checkbox-row");
    const criticCheck = el("input");
    criticCheck.type = "checkbox";
    criticCheck.checked = Boolean(draft.execution.critic_review);
    criticCheck.disabled = saving;
    criticCheck.addEventListener("change", () => {
      draft.execution.critic_review = criticCheck.checked;
      render();
    });
    criticRow.append(criticCheck, el("span", "", "İkinci görüş"));
    modelsCard.append(
      criticRow,
      el(
        "p",
        "dim small",
        "Orta ve üstü riskli planlara eleştirmen modeli bakar; ek model çağrısı harcar.",
      ),
    );

    const knownProviderIds = new Map(providers.map((p) => [p.id, p.label || p.id]));
    for (const role of CONFIG_ROLES) {
      if (role.key === "critic" && !draft.execution.critic_review) continue;
      draft.models[role.key] = draft.models[role.key] || { provider: "agy", model: "" };
      const ref = draft.models[role.key];

      const roleBox = el("div", "role-row");
      roleBox.append(el("span", "field-label", role.label));

      const pair = el("div", "field-pair");
      const provSelect = el("select", "field-select");
      provSelect.setAttribute("aria-label", `${role.label} sağlayıcısı`);
      const options = new Map(knownProviderIds);
      if (ref.provider && !options.has(ref.provider)) {
        options.set(ref.provider, ref.provider);
      }
      if (!options.size) options.set("agy", "agy");
      for (const [id, label] of options.entries()) {
        provSelect.append(new Option(label, id));
      }
      provSelect.value = ref.provider || "";
      provSelect.disabled = saving;
      provSelect.addEventListener("change", () => {
        ref.provider = provSelect.value;
      });

      const modelInput = el("input", "field-input");
      modelInput.type = "text";
      modelInput.placeholder = "Model adı (boş: varsayılan)";
      modelInput.setAttribute("aria-label", `${role.label} model adı`);
      modelInput.value = ref.model || "";
      modelInput.disabled = saving;
      modelInput.addEventListener("input", () => {
        ref.model = modelInput.value.trim();
      });

      pair.append(provSelect, modelInput);
      roleBox.append(pair);
      modelsCard.append(roleBox);
    }
    form.append(modelsCard);

    // 3. DAW adapter, project_file & Vault path
    const dawCard = el("div", "card");
    dawCard.append(el("h3", "card-title", "DAW ve depo"));

    const adapterWrap = el("label", "field-col");
    adapterWrap.append(el("span", "field-label", "DAW adaptörü"));
    const adapterSel = el("select", "field-select");
    const adapterValues = new Set(ADAPTER_OPTIONS.map((o) => o.value));
    for (const opt of ADAPTER_OPTIONS) {
      adapterSel.append(new Option(opt.label, opt.value));
    }
    if (draft.daw.adapter && !adapterValues.has(draft.daw.adapter)) {
      adapterSel.append(new Option(draft.daw.adapter, draft.daw.adapter));
    }
    adapterSel.value = draft.daw.adapter || "fake";
    adapterSel.disabled = saving;
    adapterSel.addEventListener("change", () => {
      draft.daw.adapter = adapterSel.value;
    });
    adapterWrap.append(
      adapterSel,
      el("span", "dim small", "Adaptör değişikliği uygulamanın yeniden başlatılmasını gerektirir."),
    );

    const projFileWrap = el("label", "field-col");
    projFileWrap.append(el("span", "field-label", "FL proje dosyası (isteğe bağlı)"));
    const projFileInput = el("input", "field-input");
    projFileInput.type = "text";
    projFileInput.placeholder = "Örn. C:\\...\\Proje.flp";
    projFileInput.value = draft.daw.project_file ?? "";
    projFileInput.disabled = saving;
    projFileInput.addEventListener("input", () => {
      const val = projFileInput.value.trim();
      draft.daw.project_file = val ? val : null;
    });
    projFileWrap.append(
      projFileInput,
      el(
        "span",
        "dim small",
        "Boşsa FL'nin son açılanlar listesinden bulunur. Aynı adda birden çok proje varsa projeyi FL'de farklı adla kaydet.",
      ),
    );

    const vaultWrap = el("label", "field-col");
    vaultWrap.append(el("span", "field-label", "Depo yolu (ProducerVault)"));
    const vaultInput = el("input", "field-input");
    vaultInput.type = "text";
    vaultInput.placeholder = "Varsayılan klasör (boş bırakılabilir)";
    vaultInput.value = draft.vault_path ?? "";
    vaultInput.disabled = saving;
    vaultInput.addEventListener("input", () => {
      const val = vaultInput.value.trim();
      draft.vault_path = val ? val : null;
    });
    vaultWrap.append(vaultInput);

    dawCard.append(adapterWrap, projFileWrap, vaultWrap);
    form.append(dawCard);

    // 4. Privacy: allowed_asset_roots & cloud audio consent
    const privacyCard = el("div", "card");
    privacyCard.append(el("h3", "card-title", "Gizlilik ve izinli klasörler"));

    const rootsWrap = el("label", "field-col");
    rootsWrap.append(el("span", "field-label", "İzinli ses klasörleri (her satırda bir klasör)"));
    const rootsInput = el("textarea", "field-input");
    rootsInput.rows = 3;
    rootsInput.placeholder = "C:\\Users\\...\\Exports";
    rootsInput.value = (draft.privacy.allowed_asset_roots || []).join("\n");
    rootsInput.disabled = saving;
    rootsInput.addEventListener("input", () => {
      draft.privacy.allowed_asset_roots = rootsInput.value
        .split(/\r?\n/)
        .map((line) => line.trim())
        .filter(Boolean);
    });
    rootsWrap.append(
      rootsInput,
      el("span", "dim small", "Dışa aktarılan WAV dosyalarının okunmasına izin verilen klasörler."),
    );

    const cloudWrap = el("label", "checkbox-row");
    const cloudInput = el("input");
    cloudInput.type = "checkbox";
    cloudInput.checked = Boolean(draft.privacy.cloud_audio);
    cloudInput.disabled = saving;
    cloudInput.addEventListener("change", () => {
      draft.privacy.cloud_audio = cloudInput.checked;
    });
    cloudWrap.append(cloudInput, el("span", "", "Şarkıyı dinlemesini isteyince kısa kaydı yapay zekâya (Google) gönder"));

    const explain = el(
      "p",
      "dim small",
      "Bu kapalıyken ses gönderilmez, kayıt yalnız bilgisayarında ölçülür. Modele isteğin, proje özeti, yerel ölçümler ve ilgili notlar gider.",
    );
    privacyCard.append(rootsWrap, cloudWrap, explain);
    form.append(privacyCard);

    // Submit
    const saveRow = el("div", "row");
    saveRow.append(
      btn(saving ? "Kaydediliyor…" : "Ayarları kaydet", null, "btn-primary", {
        type: "submit",
        disabled: saving,
      }),
    );
    form.append(saveRow);

    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      saving = true;
      error = "";
      savedNotice = "";
      render();
      try {
        await configQueue;
        if (draftConfig !== draft) {
          throw new Error("Ayarlar bu sırada yeniden yüklendi. Değişikliğini yeniden yap.");
        }
        const updated = await api.saveConfig(draft, formTag);
        rawConfig = updated;
        resetDraft(updated);
        savedNotice = "Ayarlar kaydedildi.";
        await onConfigSaved(updated);
      } catch (err) {
        error = err.message || "Ayarlar kaydedilemedi.";
      } finally {
        saving = false;
        render();
      }
    });

    section.append(form);

    // Sample library & Plugins sections
    section.append(renderSampleLibraryCard());
    section.append(renderPluginsCard());

    // Backup card
    const backupCard = el("div", "card");
    backupCard.append(el("h3", "card-title", "Yedek"));
    backupCard.append(
      el("p", "dim small", "Kayıtları, ayarları ve notları tek dosyaya yedekler. Ses kayıtları ve .flp kopyaları girmez."),
    );
    const backupRow = el("div", "row");
    backupRow.append(
      btn(backupBusy ? "Yedekleniyor…" : "Yedek al", handleBackup, "btn-secondary", {
        disabled: backupBusy || saving,
      }),
    );
    backupCard.append(backupRow);
    if (backupError) {
      const errEl = el("p", "inline-error selectable-msg", backupError);
      errEl.setAttribute("role", "alert");
      backupCard.append(errEl);
    }
    if (backupPath) {
      const okEl = el("div", "inline-good selectable-msg");
      okEl.setAttribute("role", "status");
      okEl.append(el("span", "", "Yedek oluşturuldu: "), el("code", "", backupPath));
      backupCard.append(okEl);
    }
    section.append(backupCard);

    // Optional usage summary
    if (usage.length) {
      const usageCard = el("div", "card");
      usageCard.append(el("h3", "card-title", "Kullanım özeti"));
      const ul = el("ul", "usage-list");
      for (const u of usage) {
        const li = el("li", "usage-item small");
        const modelTag = u.model ? `${u.provider} / ${u.model}` : u.provider;
        const tok =
          u.input_tokens != null || u.output_tokens != null
            ? ` · ${u.input_tokens ?? 0} girdi / ${u.output_tokens ?? 0} çıktı`
            : "";
        li.textContent = `${modelTag}: ${u.calls} çağrı${tok} · ${formatNumber(u.seconds, 1)} sn`;
        ul.append(li);
      }
      usageCard.append(ul);
      section.append(usageCard);
    }

    // Version & updates section (directly above delete-project block)
    section.append(renderVersionCard(draft, health));

    // Delete active project records (two-step confirm)
    if (project) {
      const delCard = el("div", "card");
      delCard.append(el("h3", "card-title", "Proje kayıtları"));
      const previewMatches = deletePreview && deletePreview.projectId === project.id;

      if (!previewMatches) {
        const row = el("div", "row");
        row.append(
          btn(
            deleteBusy ? "Hesaplanıyor…" : "Bu projenin kayıtlarını sil",
            () => handleDeletePreview(project),
            "btn-secondary",
            { disabled: deleteBusy || saving },
          ),
        );
        delCard.append(row);
      } else {
        const summary = [
          `${deletePreview.revisions ?? 0} revizyon`,
          `${deletePreview.runs ?? 0} çalıştırma`,
          `${deletePreview.files ?? 0} dosya (${formatBytes(deletePreview.bytes ?? 0)})`,
          `${deletePreview.feedback ?? 0} geri bildirim`,
        ];
        if (deletePreview.preferences_affected) {
          summary.push(`${deletePreview.preferences_affected} tercih etkilenir`);
        }
        const box = el("div", "confirm-box");
        box.setAttribute("role", "region");
        box.setAttribute("aria-label", "Proje kayıtlarını silme onayı");
        box.append(
          el("p", "small", `Silinecekler: ${summary.join(" · ")}.`),
          el("p", "small", "FL Studio proje dosyan silinmez."),
        );
        const btnRow = el("div", "row");
        btnRow.append(
          btn(
            deleteBusy ? "Siliniyor…" : "Kalıcı olarak sil",
            () => handleDeleteConfirm(project),
            "btn-primary",
            { disabled: deleteBusy },
          ),
          btn(
            "Vazgeç",
            () => {
              deletePreview = null;
              deleteError = "";
              render();
            },
            "btn-secondary",
            { disabled: deleteBusy },
          ),
        );
        box.append(btnRow);
        delCard.append(box);
      }

      if (deleteError) {
        const errEl = el("p", "inline-error", deleteError);
        errEl.setAttribute("role", "alert");
        delCard.append(errEl);
      }

      section.append(delCard);
    }

    // Credits section (very last item in Settings)
    section.append(renderCreditsSection());
  }

  function renderSampleLibraryCard() {
    const card = el("div", "card");
    card.append(el("h3", "card-title", "Ses kütüphanesi"));

    const info = libraryInfo;
    const activeRoot = info?.sample_root || "Belirlenmedi";
    const activeLine = el("p", "small lib-path");
    activeLine.append(
      el("span", "dim", "Etkin klasör: "),
      el("code", "selectable-msg", activeRoot),
    );
    card.append(activeLine);

    const rootForm = el("form", "lib-form");
    rootForm.addEventListener("submit", handleSaveSampleRoot);

    const pathWrap = el("label", "field-col");
    pathWrap.append(el("span", "field-label", "Klasör tam yolu (boş: varsayılan FL Data klasörü)"));
    const pathIn = el("input", "field-input");
    pathIn.type = "text";
    pathIn.placeholder = info?.default_root || "Varsayılan FL Data klasörü";
    pathIn.value = sampleRootInput;
    pathIn.disabled = librarySaving || libraryScanBusy;
    pathIn.addEventListener("input", () => {
      sampleRootInput = pathIn.value;
    });
    pathWrap.append(pathIn);
    if (info?.default_root) {
      const defNote = el("span", "dim small selectable-msg");
      defNote.append(
        document.createTextNode("Varsayılan FL Data klasörü: "),
        el("code", "", info.default_root),
      );
      pathWrap.append(defNote);
    }

    const actions = el("div", "row");
    actions.append(
      btn(librarySaving ? "Kaydediliyor…" : "Kaydet", null, "btn-primary", {
        type: "submit",
        disabled: librarySaving || libraryScanBusy,
      }),
      btn(
        info?.scanning || libraryScanBusy ? "Taranıyor…" : "Yeniden tara",
        handleScanLibrary,
        "btn-secondary",
        { disabled: librarySaving || libraryScanBusy || Boolean(info?.scanning) },
      ),
    );
    const projectsWrap = el("label", "field-col");
    const projectsIn = el("input", "field-input");
    projectsIn.type = "text";
    projectsIn.placeholder = "FLP klasörünün tam yolu (boşsa kapalı)";
    projectsIn.value = projectsRootInput;
    projectsIn.disabled = librarySaving || libraryScanBusy;
    projectsIn.addEventListener("input", () => {
      projectsRootInput = projectsIn.value;
    });
    projectsWrap.append(
      el("span", "field-label", "Projeler konumu"),
      projectsIn,
      el("span", "dim small", info?.projects?.message || "Tarama kapalı."),
    );
    rootForm.append(pathWrap, projectsWrap, actions);
    card.append(rootForm);

    if (libraryNotice) {
      const ok = el("p", "inline-good", libraryNotice);
      ok.setAttribute("role", "status");
      card.append(ok);
    }
    if (libraryError) {
      const err = el("p", "inline-error", libraryError);
      err.setAttribute("role", "alert");
      card.append(err);
    }

    if (info) {
      if (info.scanning) {
        const scanningEl = el("p", "dim small", "Klasör taranıyor…");
        scanningEl.setAttribute("role", "status");
        card.append(scanningEl);
      }
      if (info.exists === false) {
        const warnEl = el("p", "inline-error", "Etkin ses klasörü bulunamadı; yolu kontrol edin.");
        warnEl.setAttribute("role", "alert");
        card.append(warnEl);
      }
      if (info.truncated) {
        card.append(
          el("p", "run-notice warn", "Çok fazla dosya bulunduğu için tarama üst sınırda durduruldu."),
        );
      }

      const countText =
        typeof info.count === "number" ? `${info.count} ses dosyası bulundu.` : "";
      if (countText) {
        card.append(el("p", "small lib-count", countText));
      }

      const typeEntries = Object.entries(info.types || {})
        .filter(([, n]) => n > 0)
        .sort((a, b) => b[1] - a[1]);
      if (typeEntries.length) {
        const pills = el("div", "metrics-row");
        const labels = info.type_labels || {};
        for (const [key, cnt] of typeEntries) {
          pills.append(el("span", "metric-pill", `${labels[key] || key}: ${cnt}`));
        }
        card.append(pills);
      }
    }

    return card;
  }

  function fillPluginList(listSlot, sortedPlugins, roleLabels) {
    listSlot.replaceChildren();
    const q = pluginQuery.trim().toLocaleLowerCase("tr");
    const filtered = q
      ? sortedPlugins.filter((p) => {
          const roleText = (roleLabels[p.role] || p.role || "").toLocaleLowerCase("tr");
          const kindText = p.kind === "generator" ? "enstrüman generator" : "efekt effect";
          const hay = `${p.name} ${p.vendor || ""} ${roleText} ${kindText}`.toLocaleLowerCase("tr");
          return hay.includes(q);
        })
      : sortedPlugins;

    if (!filtered.length) {
      listSlot.append(
        el(
          "p",
          "dim small",
          q ? "Aramayla eşleşen plugin yok." : "Kayıtlı plugin bulunamadı.",
        ),
      );
      return;
    }

    const ul = el("div", "plugin-list");
    for (const p of filtered) {
      const isUnknown = p.source === "unknown";
      const row = el("div", isUnknown ? "plugin-item plugin-unknown" : "plugin-item");

      const top = el("div", "plugin-head");
      const nameWrap = el("div", "plugin-title-wrap");
      nameWrap.append(el("span", "plugin-name", p.name));
      const tags = el("div", "plugin-tags");
      tags.append(
        el("span", "badge", p.kind === "generator" ? "Enstrüman" : "Efekt"),
      );
      if (p.external) tags.append(el("span", "badge badge-accent", "Harici"));
      if (isUnknown) tags.append(el("span", "badge pref-candidate", "İşlev bilinmiyor"));
      else if (p.source === "user") tags.append(el("span", "badge", "Elle seçildi"));
      top.append(nameWrap, tags);
      row.append(top);

      const currentRoleLabel = roleLabels[p.role] || p.role || "Bilinmiyor";
      const metaParts = [currentRoleLabel];
      if (p.vendor) metaParts.push(p.vendor);
      row.append(el("span", "dim small", metaParts.join(" · ")));

      const sel = el("select", "field-select plugin-role-select");
      sel.setAttribute("aria-label", `${p.name} işlevi`);
      sel.disabled = pluginBusyName === p.name || librarySaving;

      const autoLabel =
        p.source === "user" ? "Otomatik (düzeltmeyi kaldır)" : `Otomatik: ${currentRoleLabel}`;
      sel.append(new Option(autoLabel, "__auto__"));

      const validRoles = rolesForPluginKind(p.kind, roleLabels);
      const seenKeys = new Set();
      for (const [roleKey, roleName] of validRoles) {
        seenKeys.add(roleKey);
        sel.append(new Option(roleName, roleKey));
      }
      if (p.role && !seenKeys.has(p.role)) {
        sel.append(new Option(currentRoleLabel, p.role));
      }

      sel.value = p.source === "user" ? p.role : "__auto__";
      sel.addEventListener("change", () => {
        handlePluginRoleChange(p, sel.value);
      });
      row.append(sel);
      ul.append(row);
    }
    listSlot.append(ul);
  }

  function renderPluginsCard() {
    const card = el("div", "card");
    const roleLabels = libraryInfo?.role_labels || {};
    const sorted = sortPluginsList(libraryPlugins);
    const externalCount =
      typeof libraryInfo?.external_plugins === "number"
        ? libraryInfo.external_plugins
        : sorted.filter((p) => p.external).length;

    const head = el("div", "card-head");
    head.append(
      el("h3", "card-title", "Pluginler"),
      el("span", "dim small", `${sorted.length} toplam · ${externalCount} harici`),
    );
    card.append(head);

    if (externalCount === 0) {
      card.append(
        el(
          "p",
          "dim small lib-count",
          "Harici plugin bulunamadı. Yeni veya harici pluginlerin görünmesi için FL Studio içinde Plugin Manager ile tarama yapın.",
        ),
      );
    }

    if (pluginError) {
      const err = el("p", "inline-error", pluginError);
      err.setAttribute("role", "alert");
      card.append(err);
    }

    const searchInput = el("input", "field-input");
    searchInput.type = "search";
    searchInput.placeholder = "Plugin ara (ad, üretici, işlev)…";
    searchInput.setAttribute("aria-label", "Plugin listesinde ara");
    searchInput.value = pluginQuery;

    const listSlot = el("div", "plugin-list-slot");
    searchInput.addEventListener("input", () => {
      pluginQuery = searchInput.value;
      fillPluginList(listSlot, sorted, roleLabels);
    });

    if (sorted.length > 0) {
      card.append(searchInput);
    }
    fillPluginList(listSlot, sorted, roleLabels);
    card.append(listSlot);
    return card;
  }

  function renderVersionCard(draft, health) {
    const card = el("div", "card");
    card.id = "settingsVersionCard";
    card.append(el("h3", "card-title", "Sürüm"));

    const currentVer = updateInfo?.current || health?.version || "";
    const metaParts = [];
    if (currentVer) metaParts.push(`Mevcut sürüm: ${formatVersionTag(currentVer)}`);
    metaParts.push(
      updateInfo?.checked_at
        ? `Son denetim: ${formatTime(updateInfo.checked_at)}`
        : "Son denetim: henüz yapılmadı",
    );
    card.append(el("p", "dim small version-meta", metaParts.join(" · ")));

    const actionRow = el("div", "row");
    actionRow.append(
      btn(
        updateCheckBusy ? "Denetleniyor…" : "Güncellemeleri denetle",
        handleCheckUpdate,
        "btn-secondary",
        { disabled: updateCheckBusy || updateInstallBusy },
      ),
    );
    card.append(actionRow);

    const unsupported = (updateInfo?.unsupported || "").trim();
    if (updateInfo?.available && updateInfo?.latest) {
      const availRow = el("div", "row version-avail");
      availRow.append(
        el("strong", "small", `Yeni sürüm: ${formatVersionTag(updateInfo.latest)}`),
      );
      if (!unsupported && !updateInstallConfirm) {
        availRow.append(
          btn(
            "Güncelle",
            () => {
              updateInstallConfirm = true;
              updateError = "";
              render();
            },
            "btn-primary",
            { disabled: updateInstallBusy || updateCheckBusy },
          ),
        );
      }
      card.append(availRow);
    }

    if (unsupported) {
      card.append(el("p", "dim small version-meta", unsupported));
    }

    if (updateInstallConfirm && !unsupported) {
      const confirmBox = el("div", "confirm-box");
      confirmBox.setAttribute("role", "region");
      confirmBox.setAttribute("aria-label", "Güncelleme onayı");
      confirmBox.append(
        el(
          "p",
          "small",
          "Kayıtların, ayarların ve notların yedeklenir ve değişmez. Programda yaptığın yerel değişiklikler yeni sürümle birleştirilir; çakışma olursa güncelleme yapılmaz. Auralith kapanıp yeni sekmede açılır.",
        ),
      );
      const confirmRow = el("div", "row");
      confirmRow.append(
        btn(
          updateInstallBusy ? "Güncelleniyor…" : "Güncellemeyi başlat",
          handleInstallUpdate,
          "btn-primary",
          { disabled: updateInstallBusy },
        ),
        btn(
          "Vazgeç",
          () => {
            updateInstallConfirm = false;
            render();
          },
          "btn-secondary",
          { disabled: updateInstallBusy },
        ),
      );
      confirmBox.append(confirmRow);
      card.append(confirmBox);
    }

    if (updateInfo?.result) {
      const res = updateInfo.result;
      const resEl = el("div", res.ok === false ? "inline-error" : "inline-good");
      resEl.setAttribute("role", res.ok === false ? "alert" : "status");
      const timeStr = res.at ? ` (${formatTime(res.at)})` : "";
      resEl.textContent = `${res.message || ""}${timeStr}`;
      card.append(resEl);
    }

    if (updateError) {
      const errEl = el("p", "inline-error", updateError);
      errEl.setAttribute("role", "alert");
      card.append(errEl);
    }

    const checkRow = el("label", "checkbox-row");
    const checkInput = el("input");
    checkInput.type = "checkbox";
    checkInput.checked = draft.updates.check !== false;
    checkInput.disabled = saving || updateToggleBusy || updateInstallBusy;
    checkInput.addEventListener("change", () => {
      saveUpdateToggle("check", checkInput.checked);
    });
    checkRow.append(
      checkInput,
      el("span", "small", "Günde bir kez GitHub'dan yeni sürüm var mı diye sor"),
    );

    const autoRow = el("label", "checkbox-row");
    const autoInput = el("input");
    autoInput.type = "checkbox";
    autoInput.checked = Boolean(draft.updates.auto_install);
    autoInput.disabled = saving || updateToggleBusy || updateInstallBusy;
    autoInput.addEventListener("change", () => {
      saveUpdateToggle("auto_install", autoInput.checked);
    });
    autoRow.append(
      autoInput,
      el("span", "small", "Yeni sürümü açılışta kendiliğinden kur"),
    );

    card.append(checkRow, autoRow);
    return card;
  }

  function externalLink(text, url) {
    const a = el("a", "credit-link", text);
    a.href = url;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    return a;
  }

  function renderCreditsSection() {
    const box = el("div", "credits-section");
    box.append(el("h3", "credits-title", "Emeği geçenler"));

    const opening = el("p", "credits-note");
    opening.append(
      document.createTextNode(CREDITS.opening.before),
      externalLink(CREDITS.opening.linkText, CREDITS.opening.linkUrl),
      document.createTextNode(CREDITS.opening.after),
    );
    box.append(opening);

    for (const group of CREDITS.groups) {
      const gEl = el("div", "credits-group");
      gEl.append(el("h4", "credits-group-title", group.title));
      const ul = el("ul", "credits-list");
      for (const item of group.items) {
        const li = el("li", "credit-item");
        const head = el("span", "credit-head");
        if (item.url) {
          head.append(externalLink(item.name, item.url));
        } else {
          head.append(el("span", "credit-name", item.name));
        }
        if (item.author) {
          head.append(el("span", "dim", ` · ${item.author}`));
        }
        if (item.license) {
          head.append(el("span", "credit-license", ` (${item.license})`));
        }
        li.append(head);
        if (item.role) {
          li.append(el("span", "credit-role", ` — ${item.role}`));
        }
        ul.append(li);
      }
      gEl.append(ul);
      box.append(gEl);
    }

    box.append(el("p", "credits-note", CREDITS.closing));
    return box;
  }

  return {
    open: loadData,
    close: () => {
      sheetOpen = false;
      stopLibraryPoll();
    },
    refresh: loadData,
    setConfig: (cfg) => {
      rawConfig = cfg;
      resetDraft(cfg);
      sampleRootInput = cfg?.library?.sample_root ?? "";
      projectsRootInput = cfg?.library?.projects_root ?? "";
    },
    setUpdateInfo: (info) => {
      updateInfo = info;
    },
  };
}
