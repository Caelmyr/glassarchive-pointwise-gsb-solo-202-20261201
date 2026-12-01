"use strict";

const element = id => document.getElementById(id);
const state = { workspaces: [], captures: [], survey: null, current: null, spots: [], tools: {}, points: [], pixel: null, results: [], active: null, tab: "measure", batch: null,
  reshoot: { mode: "gap", gap: [], ruler: [], tags: [], preview: null, choice: "precision", jobs: [], job: null } };
const labels = {
  minimum_cover:"Required coverage", min_coverage:"Required scale support",
  minimum_support:"Required image support", blue_trace_threshold:"Blue trace-cue threshold",
  half_width_mm:"Sample half-width (mm)", spacing_mm:"Station spacing (mm)",
  min_change:"Minimum crossing contrast", shift_x:"Horizontal shift (px)", shift_y:"Vertical shift (px)",
  second_shift_x:"Second photo horizontal shift (px)", second_shift_y:"Second photo vertical shift (px)",
  overlap_difference:"Overlap light difference", dark_limit:"Maximum lead luminance",
  colour_span:"Maximum lead colour span", backlight_min:"Minimum transmitted opening cue",
  reflection_max:"Maximum reflected opening cue", change_delta:"Minimum Lab difference",
  paint_luma:"Maximum painted cue luminance", paint_chroma:"Minimum painted cue chroma",
  cell_px:"Section cell size (px)", rim_px:"Optical border width (px)", minimum_light:"Minimum original light",
  descriptor:"Image cue", radius:"Sampling radius (px)", gain_limit:"Maximum channel gain",
  max_conflict:"Maximum luminance difference", delta_light:"Luminance change limit",
  footprint_px:"Search footprint (px)", minimum_pixels:"Minimum pixels", reference_area_mm2:"Known area (mm²)",
  magenta_floor:"Copper tone colour cue", cyan_floor:"Cyan contrast", threshold_margin:"Cue ambiguity",
  minimum_clearance_mm:"Minimum image margin (mm)", maximum_blue_trace_cue:"Maximum blue trace cue",
};
const palettes = {
  vitrail:"linear-gradient(90deg,#171e35,#3b426d,#836598,#c490ad,#fbddb5)",
  icefire:"linear-gradient(90deg,#0a2953,#61b4de,#f5f6f1,#bb3a45,#5b0a21)",
  gray:"linear-gradient(90deg,#161719,#f8f8f8)",
  moss:"linear-gradient(90deg,#0a181a,#167053,#abc069,#f9efa7)",
};
const tabs = ["measure", "results", "reshoot", "exchange"];

const fetchJSON = async (url, opts = {}) => {
  const response = await fetch(url, opts);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "The request did not complete.");
  return data;
};
const json = (body, method = "POST") => ({ method, headers: {"Content-Type":"application/json"}, body: JSON.stringify(body) });
const capURL = (id, suffix) => "/api/captures/" + id + "/" + suffix;
const resURL = (id, suffix = "") => "/api/results/" + id + (suffix ? "/" + suffix : "");
const surveyURL = (suffix = "") => "/api/workspaces/" + state.survey.id + (suffix ? "/" + suffix : "");
const operation = () => element("operation").value;
const op = () => state.tools[operation()];
const make = (tag, text, className) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
};
const itemLabel = (key) => labels[key] || key.replaceAll("_", " ");
const valueLabel = value => value === null || value === undefined ? "—" : typeof value === "boolean" ? (value ? "Yes" : "No") : typeof value === "object" ? JSON.stringify(value) : String(value);
const err = error => notice(error.message, true);

function notice(value, error = false) {
  element("notice").textContent = value;
  element("notice").classList.toggle("error", error);
}
function longDate(value) {
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? String(value) : date.toLocaleString([], {hour12:false});
}
function option(value, title) {
  const item = make("option", title);
  item.value = value;
  return item;
}
function settings(values) {
  return new URLSearchParams(values).toString();
}
function setTools(tools) {
  state.tools = tools;
  const groups = new Map();
  const options = [];
  for (const [id, tool] of Object.entries(tools)) {
    if (!groups.has(tool.group)) {
      const group = make("optgroup");
      group.label = tool.group;
      groups.set(tool.group, group);
      options.push(group);
    }
    groups.get(tool.group).append(option(id, tool.title));
  }
  const selector = element("operation");
  selector.replaceChildren(...options);
  if (tools["lead-network"]) selector.value = "lead-network";
}
async function listSurveys() {
  const data = await fetchJSON("/api/workspaces");
  state.workspaces = data.workspaces;
  const picker = element("survey-select");
  picker.replaceChildren(option("", "Choose a survey"), ...data.workspaces.map(item => option(item.id, item.title)));
  if (state.survey) picker.value = state.survey.id;
}
async function loadSurvey(id, selected) {
  const data = await fetchJSON("/api/workspaces/" + id);
  state.survey = data.workspace;
  state.captures = data.captures;
  state.current = null;
  state.active = null;
  state.spots = [];
  element("survey-select").value = id;
  element("survey-title").textContent = data.workspace.title;
  element("survey-location").textContent = data.workspace.location || "Local survey";
  element("upload-capture").disabled = false;
  element("saved-detail").hidden = true;
  resetMarks();
  resetReshootMarks();
  paintCaptures();
  if (state.captures.length) {
    await selectCapture(state.captures.find(item => item.id === selected) || state.captures[0], Boolean(selected));
  } else {
    element("download-native-photo").hidden = true;
    element("figure").hidden = true;
    element("empty-view").hidden = false;
    element("capture-name").textContent = "Panel viewer";
    element("capture-info").textContent = "Import a panel photograph and its measured support mask.";
    updateFields();
  }
  await listFindings();
  remember();
}
function remember() {
  if (state.survey) localStorage.setItem("glassarchive-last", JSON.stringify({survey:state.survey.id,capture:state.current?.id}));
}
function paintCaptures() {
  const current = state.current?.id;
  const list = state.captures.map(item => {
    const button = make("button", undefined, "capture-button");
    button.type = "button";
    button.setAttribute("aria-pressed", String(item.id === current));
    const preview = make("img");
    preview.alt = "";
    preview.loading = "lazy";
    preview.src = capURL(item.id, "view.png") + "?view=original";
    const desc = make("span");
    const name = make("strong", item.measurement.name);
    const timestamp = make("small", item.measurement.captured_at.substring(11,16) + " UTC · " + item.width + "×" + item.height);
    desc.append(name, timestamp);
    button.append(preview, desc);
    button.addEventListener("click", () => selectCapture(item).catch(err));
    return button;
  });
  element("capture-list").replaceChildren(...list);
}
async function selectCapture(item, keepTab = false) {
  state.current = item;
  resetMarks();
  paintCaptures();
  element("capture-name").textContent = item.measurement.name;
  const phase = item.measurement.stage === "unrecorded" ? "" : " · " + item.measurement.stage;
  const light = item.measurement.light_mode === "unrecorded" ? "" : " · " + item.measurement.light_mode + phase;
  element("capture-info").textContent = longDate(item.measurement.captured_at) + light + " · " + item.measurement.mm_per_pixel + " mm/px · " + Math.round(item.valid_fraction * 100) + "% valid" + (item.measurement.synthetic ? " · Synthetic exercise" : "");

  element("empty-view").hidden = true;
  element("figure").hidden = false;
  updateFields();
  if (!keepTab) showTab("measure");
  await Promise.all([paintView(), listSpots(), paintReshootView()]);
  remember();
}
async function paintView() {
  const item = state.current;
  if (!item) return;
  element("download-native-photo").href = capURL(item.id,"data/supplied");
  element("download-native-photo").hidden = false;
  const view = element("view-style").value;
  const palette = element("palette").value;
  const response = await fetch(capURL(item.id,"view.png") + "?" + settings({view,palette}));
  if (!response.ok) throw new Error("The selected frame could not be displayed.");
  const blob = await response.blob();
  if (state.current?.id !== item.id || view !== element("view-style").value || palette !== element("palette").value) return;
  const image = element("capture-image");
  const fresh = URL.createObjectURL(blob);
  if (image.dataset.blob) URL.revokeObjectURL(image.dataset.blob);
  image.dataset.blob = fresh;
  image.src = fresh;
  const lower = response.headers.get("X-Display-Lower"), upper = response.headers.get("X-Display-Upper");
  element("scale-left").textContent = lower === null ? (view === "support" ? "Detector support" : "Original image") : lower + " luminance";
  element("scale-right").textContent = upper === null ? "" : upper;
  element("gradient").hidden = lower === null;
  element("gradient").style.background = palettes[palette];
  drawOverlay();
}
function resetMarks() {
  state.points = [];
  state.pixel = null;
  element("clear-marks").disabled = true;
  element("save-spot").disabled = true;
  element("point-reading").textContent = "";
  element("marks-status").textContent = "";
  drawOverlay();
}
function drawOverlay() {
  const canvas = element("overlay");
  const active = state.current;
  if (!active) return;
  canvas.width = active.width;
  canvas.height = active.height;
  const context = canvas.getContext("2d");
  context.clearRect(0, 0, canvas.width, canvas.height);
  if (!state.points.length) return;
  const coords = state.points;
  context.strokeStyle = "#ecf4c2";
  context.fillStyle = "#e9d48d55";
  context.lineWidth = Math.max(1, canvas.width / 450);
  context.beginPath();
  context.moveTo(coords[0][0], coords[0][1]);
  for (const [x,y] of coords.slice(1)) context.lineTo(x,y);
  if (op()?.drawing === "polygon" && coords.length >= 3) {
    context.closePath();
    context.fill();
  }
  context.stroke();
  for (const [x,y] of coords) {
    context.fillStyle = "#faeec7";
    context.beginPath();
    context.arc(x,y,Math.max(2,canvas.width / 200),0,2*Math.PI);
    context.fill();
  }
}
function pointer(event) {
  const bounds = element("overlay").getBoundingClientRect();
  const item = state.current;
  if (!item || !bounds.width || !bounds.height) return null;
  const x = Math.max(0, Math.min(item.width - 1, Math.floor((event.clientX - bounds.left) * item.width / bounds.width)));
  const y = Math.max(0, Math.min(item.height - 1, Math.floor((event.clientY - bounds.top) * item.height / bounds.height)));
  return [x,y];
}
async function pick(event) {
  const item = state.current;
  const mark = pointer(event);
  if (!mark || !item) return;
  state.pixel = mark;
  if (op().drawing !== "none") {
    if ((op().drawing === "pair" && state.points.length === 2) || op().drawing === "point") state.points = [];
    if (state.points.length < 24) state.points.push(mark);
    element("clear-marks").disabled = !state.points.length;
    element("marks-status").textContent = state.points.length + (state.points.length === 1 ? " mark" : " marks");
    drawOverlay();
  }
  await readNativePoint(item,mark);
}
async function readNativePoint(item,mark) {
  const observed = await fetchJSON(capURL(item.id,"read") + "?" + settings({x:mark[0],y:mark[1]}));
  if (state.current?.id !== item.id || state.pixel !== mark) return;
  element("point-reading").textContent = "Pixel " + mark.join(", ") + " · " + (observed.centre_rgb === null ? "Unmeasured" : "RGB " + observed.centre_rgb.join(" / "));
  element("save-spot").disabled = !observed.valid;
}
async function listSpots() {
  const item = state.current;
  if (!item) {
    element("spots").replaceChildren();
    return;
  }
  const data = await fetchJSON(capURL(item.id,"spots"));
  if (state.current?.id !== item.id) return;
  state.spots = data.spots;
  const sheet = element("spot-contact");
  sheet.hidden = !state.spots.length;
  sheet.href = capURL(item.id,"spot-sheet.png");
  element("spots").replaceChildren(...data.spots.map(spot => {
    const marker = make("div", spot.title, "spot-item");
    marker.append(make("small", spot.x + ", " + spot.y + " · " + "RGB " + valueLabel(spot.observed.median_rgb)));
    return marker;
  }));
}
function configureField(key, initial) {
  const label = make("label", itemLabel(key), "field");
  const options = {descriptor:["blue_trace","copper_tone","shade"], model:["translation","rigid","affine"], palette:Object.keys(palettes)};
  const entry = options[key] ? make("select") : make("input");
  if (options[key]) entry.append(...options[key].map(value => option(value,value)));
  if (typeof initial === "number") {
    entry.type = "number";
    entry.step = "any";
  }
  entry.value = initial;
  entry.dataset.parameter = key;
  label.append(entry);
  return label;
}
function updateFields() {
  const tool = op();
  if (!tool) return;
  const instructions = {
    polygon:"Click three or more vertices to draw a measurement area. No marks selects the full frame.",
    line:"Click along the trace to add vertices. No marks uses the suggested line.",
    pair:"Click the two required locations on the image.",
    point:"Choose the measured source pixel.",
    none:"Click a pixel for a RGB reading.",
  };
  element("drawing-instructions").textContent = {
    "lead-width":"Mark two endpoints along the visible lead centre. Widths are sampled across that line.",
    "glass-loss":"Choose transmitted light first and reflected light as the second photograph.",
    "repair-compare":"Start on a before photograph and select an after photograph under the same light.",
  }[operation()] || instructions[tool.drawing];
  element("parameter-fields").replaceChildren(...Object.entries(tool.defaults).map(([field, value]) => configureField(field,value)));
  element("advanced").value = "";
  const area = [[84,202],[177,180],[271,118],[360,86],[449,118],[543,180],[636,202],[636,441],[84,441]];
  const examples = {
    overlap: {tiles:[{x:0,y:0},{x:25,y:3}]},
    classify:{training:[{land:"blue_trace",points:[[36,58],[52,58],[52,74],[36,74]]},
                        {land:"copper_tone",points:[[253,58],[272,58],[272,74],[253,74]]}]},
    scale:{references:[{points:[[533,480],[653,480]],length_mm:28.8}]},
    "lead-network":{points:area},
    "lead-width":{points:[[360,267],[360,430]]},
    "pane-inventory":{points:area},
    "dual-coverage":{points:[[100,179],[632,179],[632,438],[100,438]]},
    "glass-loss":{points:[[198,310],[262,310],[262,375],[198,375]]},
    "repair-compare":{points:[[198,310],[262,310],[262,375],[198,375]],shift_x:-3,shift_y:2},
    "paint-ledger":{points:[[104,266],[182,266],[182,371],[104,371]]},
  };
  element("advanced").placeholder = JSON.stringify(examples[operation()] || {});
  configureControlPatches(state.current?.measurement.synthetic && examples[operation()]);
  const others = state.captures.filter(item => item.id !== state.current?.id);
  const extra = element("other-captures");
  if (tool.maximum === 2) {
    const choice = make("select");
    choice.id = "secondary";
    choice.append(option("","Choose a capture"), ...others.map(x => option(x.id,x.measurement.name)));
    const paired = others.find(item => {
      const source = state.current?.measurement;
      if (!source) return false;
      if (operation() === "glass-loss") return item.measurement.stage === source.stage && item.measurement.light_mode === "reflected";
      if (operation() === "repair-compare") return item.measurement.stage === "after" && item.measurement.light_mode === source.light_mode;
      return false;
    });
    if (paired) choice.value = paired.id;
    const label = make("label","Second capture");
    label.append(choice);
    extra.replaceChildren(label);
  } else if (tool.maximum > 2) {
    const listing = make("div", undefined, "check-list");
    for (const item of others) {
      const label = make("label", item.measurement.name, "check");
      const check = make("input");
      check.value = item.id;
      check.type = "checkbox";
      check.className = "timed-choice";
      label.prepend(check);
      listing.append(label);
    }
    extra.replaceChildren(make("p","Additional captures"), listing);
  } else {
    extra.replaceChildren();
  }
  element("preview").disabled = !state.current;
  element("save").disabled = !state.current;
  element("analysis-result").hidden = true;
}
function configureControlPatches(example) {
  const container = element("control-patches");
  container.replaceChildren();
  container.hidden = !example;
  if (!example) return;
  const demo = make("button", "Load exercise positions");
  demo.type = "button";
  demo.addEventListener("click", () => {
    element("advanced").value = JSON.stringify(example,null,2);
    element("clear-marks").click();
    notice("Exercise positions loaded.");
  });
  container.append(demo);
}

function inputForMeasurement(save) {
  const selected = state.current;
  const tool = op();
  if (!selected) throw new Error("Choose a capture first.");
  const captures = [selected.id];
  if (tool.maximum === 2 && element("secondary")?.value) captures.push(element("secondary").value);
  if (tool.maximum > 2) captures.push(...Array.from(document.querySelectorAll(".timed-choice:checked")).map(item => item.value));
  const params = {};
  for (const input of document.querySelectorAll("[data-parameter]")) {
    if (!input.value) continue;
    params[input.dataset.parameter] = input.type === "number" ? Number(input.value) : input.value;
  }
  const custom = element("advanced").value.trim();
  if (custom || ["overlap","classify","scale"].includes(operation())) {
    const advanced = JSON.parse(custom || element("advanced").placeholder);
    if (!advanced || typeof advanced !== "object" || Array.isArray(advanced)) throw new Error("Advanced parameters must be a JSON object.");
    Object.assign(params, advanced);
  }
  if (state.points.length) {
    if (tool.drawing === "pair" && state.points.length !== 2) throw new Error("Mark two locations on the image.");
    if (tool.drawing === "line" && state.points.length < 2) throw new Error("Mark at least two profile points.");
    if (tool.drawing === "polygon" && state.points.length < 3) throw new Error("Mark at least three polygon vertices.");
    if (tool.drawing === "pair") params.markers = state.points;
    else if (tool.drawing === "point") [params.x,params.y] = state.points[0];
    else if (tool.drawing !== "none") params.points = state.points;
  }
  if (captures.length < tool.minimum) throw new Error("Select at least " + tool.minimum + " captures.");
  return { operation:operation(), captures, params, save };
}
function metrics(target, statistics) {
  const stats = make("div",undefined,"metrics");
  for (const [name,value] of Object.entries(statistics || {})) {
    const metric = make("div", undefined, "metric");
    metric.append(make("strong",valueLabel(value)), make("small",itemLabel(name)));
    stats.append(metric);
  }
  target.replaceChildren(stats);
}
function profileChart(item) {
  const values =  item.blue_trace_cue || item.reference_blue_trace_cue || item.luminance;
  if (!Array.isArray(values)) return null;
  const finite = values.filter(x => x !== null);
  if (!finite.length) return null;
  const canvas = make("canvas",undefined,"profile-chart");
  canvas.width = 360;
  canvas.height = 120;
  const draw = canvas.getContext("2d");
  const min = Math.min(...finite), max = Math.max(...finite);
  draw.strokeStyle = "#a9e5ae";
  draw.lineWidth = 1.7;
  draw.beginPath();
  let pen = false;
  for (const [index,value] of values.entries()) {
    if (value === null) {pen = false; continue;}
    const x = 8 + index / Math.max(1, values.length - 1) * 344;
    const y = 109 - (value - min) / Math.max(0.01,max - min) * 98;
    if (!pen) draw.moveTo(x,y);
    else draw.lineTo(x,y);
    pen = true;
  }
  draw.stroke();
  return canvas;
}
function reportData(target, report) {
  const result = [];
  if (report.legend) result.push(make("p",report.legend));
  if (report.decision?.reason) result.push(make("p",report.decision.reason));
  if (report.profile) {
    const profile = profileChart(report.profile);
    if (profile) result.push(profile);
  }
  for (const [key, rows] of Object.entries(report)) {
    if (key === "captures" || !Array.isArray(rows) || !rows.length || Array.isArray(rows[0]) || typeof rows[0] !== "object") continue;
    const detail = make("details",undefined,"data-block");
    const summary = make("summary",itemLabel(key) + " · " + rows.length);
    const content = make("div",undefined,"table-scroll");
    const table = make("table");
    const header = make("tr");
    const cols = Object.keys(rows[0]);
    header.append(...cols.map(name => make("th",itemLabel(name))));
    table.append(header);
    for (const row of rows.slice(0, 120)) {
      const tr = make("tr");
      tr.append(...cols.map(name => make("td",valueLabel(row[name]))));
      table.append(tr);
    }
    content.append(table);
    detail.append(summary,content);
    result.push(detail);
  }
  target.replaceChildren(...result);
}
async function measure(save) {
  const body = inputForMeasurement(save);
  notice(save ? "Saving finding…" : "Measuring…");
  element("save").disabled = element("preview").disabled = true;
  try {
    const response = await fetchJSON(surveyURL("measure"), json(body));
    const report = response.report;
    element("analysis-result").hidden = false;
    element("analysis-title").textContent = report.title;
    metrics(element("analysis-stats"), report.statistics);
    reportData(element("analysis-details"), report);
    notice(save ? "Finding saved." : "Measurement complete.");
    if (save) {
      await listFindings();
      await showFinding(response.id);
      showTab("results");
    }
  } finally {
    element("save").disabled = element("preview").disabled = !state.current;
  }
}
function showTab(key) {
  state.tab = key;
  for (const tab of tabs) {
    element(tab + "-panel").hidden = tab !== key;
    if (tab === key) element(tab + "-tab").setAttribute("aria-current", "page");
    else element(tab + "-tab").removeAttribute("aria-current");
  }
}
async function listFindings() {
  if (!state.survey) return;
  const data = await fetchJSON(surveyURL("results"));
  state.results = data.results;
  element("result-count").textContent = data.results.length || "";
  paintFindings();
}
function paintFindings() {
  const choices = state.results.map(item => {
    const button = make("button",item.title + (item.review ? " · " + item.review.status : ""));
    button.setAttribute("aria-pressed", String(item.id === state.active?.id));
    button.addEventListener("click", () => showFinding(item.id).catch(err));
    return button;
  });
  element("saved-list").replaceChildren(...choices.length ? choices : [make("p","No findings have been saved.")]);
  element("exchange-items").replaceChildren(...state.results.map(item => {
    const label = make("label",item.title,"check");
    const checkbox = make("input");
    checkbox.type = "checkbox";
    checkbox.value = item.id;
    label.prepend(checkbox);
    return label;
  }));
}
async function showFinding(id) {
  const [data, layers] = await Promise.all([fetchJSON(resURL(id)),fetchJSON(resURL(id,"layers"))]);
  state.active = data;
  element("saved-detail").hidden = false;
  element("saved-title").textContent = data.report.title;
  element("saved-info").textContent = longDate(data.created_at) + " · " + data.report.unit + " · " + data.report.captures.map(cap => cap.name).join(", ");
  element("result-layer").replaceChildren(option("none","Measurements only"), ...layers.layers.map(layer => option(layer,itemLabel(layer))));
  if (layers.layers.includes(data.report.default_layer)) element("result-layer").value = data.report.default_layer;
  element("table-choice").replaceChildren(...data.tables.map(table => option(table,itemLabel(table))));
  element("eligible").textContent = data.review.eligibility.reason;
  element("verify-result").disabled = !data.review.eligibility.eligible;
  element("status-history").replaceChildren(...data.review.history.map(row => make("p",row.status + " · " + row.reviewer + " · " + longDate(row.recorded_at) + (row.note ? " · " + row.note : ""))));
  metrics(element("saved-stats"), data.report.statistics);
  reportData(element("saved-data"), data.report);
  updateEvidenceLinks();
  paintFindings();
}
function updateEvidenceLinks() {
  const id = state.active?.id;
  if (!id) return;
  const layer = element("result-layer").value;
  const selected = {layer};
  element("saved-image").src = resURL(id,"view.png") + "?" + settings(selected);
  element("download-plate").href = resURL(id,"plate.png") + "?" + settings(selected);
  element("download-grid").href = resURL(id,"grid.csv");
  element("download-table").href = resURL(id,"table.csv") + "?" + settings({name:element("table-choice").value});
}
async function review(status) {
  const data = state.active;
  if (!data) return;
  const payload = {
    status, revision:data.review.decision?.revision || 0, reviewer:element("reviewer").value,
    note:element("review-note").value,
  };
  await fetchJSON(resURL(data.id,"review"),json(payload));
  await listFindings();
  await showFinding(data.id);
  notice("Inspection decision saved.");
}
async function saveBundle() {
  if (!state.survey) return;
  const ids = Array.from(element("exchange-items").querySelectorAll(":checked")).map(input => input.value);
  if (!ids.length) throw new Error("Mark the findings to include first.");
  const response = await fetch(surveyURL("exchange"), json({results:ids,include_captures:element("with-original").checked}));
  if (!response.ok) throw new Error((await response.json()).error);
  await saveDownload(response,"glassarchive-evidence.zip");
}
async function saveDownload(response, name) {
  const anchor = make("a");
  const href = URL.createObjectURL(await response.blob());
  anchor.href = href;
  anchor.download = name;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(href),3000);
}
const on = (id,event,handler) => element(id).addEventListener(event,handler);
const click = (id,action) => on(id,"click",() => Promise.resolve().then(action).catch(err));
const submit = (id,action) => on(id,"submit",ev => {ev.preventDefault(); Promise.resolve().then(() => action(ev)).catch(err);});
on("overlay","pointermove",ev => {
  const point = pointer(ev);
  if (point) element("cursor-position").textContent = "x " + point[0] + " · y " + point[1];
});
on("overlay","click",ev => pick(ev).catch(err));
on("capture-image","load",drawOverlay);
on("reshoot-image","load",drawReshootOverlay);
on("reshoot-overlay","click",ev => { try { pickReshootPoint(ev); } catch (e) { err(e); }});
document.querySelectorAll("#reshoot-mark-buttons [data-mark]").forEach(button => {
  button.addEventListener("click", () => {
    state.reshoot.mode = button.dataset.mark;
    document.querySelectorAll("#reshoot-mark-buttons [data-mark]").forEach(b => b.classList.toggle("mark-active", b === button));
  });
});
click("reshoot-clear", resetReshootMarks);
click("reshoot-preview", previewReshoot);
click("reshoot-issue", issueReshoot);
submit("acceptance-form", submitAcceptance);
on("operation","change",() => {resetMarks(); updateFields();});
on("survey-select","change",ev => {if (ev.target.value) loadSurvey(ev.target.value).catch(err);});
on("view-style","change",() => paintView().catch(err));
on("palette","change",() => paintView().catch(err));
on("result-layer","change",updateEvidenceLinks);
on("table-choice","change",updateEvidenceLinks);
click("clear-marks",resetMarks);
click("open-demo",async () => {
  notice("Opening the sample panel…");
  const survey = await fetchJSON("/api/workspaces/demo",json({}));
  await listSurveys();
  await loadSurvey(survey.id);
  notice("Sample panel ready.");
});
click("new-survey",() => element("survey-dialog").showModal());
click("upload-capture",() => element("upload-dialog").showModal());
click("save-spot",() => element("spot-dialog").showModal());
for (const key of tabs) click(key + "-tab", async () => {
  showTab(key);
  if (key === "reshoot") {
    await paintReshootView();
    await listReshootJobs();
  }
});
for (const button of document.querySelectorAll("[data-close]")) button.addEventListener("click",() => element(button.dataset.close).close());
click("preview",() => measure(false));
click("save",() => measure(true));
click("retake-result",() => review("retake"));
click("reproduce-result",async () => {
  if (!state.active) return;
  const data = await fetchJSON(resURL(state.active.id,"reproduce"),json({}));
  notice(data.match ? "The rerun matches the saved report and all measurement planes." : "One or more saved measurements differ from a rerun.", !data.match);
});
click("export-exchange",saveBundle);
click("export-field-sheet",async () => {
  if (!state.survey) return;
  const ids = Array.from(element("exchange-items").querySelectorAll(":checked")).map(input => input.value);
  if (!ids.length) throw new Error("Mark the findings to include first.");
  const response = await fetch(surveyURL("field-sheet.pdf"),json({results:ids}));
  if (!response.ok) throw new Error((await response.json()).error);
  await saveDownload(response,"glassarchive-field-sheet.pdf");
});
submit("batch-form",async () => {
  if (!state.survey) throw new Error("Open the target survey first.");
  const form = element("batch-form");
  const data = await fetchJSON(surveyURL("intake/preview"),{method:"POST",body:new FormData(form)});
  state.batch = {survey:state.survey.id, file:form.elements.bundle.files[0], checksum:data.checksum};
  element("batch-verification").replaceChildren(
    make("p",data.title + " · " + data.count + " capture(s)"),
    ...data.captures.map(item => make("p",item.name + " · " + item.measured_pixels + " measured pixels"))
  );
  element("batch-commit").disabled = false;
});
click("batch-commit",async () => {
  const form = element("batch-form");
  const batch = state.batch;
  if (!state.survey || !batch || batch.survey !== state.survey.id || batch.file !== form.elements.bundle.files[0]) {
    throw new Error("Preview the selected capture archive in this survey first.");
  }
  const body = new FormData(form);
  body.set("checksum",batch.checksum);
  const data = await fetchJSON(surveyURL("intake/commit"),{method:"POST",body});
  await loadSurvey(state.survey.id);
  element("batch-commit").disabled = true;
  notice(data.previously_imported ? "This capture archive was previously imported." : "Capture archive imported.");
});
submit("survey-form",async () => {
  const form = element("survey-form");
  const survey = await fetchJSON("/api/workspaces",json(Object.fromEntries(new FormData(form))));
  element("survey-dialog").close();
  form.reset();
  await listSurveys();
  await loadSurvey(survey.id);
});
submit("upload-form",async () => {
  if (!state.survey) return;
  const form = element("upload-form");
  const item = await fetchJSON(surveyURL("captures"),{method:"POST",body:new FormData(form)});
  element("upload-dialog").close();
  form.reset();
  await listSurveys();
  await loadSurvey(state.survey.id,item.id);
  notice("Capture saved.");
});
submit("spot-form",async () => {
  if (!state.current || !state.pixel) return;
  const form = element("spot-form");
  const body = Object.fromEntries(new FormData(form));
  [body.x,body.y] = state.pixel;
  await fetchJSON(capURL(state.current.id,"spots"),json(body));
  element("spot-dialog").close();
  form.reset();
  await listSpots();
});
submit("review-form",() => review("verified"));
submit("check-exchange",async () => {
  const form = element("check-exchange");
  const response = await fetchJSON("/api/exchange/verify",{method:"POST",body:new FormData(form)});
  element("restore-exchange").hidden = !response.originals.every(item => item.original_included);
  element("exchange-verification").replaceChildren(
    make("p",response.survey + " · " + response.results.length + " findings · all declared checksums verified."),
    ...response.originals.map(item => make("p",item.name + " · " + (item.original_included ? "Original plane checked" : "Reference only")))
  );
});
click("restore-exchange",async () => {
  const form = element("check-exchange");
  const data = await fetchJSON("/api/exchange/restore",{method:"POST",body:new FormData(form)});
  await listSurveys();
  await loadSurvey(data.survey.id);
  notice("Restored " + data.results + " findings for independent review.");
});
// ---------------------------------------------------------------------------
// Came gap reshoot: planning, one three-tag issue, return-frame acceptance
// ---------------------------------------------------------------------------
const reshootURL = (suffix = "") => "/api/reshoots/" + (state.reshoot.job?.id ? state.reshoot.job.id + (suffix ? "/" + suffix : "") : "");

function resetReshootMarks() {
  state.reshoot.gap = [];
  state.reshoot.ruler = [];
  state.reshoot.tags = [];
  state.reshoot.preview = null;
  state.reshoot.choice = "precision";
  element("reshoot-choices").hidden = true;
  element("reshoot-notice").textContent = "";
  updateReshootMarkStatus();
  drawReshootOverlay();
}

function updateReshootMarkStatus() {
  const r = state.reshoot;
  element("reshoot-mark-status").textContent =
    `Gap ${r.gap.length} pts · ruler ${r.ruler.length}/2 · tags ${r.tags.length}`;
}

async function paintReshootView() {
  const item = state.current;
  if (!item) {
    element("reshoot-figure").hidden = true;
    element("reshoot-empty").hidden = false;
    return;
  }
  element("reshoot-empty").hidden = true;
  element("reshoot-figure").hidden = false;
  element("reshoot-image").src = capURL(item.id, "view.png") + "?view=original";
  drawReshootOverlay();
}

function drawReshootOverlay() {
  const canvas = element("reshoot-overlay");
  const item = state.current;
  if (!item) return;
  canvas.width = item.width;
  canvas.height = item.height;
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  const r = state.reshoot;
  const dot = (x, y, color) => {
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.arc(x, y, Math.max(2.5, canvas.width / 180), 0, 2 * Math.PI);
    ctx.fill();
  };
  const stroke = (points, color, close, width) => {
    if (points.length < 2) return;
    ctx.strokeStyle = color;
    ctx.lineWidth = width || Math.max(1.5, canvas.width / 300);
    ctx.beginPath();
    ctx.moveTo(points[0][0], points[0][1]);
    for (const [x, y] of points.slice(1)) ctx.lineTo(x, y);
    if (close) ctx.closePath();
    ctx.stroke();
  };
  if (r.gap.length) {
    stroke(r.gap, "#f67271", r.gap.length >= 3);
    r.gap.forEach(([x, y]) => dot(x, y, "#f67271"));
  }
  if (r.ruler.length) {
    stroke(r.ruler, "#9af597", false, 2.5);
    r.ruler.forEach(([x, y]) => dot(x, y, "#9af597"));
  }
  r.tags.forEach(([x, y], i) => {
    dot(x, y, "#fac86f");
    ctx.fillStyle = "#fac86f";
    ctx.font = `${Math.max(11, canvas.width / 55)}px sans-serif`;
    ctx.fillText(String(i + 1), x + 6, y - 6);
  });
  const selection = r.preview?.[r.choice + "_choice"];
  if (selection) {
    stroke(selection.triangle, "#fac86f", true, 2);
    const rect = selection.frame.rectangle;
    stroke(rect, "#67c4ee", true, 3);
  }
}

function reshootPointer(event) {
  const bounds = element("reshoot-overlay").getBoundingClientRect();
  const item = state.current;
  if (!item || !bounds.width || !bounds.height) return null;
  const x = Math.max(0, Math.min(item.width - 1, Math.floor((event.clientX - bounds.left) * item.width / bounds.width)));
  const y = Math.max(0, Math.min(item.height - 1, Math.floor((event.clientY - bounds.top) * item.height / bounds.height)));
  return [x, y];
}

function pickReshootPoint(event) {
  const mark = reshootPointer(event);
  if (!mark) return;
  const r = state.reshoot;
  if (r.mode === "gap") {
    if (r.gap.length >= 48) return notice("The gap polygon already has 48 vertices.");
    r.gap.push(mark);
  } else if (r.mode === "ruler") {
    if (r.ruler.length >= 2) r.ruler = [];
    r.ruler.push(mark);
  } else if (r.tags.length < 14) {
    r.tags.push(mark);
  }
  r.preview = null;
  element("reshoot-choices").hidden = true;
  updateReshootMarkStatus();
  drawReshootOverlay();
}

function reshootBody() {
  const r = state.reshoot;
  return {
    gap_polygon: r.gap,
    ruler_points: r.ruler,
    tag_candidates: r.tags.map((point, i) => ({label: "T" + (i + 1), point})),
    camera_native_frame: {
      width: Number(element("rs-frame-w").value),
      height: Number(element("rs-frame-h").value),
    },
    neighbourhood_px: Number(element("rs-neighbour").value),
    old_plate_localisation_px: Number(element("rs-old-err").value),
    return_localisation_px: Number(element("rs-new-err").value),
    scale_length_tolerance: Number(element("rs-scale-tol").value),
    maximum_relative_error: Number(element("rs-max-rel").value),
  };
}

function validateReshootMarks() {
  const r = state.reshoot;
  if (r.gap.length < 3) throw new Error("Mark the gap polygon with at least three vertices.");
  if (r.ruler.length !== 2) throw new Error("Mark the two fixed ruler endpoints.");
  if (r.tags.length < 3) throw new Error("Mark at least three placed locating tags.");
}

async function previewReshoot() {
  if (!state.current) throw new Error("Select the old reflected photograph first.");
  validateReshootMarks();
  const data = await fetchJSON(capURL(state.current.id, "reshoot/preview"), json(reshootBody()));
  state.reshoot.preview = data;
  const stats = data.statistics;
  const noticeEl = element("reshoot-notice");
  if (!stats.feasible_triples) {
    element("reshoot-choices").hidden = true;
    noticeEl.textContent = "No tag triple fits the native frame while enclosing the gap. Add wider-spaced tags or a larger native frame.";
    drawReshootOverlay();
    return;
  }
  noticeEl.textContent = `${stats.feasible_triples} of ${stats.triples_evaluated} triples are feasible; ` +
    `${stats.triples_within_error_limit} meet the relative-error limit.`;
  paintReshootChoices(data);
  element("reshoot-choices").hidden = false;
  drawReshootOverlay();
}

function choiceCard(plan, kind) {
  const card = make("label", undefined, "reshoot-option");
  if (kind === state.reshoot.choice) card.classList.add("selected");
  const budget = plan.error_budget;
  card.append(
    make("strong", kind === "precision" ? "Precision layout · most accurate ruler" : "Margin layout · most camera edge room"),
    make("span", "Tags " + plan.tags.map(t => t.label).join(" · ")),
  );
  const metricsBox = make("div", undefined, "metrics");
  for (const [name, value] of [
    ["guaranteed relative error", budget.guaranteed_relative_error],
    ["position bound (px)", budget.position_difference_bound_px],
    ["position bound (mm)", budget.position_difference_bound_mm],
    ["edge margin (px)", plan.frame.minimum_edge_margin_px],
    ["gap inside triangle", plan.gap_inside_triangle],
    ["meets error limit", plan.meets_error_limit],
  ]) {
    const cell = make("div", undefined, "metric");
    cell.append(make("strong", valueLabel(value)), make("small", name));
    metricsBox.append(cell);
  }
  card.append(metricsBox);
  const radio = make("input");
  radio.type = "radio";
  radio.name = "reshoot-choice";
  radio.checked = kind === state.reshoot.choice;
  radio.addEventListener("change", () => {
    state.reshoot.choice = kind;
    document.querySelectorAll(".reshoot-option").forEach(el => el.classList.remove("selected"));
    card.classList.add("selected");
    drawReshootOverlay();
  });
  card.prepend(radio);
  return card;
}

function paintReshootChoices(data) {
  const box = element("reshoot-options");
  box.replaceChildren(choiceCard(data.precision_choice, "precision"), choiceCard(data.margin_choice, "margin"));
}

async function issueReshoot() {
  if (!state.reshoot.preview) throw new Error("Evaluate the tag triples first.");
  const body = reshootBody();
  body.choice = state.reshoot.choice;
  body.title = element("rs-title").value || "Came gap reshoot";
  const job = await fetchJSON(capURL(state.current.id, "reshoot"), json(body));
  element("reshoot-notice").textContent = "Plan issued with three tags and one native frame. The job stays open until the return frame passes acceptance.";
  resetReshootMarks();
  await listReshootJobs();
  await showReshootJob(job.id);
}

async function listReshootJobs() {
  if (!state.survey) return;
  const data = await fetchJSON(surveyURL("reshoots"));
  state.reshoot.jobs = data.reshoots;
  const list = element("reshoot-job-list");
  if (!data.reshoots.length) {
    list.replaceChildren(make("p", "No reshoot jobs issued in this survey.", "hint"));
    return;
  }
  list.replaceChildren(...data.reshoots.map(job => {
    const button = make("button");
    const status = job.acceptance?.status || "pending";
    const badge = make("span", status, "job-status " + status);
    button.append(make("strong", job.title), badge,
      make("small", longDate(job.created_at) + " · " + job.plan.selection.tags.map(t => t.label).join(", ")));
    button.addEventListener("click", () => showReshootJob(job.id).catch(err));
    return button;
  }));
}

async function showReshootJob(id) {
  const job = await fetchJSON("/api/reshoots/" + id);
  state.reshoot.job = job;
  const detail = element("reshoot-job-detail");
  detail.hidden = false;
  const plan = job.plan;
  const budget = plan.error_budget;
  const currentStatus = job.acceptance?.status || "pending";
  const badge = make("span", currentStatus, "job-status " + currentStatus);
  const img = make("img");
  img.alt = "Issued plan over the old plate";
  img.src = "/api/reshoots/" + id + "/plan.png";
  const stat = (name, value) => {
    const cell = make("div", undefined, "metric");
    cell.append(make("strong", valueLabel(value)), make("small", name));
    return cell;
  };
  const metricsBox = make("div", undefined, "metrics");
  metricsBox.append(
    stat("status", job.acceptance?.status || "pending"),
    stat("native frame (px)", plan.native_frame_px.join(" × ")),
    stat("guaranteed relative error", budget.guaranteed_relative_error),
    stat("position bound (px)", budget.position_difference_bound_px),
    stat("edge margin (px)", plan.selection.frame.minimum_edge_margin_px),
    stat("revision", job.revision),
  );
  const ranges = make("p", "Old plate pixel ranges · gap " +
    JSON.stringify(plan.pixel_ranges.gap_window) + " · native frame " + JSON.stringify(plan.pixel_ranges.native_frame_window), "hint");
  const links = make("div", undefined, "downloads");
  const record = make("a", "Download job record (JSON)");
  record.href = "/api/reshoots/" + id + "/record.json";
  links.append(record);
  if (job.acceptance) {
    const accImg = make("img");
    accImg.alt = "Return frame acceptance overlay";
    accImg.src = "/api/reshoots/" + id + "/acceptance.png";
    const accText = make("p", "Acceptance: " + job.acceptance.status +
      (job.acceptance.reasons.length ? " · " + job.acceptance.reasons.join(", ") : "") +
      " · fit residuals " + valueLabel(job.acceptance.fit_residuals_px) + " px (do not reduce the propagated bound)", "hint");
    const retRanges = make("p", "Return pixel range " + JSON.stringify(job.acceptance.return_pixel_ranges.frame) +
      " · measured pixels " + job.acceptance.return_pixel_ranges.measured_pixels, "hint");
    detail.replaceChildren(make("h3", job.title), badge, img, metricsBox, ranges, accImg, accText, retRanges, links);
  } else {
    const acceptButton = make("button", "Re-check a returned native frame", "primary");
    acceptButton.addEventListener("click", () => openAcceptanceDialog(job).catch(err));
    detail.replaceChildren(make("h3", job.title), badge, img, metricsBox, ranges, acceptButton, links);
  }
  paintAcceptanceCaptureChoice();
}

function paintAcceptanceCaptureChoice() {
  const select = element("accept-capture");
  select.replaceChildren(option("", "Choose the returned capture"),
    ...state.captures.map(item => option(item.id, item.measurement.name + " · " + item.width + "×" + item.height)));
}

async function openAcceptanceDialog(job) {
  if (state.survey) {
    const data = await fetchJSON("/api/workspaces/" + state.survey.id);
    state.captures = data.captures;
  }
  paintAcceptanceCaptureChoice();
  const box = element("accept-tags");
  box.replaceChildren(...job.plan.selection.tags.map((tag, i) => {
    const row = make("div", undefined, "accept-tag-row");
    const xLabel = make("label", `Tag ${i + 1} (${tag.label}) x`);
    const xInput = document.createElement("input");
    xInput.type = "number";
    xInput.min = "0";
    xInput.step = "any";
    xInput.dataset.tag = String(i);
    xInput.dataset.axis = "x";
    xLabel.append(xInput);
    const yLabel = make("label", "y");
    const yInput = document.createElement("input");
    yInput.type = "number";
    yInput.min = "0";
    yInput.step = "any";
    yInput.dataset.tag = String(i);
    yInput.dataset.axis = "y";
    yLabel.append(yInput);
    const cropLabel = make("label", "Cropped");
    const crop = document.createElement("input");
    crop.type = "checkbox";
    crop.dataset.tag = String(i);
    crop.dataset.crop = "";
    cropLabel.append(crop);
    row.append(xLabel, yLabel, cropLabel);
    return row;
  }));
  element("acceptance-dialog").showModal();
}

async function submitAcceptance(event) {
  event.preventDefault();
  const job = state.reshoot.job;
  const captureId = element("accept-capture").value;
  if (!captureId) throw new Error("Choose the returned native-frame capture.");
  const observed_tags = [];
  for (let i = 0; i < job.plan.selection.tags.length; i += 1) {
    const crop = document.querySelector(`[data-tag="${i}"][data-crop]`).checked;
    if (crop) {
      observed_tags.push({tag_index: i, cropped: true});
      continue;
    }
    const x = document.querySelector(`[data-tag="${i}"][data-axis="x"]`).value;
    const y = document.querySelector(`[data-tag="${i}"][data-axis="y"]`).value;
    if (x === "" || y === "") throw new Error(`Enter both coordinates for tag ${i + 1}, or mark it cropped.`);
    observed_tags.push({tag_index: i, point: [Number(x), Number(y)]});
  }
  const updated = await fetchJSON("/api/reshoots/" + job.id + "/acceptance",
    json({return_capture_id: captureId, revision: job.revision, observed_tags}));
  element("acceptance-dialog").close();
  await listReshootJobs();
  await showReshootJob(updated.id);
  notice(updated.acceptance.status === "accepted"
    ? "Return frame accepted: all tags read, gap covered and the declared budget holds."
    : "Return frame kept pending: " + updated.acceptance.reasons.join(", "));
}

async function boot() {
  const toolData = await fetchJSON("/api/tools");
  setTools(toolData.tools);
  updateFields();
  await listSurveys();
  let recent = null;
  try { recent = JSON.parse(localStorage.getItem("glassarchive-last")); } catch {}
  if (recent?.survey && state.workspaces.some(item => item.id === recent.survey)) await loadSurvey(recent.survey,recent.capture);
}
boot().catch(err);
