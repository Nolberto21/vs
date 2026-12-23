// ─── Utilidades ───────────────────────────────────────────────────────────
const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => document.querySelectorAll(sel);

function fmtSize(b) {
  if (b == null || b < 0) return "–";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0, v = b;
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(1)} ${units[i]}`;
}
function fmtSpeed(bps) {
  if (!bps || bps <= 0) return "–";
  return fmtSize(bps) + "/s";
}
function fmtEta(sec) {
  if (sec == null || sec < 0 || isNaN(sec)) return "–";
  sec = Math.floor(sec);
  if (sec < 60) return `${sec}s`;
  if (sec < 3600) return `${Math.floor(sec/60)}m ${sec%60}s`;
  return `${Math.floor(sec/3600)}h ${Math.floor((sec%3600)/60)}m`;
}
function esc(s) {
  return String(s).replace(/[&<>"']/g, c => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  }[c]));
}

// ─── Catálogo ─────────────────────────────────────────────────────────────
let CATALOG = null;

async function loadCatalog() {
  const res = await fetch("/api/workloads");
  CATALOG = await res.json();

  fillSelect("#sel-year", CATALOG.years.map(y => ({ v: y.year, t: y.year })));
  fillSelect("#mg-year", CATALOG.years.map(y => ({ v: y.year, t: y.year })));

  fillSelect("#sel-edition", CATALOG.editions.map(e => ({ v: e.id, t: e.label })));
  fillSelect("#mg-edition", CATALOG.editions.map(e => ({ v: e.id, t: e.label })));

  fillSelect("#sel-language", CATALOG.languages.map(l => ({ v: l.code, t: l.label })));
  fillSelect("#mg-language", CATALOG.languages.map(l => ({ v: l.code, t: l.label })));

  fillSelect("#sel-workload", CATALOG.workloads.map(w => ({
    v: w.id, t: `${w.display_name}  ·  ${w.estimated_gb} GB`,
  })));

  // Defaults
  $("#sel-year").value = "2026";
  $("#sel-edition").value = "community";
  $("#sel-language").value = "es-ES";
  $("#sel-workload").value = "Microsoft.VisualStudio.Workload.ManagedDesktop";

  $("#mg-year").value = "2026";
  $("#mg-edition").value = "community";
  $("#mg-language").value = "es-ES";
}
function fillSelect(sel, items) {
  const el = $(sel);
  el.innerHTML = "";
  for (const it of items) {
    const o = document.createElement("option");
    o.value = it.v;
    o.textContent = it.t;
    el.appendChild(o);
  }
}

// ─── SSE ──────────────────────────────────────────────────────────────────
let evSource = null;

function connectSSE() {
  if (evSource) evSource.close();
  evSource = new EventSource("/api/events");
  evSource.onmessage = (ev) => {
    const data = JSON.parse(ev.data);
    if (data.type === "state") updateState(data.state, data.public_url);
    else if (data.type === "log") appendLog(data.entry);
  };
  evSource.onerror = () => {
    console.warn("SSE desconectado; reintentando en 3s");
    setTimeout(connectSSE, 3000);
  };
}

// ─── Helper: enlaza un badge con una URL (click = copiar) ─────────────────
function _bindUrlBadge(el, url, label) {
  if (!el) return;
  if (!url) {
    el.textContent = `${label}: –`;
    el.removeAttribute("href");
    el.onclick = null;
    el.title = "Sin URL todavía";
    return;
  }
  const short = url.replace(/^https?:\/\//, "");
  el.textContent = `${label}: ${short.slice(0, 26)}${short.length > 26 ? "…" : ""}`;
  el.href = url;
  el.title = `${url}  (click para copiar)`;
  el.onclick = (e) => {
    e.preventDefault();
    navigator.clipboard.writeText(url).then(() => {
      el.textContent = "✅ copiado";
      setTimeout(() => _bindUrlBadge(el, url, label), 1200);
    }).catch(() => {
      window.open(url, "_blank");
    });
  };
}

// ─── Actualiza todo el estado en la UI ────────────────────────────────────
function updateState(s, publicUrl) {
  // URLs públicas: s.public_urls tiene {cloudflared, flaregui}
  const urls = s.public_urls || {};
  const cf = urls.cloudflared || null;
  const fg = urls.flaregui || null;

  // Cabecera nueva con dos badges
  _bindUrlBadge($("#public-url-cf"), cf, "CF");
  _bindUrlBadge($("#public-url-fg"), fg, "FG");

  // Fallback por si el HTML todavía tiene un solo #public-url
  const legacy = $("#public-url");
  if (legacy) {
    const chosen = cf || fg || publicUrl || null;
    if (chosen) {
      legacy.textContent = chosen;
      legacy.onclick = () => {
        navigator.clipboard.writeText(chosen);
        legacy.textContent = "✅ copiado";
        setTimeout(() => { legacy.textContent = chosen; }, 1200);
      };
    }
  }

  // ─── Badge de estado ───────────────────────────────────────────────
  const badge = $("#status-badge");
  badge.textContent = s.status || "IDLE";
  badge.className = "badge";
  if (s.status === "RUNNING") badge.classList.add("running");
  else if (s.status === "DONE") badge.classList.add("done");
  else if (s.status === "ERROR") badge.classList.add("error");
  else if (s.status === "CANCELLED") badge.classList.add("cancelled");

  // ─── Campos de estado ──────────────────────────────────────────────
  $("#st-job").textContent = s.job_id || "–";
  $("#st-phase").textContent = s.phase || "–";
  $("#st-year").textContent = s.year || "–";
  $("#st-edition").textContent = s.edition || "–";
  $("#st-language").textContent = s.language || "–";
  $("#st-workload").textContent = s.workload_display || s.workload || "–";
  $("#st-files").textContent = s.files_total
    ? `${s.files_done}/${s.files_total}` : "–";
  $("#st-bytes").textContent = s.bytes_total
    ? `${fmtSize(s.bytes_done)} / ${fmtSize(s.bytes_total)}` : "–";
  $("#st-speed").textContent = fmtSpeed(s.speed_bps);
  $("#st-eta").textContent = fmtEta(s.eta_seconds);
  $("#st-detail").textContent = s.phase_detail || "–";

  const pct = s.percent != null
    ? s.percent
    : (s.bytes_total > 0 ? Math.min(100, (s.bytes_done / s.bytes_total) * 100) : 0);
  $("#st-bar").style.width = `${pct.toFixed(1)}%`;
  if ($("#st-percent")) $("#st-percent").textContent = `${pct.toFixed(1)}%`;
  $("#st-error").textContent = s.error || "";

  // Bloquear botón mientras el job corre
  const btn = $("#btn-start");
  if (btn) btn.disabled = (s.status === "RUNNING");
}

// ─── Consola ──────────────────────────────────────────────────────────────
const logBuffer = [];
const MAX_LOG_LINES = 3000;

function appendLog(entry) {
  logBuffer.push(entry);
  if (logBuffer.length > MAX_LOG_LINES) {
    logBuffer.splice(0, logBuffer.length - MAX_LOG_LINES);
  }
  renderLog(entry);
}

function renderLog(entry) {
  const lvl = (entry.level || "INFO").toUpperCase();
  const checkbox = document.querySelector(`.lvl-filter[value="${lvl}"]`);
  if (checkbox && !checkbox.checked) return;

  const div = document.createElement("span");
  div.className = `log-line lvl-${lvl}`;
  const ts = new Date(entry.ts * 1000).toLocaleTimeString();
  div.innerHTML = `<span class="log-ts">[${ts}]</span>`
    + `<span class="log-level">${lvl}</span>`
    + `<span class="log-msg">${esc(entry.message)}</span>`;

  const c = $("#console");
  c.appendChild(div);
  while (c.children.length > MAX_LOG_LINES) c.removeChild(c.firstChild);
  c.scrollTop = c.scrollHeight;
}

function rerenderLogs() {
  const c = $("#console");
  c.innerHTML = "";
  for (const e of logBuffer) renderLog(e);
}
$$(".lvl-filter").forEach(cb => cb.addEventListener("change", rerenderLogs));
$("#btn-clear-logs").addEventListener("click", () => {
  logBuffer.length = 0;
  $("#console").innerHTML = "";
});

// ─── Iniciar job ──────────────────────────────────────────────────────────
$("#btn-start").addEventListener("click", async () => {
  const body = {
    year: parseInt($("#sel-year").value, 10),
    edition: $("#sel-edition").value,
    language: $("#sel-language").value,
    workload: $("#sel-workload").value,
    include_recommended: $("#chk-rec").checked,
    include_optional: $("#chk-opt").checked,
    force: $("#chk-force").checked,
  };

  $("#start-result").textContent = "⏳ Enviando…";
  try {
    const res = await fetch("/api/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || res.statusText);
    $("#start-result").textContent = "✅ Job lanzado. Sigue el progreso arriba.";
  } catch (err) {
    $("#start-result").textContent = `❌ ${err.message}`;
  }
});

// ─── Master.json ──────────────────────────────────────────────────────────
$("#btn-load-master").addEventListener("click", loadMaster);

async function loadMaster() {
  const y = $("#mg-year").value;
  const e = $("#mg-edition").value;
  const l = $("#mg-language").value;

  const res = await fetch(`/api/master?year=${y}&edition=${e}&language=${l}`);
  const master = await res.json();

  const container = $("#master-list");
  container.innerHTML = "";

  const wls = master.workloads || {};
  const keys = Object.keys(wls);

  if (keys.length === 0) {
    container.innerHTML = `<div class="hint">Sin workloads subidos aún.</div>`;
    return;
  }

  for (const wid of keys) {
    const wl = wls[wid];
    const item = document.createElement("div");
    item.className = "master-item";
    item.innerHTML = `
      <h4>${esc(wl.display_name || wid)}</h4>
      <div class="meta">
        <code>${esc(wid)}</code> ·
        ${wl.file_count} archivos ·
        ${fmtSize(wl.total_size)} ·
        subido ${new Date(wl.uploaded_at).toLocaleString()}
      </div>
      <div class="actions">
        <button class="btn-borrar danger" data-wid="${esc(wid)}">🗑️ Borrar remoto</button>
        <button class="btn-detalles" data-wid="${esc(wid)}">📋 Ver archivos</button>
      </div>
    `;
    container.appendChild(item);
  }

  container.querySelectorAll(".btn-borrar").forEach(btn => {
    btn.addEventListener("click", async () => {
      const wid = btn.dataset.wid;
      if (!confirm(`¿Borrar TODOS los archivos de ${wid} en ToDus?`)) return;
      const res = await fetch("/api/delete-remote", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ year: +y, edition: e, language: l, workload: wid }),
      });
      const data = await res.json();
      alert(`Borrados: ${data.deleted_files} archivos`);
      loadMaster();
    });
  });

  container.querySelectorAll(".btn-detalles").forEach(btn => {
    btn.addEventListener("click", () => {
      const wid = btn.dataset.wid;
      const wl = wls[wid];
      const lines = wl.files.map(f =>
        `${f.rel_path}  (${fmtSize(f.size)})  ${f.sha256.slice(0,12)}…`
      ).join("\n");
      alert(`${wl.files.length} archivos:\n\n${lines.slice(0, 3000)}`
        + (lines.length > 3000 ? "\n…" : ""));
    });
  });
}

// ─── Borrado local manual ─────────────────────────────────────────────────
$("#btn-delete-local").addEventListener("click", async () => {
  if (!confirm("¿Borrar C:/vs_layout en el runner?")) return;
  const res = await fetch("/api/delete-local", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: "{}",
  });
  const data = await res.json();
  alert(data.deleted ? "✅ Borrado" : "⚠️ No había nada que borrar");
});

// ─── Arranque ─────────────────────────────────────────────────────────────
(async function init() {
  await loadCatalog();
  connectSSE();
})();