"use strict";
const $ = (s, root = document) => root.querySelector(s);
const SETS = { original: "Original", mockup: "Mockup" };
let state = { products: [], unmatched: [], folders: {}, output: "", extraFolders: [], extras: [], job: {}, making: {}, style: {} };

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}
const src = (item, size) => `/img/${item.id}?s=${size}&v=${item.v}`;
const say = text => { $("#status").textContent = text; };

async function api(path, options = {}) {
  const res = await fetch(path, { ...options, headers: { "X-Canvas": "1", ...options.headers } });
  const body = await res.json();
  if (!res.ok) throw new Error(body.error || res.statusText);
  return body;
}
const post = (path, data) => api(path, { method: "POST", body: JSON.stringify(data) });

const category = code => { const p = code.split("-"); return p.length > 2 ? `${p[0]}-${p[1]}` : p[0]; };
const chosen = () => $("#category").value;
let poll;

async function load() {
  try {
    state = await api(`/api/state?category=${encodeURIComponent(chosen())}`);
    // The screen updates on reload, but the program behind it only when restarted.
    if (state.api !== 8) return say("The app was updated. Press Ctrl+C in its terminal and start it again.");
    fillCategories();
    render();
    matchBar();
    genBar();
    clearTimeout(poll);
    if (state.job.running || state.making.running) poll = setTimeout(load, 3000);
  } catch (e) { say(e.message); }
}

function fillCategories() {
  const select = $("#category"), keep = select.value;
  const names = [...new Set(state.products.map(p => category(p.code)))].sort();
  select.replaceChildren(el("option", { value: "", textContent: "All categories" }),
    ...names.map(n => el("option", { value: n, textContent: n })));
  select.value = names.includes(keep) ? keep : "";
}

function matchBar() {
  const { job, pending, suggested, extras, perRequest } = state, cat = chosen();
  const loose = state.unmatched.filter(i => i.set === "original" || i.set === "extra").length;
  $("#matchbar").hidden = !(loose || suggested || extras.length || job.running || job.error);
  let text = "";
  if (job.running) text = `Looking for ${job.category} photos: ${job.done} of ${job.total} checked…`;
  else if (job.error) text = job.error;
  else if (!cat && loose) text = `${loose} photos have no product ID. Choose a category to sort them.`;
  else if (pending) text = `${pending} photos not yet checked for ${cat} (about ${Math.ceil(pending / perRequest)} Claude requests).`;
  else if (cat) text = `All extra photos have been checked for ${cat}.`;
  if (suggested) text += ` ${suggested} suggestions to confirm.`;
  $("#match-text").textContent = text;
  $("#match-start").hidden = job.running || !cat || !pending;
  $("#match-stop").hidden = !job.running;
  $("#confirm-sure").hidden = !(cat && suggested);
  $("#extras").replaceChildren(...extras.map(x => el("span", { className: "chip", title: x.source }, x.name,
    el("button", { textContent: "✕", title: "Remove these extra photos", onclick: () => act("/api/extra/remove", { source: x.source }) }))));
}

function genBar() {
  const m = state.making;
  $("#genbar").hidden = !(m.running || m.error);
  $("#gen-text").textContent = m.running
    ? `Making ${m.code}: ${m.step}. ${m.done} done, ${m.waiting} waiting.`
    : m.error;
  $("#gen-stop").hidden = !m.running;
}

const selected = new Set();
let shownCodes = [];     // products on screen that can be generated
const countSelected = () => {
  $("#select-all").checked = shownCodes.length > 0 && shownCodes.every(c => selected.has(c));
  $("#generate").disabled = !selected.size;
  $("#copy-many").disabled = !selected.size;
  $("#generate").textContent = selected.size ? `Generate selected (${selected.size})` : "Generate selected";
};

async function act(path, data) {
  try { await post(path, data); await load(); } catch (e) { alert(e.message); }
}

/* ---------- canvas ---------- */
const view = { x: 0, y: 0, z: 1 };
const applyView = () => {
  $("#world").style.transform = `translate(${view.x}px, ${view.y}px) scale(${view.z})`;
  $("#zoom-level").textContent = `${Math.round(view.z * 100)}%`;
};

function tile(item, onClick) {
  const fig = el("figure", { className: item.status || "", title: item.name },
    el("img", { src: src(item, 400), loading: "lazy", draggable: false, alt: item.name }),
    el("figcaption", { textContent: item.name }));
  fig.dataset.id = item.id;
  if (item.differences) {
    const n = item.differences.length;
    fig.append(el("div", { className: n ? "check bad-note" : "check", textContent: n ? `${n} difference${n > 1 ? "s" : ""} found` : "No differences found" }));
  }
  fig.onclick = onClick;
  if (item.suggest) {
    fig.className = item.sure ? "suggest" : "suggest unsure";
    const answer = yes => e => { e.stopPropagation(); act("/api/match/confirm", { id: item.id, code: item.code, yes }); };
    fig.append(el("div", { className: "answer" },
      el("span", { textContent: item.sure ? "Suggested" : "Not sure" }),
      el("button", { textContent: "✓", title: "Yes, this is the same product", onclick: answer(true) }),
      el("button", { textContent: "✗", title: "No, a different product", onclick: answer(false) })));
  }
  return fig;
}

async function showPrompt(code, button) {
  button.disabled = true;
  button.textContent = "Writing prompt…";
  try {
    if (!await claudeReady()) return;
    const reply = await post("/api/prompt", { code });
    showRequest(`${code} (${reply.surface})`, code, reply, reply.folder,
      `Gemini is asked to save ${reply.save_as} where the canvas picks it up. If it cannot, download it, give it that name and drop it into the mockups box.`);
  } catch (e) { alert(e.message); }
  finally { button.disabled = false; button.textContent = "Copy prompt"; }
}

function showRequest(title, id, prompt, folder, after) {
  $("#prompt-title").textContent = title;
  $("#prompt-text").value = prompt.prompt;
  $("#prompt-files").replaceChildren(...prompt.files.map(f => el("li", { textContent: f })));
  $("#prompt-copy").textContent = "Copy prompt";
  const photos = $("#prompt-photos");
  photos.textContent = "Open photos folder";
  photos.onclick = async () => {
    try {
      await post("/api/prompt/photos", { code: id });
      photos.textContent = "Opened: check the taskbar";   // Windows may open it behind the browser
    } catch (e) { alert(e.message); }
  };
  $("#prompt-after").textContent = `Photos folder: ${folder}. ${after}`;
  $("#prompt").showModal();
}

// Gemini takes 10 images, so one message covers 4 products; the rest stay ticked for the next one.
async function showMany() {
  const button = $("#copy-many"), codes = shownCodes.filter(c => selected.has(c)).concat([...selected].filter(c => !shownCodes.includes(c))).slice(0, 4);
  button.disabled = true;
  button.textContent = "Writing prompts…";
  try {
    if (!await claudeReady()) return;
    const reply = await post("/api/prompt/batch", { codes });
    codes.forEach(c => selected.delete(c));
    render();
    const left = selected.size ? ` ${selected.size} more still ticked: click the button again for them.` : "";
    showRequest(codes.join(", "), "batch", reply, reply.folder, `Gemini is asked to save each picture where the canvas picks it up.${left}`);
  } catch (e) { alert(e.message); }
  finally { button.textContent = "Copy prompts for selected"; countSelected(); }
}

function row(product) {
  const cols = Object.entries(SETS).map(([set, label]) => {
    const items = product[set];
    const tiles = el("div", { className: "tiles" }, ...items.map(i => tile({ ...i, code: product.code }, () => openViewer(product, i))));
    if (!items.length) tiles.append(el("span", { className: "more", textContent: "none" }));
    return el("div", { className: "col" }, el("h3", { textContent: label }), tiles);
  });
  const box = el("input", { type: "checkbox", checked: selected.has(product.code), title: "Select for generating" });
  box.onchange = () => { box.checked ? selected.add(product.code) : selected.delete(product.code); countSelected(); };
  const heading = el("h2", {}, el("label", {}, box, " ", product.code), el("small", { textContent: "click a picture to compare" }));
  if (product.original.some(i => !i.suggest)) {
    const copy = el("button", { className: "small", textContent: "Copy prompt", title: "For making this one in the Gemini app" });
    copy.onclick = () => showPrompt(product.code, copy);
    heading.append(copy);
  }
  return el("section", { className: "row" }, heading, el("div", { className: "cols" }, ...cols));
}

const guide = () => $("#guide").content.cloneNode(true);

// An extra folder is expected to hold other products, so its unmatched photos are not shown.
// Files put in the other three boxes without a product ID are kept reachable.
const strays = () => state.unmatched.filter(i => i.set !== "extra");
let revealed = 0;
function unmatchedSection() {
  const all = strays(), more = count => () => { revealed = count; render(); };
  const link = (textContent, count) => el("button", { textContent, onclick: more(count) });
  if (!revealed) return el("p", {}, link(`Show ${all.length} photos not matched to a product`, 40));
  const tiles = all.slice(0, revealed).map(i => {
    const fig = tile(i, () => assign(i));
    fig.title = `${i.name} (click only if you want to add it to a product yourself)`;
    return fig;
  });
  const controls = el("p", {}, link("Hide", 0));
  if (all.length > revealed) controls.append(" ", link("Show more", revealed + 40));
  return el("section", { className: "row" }, el("h2", { textContent: `Not matched (${all.length})` }),
    el("div", { className: "tiles wrap" }, ...tiles), controls);
}

function render() {
  const term = $("#search").value.trim().toUpperCase();
  const onlyNew = $("#only-new").checked;
  const cat = chosen();
  const products = state.products.filter(p => p.code.includes(term) && (!cat || category(p.code) === cat) && (!onlyNew || p.mockup.length));
  const world = $("#world");
  world.replaceChildren(...products.map(row));
  shownCodes = products.filter(p => p.original.some(i => !i.suggest)).map(p => p.code);
  countSelected();
  if (strays().length && !term) world.append(unmatchedSection());
  if (!world.children.length) {
    world.append(state.products.length ? el("p", { className: "empty", textContent: "No product matches your search or filter." }) : guide());
  }
  say(`${products.length} products`);
}

async function assign(item) {
  const code = prompt(`Product ID for ${item.name}`);
  if (!code) return;
  try { await post("/api/assign", { id: item.id, code }); await load(); } catch (e) { say(e.message); }
}

/* ---------- drag or scroll to move, pinch or Ctrl+scroll to zoom ---------- */
function panZoom(surface, target, apply, limit = () => {}) {
  const update = () => { limit(); apply(); };
  let from = null, moved = false;
  surface.addEventListener("pointerdown", e => {
    if (e.button !== 0) return;
    from = { x: e.clientX - target.x, y: e.clientY - target.y, sx: e.clientX, sy: e.clientY };
    moved = false;
  });
  surface.addEventListener("pointermove", e => {
    if (!from) return;
    if (!moved && Math.hypot(e.clientX - from.sx, e.clientY - from.sy) < 4) return;
    if (!moved) { surface.setPointerCapture(e.pointerId); surface.classList.add("dragging"); moved = true; }
    target.x = e.clientX - from.x;
    target.y = e.clientY - from.y;
    update();
  });
  const stop = () => { from = null; surface.classList.remove("dragging"); };
  surface.addEventListener("pointerup", stop);
  surface.addEventListener("pointercancel", stop);
  surface.addEventListener("click", e => { if (moved) e.stopPropagation(); }, true);
  surface.addEventListener("wheel", e => {
    e.preventDefault();
    // A trackpad pinch arrives as a wheel event with Ctrl held.
    if (!e.ctrlKey && !e.metaKey) {
      const step = e.deltaMode === 1 ? 30 : 1;          // some mice report lines, not pixels
      target.x -= (e.shiftKey && !e.deltaX ? e.deltaY : e.deltaX) * step;
      target.y -= (e.shiftKey && !e.deltaX ? 0 : e.deltaY) * step;
      return update();
    }
    const box = surface.getBoundingClientRect();
    const px = e.clientX - box.left, py = e.clientY - box.top;
    const z = Math.min(12, Math.max(0.15, target.z * Math.exp(-Math.max(-40, Math.min(40, e.deltaY)) * 0.01)));
    target.x = px - (px - target.x) * z / target.z;
    target.y = py - (py - target.y) * z / target.z;
    target.z = z;
    update();
  }, { passive: false });
}

/* ---------- side-by-side viewer ---------- */
// The original photo is framed differently from the mockup, so each moves on its own.
const zooms = { original: { x: 0, y: 0, z: 1 }, mockups: { x: 0, y: 0, z: 1 } };
const applyZoom = () => document.querySelectorAll(".stage").forEach(stage => {
  const zoom = zooms[stage.dataset.group];
  stage.firstChild.style.transform = `translate(${zoom.x}px, ${zoom.y}px) scale(${zoom.z})`;
});
let current = null;        // the new mockup being reviewed

// Lines in the same order and units as File Explorer's hover box.
async function showProperties(list, item) {
  list.replaceChildren();
  list.dataset.id = item.id;
  const p = await (await fetch(`/api/info?id=${item.id}`)).json();
  if (list.dataset.id !== item.id) return;          // another picture was chosen meanwhile
  const mb = p.bytes / 1048576;
  const size = mb >= 1 ? `${mb.toPrecision(3)} MB` : `${Math.round(p.bytes / 1024)} KB`;
  const rows = [["Item type", p.type], ["Dimensions", `${p.width} x ${p.height}`], ["Size", size]];
  list.replaceChildren(...rows.map(([name, value]) => el("li", { textContent: `${name}: ${value}` })));
}

function openViewer(product, clicked) {
  for (const zoom of Object.values(zooms)) Object.assign(zoom, { x: 0, y: 0, z: 1 });
  $("#v-title").textContent = product.code;
  const kind = clicked.name.includes("_lifestyle") ? "_lifestyle" : "_product";
  const panes = Object.entries(SETS).filter(([set]) => product[set].length).map(([set, label]) => {
    const items = product[set];
    const first = clicked.set === set ? clicked : items.find(i => i.name.includes(kind)) || items[0];
    const img = el("img", { draggable: false });
    const select = el("select", {}, ...items.map(i => el("option", { value: i.id, textContent: `${label}: ${i.name}${i.suggest ? " (suggested)" : ""}` })));
    const info = el("ul", { className: "info" });
    const show = item => {
      showProperties(info, item);
      img.src = src(item, 0);       // 0: the file itself, not a resized copy
      img.alt = item.name;
      if (set === "mockup") setCurrent(item);
    };
    select.value = first.id;
    select.onchange = () => show(items.find(i => i.id === select.value));
    const stage = el("div", { className: "stage" }, img);
    stage.dataset.group = set === "original" ? "original" : "mockups";
    panZoom(stage, zooms[stage.dataset.group], applyZoom);
    const pane = el("div", { className: "pane" }, select, info, stage);
    show(first);
    return pane;
  });
  if (!product.mockup.length) setCurrent(null);
  $("#panes").replaceChildren(...panes);
  applyZoom();
  $("#viewer").showModal();
}

function setCurrent(item) {
  current = item;
  $("#v-differences").replaceChildren(...(item?.differences || []).map(text => el("li", { textContent: text })));
  $("#v-comment").value = item?.comment || "";
  for (const id of ["#v-comment", "#v-approve", "#v-reject"]) $(id).disabled = !item;
}

async function decide(status) {
  if (!current) return;
  const item = current, comment = $("#v-comment").value;
  try {
    const result = await post("/api/review", { id: item.id, status, comment });
    $("#viewer").close();
    await load();
    say(result.saved ? `Saved ${result.saved}` : status === "rejected" ? `${item.name} removed${result.learning ? "; Claude's notes will be used next time" : ""}` : `${item.name}: ${result.status}`);
  } catch (e) { alert(e.message); }
}

/* ---------- adding images ---------- */
// A dropped folder arrives as one entry, so walk through it to reach the files inside.
async function filesIn(entry) {
  if (entry.isFile) return [await new Promise((ok, fail) => entry.file(ok, fail))];
  const reader = entry.createReader(), found = [];
  for (;;) {   // a folder is listed in batches until an empty one
    const batch = await new Promise((ok, fail) => reader.readEntries(ok, fail));
    if (!batch.length) return found;
    for (const child of batch) found.push(...await filesIn(child));
  }
}

async function upload(set, files, source = "") {
  const images = [...files].filter(f => /\.(jpe?g|png|webp)$/i.test(f.name));
  if (!images.length) return say("No JPG, PNG or WEBP images in what you dropped");
  let done = 0, failed = 0, reason = "";
  const queue = [...images];
  const worker = async () => {
    for (let file; (file = queue.shift());) {
      try {
        await api(`/api/upload?set=${set}&source=${encodeURIComponent(source)}&name=${encodeURIComponent(file.name)}`, { method: "PUT", body: file });
      } catch (e) { failed++; reason = e.message; }
      say(`Adding ${++done} of ${images.length}`);
    }
  };
  await Promise.all([worker(), worker(), worker(), worker()]);   // four at a time
  await post("/api/rescan", {});
  await load();
  // Dropping one category's originals means that is the category being worked on.
  if (set === "original") {
    const cats = new Set(images.map(f => f.name.match(/[A-Z]{3}(-[A-Z0-9]+?)*?-\d{3}(?!\d)/i)?.[0].toUpperCase()).filter(Boolean).map(category));
    if (cats.size === 1) { $("#category").value = [...cats][0]; await load(); }
  }
  if (failed) say(`${failed} file(s) could not be added: ${reason}`);
}

// Clicking picks files. A browser's picker cannot offer files and folders together; folders can be dropped.
function pick(set) {
  const input = el("input", { type: "file", multiple: true, accept: ".jpg,.jpeg,.png,.webp" });
  input.onchange = async () => { try { await upload(set, input.files); } catch (e) { say(e.message); } };
  input.click();
}

for (const zone of document.querySelectorAll(".drop")) {
  zone.onclick = () => pick(zone.dataset.set);
  zone.onkeydown = e => {
    if ((e.key === "Enter" || e.key === " ")) { e.preventDefault(); pick(zone.dataset.set); }
  };
  zone.ondragover = e => { e.preventDefault(); zone.classList.add("over"); };
  zone.ondragleave = () => zone.classList.remove("over");
  zone.ondrop = async e => {
    e.preventDefault();
    zone.classList.remove("over");
    // The entries must be taken before the first await, or the browser discards them.
    const entries = [...e.dataTransfer.items].map(i => i.webkitGetAsEntry()).filter(Boolean);
    say("Reading…");
    const source = entries.find(x => x.isDirectory)?.name || "";
    try { await upload(zone.dataset.set, (await Promise.all(entries.map(filesIn))).flat(), source); }
    catch (err) { say(err.message); }
  };
}
// Stop a missed drop from replacing the page with the image.
addEventListener("dragover", e => e.preventDefault());
addEventListener("drop", e => e.preventDefault());

$("#folders-btn").onclick = () => {
  const form = $("#folders form");
  for (const set of Object.keys(SETS)) form.elements[set].value = state.folders[set] || "";
  form.elements.extra.value = state.extraFolders.join("\n");
  form.elements.output.value = state.output;
  $("#folders .error").textContent = "";
  $("#folders").showModal();
};
$("#folders form").onsubmit = async e => {
  if (e.submitter.value !== "save") return;
  e.preventDefault();
  say("Reading folders…");
  try {
    await post("/api/folders", Object.fromEntries(new FormData(e.target)));
    $("#folders").close();
    await load();
  } catch (err) { $("#folders .error").textContent = err.message; }
};
const resetView = () => { Object.assign(view, { x: 0, y: 0, z: 1 }); applyView(); };
// Picks up files added to the folders while you were away from the page.
const refresh = async () => { try { await post("/api/rescan", {}); await load(); } catch (e) { say(e.message); } };
addEventListener("focus", () => { if (!document.querySelector("dialog[open]")) refresh(); });
// Keeps the rows from being scrolled out of sight.
function keepInView() {
  const box = $("#canvas"), world = $("#world");
  view.x = Math.min(0, Math.max(view.x, Math.min(0, box.clientWidth - world.offsetWidth * view.z)));
  view.y = Math.min(0, Math.max(view.y, Math.min(0, box.clientHeight - world.offsetHeight * view.z)));
}
$("#only-new").onchange = render;
let typing;
$("#search").oninput = () => { clearTimeout(typing); typing = setTimeout(() => { render(); resetView(); }, 200); };
$("#category").onchange = async () => { await load(); resetView(); };
// Only matching needs Claude, so sign-in is checked here and not when the app opens.
async function claudeReady() {
  say("Checking Claude sign-in…");
  const { status } = await api("/api/claude");
  say("");
  if (status === "ready") return true;
  if (status === "missing")
    alert("Claude Code is not installed. In a terminal run:\n\nwinget install --id Anthropic.ClaudeCode -e\n\nThen close this app and start it again.");
  else if (confirm("You are not signed in to Claude. Open the sign-in page now?")) {
    await post("/api/claude/login", {});
    alert("Finish signing in, then try again.");
  }
  return false;
}

$("#match-start").onclick = async () => {
  try { if (!await claudeReady()) return; } catch (e) { return alert(e.message); }
  const { pending, perRequest } = state;
  if (confirm(`Check ${pending} photos for ${chosen()}? This sends them to Claude in about ${Math.ceil(pending / perRequest)} requests, using your Claude plan.`))
    act("/api/match/start", { category: chosen() });
};
$("#generate").onclick = async () => {
  try {
    if (!await claudeReady()) return;
    const codes = [...selected];
    if (!confirm(`Make ${codes.length} mockup(s)? This uses your Claude plan and your Gemini image quota.`)) return;
    await post("/api/generate", { codes });
    selected.clear();
    countSelected();
    await load();
  } catch (e) { alert(e.message); }
};
$("#select-all").onchange = e => {
  for (const code of shownCodes) e.target.checked ? selected.add(code) : selected.delete(code);
  render();
};
$("#prompt-copy").onclick = async () => {
  await navigator.clipboard.writeText($("#prompt-text").value);
  $("#prompt-copy").textContent = "Copied";
};
$("#copy-many").onclick = showMany;
$("#gen-stop").onclick = () => act("/api/generate/stop", {});
$("#style-btn").onclick = () => {
  const form = $("#style form");
  for (const name of ["look", "surfaces", "prop"]) form.elements[name].value = state.style[name];
  $("#style .error").textContent = "";
  $("#style").showModal();
};
$("#style form").onsubmit = async e => {
  if (e.submitter.value !== "save") return;
  e.preventDefault();
  try {
    await post("/api/style", Object.fromEntries(new FormData(e.target)));
    $("#style").close();
    await load();
  } catch (err) { $("#style .error").textContent = err.message; }
};
$("#match-stop").onclick = () => act("/api/match/stop", {});
$("#confirm-sure").onclick = () => act("/api/match/confirm-sure", { category: chosen() });
$("#help-btn").onclick = () => { $("#help-body").replaceChildren(guide()); $("#help").showModal(); };
$("#v-close").onclick = () => $("#viewer").close();
$("#v-approve").onclick = () => decide("approved");
$("#v-reject").onclick = () => decide("rejected");

// The buttons zoom around the middle of the canvas.
function zoomTo(level) {
  const box = $("#canvas"), z = Math.min(4, Math.max(0.15, level));
  const x = box.clientWidth / 2, y = box.clientHeight / 2;
  view.x = x - (x - view.x) * z / view.z;
  view.y = y - (y - view.y) * z / view.z;
  view.z = z;
  keepInView();
  applyView();
}
$("#zoom-in").onclick = () => zoomTo(view.z * 1.25);
$("#zoom-out").onclick = () => zoomTo(view.z / 1.25);
$("#zoom-level").onclick = () => zoomTo(1);
panZoom($("#canvas"), view, applyView, keepInView);
refresh();
