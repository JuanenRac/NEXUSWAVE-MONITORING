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
  $("nodes").replaceChildren(...status.nodes.map((node) => {
    const alarms = status.active.filter((alarm) => alarm.node_id === node.node_id);
    const worst = alarms.some((alarm) => alarm.severity === "critical") ? "critical" : "warning";
    const state = node.lost ? el("span", { class: "badge critical", text: t("state.lost") })
      : alarms.length ? el("span", { class: `badge ${worst}`, text: `${alarms.length} · ${t(`severity.${worst}`)}` })
        : el("span", { class: "badge good", text: t("state.ok") });
    return el("div", { class: "card" },
      el("h3", {}, el("span", { text: node.node_id }), state),
      el("dl", {}, ...Object.entries(node.metrics).sort().flatMap(([metric, value]) =>
        [el("dt", { text: t(`m.${metric}`) }), el("dd", { text: number(value) })])),
      el("p", { class: "hint" }, moment(node.last_s), " ", simBadge(node.simulated) || ""));
  }));
  if (status.nodes.length === 0) $("nodes").replaceChildren(empty());
}

async function drawAlarms() {
  $("alarm-active").replaceChildren(activeTable());
  fill($("silence-node"), [["*", t("all")], ...status.nodes.map((node) => [node.node_id, node.node_id])]);
  fill($("silence-code"), [["*", t("all")], ...Object.keys(texts.en).filter((key) => key.startsWith("c.")).map((key) => [key.slice(2), t(key)])]);
  $("silences").replaceChildren(table(["node", "alarm", "until", "reason", ""], status.silences.map((item) => [
    item.node_id === "*" ? t("all") : item.node_id,
    item.code === "*" ? t("all") : t(`c.${item.code}`),
    moment(item.until_s),
    item.reason,
    el("button", { type: "button", text: t("remove"), onclick: () => change(`/api/silences/${encodeURIComponent(item.id)}`, "DELETE") }),
  ])));
  const { log } = await getJson("/api/alarms/log");
  $("alarm-log").replaceChildren(table(["severity", "node", "alarm", "since", "ended", ""], log.map((alarm) => [
    severityBadge(alarm.severity), alarm.node_id, t(`c.${alarm.code}`), moment(alarm.began_s),
    alarm.ended_s === null ? t("still.active") : moment(alarm.ended_s),
    el("span", {}, alarm.silenced ? el("span", { class: "badge quiet", text: t("silenced") }) : "", " ", simBadge(alarm.simulated) || ""),
  ])));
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

function reportQuery(extra = {}) {
  const period = $("report-period").value;
  const date = $("report-date").value.slice(0, period === "month" ? 7 : 10);
  return new URLSearchParams({ period, date, ...extra });
}

function drawReport() {
  if (!report) return;
  $("report-title").replaceChildren(`NEXUSWAVE · ${t(report.period === "day" ? "daily" : "monthly")} · ${report.date} `, simBadge(report.simulated) || "");
  $("report").replaceChildren(
    report.complete ? "" : el("p", { class: "hint", text: t("incomplete") }),
    el("h2", { text: t("readings") }),
    table(["node", "reading", "min", "mean", "max", "samples", ""], report.readings.map((r) =>
      [r.node_id, t(`m.${r.metric}`), number(r.min), number(r.mean), number(r.max), r.count, simBadge(r.simulated)])),
    el("h2", { text: t("tab.alarms") }),
    table(["severity", "node", "alarm", "raised", "active.time", ""], report.alarms.map((a) =>
      [severityBadge(a.severity), a.node_id, t(`c.${a.code}`), a.raised, duration(a.active_s), simBadge(a.simulated)])));
}

async function loadReport() {
  report = await getJson(`/api/report?${reportQuery()}`);
  drawReport();
}

async function download(format) {
  const response = await api(`/api/report?${reportQuery(format === "csv" ? { format } : {})}`);
  const link = el("a", { href: URL.createObjectURL(await response.blob()), download: `nexuswave-report-${reportQuery().get("date")}.${format}` });
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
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

/* ---- page ---- */

async function refresh() {
  try {
    status = await getJson("/api/status");
    if ($("message").textContent === t("offline") || $("message").textContent === t("err.token_needed")) say("");
    $("simulated").hidden = !status.simulated;
    $("version").textContent = status.version;
    if (tab === "overview") drawOverview();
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
  await refresh();
  try {
    if (name === "settings") await drawSettings();
    if (name === "reports") await loadReport();
  } catch { /* said in the message line */ }
}

function translate() {
  document.documentElement.lang = language;
  document.title = `NEXUSWAVE · ${t("title")}`;
  for (const node of document.querySelectorAll("[data-t]")) node.textContent = t(node.dataset.t);
  $("token").placeholder = t("token");
}

async function start() {
  texts = await (await fetch("/i18n.json")).json();
  fill($("language"), LANGUAGES.map((code) => [code, texts[code]._name]), language);
  translate();
  $("report-date").value = new Date().toISOString().slice(0, 10);
  $("signout").hidden = !token;
  $("language").addEventListener("change", () => {
    language = $("language").value;
    try { localStorage.setItem("language", language); } catch { /* private window */ }
    translate();
    show(tab);
  });
  $("signin").addEventListener("submit", (event) => {
    event.preventDefault();
    token = $("token").value;
    $("token").value = "";
    sessionStorage.setItem("token", token);
    $("signout").hidden = !token;
    show(tab);
  });
  $("signout").addEventListener("click", () => {
    token = "";
    sessionStorage.removeItem("token");
    location.reload();
  });
  for (const button of $("tabs").children) button.addEventListener("click", () => show(button.dataset.tab));
  for (const id of ["chart-node", "chart-metric", "chart-hours", "chart-table"]) $(id).addEventListener("change", refresh);
  $("silence").addEventListener("submit", async (event) => {
    event.preventDefault();
    const body = { node_id: $("silence-node").value, code: $("silence-code").value, minutes: Number($("silence-minutes").value), reason: $("silence-reason").value };
    if (await change("/api/silences", "POST", body)) $("silence-reason").value = "";
  });
  $("report-form").addEventListener("submit", (event) => { event.preventDefault(); loadReport().catch(() => {}); });
  $("report-csv").addEventListener("click", () => download("csv").catch(() => {}));
  $("report-json").addEventListener("click", () => download("json").catch(() => {}));
  $("report-print").addEventListener("click", () => window.print());
  $("settings-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (await change("/api/settings", "PUT", settingsBody())) await drawSettings().catch(() => {});
  });
  const asked = location.hash.slice(1);
  const known = [...$("tabs").children].some((button) => button.dataset.tab === asked);
  await show(known ? asked : "overview");
  setInterval(() => { if (!document.hidden && (tab === "overview" || tab === "charts")) refresh(); }, 5000);
}

start();
