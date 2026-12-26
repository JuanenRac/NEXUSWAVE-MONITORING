// NEXUSWAVE-MONITORING - web page. Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"use strict";

const LANGUAGES = ["en", "es", "de", "fr", "it", "ja", "zh", "pt"];
const HOURS = [1, 6, 24, 168, 720];
const $ = (id) => document.getElementById(id);
const stored = (name) => { try { return localStorage.getItem(name); } catch { return null; } };

let texts = {};
let language = stored("language") || navigator.language.slice(0, 2);
if (!LANGUAGES.includes(language)) language = "en";
let token = sessionStorage.getItem("token") || "";
let about = null; // what the service says about signing in and about who is signed in
let withKey = false;
let asking = false; // an open page where someone wants to give the administrator key
let hidden = [];
try { hidden = JSON.parse(stored("hidden") || "[]"); } catch { hidden = []; }
if (!Array.isArray(hidden)) hidden = [];
let tab = "overview";
let status = null;
let report = null;

const t = (key) => (texts[language] && texts[language][key]) || key.replace(/^[a-z]\./, "");

// Every text from the service goes in as text, never as markup.
function el(tag, attributes, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes || {})) {
    if (name === "text") node.textContent = value;
    else if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else if (value !== false) node.setAttribute(name, value === true ? "" : value);
  }
  node.append(...children.filter((child) => child !== null));
  return node;
}

const number = (value) => new Intl.NumberFormat(language, { maximumFractionDigits: 2 }).format(value);
const moment = (seconds) => new Intl.DateTimeFormat(language, { dateStyle: "short", timeStyle: "medium" }).format(seconds * 1000);
const duration = (seconds) => {
  const s = Math.round(seconds);
  return [Math.floor(s / 3600), Math.floor(s / 60) % 60, s % 60].map((part) => String(part).padStart(2, "0")).join(":");
};
const simBadge = (simulated) => (simulated ? el("span", { class: "badge sim", text: t("simulated") }) : null);
const severityBadge = (severity) => el("span", { class: `badge ${severity}`, text: t(`severity.${severity}`) });
const empty = () => el("p", { class: "empty", text: t("nothing") });

function table(headings, rows) {
  if (rows.length === 0) return empty();
  return el("div", { class: "scroll" }, el("table", {},
    el("thead", {}, el("tr", {}, ...headings.map((key) => el("th", { text: key ? t(key) : "" })))),
    el("tbody", {}, ...rows.map((row) => el("tr", {}, ...row.map((cell) =>
      cell instanceof Node ? el("td", {}, cell) : el("td", { text: cell === null ? "" : String(cell) })))))));
}

function say(key) {
  $("message").hidden = !key;
  $("message").textContent = key ? t(key) : "";
}

async function api(path, options = {}) {
  const headers = { ...(options.body ? { "content-type": "application/json" } : {}), ...(token ? { authorization: `Bearer ${token}` } : {}) };
  let response;
  try {
    response = await fetch(path, { ...options, headers });
  } catch {
    say("offline");
    throw new Error("offline");
  }
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    say(texts.en[`err.${body.error}`] ? `err.${body.error}` : "err.other");
    // A session that ended, or a key that is no longer accepted: back to signing in.
    if (token && ["wrong_token", "keys_not_accepted", "sign_in_needed"].includes(body.error)) {
      forget();
      await enter();
    }
    throw new Error(body.error);
  }
  return response;
}
const getJson = async (path) => (await api(path)).json();

function fill(select, options, keep) {
  const before = keep ?? select.value;
  select.replaceChildren(...options.map(([value, label]) => el("option", { value, text: label })));
  if (options.some(([value]) => String(value) === String(before))) select.value = before;
}

/* ---- overview and alarms ---- */

function activeTable() {
  return table(["severity", "node", "alarm", "since", ""], status.active.map((alarm) => [
    severityBadge(alarm.severity),
    alarm.node_id,
    t(`c.${alarm.code}`),
    alarm.since_s === null ? "" : moment(alarm.since_s),
    el("span", {}, alarm.silenced ? el("span", { class: "badge quiet", text: t("silenced") }) : "", " ", simBadge(alarm.simulated) || ""),
  ]));
}

function drawOverview() {
  const critical = status.active.filter((alarm) => alarm.severity === "critical").length;
  const tile = (value, key, extra = "") => el("div", { class: `tile ${extra}` }, el("b", { text: number(value) }), el("span", { text: t(key) }));
  $("summary").replaceChildren(tile(status.nodes.length, "nodes"), tile(status.active.length, "active.count", critical ? "critical" : ""),
    tile(status.silences.length, "silences.count"));
  $("active").replaceChildren(status.active.length ? el("div", { class: "panel" }, el("h2", { text: t("active.count") }), activeTable()) : "");
  const rank = (node) => (node.lost ? 0 : status.active.some((alarm) => alarm.node_id === node.node_id && alarm.severity === "critical") ? 1
    : status.active.some((alarm) => alarm.node_id === node.node_id) || node.outside.length ? 2 : 3);
  // Those that need a look first.
  $("nodes").replaceChildren(...[...status.nodes].sort((a, b) => rank(a) - rank(b) || a.node_id.localeCompare(b.node_id)).map((node) => {
    const alarms = status.active.filter((alarm) => alarm.node_id === node.node_id);
    const worst = alarms.some((alarm) => alarm.severity === "critical") ? "critical" : "warning";
    const state = node.lost ? el("span", { class: "badge critical", text: t("state.lost") })
      : alarms.length ? el("span", { class: `badge ${worst}`, text: `${alarms.length} · ${t(`severity.${worst}`)}` })
        : el("span", { class: "badge good", text: t("state.ok") });
    return el("div", { class: "card" },
      el("h3", {}, el("span", { text: node.node_id }), state),
      el("dl", {}, ...Object.entries(node.metrics).sort().flatMap(([metric, value]) =>
        [el("dt", { text: t(`m.${metric}`) }), node.outside.includes(metric)
          ? el("dd", { class: "outside", title: t("outside"), text: `▲ ${number(value)}` })
          : el("dd", { text: number(value) })])),
      el("p", { class: "hint" }, moment(node.last_s), node.lost ? ` · ${t("silent.for")} ${duration(status.now_s - node.last_s)}` : "",
        " ", simBadge(node.simulated) || ""));
  }));
  if (status.nodes.length === 0) $("nodes").replaceChildren(empty());
}

async function drawAlarms() {
  $("alarm-active").replaceChildren(activeTable());
  fill($("silence-node"), [["*", t("all")], ...status.nodes.map((node) => [node.node_id, node.node_id])]);
  fill($("silence-code"), [["*", t("all")], ...Object.keys(texts.en).filter((key) => key.startsWith("c.")).map((key) => [key.slice(2), t(key)])]);
  $("silence").hidden = !status.may.silences;
  $("silences").replaceChildren(table(["node", "alarm", "until", "reason", ""], status.silences.map((item) => [
    item.node_id === "*" ? t("all") : item.node_id,
    item.code === "*" ? t("all") : t(`c.${item.code}`),
    moment(item.until_s),
    item.reason,
    status.may.silences
      ? el("button", { type: "button", text: t("remove"), onclick: () => change(`/api/silences/${encodeURIComponent(item.id)}`, "DELETE") })
      : "",
  ])));
  fill($("log-node"), [["", t("all")], ...status.nodes.map((node) => [node.node_id, node.node_id])]);
  fill($("log-severity"), [["", t("all")], ...["info", "warning", "critical"].map((name) => [name, t(`severity.${name}`)])]);
  const { log } = await getJson(`/api/alarms/log?${logQuery()}`);
  $("alarm-log").replaceChildren(table(["severity", "node", "alarm", "since", "ended", ""], log.map((alarm) => [
    severityBadge(alarm.severity), alarm.node_id, t(`c.${alarm.code}`), moment(alarm.began_s),
    alarm.ended_s === null ? t("still.active") : moment(alarm.ended_s),
    el("span", {}, alarm.silenced ? el("span", { class: "badge quiet", text: t("silenced") }) : "", " ", simBadge(alarm.simulated) || ""),
  ])));
}

const logQuery = (extra = {}) => new URLSearchParams({ node: $("log-node").value, severity: $("log-severity").value, ...extra });

async function downloadList(path, name) {
  await save(await api(path), name);
}

/* ---- a sound and a notice of the browser for a new critical alarm: off until switched on here ---- */

let known = null; // the critical alarms already seen; null until the first look

function beep() {
  try {
    const sound = new AudioContext();
    const tone = sound.createOscillator();
    tone.frequency.value = 880;
    tone.connect(sound.destination);
    tone.start();
    tone.stop(sound.currentTime + 0.4);
    tone.onended = () => sound.close();
  } catch { /* a browser without sound */ }
}

function announce() {
  const now = status.active.filter((alarm) => alarm.severity === "critical" && !alarm.silenced);
  const keys = new Set(now.map((alarm) => `${alarm.node_id}/${alarm.code}`));
  const fresh = known === null ? [] : now.filter((alarm) => !known.has(`${alarm.node_id}/${alarm.code}`));
  known = keys;
  if (!$("notify").checked || fresh.length === 0) return;
  beep();
  if (window.Notification && Notification.permission === "granted") {
    for (const alarm of fresh.slice(0, 3)) {
      new Notification("NEXUSWAVE", { body: `${alarm.node_id}: ${t(`c.${alarm.code}`)}${alarm.simulated ? ` (${t("simulated")})` : ""}` });
    }
  }
}

async function change(path, method, body) {
  try {
    await api(path, { method, ...(body ? { body: JSON.stringify(body) } : {}) });
  } catch {
    return false;
  }
  await refresh();
  say("saved");
  return true;
}

/* ---- charts ---- */

const SVG = "http://www.w3.org/2000/svg";
function shape(tag, attributes, text) {
  const node = document.createElementNS(SVG, tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  if (text !== undefined) node.textContent = text;
  return node;
}

function drawChart(data) {
  const points = data.points;
  $("chart-title").replaceChildren(`${t(`m.${data.metric}`)} · ${data.node_id} `, simBadge(points.some((point) => point.simulated)) || "");
  $("chart-rows").replaceChildren(table(["time", "min", "mean", "max", "samples"],
    [...points].reverse().map((p) => [moment(p.t), number(p.min), number(p.mean), number(p.max), p.count])));
  $("chart-key").replaceChildren(el("span", { text: `${t("mean")} · ${t("band")}` }),
    ...(data.limits.length ? [el("span", { class: "limit", text: t("limit") })] : []));
  if (points.length === 0) {
    $("chart").replaceChildren(empty());
    return;
  }
  const width = Math.max(320, $("chart").clientWidth || 900);
  const height = 320;
  const left = 56;
  const right = 12;
  const top = 10;
  const bottom = 26;
  const values = [...points.flatMap((p) => [p.min, p.max]), ...data.limits.map((limit) => limit.value)];
  let low = Math.min(...values);
  let high = Math.max(...values);
  const pad = (high - low) * 0.08 || Math.abs(high) * 0.1 || 1;
  low -= pad;
  high += pad;
  const x = (time) => left + ((time - data.from_s) / (data.to_s - data.from_s)) * (width - left - right);
  const y = (value) => top + ((high - value) / (high - low)) * (height - top - bottom);
  const at = (time) => Math.max(left, x(time + data.step_s / 2));
  const svg = shape("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": $("chart-title").textContent });
  // Grid lines on round numbers.
  const rough = (high - low) / 4;
  const unit = 10 ** Math.floor(Math.log10(rough));
  const spacing = unit * [1, 2, 2.5, 5, 10].find((factor) => factor * unit >= rough);
  for (let i = Math.ceil(low / spacing); i * spacing <= high; i += 1) {
    const value = i * spacing;
    svg.append(shape("line", { class: "grid", x1: left, x2: width - right, y1: y(value), y2: y(value) }),
      shape("text", { x: left - 8, y: y(value) + 4, "text-anchor": "end" }, number(value)));
  }
  const long = data.to_s - data.from_s > 86400;
  const clock = new Intl.DateTimeFormat(language, long ? { month: "2-digit", day: "2-digit" } : { hour: "2-digit", minute: "2-digit" });
  const ticks = width < 560 ? 3 : 6;
  for (let i = 0; i <= ticks; i += 1) {
    const time = data.from_s + ((data.to_s - data.from_s) * i) / ticks;
    svg.append(shape("text", { x: x(time), y: height - 8, "text-anchor": i === 0 ? "start" : i === ticks ? "end" : "middle" }, clock.format(time * 1000)));
  }
  // A gap in the readings stays a gap in the line: longer than what is usual between two points of this series.
  const spacings = points.slice(1).map((point, i) => point.t - points[i].t).sort((a, b) => a - b);
  const usual = Math.max(data.step_s, spacings[Math.floor(spacings.length / 2)] || 0);
  const runs = [];
  for (const point of points) {
    const run = runs[runs.length - 1];
    if (run && point.t - run[run.length - 1].t <= usual * 2.5) run.push(point);
    else runs.push([point]);
  }
  for (const run of runs) {
    if (run.length === 1) {
      svg.append(shape("circle", { class: "dot", cx: at(run[0].t), cy: y(run[0].mean), r: 4 }));
      continue;
    }
    const upper = run.map((p) => `${at(p.t)},${y(p.max)}`);
    const lower = run.map((p) => `${at(p.t)},${y(p.min)}`).reverse();
    svg.append(shape("polygon", { class: "band", points: [...upper, ...lower].join(" ") }),
      shape("polyline", { class: "line", points: run.map((p) => `${at(p.t)},${y(p.mean)}`).join(" ") }));
  }
  for (const limit of data.limits) svg.append(shape("line", { class: "limit", x1: left, x2: width - right, y1: y(limit.value), y2: y(limit.value) }));
  const cross = shape("line", { class: "cross", y1: top, y2: height - bottom, visibility: "hidden" });
  const dot = shape("circle", { class: "dot", r: 5, visibility: "hidden" });
  svg.append(cross, dot);
  const tip = el("div", { class: "tip", hidden: true });
  svg.addEventListener("pointermove", (event) => {
    const box = svg.getBoundingClientRect();
    const px = ((event.clientX - box.left) / box.width) * width;
    const near = points.reduce((best, p) => (Math.abs(at(p.t) - px) < Math.abs(at(best.t) - px) ? p : best));
    cross.setAttribute("x1", at(near.t));
    cross.setAttribute("x2", at(near.t));
    dot.setAttribute("cx", at(near.t));
    dot.setAttribute("cy", y(near.mean));
    cross.setAttribute("visibility", "visible");
    dot.setAttribute("visibility", "visible");
    tip.hidden = false;
    tip.replaceChildren(el("div", { text: moment(near.t) }),
      ...["min", "mean", "max"].map((name) => el("div", { text: `${t(name)}: ${number(near[name])}` })));
    const shown = (at(near.t) / width) * box.width;
    tip.style.left = `${shown > box.width / 2 ? shown - tip.offsetWidth - 12 : shown + 12}px`;
    tip.style.top = "12px";
  });
  svg.addEventListener("pointerleave", () => {
    tip.hidden = true;
    cross.setAttribute("visibility", "hidden");
    dot.setAttribute("visibility", "hidden");
  });
  $("chart").replaceChildren(svg, tip);
}

async function drawCharts() {
  const { series } = await getJson("/api/series");
  fill($("chart-node"), [...new Set(series.map((item) => item.node_id))].map((node) => [node, node]));
  fill($("chart-metric"), series.filter((item) => item.node_id === $("chart-node").value).map((item) => [item.metric, t(`m.${item.metric}`)]));
  fill($("chart-hours"), HOURS.filter((hours) => hours <= Math.max(24, status.retention_hours))
    .map((hours) => [hours, new Intl.NumberFormat(language, { style: "unit", unit: hours > 24 ? "day" : "hour" }).format(hours > 24 ? hours / 24 : hours)]));
  $("chart-rows").hidden = !$("chart-table").checked;
  if (series.length === 0) {
    $("chart").replaceChildren(empty());
    return;
  }
  const query = new URLSearchParams({ node: $("chart-node").value, metric: $("chart-metric").value, hours: $("chart-hours").value });
  drawChart(await getJson(`/api/history?${query}`));
}

/* ---- reports ---- */

const PERIOD_NAMES = { day: "daily", week: "weekly", month: "monthly" };
let reports = null; // switches, stations, schedules, written files and notices

const comparing = () => $("report-view").value === "comparison";

function reportQuery(extra = {}) {
  const period = $("report-period").value;
  const date = $("report-date").value.slice(0, period === "month" ? 7 : 10);
  const station = comparing() ? "" : $("report-station").value;
  return new URLSearchParams({ period, date, ...(station ? { station } : {}), ...extra });
}
const reportPath = (extra) => `/api/${comparing() ? "compare" : "report"}?${reportQuery(extra)}`;

function reportTables() {
  return [el("h2", { text: t("readings") }),
    table(["node", "reading", "min", "mean", "max", "samples", ""], report.readings.map((r) =>
      [r.node_id, t(`m.${r.metric}`), number(r.min), number(r.mean), number(r.max), r.count, simBadge(r.simulated)])),
    el("h2", { text: t("tab.alarms") }),
    table(["severity", "node", "alarm", "raised", "active.time", ""], report.alarms.map((a) =>
      [severityBadge(a.severity), a.node_id, t(`c.${a.code}`), a.raised, duration(a.active_s), simBadge(a.simulated)]))];
}

function comparisonTables() {
  const before = (item, value) => (item.previous.has_data ? value : t("no_data"));
  const summary = report.stations.map((item) => (item.has_data
    ? [item.name, item.raised, before(item, item.previous.raised), duration(item.alarm_s), duration(item.critical_s),
      duration(item.lost_s), simBadge(item.simulated)]
    : [item.name, t("no_data"), "", "", "", "", null]));
  const values = report.stations.flatMap((item) => Object.entries(item.metrics).map(([metric, now]) => {
    const past = item.previous.metrics[metric];
    const change = past ? now.mean - past.mean : null;
    return [item.name, t(`m.${metric}`), number(now.min), number(now.mean), number(now.max), past ? number(past.mean) : "",
      change === null ? "" : `${change > 0 ? "+" : ""}${number(change)}`];
  }));
  return [el("p", { class: "hint", text: `${t("previous")}: ${report.previous_date}` }),
    el("h2", { text: t("stations") }),
    table(["station.name", "raised", "previous", "time.alarm", "time.critical", "time.lost", ""], summary),
    el("h2", { text: t("readings") }),
    table(["station.name", "reading", "min", "mean", "max", "previous", "change"], values)];
}

function drawReport() {
  if (!report) return;
  const comparison = Array.isArray(report.stations);
  $("report-title").replaceChildren(["NEXUSWAVE", comparison ? t("view.comparison") : null, t(PERIOD_NAMES[report.period]), report.date,
    report.station || null].filter(Boolean).join(" · "), " ", simBadge(report.simulated) || "");
  $("report").replaceChildren(
    report.complete ? "" : el("p", { class: "hint", text: t("incomplete") }),
    ...(comparison ? comparisonTables() : reportTables()));
}

async function loadReport() {
  $("report-station-field").hidden = comparing();
  report = null;
  $("report-title").replaceChildren();
  $("report").replaceChildren();
  report = await getJson(reportPath());
  drawReport();
}

async function save(response, name) {
  const link = el("a", { href: URL.createObjectURL(await response.blob()), download: name });
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

async function download(format) {
  const response = await api(reportPath({ format, lang: language }));
  await save(response, `nexuswave-${comparing() ? "comparison" : "report"}-${reportQuery().get("date")}.${format}`);
}

/* ---- stations and scheduled reports ---- */

const field = (key, control) => el("label", {}, el("span", { text: t(key) }), control);
const choose = (name, values, chosen) => {
  const select = el("select", { "data-key": name }, ...values.map(([value, label]) => el("option", { value, text: label })));
  select.value = chosen;
  return select;
};
const check = (name, key, on) => el("label", { class: "check" }, el("input", { type: "checkbox", "data-key": name, checked: on }), el("span", { text: t(key) }));
const removeButton = () => el("button", { type: "button", text: t("remove"), onclick: (event) => event.target.closest(".row").remove() });
const slug = (name) => name.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40);

function stationRow(station) {
  return el("div", { class: "row filters", "data-id": station.id },
    field("station.name", el("input", { "data-key": "name", value: station.name, maxlength: 64, required: true })),
    field("station.nodes", el("input", { "data-key": "nodes", value: station.nodes.join(", "), required: true, size: 40 })),
    removeButton());
}

function scheduleRow(item) {
  return el("div", { class: "row filters" },
    check("enabled", "enabled", item.enabled),
    field("s.id", el("input", { "data-key": "id", value: item.id, pattern: "[a-z0-9][a-z0-9\\-]{0,39}", required: true, size: 14 })),
    field("s.period", choose("period", Object.entries(PERIOD_NAMES).map(([value, key]) => [value, t(key)]), item.period)),
    field("s.content", choose("content", [["report", t("view.report")], ["comparison", t("view.comparison")]], item.content)),
    field("station.name", choose("station", [["", t("station.all")], ...reports.config.stations.map((s) => [s.id, s.name])], item.station)),
    el("fieldset", {}, el("legend", { text: t("s.formats") }), ...["pdf", "csv", "json"].map((name) =>
      el("label", { class: "check" }, el("input", { type: "checkbox", "data-format": name, checked: item.formats.includes(name) }),
        el("span", { text: name.toUpperCase() })))),
    field("s.hour", el("input", { type: "number", "data-key": "hour_utc", min: 0, max: 23, value: item.hour_utc, required: true })),
    field("s.language", choose("language", LANGUAGES.map((code) => [code, texts[code]._name]), item.language)),
    field("s.critical", el("input", { type: "number", "data-key": "critical_minutes", min: 0, max: 44640, value: item.critical_minutes, required: true })),
    field("s.keep", el("input", { type: "number", "data-key": "keep", min: 1, max: 400, value: item.keep, required: true })),
    check("notify", "s.notify", item.notify),
    removeButton());
}

async function drawSchedules() {
  reports = await getJson("/api/reports");
  const config = reports.config;
  fill($("report-station"), [["", t("station.all")], ...config.stations.map((s) => [s.id, s.name])]);
  for (const name of ["enabled", "comparison", "export", "notify_server", "send_server"]) $(`sw-${name}`).checked = config[name];
  $("no-storage").hidden = reports.storage;
  $("station-rows").replaceChildren(...config.stations.map(stationRow));
  $("schedule-rows").replaceChildren(...config.schedules.map(scheduleRow));
  const may = Boolean(status && status.may.settings);
  for (const control of $("schedules-form").querySelectorAll("input, select, button")) control.disabled = !may;
  for (const id of ["report-pdf", "report-csv", "report-json"]) $(id).disabled = !config.export;
  $("report-view").options[1].disabled = !config.comparison;
  $("report-files").replaceChildren(table(["files", "time", ""], reports.files.map((file) => [file.name, moment(file.written_s),
    el("button", { type: "button", text: t("download"), disabled: !config.export,
      onclick: async () => { try { await save(await api(`/api/reports/files/${encodeURIComponent(file.name)}`), file.name); } catch { /* said */ } } })])));
  $("report-notices").replaceChildren(table(["time", "notices", "s.id", "date", ""], reports.notices.map((item) =>
    [moment(item.at_s), t(`notice.${item.kind}`), item.schedule, item.date, item.detail])));
}

function schedulesBody() {
  const value = (row, key) => row.querySelector(`[data-key="${key}"]`);
  const used = new Set();
  const stations = [...$("station-rows").children].map((row, index) => {
    const name = value(row, "name").value.trim();
    let id = row.dataset.id || slug(name) || `station-${index + 1}`;
    while (used.has(id)) id = `${id.slice(0, 36)}-${index + 1}`;
    used.add(id);
    return { id, name, nodes: value(row, "nodes").value.split(",").map((node) => node.trim()).filter(Boolean) };
  });
  const schedules = [...$("schedule-rows").children].map((row) => {
    const content = value(row, "content").value;
    const station = value(row, "station").value;
    return {
      id: value(row, "id").value.trim(), enabled: value(row, "enabled").checked, period: value(row, "period").value, content,
      station: content === "report" && used.has(station) ? station : "",
      formats: [...row.querySelectorAll("[data-format]")].filter((box) => box.checked).map((box) => box.dataset.format),
      hour_utc: Number(value(row, "hour_utc").value), language: value(row, "language").value, notify: value(row, "notify").checked,
      critical_minutes: Number(value(row, "critical_minutes").value), keep: Number(value(row, "keep").value),
    };
  });
  const switches = Object.fromEntries(["enabled", "comparison", "export", "notify_server", "send_server"].map((name) => [name, $(`sw-${name}`).checked]));
  return { ...switches, stations, schedules };
}

/* ---- settings ---- */

async function drawSettings() {
  const data = await getJson("/api/settings");
  const input = (row, key) => el("input", { type: "number", step: "any", value: row[key], required: true, "data-code": row.code, "data-key": key,
    "aria-label": `${t(`c.${row.code}`)} ${key}` });
  $("limits").replaceChildren(table(["enabled", "alarm", "reading", "condition", "limit", "shipped", "hysteresis", "raise_after", "clear_after"],
    data.limits.map((row) => [
      el("input", { type: "checkbox", checked: row.enabled, "data-code": row.code, "data-key": "enabled", "aria-label": t(`c.${row.code}`) }),
      t(`c.${row.code}`), t(`m.${row.metric}`), t(row.side), input(row, "value"), number(row.shipped),
      input(row, "hysteresis"), input(row, "raise_after_s"), input(row, "clear_after_s"),
    ])));
  const may = Boolean(status && status.may.settings);
  for (const field of $("settings-form").querySelectorAll("input, button")) field.disabled = !may;
  $("retention").value = data.retention_hours;
  $("summary-days").value = data.summary_days;
}

function settingsBody() {
  const limits = {};
  for (const field of $("limits").querySelectorAll("input[data-code]")) {
    const change = (limits[field.dataset.code] ||= {});
    change[field.dataset.key] = field.type === "checkbox" ? field.checked : Number(field.value);
  }
  return { limits, retention_hours: Number($("retention").value), summary_days: Number($("summary-days").value) };
}

/* ---- what the server knows: broadcast log, silence, power and RDS ---- */

const millis = (value) => (value === null || value === undefined ? "" : moment(value / 1000));
const facts = (rows) => el("dl", {}, ...rows.filter((row) => row !== null).flatMap(([key, value]) =>
  [el("dt", { text: t(key) }), el("dd", { text: value })]));
const problem = (part) => (part && part.error ? el("p", { class: "empty", text: t(`part.${part.error}`) }) : null);
const yes = (value) => t(value ? "on" : "off");

function logTable(part) {
  const notes = [];
  if (part.recording === false) notes.push(el("p", { class: "hint", text: t("station.not_recording") }));
  return el("div", {}, ...notes, table(["began", "ended", "source", "profile", "why", "by", ""], part.entries.map((entry) => [
    millis(entry.start_ms), entry.end_ms === null ? t("still.active") : millis(entry.end_ms), entry.source, entry.profile,
    t(`why.${entry.reason}`), entry.by,
    el("span", {}, entry.interrupted ? el("span", { class: "badge quiet", text: t("interrupted") }) : "", " ", simBadge(entry.simulated) || ""),
  ])));
}

function drawPower(power) {
  return problem(power) || el("div", {},
    el("p", { class: "big" }, el("b", { text: power.level_w === null ? "–" : `${number(power.level_w)} W` }), " ", simBadge(power.simulated) || ""),
    el("p", { class: "hint", text: t("station.power.note") }),
    facts([["station.timetable", yes(power.enabled)],
      power.reason ? ["why", t(`why.${power.reason}`)] : null,
      power.max_w === null ? null : ["max", `${number(power.max_w)} W`],
      power.next === null ? null : ["station.next", `${number(power.next.power_w)} W · ${millis(power.next.at_ms)}`],
      power.clock_ok ? null : ["station.clock", t("station.clock.unset")]]));
}

function drawRds(rds) {
  return problem(rds) || el("div", {},
    el("p", { class: "big" }, el("b", { class: "ps", text: rds.ps[0] || "–" }), " ", simBadge(rds.simulated) || ""),
    facts([["station.live", yes(rds.enabled)], ["station.radiotext", rds.radiotext || "–"],
      rds.ps.length > 1 ? ["station.names", rds.ps.join(" · ")] : null,
      rds.slot ? ["station.slot", rds.slot] : null,
      ["station.sent", millis(rds.sent_ms) || "–"],
      rds.clock_ok ? null : ["station.clock", t("station.clock.unset")]]));
}

async function drawStation() {
  const data = await getJson(`/api/server?${new URLSearchParams({ node: $("station-node").value })}`);
  $("station-note").hidden = data.available;
  $("station-note").textContent = data.available ? "" : t(`station.${data.reason}`);
  fill($("station-node"), data.nodes.map((node) => [node.node_id, node.node_id]), data.node);
  const shown = data.readings.filter((name) => !hidden.includes(name));
  for (const name of ["power", "rds", "silence", "broadcast_log"]) $(`card-${name}`).hidden = !data.available || !shown.includes(name);
  $("station-show").replaceChildren(el("legend", { text: t("station.show") }), ...data.readings.map((name) => {
    const box = el("input", { type: "checkbox", checked: shown.includes(name), onchange: () => {
      hidden = box.checked ? hidden.filter((item) => item !== name) : [...hidden, name];
      try { localStorage.setItem("hidden", JSON.stringify(hidden)); } catch { /* private window */ }
      refresh();
    } });
    return el("label", { class: "check" }, box, el("span", { text: t(`station.${name}`) }));
  }));
  if (!data.available) return;
  const none = () => el("p", { class: "empty", text: t("station.no_node") });
  $("power").replaceChildren(data.power ? drawPower(data.power) : none());
  $("rds").replaceChildren(data.rds ? drawRds(data.rds) : none());
  if (data.silence) $("silence-changes").replaceChildren(problem(data.silence) || logTable(data.silence));
  if (data.broadcast_log) $("broadcast-log").replaceChildren(problem(data.broadcast_log) || logTable(data.broadcast_log));
}

/* ---- signing in ---- */

function forget() {
  token = "";
  sessionStorage.removeItem("token");
}

function keep(value) {
  token = value;
  sessionStorage.setItem("token", value);
}

const allowed = () => Boolean(about && (about.signed_in || about.open));

function drawLogin() {
  const accounts = about.accounts;
  if (!accounts) withKey = true;
  else if (!about.keys_accepted) withKey = false;
  else if (about.server_reachable === false) withKey = true;
  $("with-account").hidden = withKey;
  $("with-key").hidden = !withKey;
  for (const id of ["user", "password"]) $(id).required = !withKey;
  $("token").required = withKey;
  $("other-way").hidden = !(accounts && about.keys_accepted);
  $("other-way").textContent = t(withKey ? "signin.account" : "signin.key");
  $("signin-hint").textContent = t(about.server_reachable === false
    ? (about.keys_accepted ? "signin.down_key" : "signin.down")
    : withKey ? "signin.hint_key" : "signin.hint");
}

// Shows either the form to sign in or the pages, as the service says.
async function enter() {
  try {
    about = await getJson("/api/session");
  } catch {
    return;
  }
  if (token && !about.signed_in) forget();
  const who = about.signed_in;
  if (who || !about.open) asking = false;
  const inside = allowed() && !asking;
  $("login").hidden = inside;
  $("tabs").hidden = !inside;
  document.querySelector("main").hidden = !inside;
  $("account").hidden = !who && !about.open;
  $("signout").hidden = !who;
  $("ask").hidden = Boolean(who) || !about.open;
  $("who").textContent = who
    ? [who.name, t(`role.${who.role}`), who.read_only ? t("read_only") : ""].filter(Boolean).join(" · ") : "";
  document.querySelector('[data-tab="station"]').hidden = about.readings.length === 0;
  if (!inside) {
    $("simulated").hidden = true;
    drawLogin();
  }
}

async function signIn() {
  if (withKey) {
    keep($("token").value);
    $("token").value = "";
  } else {
    const body = { name: $("user").value.trim(), password: $("password").value, code: $("code").value.trim() };
    let answer;
    try {
      answer = await (await api("/api/signin", { method: "POST", body: JSON.stringify(body) })).json();
    } catch (error) {
      if (error.message === "code_required") {
        $("code-field").hidden = false;
        $("code").focus();
      } else {
        $("password").value = "";
        await enter(); // the server may have stopped answering: the key may be accepted now
      }
      return;
    }
    keep(answer.token);
    $("password").value = "";
    $("code").value = "";
    $("code-field").hidden = true;
  }
  say("");
  asking = false;
  await enter();
  if (allowed()) await show(tab);
  else say("err.wrong_token");
}

/* ---- page ---- */

async function refresh() {
  if (!allowed()) return;
  try {
    status = await getJson("/api/status");
    announce();
    if ($("message").textContent === t("offline")) say("");
    $("simulated").hidden = !status.simulated;
    $("version").textContent = status.version;
    if (tab === "overview") drawOverview();
    if (tab === "station") await drawStation();
    if (tab === "charts") await drawCharts();
    if (tab === "alarms") await drawAlarms();
  } catch { /* said in the message line */ }
}

async function show(name) {
  tab = name;
  for (const section of document.querySelectorAll("main > section")) section.hidden = section.id !== name;
  for (const button of $("tabs").children) {
    if (button.dataset.tab === name) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  say("");
  if (!allowed()) return;
  await refresh();
  try {
    if (name === "settings") await drawSettings();
    if (name === "reports") {
      await drawSchedules();
      await loadReport();
    }
  } catch { /* said in the message line */ }
}

// Every field that hides what is typed has an eye that shows it and hides it again.
function nameEye(eye) {
  const shown = $(eye.dataset.eye).type === "text";
  eye.setAttribute("aria-pressed", String(shown));
  eye.setAttribute("aria-label", t(shown ? "secret.hide" : "secret.show"));
  eye.title = t(shown ? "secret.hide" : "secret.show");
}

function toggleSecret(eye) {
  const field = $(eye.dataset.eye);
  field.type = field.type === "password" ? "text" : "password";
  nameEye(eye);
}

function translate() {
  document.documentElement.lang = language;
  document.title = `NEXUSWAVE · ${t("title")}`;
  for (const node of document.querySelectorAll("[data-t]")) node.textContent = t(node.dataset.t);
  for (const eye of document.querySelectorAll("[data-eye]")) nameEye(eye);
  if (about) {
    if (!allowed()) drawLogin();
  }
}

async function start() {
  texts = await (await fetch("/i18n.json")).json();
  fill($("language"), LANGUAGES.map((code) => [code, texts[code]._name]), language);
  translate();
  $("report-date").value = new Date().toISOString().slice(0, 10);
  $("language").addEventListener("change", () => {
    language = $("language").value;
    try { localStorage.setItem("language", language); } catch { /* private window */ }
    translate();
    enter().then(() => show(tab));
  });
  for (const eye of document.querySelectorAll("[data-eye]")) eye.addEventListener("click", () => toggleSecret(eye));
  $("signin").addEventListener("submit", (event) => { event.preventDefault(); signIn().catch(() => {}); });
  $("ask").addEventListener("click", () => { asking = !asking; enter().then(() => show(tab)); });
  $("other-way").addEventListener("click", () => { withKey = !withKey; say(""); drawLogin(); });
  $("signout").addEventListener("click", async () => {
    try {
      await api("/api/signout", { method: "POST", body: "{}" });
    } catch { /* the session ends by itself */ }
    forget();
    location.reload();
  });
  for (const button of $("tabs").children) button.addEventListener("click", () => show(button.dataset.tab));
  $("notify").checked = stored("notify") === "1";
  $("notify").addEventListener("change", () => {
    try { localStorage.setItem("notify", $("notify").checked ? "1" : "0"); } catch { /* private window */ }
    // The browser only asks from a touch of the person; the sound needs no permission.
    if ($("notify").checked && window.Notification && Notification.permission === "default") Notification.requestPermission();
  });
  for (const id of ["log-node", "log-severity"]) $(id).addEventListener("change", refresh);
  $("log-csv").addEventListener("click", () => downloadList(`/api/alarms/log?${logQuery({ format: "csv" })}`, "nexuswave-alarms.csv").catch(() => {}));
  $("chart-csv").addEventListener("click", () => {
    const query = new URLSearchParams({ node: $("chart-node").value, metric: $("chart-metric").value, hours: $("chart-hours").value, format: "csv" });
    downloadList(`/api/history?${query}`, `nexuswave-${$("chart-node").value}-${$("chart-metric").value}.csv`).catch(() => {});
  });
  for (const id of ["station-node", "chart-node", "chart-metric", "chart-hours", "chart-table"]) $(id).addEventListener("change", refresh);
  $("silence").addEventListener("submit", async (event) => {
    event.preventDefault();
    const body = { node_id: $("silence-node").value, code: $("silence-code").value, minutes: Number($("silence-minutes").value), reason: $("silence-reason").value };
    if (await change("/api/silences", "POST", body)) $("silence-reason").value = "";
  });
  $("report-form").addEventListener("submit", (event) => { event.preventDefault(); loadReport().catch(() => {}); });
  $("report-pdf").addEventListener("click", () => download("pdf").catch(() => {}));
  for (const id of ["report-view", "report-period", "report-station"]) $(id).addEventListener("change", () => loadReport().catch(() => {}));
  $("station-add").addEventListener("click", () => $("station-rows").append(stationRow({ id: "", name: "", nodes: [] })));
  $("schedule-add").addEventListener("click", () => $("schedule-rows").append(scheduleRow({
    id: `report-${$("schedule-rows").children.length + 1}`, enabled: true, period: "day", content: "report", station: "",
    formats: ["pdf"], hour_utc: 6, language, notify: true, critical_minutes: 0, keep: 30,
  })));
  $("schedules-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (await change("/api/reports", "PUT", schedulesBody())) await drawSchedules().catch(() => {});
  });
  $("report-csv").addEventListener("click", () => download("csv").catch(() => {}));
  $("report-json").addEventListener("click", () => download("json").catch(() => {}));
  $("report-print").addEventListener("click", () => window.print());
  $("settings-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (await change("/api/settings", "PUT", settingsBody())) await drawSettings().catch(() => {});
  });
  const asked = location.hash.slice(1);
  const known = [...$("tabs").children].some((button) => button.dataset.tab === asked);
  await enter();
  await show(known ? asked : "overview");
  setInterval(() => {
    if (!document.hidden && (tab === "overview" || tab === "charts")) refresh();
    // With the notice on, the alarms are also read elsewhere and while the page is behind another.
    else if ($("notify").checked && allowed()) getJson("/api/status").then((answer) => { status = answer; announce(); }, () => {});
  }, 5000);
  // Asks the server less often: it limits how many requests an address makes.
  setInterval(() => { if (!document.hidden && tab === "station") refresh(); }, 15000);
}

start();
