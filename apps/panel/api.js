export const PROTOCOL_VERSION = 1;

export class ApiError extends Error {
  constructor(message, { status = 0, code = "unknown", network = false } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.network = network;
  }
}

export function readTokenFromHash(hash = location.hash) {
  const raw = typeof hash === "string" ? hash.replace(/^#/, "") : "";
  return new URLSearchParams(raw).get("t") || "";
}

let authToken = "";

export function setAuthToken(token) {
  authToken = token || "";
}

export function getAuthToken() {
  return authToken;
}

function defaultStatusMessage(status) {
  switch (status) {
    case 401:
      return "Oturum anahtarı eksik veya geçersiz. Paneli yardımcı uygulamadan yeniden açın.";
    case 403:
      return "Bu işlem için izin verilmedi.";
    case 404:
      return "İstenen kayıt bulunamadı.";
    case 409:
      return "Proje durumu değişti; işlem çakışması oluştu.";
    case 422:
      return "Gönderilen veriler geçersiz.";
    case 503:
      return "Yardımcı servis veya DAW köprüsü şu anda kullanılamıyor.";
    default:
      return `İstek başarısız oldu (HTTP ${status}).`;
  }
}

async function parseErrorBody(response) {
  const text = await response.text().catch(() => "");
  if (!text) return { code: "http_error", message: defaultStatusMessage(response.status) };
  try {
    const data = JSON.parse(text);
    if (data && typeof data === "object") {
      if (data.error && typeof data.error === "object") {
        return {
          code: data.error.code || "http_error",
          message: data.error.message || defaultStatusMessage(response.status),
        };
      }
      if (typeof data.error === "string") {
        return { code: "http_error", message: data.error };
      }
      if (typeof data.detail === "string") {
        return { code: "http_error", message: data.detail };
      }
    }
  } catch {
    // Non-JSON error body
  }
  return { code: "http_error", message: defaultStatusMessage(response.status) };
}

// Config object -> version (ETag) it was read at
const configTags = new WeakMap();
export const configTag = (config) => configTags.get(config) || "";

export async function request(path, { method = "GET", body, auth = true, signal, ifMatch } = {}) {
  const headers = { Accept: "application/json" };
  if (ifMatch) headers["If-Match"] = ifMatch;
  if (auth && authToken) {
    headers["X-Wavedotz-Token"] = authToken;
  }
  const init = { method, headers, signal };
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(path, init);
  } catch (err) {
    if (err && err.name === "AbortError") throw err;
    throw new ApiError("Yardımcı servise ulaşılamıyor. Servisin çalıştığından emin olun.", {
      status: 0,
      code: "network_error",
      network: true,
    });
  }
  if (!response.ok) {
    const { code, message } = await parseErrorBody(response);
    throw new ApiError(message, { status: response.status, code });
  }
  if (response.status === 204) return null;
  const text = await response.text();
  if (!text) return null;
  const data = JSON.parse(text);
  const tag = path === "/v1/config" ? response.headers.get("ETag") : "";
  if (tag) configTags.set(data, tag);
  return data;
}

export async function fetchBlob(path, { signal } = {}) {
  const headers = {};
  if (authToken) headers["X-Wavedotz-Token"] = authToken;
  let response;
  try {
    response = await fetch(path, { method: "GET", headers, signal });
  } catch (err) {
    if (err && err.name === "AbortError") throw err;
    throw new ApiError("Ses dosyası indirilemedi. Servis bağlantısını kontrol edin.", {
      status: 0,
      code: "network_error",
      network: true,
    });
  }
  if (!response.ok) {
    const { code, message } = await parseErrorBody(response);
    throw new ApiError(message, { status: response.status, code });
  }
  return response.blob();
}

export const api = {
  health: () => request("/v1/health", { auth: false }),
  status: () => request("/v1/status"),
  capabilities: () => request("/v1/capabilities"),
  syncProject: () => request("/v1/projects/sync", { method: "POST", body: {} }),
  listProjects: () => request("/v1/projects"),
  getSnapshot: (projectId) => request(`/v1/projects/${encodeURIComponent(projectId)}/snapshot`),
  listRevisions: (projectId) => request(`/v1/projects/${encodeURIComponent(projectId)}/revisions`),
  createRun: (payload) => request("/v1/runs", { method: "POST", body: payload }),
  listRuns: (projectId) => {
    const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
    return request(`/v1/runs${qs}`);
  },
  getRun: (runId) => request(`/v1/runs/${encodeURIComponent(runId)}`),
  approveRun: (runId, payload) =>
    request(`/v1/runs/${encodeURIComponent(runId)}/approve`, { method: "POST", body: payload }),
  cancelRun: (runId) =>
    request(`/v1/runs/${encodeURIComponent(runId)}/cancel`, { method: "POST", body: {} }),
  restoreRevision: (revisionId) =>
    request(`/v1/revisions/${encodeURIComponent(revisionId)}/restore`, {
      method: "POST",
      body: { confirm: true },
    }),
  renderRevision: (revisionId) =>
    request(`/v1/revisions/${encodeURIComponent(revisionId)}/render`, {
      method: "POST",
      body: {},
    }),
  attachRevisionAudio: (revisionId, path) =>
    request(`/v1/revisions/${encodeURIComponent(revisionId)}/audio`, {
      method: "POST",
      body: { path },
    }),
  listMasteringProfiles: () => request("/v1/mastering/profiles"),
  masterArtifact: (artifactId, profile) =>
    request(`/v1/artifacts/${encodeURIComponent(artifactId)}/master`, {
      method: "POST",
      body: profile,
    }),
  createBackup: () => request("/v1/backup", { method: "POST", body: {} }),
  importScan: (roots) => request("/v1/import/scan", { method: "POST", body: { roots } }),
  importCard: (payload) => request("/v1/import/card", { method: "POST", body: payload }),
  deleteProject: (projectId, confirm) =>
    request(`/v1/projects/${encodeURIComponent(projectId)}/delete`, {
      method: "POST",
      body: { confirm: Boolean(confirm) },
    }),
  listArtifacts: (projectId) => {
    const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
    return request(`/v1/artifacts${qs}`);
  },
  artifactAudioBlob: (artifactId, signal) =>
    fetchBlob(`/v1/artifacts/${encodeURIComponent(artifactId)}/audio`, { signal }),
  computeAb: (aArtifactId, bArtifactId) =>
    request("/v1/ab", {
      method: "POST",
      body: { a_artifact_id: aArtifactId, b_artifact_id: bArtifactId },
    }),
  submitFeedback: (payload) => request("/v1/feedback", { method: "POST", body: payload }),
  searchMemory: (q, genre = "") => {
    const params = new URLSearchParams();
    if (q) params.set("q", q);
    if (genre) params.set("genre", genre);
    return request(`/v1/memory/search?${params.toString()}`);
  },
  listPreferences: () => request("/v1/memory/preferences"),
  reviewPreference: (prefId, decision) =>
    request(`/v1/memory/preferences/${encodeURIComponent(prefId)}/review`, {
      method: "POST",
      body: { decision },
    }),
  getConfig: () => request("/v1/config"),
  saveConfig: async (config, ifMatch) => {
    if (!ifMatch) throw new ApiError("Ayar sürümü bilinmiyor. Yenile ve yeniden dene.", { code: "config_changed" });
    return request("/v1/config", { method: "PUT", body: config, ifMatch });
  },
  getUpdateStatus: () => request("/v1/update"),
  checkUpdate: () => request("/v1/update/check", { method: "POST", body: {} }),
  installUpdate: () =>
    request("/v1/update/install", { method: "POST", body: { confirm: true } }),
  getLibrary: () => request("/v1/library"),
  scanLibrary: () => request("/v1/library/scan", { method: "POST", body: {} }),
  listLibrarySamples: (q = "", type = "", limit = 50) => {
    const params = new URLSearchParams();
    if (q) params.set("q", q);
    if (type) params.set("type", type);
    if (limit) params.set("limit", String(limit));
    return request(`/v1/library/samples?${params.toString()}`);
  },
  librarySampleAudioBlob: (sampleId, signal) =>
    fetchBlob(`/v1/library/samples/${encodeURIComponent(sampleId)}/audio`, { signal }),
  listLibraryPlugins: () => request("/v1/library/plugins"),
  openRunKit: (runId) =>
    request(`/v1/runs/${encodeURIComponent(runId)}/kit`, { method: "POST", body: {} }),
  loginProvider: (providerId) =>
    request(`/v1/providers/${encodeURIComponent(providerId)}/login`, {
      method: "POST",
      body: {},
    }),
  getUsage: () => request("/v1/usage"),
};
