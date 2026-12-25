import { createViewer } from "./viewer.js";

const $ = (id) => document.getElementById(id);
const sidebar = $("sidebar");
const statusDot = $("statusDot");
const statusText = $("statusText");
const viewportHud = $("viewportHud");
const viewTools = $("viewTools");
const tourBtn = $("tourBtn");
const frustaCheckbox = $("frustaCheckbox");
const fileInput = $("fileInput");

const viewer = createViewer($("canvas"));

const STAGES = ["frames", "poses", "train", "export"];
const STAGE_LABEL = { frames: "Frames", poses: "Poses", train: "Train", export: "Export" };

let jobId = null;
let es = null;
let selectedFile = null;
let objectUrl = null; // blob URL for selectedFile; revoked when it is replaced or cleared
let inputUrl = null; // the server's copy of the upload, for tabs that did not do the upload
let currentPanel = null; // 'idle' | 'running' | 'done' | 'error'
let els = {}; // cached refs into the currently-mounted panel
let seenFrames = new Set();
let lastSparseUrl = null;
let lastCheckpointUrl = null;
let checkpointCount = 0;
let lastCamerasCount = 0;

function showFrusta(on) {
  frustaCheckbox.checked = on;
  viewer.setFrustaVisible(on);
}

frustaCheckbox.addEventListener("change", () => showFrusta(frustaCheckbox.checked));
tourBtn.addEventListener("click", () => {
  if (viewer.tour.touring) return viewer.tour.stop();
  showFrusta(false); // the tour flies straight through them
  viewer.tour.start();
  tourBtn.blur(); // so WASD goes to the viewer, not the button
});
viewer.tour.onChange((on) => { tourBtn.textContent = on ? "\u25a0 stop" : "\u25b6 tour"; });

function humanSize(bytes) {
  if (bytes == null) return "";
  const units = ["B", "KB", "MB", "GB"];
  let n = bytes, u = 0;
  while (n >= 1024 && u < units.length - 1) { n /= 1024; u++; }
  return `${n.toFixed(u === 0 ? 0 : 1)} ${units[u]}`;
}

function escapeHTML(text) {
  const el = document.createElement("span");
  el.textContent = text;
  return el.innerHTML;
}

// Prefer the local blob: the tab that uploaded already holds the bytes, so there
// is no reason to pull them back off the server. A reload or a second tab has
// only the job id, and falls back to the copy the job wrote to disk.
function videoSrc() {
  return objectUrl || inputUrl;
}

function videoPlayerHTML(src, meta) {
  return `
    <div class="video-preview">
      <video src="${src}" muted loop autoplay playsinline></video>
    </div>
    <div class="video-meta">${meta}</div>
  `;
}

function setStatusPill(stage) {
  statusText.textContent = (stage || "idle").toUpperCase();
  statusDot.className = "dot" + (
    stage === "done" ? " good" :
    stage === "error" || stage === "cancelled" ? " bad" :
    STAGES.includes(stage) ? " active" : ""
  );
}

// ---------------------------------------------------------------- mounting --
function mount(panel) {
  currentPanel = panel;
  if (panel === "idle") mountIdle();
  else if (panel === "running") mountRunning();
  else if (panel === "done") mountDone();
  else if (panel === "error") mountError();
}

function mountIdle() {
  sidebar.innerHTML = `
    <div class="eyebrow">new reconstruction</div>
    <div class="setup-warning" id="setupWarning" hidden></div>
    <div class="dropzone" id="dropzone" tabindex="0">
      <div class="glyph">⌁</div>
      <div class="hint">Drop a video, or click to browse</div>
      <div class="sub">MP4 · MOV · WEBM</div>
    </div>
    <div id="videoPreviewSlot"></div>
    <div class="field">
      <label>Preset</label>
      <select id="presetSelect">
        <option value="fast">Fast — ~1.5 min</option>
        <option value="preview">Preview — ~8 min</option>
        <option value="high" selected>High — ~14 min</option>
        <option value="max">Max — ~1 h</option>
      </select>
    </div>
    <div class="field">
      <label>Pose backend</label>
      <select id="poseSelect">
        <option value="colmap" selected>COLMAP — best quality</option>
        <option value="da3">Depth Anything 3 — fast, experimental</option>
      </select>
    </div>
    <button class="btn btn-primary" id="startBtn" disabled>Start reconstruction</button>
    <div class="inline-msg" id="startMsg"></div>
    <div class="scenes" id="scenes" hidden></div>
  `;
  els = {
    dropzone: $("dropzone"),
    previewSlot: $("videoPreviewSlot"),
    presetSelect: $("presetSelect"),
    poseSelect: $("poseSelect"),
    startBtn: $("startBtn"),
    startMsg: $("startMsg"),
  };
  els.dropzone.addEventListener("click", () => fileInput.click());
  els.dropzone.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") fileInput.click(); });
  els.dropzone.addEventListener("dragover", (e) => { e.preventDefault(); els.dropzone.classList.add("drag"); });
  els.dropzone.addEventListener("dragleave", () => els.dropzone.classList.remove("drag"));
  els.dropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    els.dropzone.classList.remove("drag");
    if (e.dataTransfer.files[0]) handleFile(e.dataTransfer.files[0]);
  });
  fileInput.onchange = () => { if (fileInput.files[0]) handleFile(fileInput.files[0]); };
  els.startBtn.addEventListener("click", startJob);
  if (selectedFile) renderVideoPreview();
  checkSetup();
  listScenes();
}

const ago = (seconds) => {
  const days = Math.floor((Date.now() / 1000 - seconds) / 86400);
  if (days < 1) return "today";
  if (days < 7) return days === 1 ? "yesterday" : `${days} days ago`;
  return new Date(seconds * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
};

async function listScenes() {
  const slot = $("scenes");
  let scenes;
  try {
    scenes = await (await fetch("/api/jobs")).json();
  } catch { return; }
  if (!slot.isConnected) return;
  slot.hidden = !scenes.length;
  slot.innerHTML = `<div class="eyebrow">your scenes</div>`;
  for (const scene of scenes) {
    const failed = scene.stage !== "done";
    const row = document.createElement("div");
    row.className = "scene";
    row.innerHTML = `
      <button class="scene-open">
        ${scene.thumb_url ? `<img src="${scene.thumb_url}" alt="" loading="lazy" />` : `<span class="scene-blank"></span>`}
        <span>
          <span class="name">${escapeHTML(scene.name)}</span>
          <span class="size">${[ago(scene.created), scene.preset, failed && (scene.stage === "error" ? "failed" : scene.stage)].filter(Boolean).join(" · ")}</span>
        </span>
      </button>
      <button class="scene-delete" aria-label="Delete ${escapeHTML(scene.name)}">delete</button>`;
    row.querySelector("img")?.addEventListener("error", (e) => { e.target.style.visibility = "hidden"; });
    row.querySelector(".scene-open").addEventListener("click", () => openScene(scene.job_id));
    // Deleting takes the source video with it, so ask once, in place.
    const del = row.querySelector(".scene-delete");
    del.addEventListener("click", async () => {
      if (!del.classList.contains("sure")) {
        del.classList.add("sure");
        del.textContent = "delete files?";
        setTimeout(() => { del.classList.remove("sure"); del.textContent = "delete"; }, 4000);
        return;
      }
      const res = await fetch(`/api/jobs/${scene.job_id}`, { method: "DELETE" }).catch(() => null);
      if (res?.ok) listScenes();
    });
    slot.appendChild(row);
  }
}

function openScene(id) {
  resetToIdle();
  jobId = id;
  sessionStorage.setItem("vts_job", id);
  mount("running");
  connectEvents(id);
}

// Say what is broken before the upload, not after it.
async function checkSetup() {
  const slot = $("setupWarning");
  try {
    const { ok, checks } = await (await fetch("/api/health")).json();
    if (ok || !slot.isConnected) return;
    slot.innerHTML = "<strong>Setup needs attention</strong>" + checks
      .filter((c) => c.required && !c.ok)
      .map((c) => `<div>${escapeHTML(c.name)}: run <code>${escapeHTML(c.fix)}</code></div>`)
      .join("");
    slot.hidden = false;
  } catch { /* the job itself will report what is wrong */ }
}

function handleFile(file) {
  if (!file.type.startsWith("video/")) {
    els.startMsg.textContent = "That doesn't look like a video file.";
    return;
  }
  els.startMsg.textContent = "";
  if (objectUrl) URL.revokeObjectURL(objectUrl);
  selectedFile = file;
  objectUrl = URL.createObjectURL(file);
  renderVideoPreview();
}

function renderVideoPreview() {
  els.previewSlot.innerHTML = videoPlayerHTML(
    videoSrc(),
    `<span>${escapeHTML(selectedFile.name)} · ${humanSize(selectedFile.size)}</span><button id="clearBtn">remove</button>`,
  );
  $("clearBtn").addEventListener("click", () => {
    if (objectUrl) { URL.revokeObjectURL(objectUrl); objectUrl = null; }
    selectedFile = null;
    els.previewSlot.innerHTML = "";
    els.startBtn.disabled = true;
  });
  els.startBtn.disabled = false;
}

function mountRunning() {
  sidebar.innerHTML = `
    <div class="eyebrow">reconstruction in progress</div>
    <div id="sourceSlot"></div>
    <div class="stage-tracker" id="stageTracker">
      ${STAGES.map((s) => `
        <div class="stage-row" data-stage="${s}">
          <span class="dot"></span>
          <span class="label">${STAGE_LABEL[s]}</span>
          <span class="detail" data-detail="${s}"></span>
        </div>`).join("")}
    </div>
    <div class="progress-track"><div class="progress-fill" id="progressFill"></div></div>
    <div class="status-msg" id="statusMsg">—</div>
    <div id="filmstripSlot"></div>
    <hr class="hr" />
    <button class="btn btn-danger" id="cancelBtn">Cancel job</button>
  `;
  els = {
    sourceSlot: $("sourceSlot"),
    tracker: $("stageTracker"),
    progressFill: $("progressFill"),
    statusMsg: $("statusMsg"),
    filmstripSlot: $("filmstripSlot"),
    cancelBtn: $("cancelBtn"),
  };
  els.cancelBtn.addEventListener("click", () => {
    els.cancelBtn.disabled = true;
    els.cancelBtn.textContent = "Cancelling…";
    fetch(`/api/jobs/${jobId}/cancel`, { method: "POST" }).catch(() => {});
  });
  viewTools.hidden = false;
}

function mountDone() {
  sidebar.innerHTML = `
    <div class="eyebrow">reconstruction complete</div>
    <h2 class="panel-title" id="sceneName">Scene ready</h2>
    <div id="shareVideo"></div>
    <div class="artifact-list" id="artifactList"></div>
    <hr class="hr" />
    <button class="btn" id="newVideoBtn">New video</button>
  `;
  els = { artifactList: $("artifactList"), sceneName: $("sceneName"), shareVideo: $("shareVideo") };
  viewTools.hidden = false;
  $("newVideoBtn").addEventListener("click", resetToIdle);
}

function mountError() {
  sidebar.innerHTML = `
    <div class="eyebrow" id="errorEyebrow">error</div>
    <h2 class="panel-title" id="errorTitle">Something went wrong</h2>
    <div class="center-note" id="errorMsg"></div>
    <button class="btn" id="resetBtn">Reset</button>
  `;
  els = { title: $("errorTitle"), msg: $("errorMsg"), eyebrow: $("errorEyebrow") };
  $("resetBtn").addEventListener("click", resetToIdle);
}

// ------------------------------------------------------------- updating ----
// The footage stays on screen for the whole run, so the splat resolving in the
// viewport can be read against what it was reconstructed from. Mounted once and
// then left alone — rebuilding it on every state event would restart playback
// twice a second.
function renderSource() {
  const src = videoSrc();
  if (!src || !els.sourceSlot || els.sourceSlot.querySelector("video")) return;
  els.sourceSlot.innerHTML = videoPlayerHTML(src, "<span>source footage</span>");
}

function updateRunning(state) {
  renderSource();

  const idx = STAGES.indexOf(state.stage);
  els.tracker.querySelectorAll(".stage-row").forEach((row) => {
    const s = row.dataset.stage;
    const i = STAGES.indexOf(s);
    row.classList.toggle("done", idx > i || state.stage === "done");
    row.classList.toggle("active", idx === i);
  });
  const detail = els.tracker.querySelector('[data-detail="frames"]');
  if (state.frames?.count) detail.textContent = `${state.frames.count}`;
  const trainDetail = els.tracker.querySelector('[data-detail="train"]');
  if (state.checkpoint) trainDetail.textContent = `${state.checkpoint.step.toLocaleString()} / ${state.checkpoint.total_steps.toLocaleString()}`;

  els.progressFill.style.width = `${Math.round((state.progress || 0) * 100)}%`;
  els.statusMsg.textContent = state.message || "";

  const samples = state.frames?.sample || [];
  if (samples.length) {
    if (!els.filmstripSlot.querySelector(".filmstrip")) {
      els.filmstripSlot.innerHTML = `<div class="filmstrip" id="filmstrip"></div>`;
      els.filmstrip = $("filmstrip");
    }
    for (const src of samples) {
      if (seenFrames.has(src)) continue;
      seenFrames.add(src);
      const img = document.createElement("img");
      img.src = src;
      img.loading = "lazy";
      els.filmstrip.appendChild(img);
    }
  }
}

// What each file is for, in the order most people want them. scene-view.sog is what the
// viewer on this page loads, not something to keep.
const ARTIFACTS = {
  "flythrough.mp4": "Fly-through video",
  "scene.html": "Interactive page · opens offline",
  "scene.ply": "Full quality · for editors",
  "scene.spz": "Compressed · same scene",
};

function updateDone(state) {
  els.sceneName.textContent = state.name || "Scene ready";
  const files = Object.keys(ARTIFACTS)
    .map((name) => (state.artifacts || []).find((a) => a.name === name)).filter(Boolean);
  const video = files.find((a) => a.name === "flythrough.mp4");
  if (video && !els.shareVideo.firstChild) {
    els.shareVideo.innerHTML = `<div class="video-preview"><video src="${video.url}" muted loop autoplay playsinline controls></video></div>`;
  }
  const slug = (state.name || "scene").replace(/[^\p{L}\p{N}]+/gu, "-").replace(/^-|-$/g, "") || "scene";
  els.artifactList.innerHTML = files.map((a) => `
    <div class="artifact">
      <div><div class="name">${ARTIFACTS[a.name]}</div><div class="size">.${a.name.split(".").pop()} · ${humanSize(a.bytes)}</div></div>
      <a class="btn" href="${a.url}" download="${slug}.${a.name.split(".").pop()}">Download</a>
    </div>
  `).join("") || `<div class="center-note">No artifacts listed.</div>`;
}

function updateError(state) {
  const cancelled = state.stage === "cancelled";
  els.eyebrow.textContent = cancelled ? "cancelled" : "error";
  els.title.textContent = cancelled ? "Job cancelled" : "Reconstruction failed";
  els.msg.textContent = state.error || state.message || (cancelled ? "The job was cancelled." : "An unknown error occurred.");
}

function updateViewer(state) {
  if (state.sparse_url && state.sparse_url !== lastSparseUrl) {
    lastSparseUrl = state.sparse_url;
    viewer.loadSparse(state.sparse_url);
  }
  if (state.cameras && state.cameras.length && state.cameras.length !== lastCamerasCount) {
    lastCamerasCount = state.cameras.length;
    viewer.setCameras(state.cameras);
  }
  if (state.checkpoint && state.checkpoint.url !== lastCheckpointUrl) {
    lastCheckpointUrl = state.checkpoint.url;
    // The first splats also move the view in among the cameras, where their outlines
    // would cover the scene.
    if (!checkpointCount) showFrusta(false);
    checkpointCount++;
    viewer.loadCheckpoint(state.checkpoint.url);
    tourBtn.hidden = !state.cameras?.length;
  }
  viewportHud.innerHTML = state.checkpoint?.step && state.stage !== "done"
    ? `<div class="line">checkpoint <b>${checkpointCount}</b></div><div class="line">step <b>${state.checkpoint.step.toLocaleString()}</b> / ${state.checkpoint.total_steps.toLocaleString()}</div>`
    : "";
}

// --------------------------------------------------------------- driving ---
function render(state) {
  setStatusPill(state.stage);
  if (state.input_url) inputUrl = state.input_url;
  const panel = state.stage === "done" ? "done" : state.stage === "error" || state.stage === "cancelled" ? "error" : "running";
  if (panel !== currentPanel) mount(panel);
  if (panel === "running") updateRunning(state);
  else if (panel === "done") updateDone(state);
  else updateError(state);
  updateViewer(state);
  if (["done", "error", "cancelled"].includes(state.stage) && es) { es.close(); es = null; }
}

function connectEvents(id) {
  if (es) es.close();
  es = new EventSource(`/api/jobs/${id}/events`);
  es.addEventListener("state", (e) => render(JSON.parse(e.data)));
  es.addEventListener("open", () => {
    fetch(`/api/jobs/${id}`).then((r) => r.json()).then(render).catch(() => {});
  });
  es.addEventListener("error", () => {
    // Dropped connections are retried by the browser. A closed one was refused: the job is
    // gone, deleted here or in another tab.
    if (es?.readyState === EventSource.CLOSED) resetToIdle();
  });
}

function startJob() {
  if (!selectedFile) return;
  els.startBtn.disabled = true;
  els.startMsg.textContent = "";
  const form = new FormData();
  form.append("video", selectedFile);
  form.append("preset", els.presetSelect.value);
  form.append("pose_backend", els.poseSelect.value);
  fetch("/api/jobs", { method: "POST", body: form })
    .then(async (r) => {
      if (r.status === 409) throw new Error("A job is already running.");
      if (!r.ok) throw new Error(`Failed to start job (${r.status}).`);
      return r.json();
    })
    .then(({ job_id }) => {
      jobId = job_id;
      sessionStorage.setItem("vts_job", job_id);
      seenFrames = new Set();
      lastSparseUrl = null;
      lastCheckpointUrl = null;
      checkpointCount = 0;
      lastCamerasCount = 0;
      mount("running");
      setStatusPill("frames");
      connectEvents(job_id);
    })
    .catch((err) => {
      els.startBtn.disabled = false;
      els.startMsg.textContent = err.message;
    });
}

function resetToIdle() {
  if (es) { es.close(); es = null; }
  sessionStorage.removeItem("vts_job");
  jobId = null;
  if (objectUrl) { URL.revokeObjectURL(objectUrl); objectUrl = null; }
  inputUrl = null;
  selectedFile = null;
  seenFrames = new Set();
  lastSparseUrl = null;
  lastCheckpointUrl = null;
  checkpointCount = 0;
  lastCamerasCount = 0;
  viewTools.hidden = true;
  tourBtn.hidden = true;
  showFrusta(true);
  viewportHud.innerHTML = "";
  viewer.reset();
  mount("idle");
  setStatusPill("idle");
}

// ------------------------------------------------------------------- init --
(async function init() {
  let saved = sessionStorage.getItem("vts_job");
  if (!saved) {
    // attach to a job started elsewhere (another tab, or via the API)
    try {
      const { job_id } = await (await fetch("/api/jobs/active")).json();
      if (job_id) saved = job_id;
    } catch { /* older server without the endpoint */ }
  }
  if (saved) {
    jobId = saved;
    sessionStorage.setItem("vts_job", saved);
    mount("running");
    connectEvents(saved);
  } else {
    mount("idle");
  }
})();
