"use strict";
// SaddleBench page: structure cards, file upload, validation and scoring.
// Scoring mirrors saddlebench.matching.geometry.core_drift_maxdev: minimum-image displacement, subtract the mean of the
// atoms that moved no more than the median, minimum image again, largest atom displacement; found when <= 0.20 A.

const SYMBOLS = ("X H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr " +
  "Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl " +
  "Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr").split(" ");
const Z = Object.fromEntries(SYMBOLS.map((s, i) => [s.toLowerCase(), i]));
const CUTOFF = 0.20;
const S = window.SB_STRUCTURES || [];
const KEY = window.SB_PREVIEW_KEY || null;
const CONFIG = window.SB_CONFIG || {};
const byCase = Object.fromEntries(S.map((s) => [s.case, s]));
const $ = (id) => document.getElementById(id);
const fmt = (n) => n.toLocaleString("en-US");
const plain = (html) => { const d = document.createElement("div"); d.innerHTML = html; return d.textContent; };

/* ---------- which structures count: all of them, or the chosen groups ---------- */
const GROUPS = [["battery", "Batteries"], ["bulk", "Other bulk"], ["oxide", "Oxide surfaces"], ["metal", "Metal catalysts"]];
let chosen = [];                              // chosen: group ids; empty = all structures
const inUse = (s) => !chosen.length || chosen.includes(s.group);
const used = () => S.filter(inUse);
const groupBar = () => `<div class="seg groups" role="group" aria-label="Structures">${[["", "All", S.length]].concat(GROUPS.map(([k, t]) => [k, t, S.filter((s) => s.group === k).length])).map(([k, t, n]) =>
  `<button data-group="${k}" aria-pressed="${k ? chosen.includes(k) : !chosen.length}">${t} <span class="n">${n}</span></button>`).join("")}</div>`;
function chooseGroup(e) {
  const b = e.target.closest("[data-group]"); if (!b) return;
  const k = b.dataset.group, box = e.currentTarget;
  chosen = !k ? [] : chosen.includes(k) ? chosen.filter((x) => x !== k) : chosen.concat(k);
  if (chosen.length === GROUPS.length) chosen = [];
  hideTip(); renderGrid(); renderBoards(); renderHead();
  box.querySelector(`[data-group="${k}"]`)?.focus({ preventScroll: true });
}

/* ---------- structure cards ---------- */
function renderGrid() {
  $("n-ref").textContent = fmt(S.reduce((a, s) => a + s.references, 0));
  $("grid").innerHTML = used().map((s) => `
    <article class="card">
      <div class="pic">${s.svg}</div>
      <div class="body">
        <h3>${s.title}</h3>
        <p class="what">${s.what}</p>
        <div class="meta"><span>${s.atoms} atoms</span><span>${s.kind === "surface" ? s.fixed + " fixed" : "bulk"}</span><span class="task">${s.task}</span></div>
        <div class="foot-line"><span><code>${s.case}.xyz</code> &middot; ${fmt(s.references)} saddle${s.references === 1 ? "" : "s"} to find</span>${s.link ? `<a href="${s.link}" target="_blank" rel="noopener">${s.cite}</a>` : ""}</div>
      </div>
    </article>`).join("");
}

/* ---------- reading files ---------- */
function parseXYZ(text) {
  const lines = text.split(/\r?\n/); const frames = []; let i = 0;
  while (i < lines.length) {
    if (!lines[i].trim()) { i++; continue; }
    const n = Number(lines[i].trim().split(/\s+/)[0]);
    if (!Number.isInteger(n) || n <= 0) throw new Error(`line ${i + 1} should be an atom count`);
    if (i + 1 + n >= lines.length + 1) throw new Error(`frame ${frames.length + 1} is cut short`);
    const comment = lines[i + 1] || "";
    let sp = 0, pc = 1; // column of species and first position column
    const pm = comment.match(/Properties=(\S+)/i);
    if (pm) {
      const f = pm[1].split(":"); let col = 0;
      for (let k = 0; k + 2 < f.length; k += 3) {
        const name = f[k].toLowerCase(), cnt = Number(f[k + 2]);
        if (name === "species") sp = col;
        if (name === "pos") pc = col;
        col += cnt;
      }
    }
    let lattice = null;
    const lm = comment.match(/Lattice="([^"]+)"/i);
    if (lm) { lattice = lm[1].trim().split(/\s+/).map(Number); if (lattice.length !== 9) lattice = null; }
    const em = comment.match(/(?:^|\s)energy=([-+0-9.eE]+)/i); const energy = em && Number.isFinite(Number(em[1])) ? Number(em[1]) : null;
    const species = new Array(n); const pos = new Float64Array(3 * n);
    for (let a = 0; a < n; a++) {
      const t = (lines[i + 2 + a] || "").trim().split(/\s+/);
      species[a] = Z[(t[sp] || "").toLowerCase()] ?? -1;
      for (let d = 0; d < 3; d++) pos[3 * a + d] = Number(t[pc + d]);
      if (!Number.isFinite(pos[3 * a]) || !Number.isFinite(pos[3 * a + 1]) || !Number.isFinite(pos[3 * a + 2]))
        throw new Error(`frame ${frames.length + 1}, atom ${a + 1}: positions are not numbers`);
    }
    frames.push({ species, pos, lattice, energy }); i += 2 + n;
  }
  if (!frames.length) throw new Error("no frames found");
  return frames;
}

async function unzip(buf) {
  const v = new DataView(buf); const out = [];
  let e = buf.byteLength - 22;
  while (e >= 0 && v.getUint32(e, true) !== 0x06054b50) e--;
  if (e < 0) throw new Error("not a readable .zip");
  const count = v.getUint16(e + 10, true); let p = v.getUint32(e + 16, true);
  for (let k = 0; k < count; k++) {
    const method = v.getUint16(p + 10, true), csize = v.getUint32(p + 20, true);
    const nlen = v.getUint16(p + 28, true), xlen = v.getUint16(p + 30, true), clen = v.getUint16(p + 32, true);
    const off = v.getUint32(p + 42, true);
    const name = new TextDecoder().decode(new Uint8Array(buf, p + 46, nlen));
    p += 46 + nlen + xlen + clen;
    if (name.endsWith("/") || name.includes("__MACOSX")) continue;
    const start = off + 30 + v.getUint16(off + 26, true) + v.getUint16(off + 28, true);
    const raw = new Uint8Array(buf, start, csize);
    let data;
    if (method === 0) data = raw;
    else if (method === 8) data = new Uint8Array(await new Response(new Blob([raw]).stream().pipeThrough(new DecompressionStream("deflate-raw"))).arrayBuffer());
    else continue;
    out.push({ name, text: () => new TextDecoder().decode(data) });
  }
  return out;
}

async function filesFromDrop(dt) {
  const items = [...(dt.items || [])].map((it) => it.webkitGetAsEntry && it.webkitGetAsEntry()).filter(Boolean);
  if (!items.length) return [...dt.files];
  const out = [];
  async function walk(entry) {
    if (entry.isFile) { out.push(await new Promise((res, rej) => entry.file(res, rej))); return; }
    const reader = entry.createReader();
    for (;;) {
      const batch = await new Promise((res, rej) => reader.readEntries(res, rej));
      if (!batch.length) break;
      for (const b of batch) await walk(b);
    }
  }
  for (const it of items) await walk(it);
  return out;
}

/* ---------- matching files to structures ---------- */
function sameElements(frame, s) {
  if (frame.species.length !== s.numbers.length) return false;
  for (let i = 0; i < s.numbers.length; i++) if (frame.species[i] !== s.numbers[i]) return false;
  return true;
}
function describeMismatch(frame, s) {
  if (frame.species.length !== s.numbers.length)
    return `has ${frame.species.length} atoms per frame, but ${s.case} has ${s.numbers.length}`;
  for (let i = 0; i < s.numbers.length; i++)
    if (frame.species[i] !== s.numbers[i])
      return `atom ${i + 1} is ${SYMBOLS[frame.species[i]] || "?"}, but in ${s.case} it is ${SYMBOLS[s.numbers[i]]}: keep the atom order of the minimum`;
  return "does not match";
}
function identify(name, frames) {
  const base = name.split("/").pop();
  const m = base.match(/case\d{4}/i);
  const f0 = frames[0];
  let s = m ? byCase[m[0].toLowerCase()] : null;
  if (s) {
    for (let k = 0; k < frames.length; k++)
      if (!sameElements(frames[k], s)) return { error: `frame ${k + 1} ${describeMismatch(frames[k], s)}` };
  } else {
    s = S.find((x) => sameElements(f0, x));
    if (!s) return { error: m ? `${m[0]} is not one of the 20 structures` : "its atoms do not match any of the 20 minima (same atoms, same order)" };
    for (let k = 1; k < frames.length; k++)
      if (!sameElements(frames[k], s)) return { error: `frame ${k + 1} ${describeMismatch(frames[k], s)}` };
  }
  const cell = s.cell.flat();
  for (let k = 0; k < frames.length; k++) {
    const L = frames[k].lattice;
    if (L && L.some((x, j) => Math.abs(x - cell[j]) > 0.05)) return { error: `frame ${k + 1} has a different cell from ${s.case}; keep the minimum's cell` };
  }
  return { s };
}

/* ---------- geometry (as core_drift_maxdev) ---------- */
function prepCell(cell, pbc) {
  const [a, b, c] = cell;
  const det = a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0]) + a[2] * (b[0] * c[1] - b[1] * c[0]);
  const cross = (u, w) => [u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0]];
  const inv = [cross(b, c), cross(c, a), cross(a, b)].map((r) => r.map((x) => x / det)); // rows: reciprocal vectors
  const h = inv.map((r) => 1 / Math.hypot(...r)); // plane spacings
  const per = [0, 1, 2].filter((k) => pbc[k]);
  const hmin = Math.min(...per.map((k) => h[k]));
  const shifts = [];
  const rng = (k) => (pbc[k] ? [-1, 0, 1] : [0]);
  for (const i of rng(0)) for (const j of rng(1)) for (const k of rng(2)) if (i || j || k)
    shifts.push([i * a[0] + j * b[0] + k * c[0], i * a[1] + j * b[1] + k * c[1], i * a[2] + j * b[2] + k * c[2]]);
  return { cell, inv, pbc, hmin, shifts };
}
function mic(C, x, y, z, out) {
  // nearest periodic image of (x, y, z): round fractional coordinates, then check neighbours unless certainly nearest
  const { cell, inv, pbc } = C;
  let rx = x, ry = y, rz = z;
  for (let k = 0; k < 3; k++) {
    if (!pbc[k]) continue;
    const f = Math.round(x * inv[k][0] + y * inv[k][1] + z * inv[k][2]);
    if (f) { rx -= f * cell[k][0]; ry -= f * cell[k][1]; rz -= f * cell[k][2]; }
  }
  let best = rx * rx + ry * ry + rz * rz;
  if (Math.sqrt(best) >= 0.5 * C.hmin) {
    let bx = rx, by = ry, bz = rz;
    for (const s of C.shifts) {
      const qx = rx - s[0], qy = ry - s[1], qz = rz - s[2]; const d = qx * qx + qy * qy + qz * qz;
      if (d < best) { best = d; bx = qx; by = qy; bz = qz; }
    }
    rx = bx; ry = by; rz = bz;
  }
  out[0] = rx; out[1] = ry; out[2] = rz;
}
function maxdev(C, A, B, n, buf, mags, sorted) {
  const o = [0, 0, 0];
  for (let i = 0; i < n; i++) {
    mic(C, B[3 * i] - A[3 * i], B[3 * i + 1] - A[3 * i + 1], B[3 * i + 2] - A[3 * i + 2], o);
    buf[3 * i] = o[0]; buf[3 * i + 1] = o[1]; buf[3 * i + 2] = o[2];
    mags[i] = Math.hypot(o[0], o[1], o[2]); sorted[i] = mags[i];
  }
  sorted.sort();
  const med = n % 2 ? sorted[(n - 1) / 2] : 0.5 * (sorted[n / 2 - 1] + sorted[n / 2]);
  let mx = 0, my = 0, mz = 0, m = 0;
  for (let i = 0; i < n; i++) if (mags[i] <= med) { mx += buf[3 * i]; my += buf[3 * i + 1]; mz += buf[3 * i + 2]; m++; }
  mx /= m; my /= m; mz /= m;
  let worst = 0;
  for (let i = 0; i < n; i++) {
    mic(C, buf[3 * i] - mx, buf[3 * i + 1] - my, buf[3 * i + 2] - mz, o);
    const d = Math.hypot(o[0], o[1], o[2]); if (d > worst) worst = d;
  }
  return worst;
}
function decodeRefs(k) {
  if (k._refs) return k._refs;
  k._refs = k.refs.map((r) => {
    const bin = atob(r.p); const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return Float64Array.from(new Float32Array(bytes.buffer));
  });
  return k._refs;
}

/* ---------- state and UI ---------- */
let entries = []; // {name, frames, s, error}
const tick = () => new Promise((r) => setTimeout(r, 0));

async function addFiles(list) {
  for (const f of list) {
    const name = f.webkitRelativePath || f.name;
    try {
      if (/\.zip$/i.test(name)) {
        for (const z of await unzip(await f.arrayBuffer())) addText(z.name, z.text());
      } else addText(name, await f.text());
    } catch (err) { entries.push({ name, error: err.message }); }
  }
  showPicked();
}
function addText(name, text) {
  if (!/\.(ext)?xyz$/i.test(name)) { entries.push({ name, error: "not an .xyz file, skipped" }); return; }
  try {
    const frames = parseXYZ(text); const r = identify(name, frames);
    entries.push({ name, frames, s: r.s, error: r.error });
  } catch (err) { entries.push({ name, error: "could not be read: " + err.message }); }
}
function showPicked() {
  const ul = $("picked");
  ul.innerHTML = entries.map((e) => e.error
    ? `<li class="bad"><span>${esc(e.name.split("/").pop())}</span><span>problem</span></li>`
    : `<li><span>${esc(e.name.split("/").pop())}</span><span>${plain(e.s.title)} &middot; ${e.frames.length} frame${e.frames.length === 1 ? "" : "s"}</span></li>`).join("");
  const ok = entries.filter((e) => !e.error).length;
  $("go").disabled = !ok;
  $("go").textContent = ok ? `Score ${ok} file${ok === 1 ? "" : "s"}` : "Score";
}
const esc = (s) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

async function score() {
  const go = $("go"); go.disabled = true;
  const ok = entries.filter((e) => !e.error);
  const frames = {}; // case -> frames
  for (const e of ok) (frames[e.s.case] ||= []).push(...e.frames);
  try {
    if (CONFIG.scoreUrl) { const rows = await scoreRemote(ok); if (rows) showResults(rows); }
    else if (KEY) showResults(await scoreLocal(frames));
    else throw new Error("The scoring server is not connected yet.");
  } catch (err) { alert(err.message); }
  go.disabled = false; go.textContent = `Score ${ok.length} file${ok.length === 1 ? "" : "s"}`;
}
async function scoreLocal(frames) { // preview only: 0.20 A test, without the server's twin rule
  const groupOf = (k, j) => k.refs[j].g ?? j; // symmetric copies and twins of one saddle count once
  const total = Object.entries(frames).reduce((a, [c, f]) => a + f.length * KEY[c].refs.length, 0);
  let done = 0; const go = $("go"); const rows = [];
  for (const s of S) {
    const k = KEY[s.case]; const fr = frames[s.case] || []; const n = s.numbers.length;
    const found = new Set();
    if (fr.length) {
      const C = prepCell(k.cell, k.pbc); const refs = decodeRefs(k);
      const buf = new Float64Array(3 * n), mags = new Float64Array(n), sorted = new Float64Array(n);
      for (const f of fr) {
        for (let j = 0; j < refs.length; j++) if (!found.has(groupOf(k, j)) && maxdev(C, refs[j], f.pos, n, buf, mags, sorted) <= CUTOFF) found.add(groupOf(k, j));
        done += refs.length;
        go.textContent = `Scoring… ${Math.floor((100 * done) / total)}%`; await tick();
      }
    }
    rows.push({ s, frames: fr.length, found: found.size, total: new Set(k.refs.map((_, j) => groupOf(k, j))).size });
  }
  return rows;
}
let waking = null;
const quiet = (p) => p.then((r) => r, (e) => e);
// not /health: EasyPrivacy, on by default in uBlock Origin, blocks onrender.com/health
function wake() { // resolves to "ok", "blocked" (this browser cannot reach the server at all) or "slow"; one attempt at a time
  if (!CONFIG.scoreUrl) return Promise.resolve("slow");
  return (waking ||= (async () => {
    let refused = 0;
    for (const end = Date.now() + 120000; Date.now() < end;) {
      const r = await quiet(fetch(CONFIG.scoreUrl + "/awake", { cache: "no-store", signal: AbortSignal.timeout(15000) }));
      if (r.ok) return "ok";
      // a plain request that ignores the answer: it only fails when the browser or network stops it, not when the server is still starting
      const probe = await quiet(fetch(CONFIG.scoreUrl + "/awake", { mode: "no-cors", cache: "no-store", signal: AbortSignal.timeout(15000) }));
      refused = probe instanceof TypeError ? refused + 1 : 0;
      if (refused >= 3) return "blocked";
      await new Promise((r) => setTimeout(r, 2000));
    }
    return "slow";
  })().finally(() => { waking = null; }));
}
async function scoreRemote(ok) {
  const form = new FormData();
  for (const e of ok) form.append("files", new Blob([toXYZ(e)]), e.s.case + "__" + e.name.split("/").pop());
  const t0 = Date.now(), note = $("go-note"); note.hidden = true;
  const show = () => {
    const t = Math.round((Date.now() - t0) / 1000);
    $("go").textContent = t < 3 ? "Connecting…" : `Starting the scoring server… ${t} s`;
    if (t >= 5) { note.hidden = false; note.textContent = "The server sleeps when nobody uses it. Starting it takes about a minute."; }
  };
  show(); const timer = setInterval(show, 1000); const state = await wake(); clearInterval(timer); note.hidden = true;
  if (state !== "ok") {
    const host = new URL(CONFIG.scoreUrl).host;
    note.innerHTML = (state === "blocked"
      ? `Your browser cannot reach the scoring server. An ad blocker, privacy extension, VPN or network filter is probably blocking <code>${esc(host)}</code>. Allow it, or use another browser.`
      : "The scoring server did not answer. Please try again in a minute.") + ` <a href="${CONFIG.scoreUrl}/awake" target="_blank" rel="noopener">Test the connection</a>`;
    note.hidden = false; return null;
  }
  $("go").textContent = "Scoring…";
  const res = await fetch(CONFIG.scoreUrl + "/score", { method: "POST", body: form });
  if (!res.ok) {
    let why = ""; try { why = (await res.json()).detail; } catch (e) { /* no message */ }
    throw new Error("The scoring server returned an error (" + res.status + (why ? ": " + why : "") + ").");
  }
  const data = await res.json();
  return S.map((s) => ({ s, frames: data[s.case]?.frames || 0, found: data[s.case]?.found || 0, rate: data[s.case]?.rate ?? (data[s.case]?.frames ? null : 0), total: data[s.case]?.total ?? s.references }));
}
function toXYZ(e) {
  return e.frames.map((f) => {
    const n = f.species.length; const L = e.s.cell.flat().join(" ");
    const body = []; for (let i = 0; i < n; i++) body.push(`${SYMBOLS[f.species[i]]} ${f.pos[3 * i]} ${f.pos[3 * i + 1]} ${f.pos[3 * i + 2]}`);
    return `${n}\nLattice="${L}" Properties=species:S:1:pos:R:3${f.energy == null ? "" : " energy=" + f.energy}\n${body.join("\n")}`;
  }).join("\n") + "\n";
}

let lastRows = [];
const BASE = window.SB_BASELINES || [];
const pct = (x) => (100 * x).toFixed(1) + "%";
function showView(v, push) {
  $("home").hidden = v !== "home"; $("results").hidden = v !== "results";
  if (push) history.pushState({ v }, "", v === "results" ? "#results" : location.pathname);
  window.scrollTo(0, 0);
}
window.addEventListener("popstate", () => showView(location.hash === "#results" && lastRows.length ? "results" : "home", false));
// The scoreboard and the per-structure bars, on the front page and on the results page. Clicking a method shows its bars; its Settings button opens what ran.
let yours = null, open = null, all = false;   // open: whose settings are shown; all: also the methods marked "more"
let picked = BASE.length ? [BASE[0].id] : [], view = "all", metric = "found";   // picked: up to MAX_PICK methods shown as bars; view: "all" (heatmap) or "picked" (bars)
const MAX_PICK = 4, slot = {};                // slot: the colour a picked method keeps while it is picked
const RAMP = ["#cce3fd", "#b6d5f8", "#9dc8f7", "#84b9f3", "#6aabf1", "#519ced", "#338ced", "#257de0", "#2370cd", "#1b64be", "#1757ac", "#0f4a96", "#0e3d7e"];
// a method's numbers over the chosen structures
function rescored(b) {
  if (!chosen.length) return b;
  const L = used(), m = (f) => L.reduce((a, s) => a + f(s), 0) / L.length;
  return { ...b, score: m((s) => (b.by[s.case] || 0) / s.references), rate: b.rby ? m((s) => b.rby[s.case] || 0) : null, found: L.reduce((a, s) => a + (b.by[s.case] || 0), 0), n: b.sent ? L.filter((s) => b.sent.includes(s.case)).length : undefined };
}
const methods = () => (yours ? [yours] : []).concat(BASE.filter((b) => all || !b.more)).map(rescored).sort((x, y) => y.score - x.score);
const share = (b, s) => metric === "rate" ? (b.rby ? b.rby[s.case] ?? null : null) : (b.by[s.case] || 0) / s.references;
const whole = (x) => x == null ? "&ndash;" : x > 0 && x < 0.005 ? "&lt;1" : String(x < 1 ? Math.min(99, Math.round(100 * x)) : 100);
const dl = (rows) => `<dl>${rows.map(([k, v, d]) => `<dt>${esc(k)}</dt><dd>${esc(v)}${d ? `<span class="def${d === "default" ? "" : " not"}">${d}</span>` : ""}</dd>`).join("")}</dl>`;
const mean = (a) => a.reduce((x, y) => x + y, 0) / a.length;
// columns of the heatmap by group; each from the structure the baselines find most of to the one they find least of
const COLS = GROUPS.map(([k]) => S.filter((s) => s.group === k).map((s) => [mean(BASE.map((b) => b.by[s.case] / s.references)), s]).sort((x, y) => y[0] - x[0]).map((x) => x[1]));
function setPicked(ids) {
  const have = new Set(methods().map((b) => b.id)); picked = ids.filter((id) => have.has(id));
  if (!picked.length) picked = [methods()[0].id];
  for (const id of Object.keys(slot)) if (!picked.includes(id)) delete slot[id];
  for (const id of picked) if (!slot[id]) slot[id] = [1, 2, 3, 4].find((n) => !Object.values(slot).includes(n));
}
function boardRows() {
  return methods().map((b, i) => {
    const sel = picked.includes(b.id), shown = b.settings && b.id === open;
    return `<tr class="pick ${b.you ? "you" : ""} ${sel ? "sel" : ""}" data-id="${b.id}">
      <td class="cmp"><input type="checkbox" class="cmp-box" aria-label="Compare ${esc(b.method)}" ${sel ? `checked style="accent-color:var(--s${slot[b.id]})"` : picked.length >= MAX_PICK ? "disabled" : ""}></td><td class="rank">${i + 1}</td>
      <td><button class="pick-btn" aria-pressed="${sel}">${esc(b.method)}</button>${b.you ? '<span class="chip">You</span>' : `<span class="kind">${esc(b.kind)}</span>`}${b.settings ? `<button class="set-btn" aria-expanded="${!!shown}">Settings</button>` : ""}</td>
      <td class="r">${pct(b.score)}</td><td class="r">${b.rate == null ? "&ndash;" : pct(b.rate)}</td><td class="r">${fmt(b.found)}</td><td class="r">${b.n ?? used().length} / ${used().length}</td></tr>` +
      (shown ? `<tr class="set"><td colspan="7"><div class="set-grid"><div><h4>${esc(b.method)}</h4>${dl(b.settings)}</div><div><h4>Same for every baseline</h4>${dl(window.SB_COMMON || [])}</div></div>
        ${b.zip ? `<p class="set-more"><a href="${b.zip}" download>Download the code and configuration files</a></p>` : ""}</td></tr>` : "");
  }).join("");
}
function heatmap() {
  const cell = (b, s, first) => {
    const x = share(b, s), n = b.by[s.case] || 0, k = x ? Math.min(RAMP.length - 1, Math.floor(x * RAMP.length)) : -1;
    const tip = `${b.method}|${plain(s.title)}|${n} of ${s.references} saddles${b.rby ? `, ${pct(b.rby[s.case] || 0)} of the rate` : ""}`;
    return `<td class="${first ? "gap" : ""}${k >= 7 ? " lt" : ""}" data-tip="${esc(tip)}" ${k >= 0 ? `style="background:${RAMP[k]}"` : ""}>${whole(x)}</td>`;
  };
  const C = COLS.map((c, g) => [GROUPS[g][1], c.filter(inUse)]).filter(([, c]) => c.length);
  const cols = (f) => C.map(([, c], g) => c.map((s, i) => f(s, g && !i)).join("")).join("");
  return `<div class="heat-wrap"><table class="heat"><thead>
    <tr><td></td>${C.map(([t, c], g) => `<th colspan="${c.length}" class="grp${g ? " gap" : ""}">${t}</th>`).join("")}</tr>
    <tr><td></td>${cols((s, g) => `<th scope="col" class="col${g ? " gap" : ""}"><span>${s.title}</span></th>`)}</tr>
    <tr class="tofind"><th scope="row">Saddles to find</th>${cols((s, g) => `<td class="${g ? "gap" : ""}">${s.references}</td>`)}</tr></thead>
    <tbody>${methods().map((b) => `<tr class="pick ${picked.includes(b.id) && view === "picked" ? "sel" : ""}" data-id="${b.id}"><th scope="row"><button class="pick-btn">${esc(b.method)}</button></th>${cols((s, g) => cell(b, s, g))}</tr>`).join("")}</tbody></table></div>
    <p class="note">${metric === "rate" ? "Percent of the reaction rate at 423 K carried by the saddles found" : "Percent of the known saddles found"}. Darker is more. Structures go from easy to hard within each group. Click a method to see it as bars.</p>`;
}
function bars() {
  const P = methods().filter((b) => picked.includes(b.id));
  const legend = `<div class="legend">${P.map((b) => `<span><i style="background:var(--s${slot[b.id]})"></i>${esc(b.method)}</span>`).join("")}</div>`;
  const rows = COLS.flat().filter(inUse).map((s) => `<tr><td>${s.title}<span class="case">${s.case}</span></td><td class="r">${s.references}</td><td>${P.map((b) => {
    const x = share(b, s), n = b.by[s.case] || 0;
    return `<div class="bar" data-tip="${esc(`${b.method}|${plain(s.title)}|${n} of ${s.references} saddles${b.rby ? `, ${pct(b.rby[s.case] || 0)} of the rate` : ""}`)}"><div class="track"><div class="fill" style="width:${(100 * (x || 0)).toFixed(1)}%;background:var(--s${slot[b.id]})"></div></div><span class="num-of">${metric === "rate" ? "" : `${n} / ${s.references}`}</span><span class="pct">${whole(x)}${x == null ? "" : "%"}</span></div>`;
  }).join("")}</td></tr>`).join("");
  const y = P.find((b) => b.you);
  return `${legend}<table class="res-table"><thead><tr><th>Structure</th><th class="r">To find</th><th class="bar-col">${metric === "rate" ? "Rate coverage" : "Saddles found"}</th></tr></thead><tbody>${rows}</tbody></table>
    <p class="note">Tick up to ${MAX_PICK} methods in the scoreboard to compare them here.${y && y.n < used().length ? " Structures you did not submit count as nothing found." : ""}</p>`;
}
function renderBoards() {
  setPicked(picked);
  const seg = (name, val, opts) => `<div class="seg" role="group">${opts.map(([v, t]) => `<button data-${name}="${v}" aria-pressed="${v === val}">${t}</button>`).join("")}</div>`;
  const box = `<div class="struct-top"><h3 class="sec-title small">By structure</h3>${seg("view", view, [["all", "All methods"], ["picked", `Selected (${picked.length})`]])}${seg("metric", metric, [["found", "Saddles found"], ["rate", "Rate coverage"]])}</div>` + (view === "all" ? heatmap() : bars());
  const rows = boardRows();
  for (const t of ["board-body", "home-board"]) $(t).innerHTML = rows;
  for (const t of ["res-struct", "home-struct"]) $(t).innerHTML = box;
  for (const t of ["board-note", "home-note"]) $(t).textContent = `Score is the average over the ${used().length} structures${chosen.length ? " chosen" : ""}, so each structure counts the same however many saddles it has. Rate coverage is the share of the total reaction rate at 423 K that the found saddles carry, averaged the same way. Score differences below about 5 points are within the noise${chosen.length ? ", and with fewer structures the noise is larger" : ""}.`;
  for (const t of document.querySelectorAll(".group-bar")) t.innerHTML = groupBar();
}
function toggleAll(e) {
  all = e.target.checked; for (const t of document.querySelectorAll(".all-toggle")) t.checked = all;
  if (!methods().some((b) => b.id === open)) open = null;
  renderBoards();
}
function choose(e) {
  const box = e.currentTarget.id, b = e.target.closest("button"), tr = e.target.closest("tr.pick"); let focus = null;
  if (b?.dataset.view) { view = b.dataset.view; focus = `[data-view="${view}"]`; }
  else if (b?.dataset.metric) { metric = b.dataset.metric; focus = `[data-metric="${metric}"]`; }
  else if (!tr) return;
  else {
    const id = tr.dataset.id, inRow = (c) => `tr[data-id="${id}"] ${c}`;
    if (b?.classList.contains("set-btn")) { open = open === id ? null : id; focus = inRow(".set-btn"); }
    else if (e.target.closest(".cmp")) {      // tick: add to or take out of the comparison
      if (!picked.includes(id) && picked.length >= MAX_PICK) return;
      setPicked(picked.includes(id) ? picked.filter((x) => x !== id) : picked.concat(id)); view = "picked"; focus = inRow(".cmp-box");
    } else { setPicked(yours && id !== "you" ? ["you", id] : [id]); view = "picked"; open = null; focus = b ? inRow(".pick-btn") : null; }   // click: only this one, next to your own
  }
  hideTip(); renderBoards();
  if (focus) document.querySelector(`#${box} ${focus}`)?.focus({ preventScroll: true });
}
const tipBox = document.body.appendChild(Object.assign(document.createElement("div"), { className: "tip", hidden: true }));
function hideTip() { tipBox.hidden = true; }
function showTip(e) {
  const t = e.target.closest?.("[data-tip]"); if (!t) return hideTip();
  tipBox.innerHTML = t.dataset.tip.split("|").map((x, i) => i ? `<div>${esc(x)}</div>` : `<b>${esc(x)}</b>`).join(""); tipBox.hidden = false;
  tipBox.style.left = Math.min(e.clientX + 14, innerWidth - tipBox.offsetWidth - 8) + "px"; tipBox.style.top = (e.clientY + 18 + tipBox.offsetHeight > innerHeight ? e.clientY - tipBox.offsetHeight - 10 : e.clientY + 18) + "px";
}
function renderHead() {                       // the big number on the results page, over the chosen structures
  if (!lastRows.length) return;
  const rows = lastRows.filter((r) => inUse(r.s) && r.total > 0), sum = (k) => rows.reduce((a, r) => a + r[k], 0);
  $("res-label").textContent = "Your score" + (chosen.length ? `: ${GROUPS.filter(([k]) => chosen.includes(k)).map((g) => g[1].toLowerCase()).join(", ")}` : "");
  $("res-big").textContent = pct(mean(rows.map((r) => r.found / r.total)));
  $("res-sub").textContent = `${fmt(sum("found"))} of ${fmt(sum("total"))} saddles found · ${rows.filter((r) => r.frames).length} of ${rows.length} structures submitted`;
}
function showResults(rows) {
  lastRows = rows; renderHead();
  const found = rows.reduce((a, r) => a + r.found, 0), sent = rows.filter((r) => r.frames), avg = mean(rows.filter((r) => r.total > 0).map((r) => r.found / r.total));
  const bad = entries.filter((e) => e.error);
  $("issues").hidden = !bad.length;
  $("issues").innerHTML = bad.length ? `<b>${bad.length} file${bad.length === 1 ? " was" : "s were"} not scored</b><ul>${bad.map((e) => `<li><code>${esc(e.name.split("/").pop())}</code> ${esc(e.error)}</li>`).join("")}</ul>` : "";
  yours = { id: "you", method: "Your submission", you: true, score: avg, rate: rows.every((r) => r.rate != null) ? rows.reduce((a, r) => a + r.rate, 0) / rows.length : null, found, n: sent.length, sent: sent.map((r) => r.s.case), by: Object.fromEntries(rows.map((r) => [r.s.case, r.found])), rby: rows.every((r) => r.rate != null) ? Object.fromEntries(rows.map((r) => [r.s.case, r.rate])) : null };
  picked = ["you"]; view = "picked"; open = null; renderBoards();
  showView("results", true);
}
function csv() {
  const lines = ["file,structure,frames,found,reference_saddles,fraction_found"].concat(lastRows.map((r) =>
    [r.s.case + ".xyz", '"' + plain(r.s.title) + '"', r.frames, r.found, r.total, r.total ? (r.found / r.total).toFixed(4) : ""].join(",")));
  const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([lines.join("\n") + "\n"], { type: "text/csv" }));
  a.download = "saddlebench_results.csv"; a.click();
}

/* ---------- wire up ---------- */
renderGrid(); renderBoards();
for (const t of ["board-body", "home-board", "res-struct", "home-struct"]) $(t).addEventListener("click", choose);
for (const t of ["res-struct", "home-struct"]) { $(t).addEventListener("pointermove", showTip); $(t).addEventListener("pointerleave", hideTip); }
for (const t of document.querySelectorAll(".group-bar")) t.addEventListener("click", chooseGroup);
for (const t of document.querySelectorAll(".all-toggle")) { t.checked = false; t.addEventListener("change", toggleAll); }
for (const t of document.querySelectorAll(".all-count")) t.textContent = `(${BASE.length})`;
wake(); // start the scoring server while the visitor reads
const drop = $("drop");
$("files").addEventListener("change", (e) => { addFiles([...e.target.files]); e.target.value = ""; });
drop.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("files").click(); } });
["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((t) => drop.addEventListener(t, () => drop.classList.remove("over")));
drop.addEventListener("drop", async (e) => { e.preventDefault(); addFiles(await filesFromDrop(e.dataTransfer)); });
$("go").addEventListener("click", score);
$("csv").addEventListener("click", csv);
$("back").addEventListener("click", () => { entries = []; showPicked(); showView("home", true); $("score").scrollIntoView({ block: "center" }); });
if (location.hash === "#results") history.replaceState(null, "", location.pathname);
document.querySelectorAll('nav a[href^="#"]').forEach((a) => a.addEventListener("click", (e) => {
  if ($("home").hidden) { e.preventDefault(); showView("home", true); document.querySelector(a.getAttribute("href")).scrollIntoView(); }
}));
