// 「AI 畫圖」視窗的畫面：每 1～2 秒問一次 /api/state，照狀態畫出來（畫面照 docs/設計稿/ 的稿子）。
// 使用者打的字（描述、帳號名字）一律用 textContent 放進去，不用 innerHTML。
// 畫面上的字都在 /ui/i18n/<語言>.json（t("鍵")），伺服器（app.py）也用同一份；日期、時間照語言排（Intl）。
"use strict";

let S = null;            // 伺服器給的狀態
let lastKey = "";        // 上次畫的內容（一樣就不重畫，免得打字被打斷）
let lastScreen = "";     // 上次是哪個畫面（換畫面時才把游標放到預設的按鈕）
let clock = 0;           // 伺服器時間 - 這台的時間（算「已經幾秒」用）
const ui = {
  menu: null,            // 開著 ⋯ 選單的帳號
  editing: null,         // 正在改名字的帳號
  confirm: null,         // 要確認移除的帳號 {account, title}
  banner: null,          // 頁面上方的提示條 {tone, icon, title, text, act: [{label, run, primary}]}
  drafts: {},            // 輸入框裡打到一半的字
  busy: false,           // 正在送出動作
  gone: false,           // 服務已經結束了
  tab: "draw",           // 畫圖／做影片／逐字稿
  shape: { draw: "16:9", video: "16:9" },
  service: { draw: "auto", video: "auto", transcribe: "auto" },
  count: { draw: 1, video: 1 },  // 一次畫幾張（只有畫圖可以選）
  viewer: null,          // 放大來看的作品
  pick: { draw: 0, video: 0 },  // 畫好了：大圖是第幾個檔案
  detail: false,         // 沒做出來：「詳細訊息」打開了嗎
  converting: null,      // 正在轉成 PNG 的檔名
  composing: false,      // 正在用輸入法選字（這時候不重畫）
  durations: {},         // 影片長度（秒）
  tview: null,           // 放大預覽的逐字稿（最近的逐字稿那一行）
  texts: {},             // 讀過的逐字稿 {路徑: {text, chars, truncated, loading, error}}
  textsVer: 0,           // texts 改了就加一（重畫用）
  stopAsk: false,        // 「要停止轉逐字稿嗎？」開著
  copied: "",            // 剛複製好的逐字稿路徑（按鈕字改成「複製好了」）
  langs: false,          // 語言選單開著
};
const docs = new Map();  // 逐字稿的畫面留著重用：重畫時不重新排版、捲到哪裡留著
const media = new Map(); // 圖、影片的元素留著重用：重畫時不重新載入、不會閃
let mediaUsed = new Set();

const SHAPES = { draw: [["16:9", "shape.wide"], ["9:16", "shape.tall"], ["1:1", "shape.square"]],
                 video: [["16:9", "shape.wide"], ["9:16", "shape.tall"]] };
const EXPECT = { draw: 75, video: 200 };  // 平常大約幾秒做好（超過了改說「比平常久一點」）
const w = (kind, key) => t(`${kind}.${key}`);  // 每個分頁自己的字：draw.ask、video.ask、transcribe.ask…

// ---------- 多國語系（#26） ----------

let L = {};                                      // 現在這個語言的字
let lang = document.documentElement.lang || "zh-TW";
const CJK = /[\u3400-\u9fff]/;  // 數字後面接中文時空一格（台灣的排版習慣；日文、韓文平常不空）
const spaced = () => lang.startsWith("zh");

// {名字} 換成參數；中文的話，數字結尾的參數後面接中文時空一格（「帳號 3 登入好了」，跟 tools/i18n.py 一樣）
function put(text, m, value) {
  let v = String(value);
  const next = text[m.index + m[0].length];
  if (spaced() && /\d$/.test(v) && next && CJK.test(next)) v += " ";
  return v;
}
// 參數 n 是數字時，有「鍵#one」「鍵#few」這種（照 Intl.PluralRules 分）就用它：英文的 1 part／2 parts、俄文的三種
const rules = {};
function pick(key, params) {
  if (params && typeof params.n === "number") {
    const one = L[`${key}#${(rules[lang] ||= new Intl.PluralRules(lang)).select(params.n)}`];
    if (typeof one === "string") return one;
  }
  return typeof L[key] === "string" ? L[key] : key;
}
function t(key, params) {
  const text = pick(key, params);
  if (!params) return text;
  let out = "", last = 0;
  for (const m of text.matchAll(/\{(\w+)\}/g)) {
    out += text.slice(last, m.index) + (m[1] in params ? put(text, m, params[m[1]]) : m[0]);
    last = m.index + m[0].length;
  }
  return out + text.slice(last);
}
// 參數裡有元素（例如一直在變的「24 秒」）：回傳字和元素排好的一串
function tn(key, params) {
  const text = pick(key, params);
  const out = [];
  let last = 0;
  for (const m of text.matchAll(/\{(\w+)\}/g)) {
    out.push(text.slice(last, m.index));
    const v = params[m[1]];
    out.push(v instanceof Node ? v : v === undefined ? m[0] : put(text, m, v));
    last = m.index + m[0].length;
  }
  out.push(text.slice(last));
  return out.filter((x) => x !== "");
}
const list = (items) => items.join(t("common.sep"));
const num = (n) => new Intl.NumberFormat(lang).format(n);

async function loadLang(code) {
  const res = await fetch(`/ui/i18n/${code}.json`, { cache: "no-cache" });
  if (!res.ok) throw new Error("lang");
  L = await res.json();
  lang = code;
  document.documentElement.lang = code;
  document.title = t("app.title");
  document.getElementById("app-name").textContent = t("app.title");
  document.getElementById("tabs").setAttribute("aria-label", t("app.tabs"));
  docs.clear();
}

// 伺服器給的日期記號 ⟦w:秒數⟧ 換成這個語言的寫法（tools/i18n.py 的 when_mark）
function dayDiff(at) {
  const now = new Date(nowSec() * 1000);
  const day = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  return Math.round((day(at) - day(now)) / 86400000);
}
function whenText(kind, ts) {
  if (kind === "a") {
    const sec = Math.max(0, nowSec() - ts);
    if (sec < 60) return t("ago.now");
    // 「3 分鐘前」「昨天」「3 minutes ago」：每個語言自己的說法
    const rel = new Intl.RelativeTimeFormat(lang, { numeric: "auto" });
    const ago = sec < 3600 ? rel.format(-Math.floor(sec / 60), "minute")
      : sec < 86400 ? rel.format(-Math.floor(sec / 3600), "hour") : rel.format(-Math.floor(sec / 86400), "day");
    return t("ago.at", { ago });
  }
  const at = new Date(ts * 1000);
  const diff = dayDiff(at);
  const time = at.toLocaleTimeString(lang, { hour: "2-digit", minute: "2-digit", hourCycle: lang === "en" ? "h12" : "h23" });
  const md = at.toLocaleDateString(lang, { month: "numeric", day: "numeric" });
  if (diff === 0) return t("when.today", { time });
  if (kind === "w") {
    if (diff === 1) return t("when.tomorrow", { time });
    return t("when.date", { md, wd: at.toLocaleDateString(lang, { weekday: "short" }), wdn: at.toLocaleDateString(lang, { weekday: "narrow" }) });
  }
  if (diff === -1) return kind === "f" ? t("when.yesterday_at", { time }) : t("when.yesterday");
  return kind === "f" ? t("when.past_at", { md, time }) : t("when.past", { md });
}
function marks(v) {
  if (typeof v === "string") {
    if (!v.includes("\u27e6")) return v;
    return v.replace(/\u27e6([wdfa]):(\d+)\u27e7(?=(.?))/g, (m, kind, ts, next) => {
      let text = whenText(kind, Number(ts));
      if (spaced() && /\d$/.test(text) && next && CJK.test(next)) text += " ";
      return text;
    });
  }
  if (Array.isArray(v)) return v.map(marks);
  if (v && typeof v === "object") {
    const o = {};
    for (const k of Object.keys(v)) o[k] = marks(v[k]);
    return o;
  }
  return v;
}

// 右上角的「🌐 English ▾」：每個語言用它自己的寫法
function langEl() {
  const slot = document.getElementById("lang");
  slot.replaceChildren();
  if (!S || !S.langs) return;
  const name = (S.langs.find(([code]) => code === lang) || [lang, lang])[1];
  slot.append(h("button", { class: "lang" + (ui.langs ? " on" : ""), "aria-haspopup": "menu", "aria-expanded": ui.langs ? "true" : "false",
    title: t("app.lang"), "aria-label": `${t("app.lang")}: ${name}`,
    onclick: () => { ui.langs = !ui.langs; draw(true); } }, `🌐 ${name} ${ui.langs ? "▴" : "▾"}`));
  if (!ui.langs) return;
  const pick = async (code) => {
    ui.langs = false;
    const r = await act("/api/lang", { lang: code });
    if (r && r.ok) { await loadLang(r.lang); await refreshNow(); }
    draw(true);
  };
  slot.append(h("div", { class: "langs", role: "menu" },
    h("button", { class: "auto" + (S.lang_setting === "auto" ? " cur" : ""), role: "menuitemradio",
      "aria-checked": S.lang_setting === "auto" ? "true" : "false", onclick: () => pick("auto") }, t("app.lang_auto")),
    S.langs.map(([code, label]) => h("button", { class: S.lang_setting !== "auto" && code === lang ? "cur" : "", lang: code,
      role: "menuitemradio", "aria-checked": S.lang_setting !== "auto" && code === lang ? "true" : "false",
      "data-autofocus": code === lang, onclick: () => pick(code) }, label))));
}

// ---------- 小工具 ----------

const nowSec = () => Date.now() / 1000 + clock;
function dur(sec) {
  sec = Math.max(0, Math.floor(sec));
  if (sec < 60) return t("dur.s", { s: sec });
  return sec % 60 ? t("dur.ms", { m: Math.floor(sec / 60), s: sec % 60 }) : t("dur.m", { m: sec / 60 });
}

function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "text") el.textContent = v;
    else if (k === "style") Object.assign(el.style, v);
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "value") el.value = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

async function api(path, body) {
  const opts = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  };
  const res = await fetch(path, opts);
  if (res.status === 403) { ui.gone = true; draw(); throw new Error("gone"); }
  return res.json();
}

async function act(path, body = {}) {
  ui.busy = true;
  draw();
  try {
    const r = await api(path, body);
    if (r && r.ok === false && r.error) {
      ui.banner = { tone: "bad", icon: "!", title: t("app.failed"), text: r.error };
    }
    await refreshNow();
    return r;
  } catch (e) {
    return { ok: false };
  } finally {
    ui.busy = false;
    draw(true);
  }
}

async function setState(next) {
  clock = next.now - Date.now() / 1000;
  if (next.lang && (next.lang !== lang || !L._lang)) {
    try { await loadLang(next.lang); } catch (e) { /* 下一輪再試 */ }
  }
  S = marks(next);
}

async function refreshNow() {
  try { await setState(await api("/api/state")); } catch (e) { /* 下一輪再試 */ }
}

const running = () => S && Object.values(S.jobs || {}).some((j) => j && (j.phase === "running" || j.phase === "queued"));

let failures = 0;
async function poll() {
  try {
    await setState(await api("/api/state"));
    failures = 0;
    draw();
  } catch (e) {
    if (++failures >= 3 && !ui.gone) { ui.gone = true; draw(true); }
  }
  if (!ui.gone) setTimeout(poll, S && (S.flow || running()) ? 1000 : 2000);
}

// 「已經 24 秒」這類一直在變的字：每秒改字就好，不用整個重畫
function tick() {
  const now = nowSec();
  for (const el of document.querySelectorAll("[data-since]")) {
    const sec = now - Number(el.dataset.since);
    if (el.dataset.expect) {
      el.textContent = sec > Number(el.dataset.expect) ? t("app.slower") : el.dataset.text;
    } else {
      el.textContent = dur(sec);
    }
  }
}
setInterval(tick, 1000);

window.addEventListener("pagehide", () => navigator.sendBeacon("/api/bye", ""));
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  if (ui.langs) { ui.langs = false; draw(true); }
  else if (ui.viewer) { ui.viewer = null; draw(true); }
  else if (ui.tview) { ui.tview = null; draw(true); }
  else if (ui.stopAsk) { ui.stopAsk = false; draw(true); }
  else if (ui.confirm) { ui.confirm = null; draw(true); }
  else if (ui.menu !== null) { ui.menu = null; draw(true); }
  else if (ui.editing !== null) { ui.editing = null; draw(true); }
});
document.addEventListener("click", (e) => {
  if (ui.menu !== null && !e.target.closest(".menu") && !e.target.closest(".more")) { ui.menu = null; draw(true); }
  // 按 🌐 會重畫右上角，按下去的那個按鈕已經不在畫面上了：用它自己的 class 認
  if (ui.langs && !e.target.closest(".lang-slot, .lang, .langs")) { ui.langs = false; draw(true); }
});
// 用輸入法打中文時，選字還沒結束不能重畫（輸入框換掉的話，打到一半的字會不見）
document.addEventListener("compositionstart", () => { ui.composing = true; });
document.addEventListener("compositionend", () => { ui.composing = false; setTimeout(() => draw(), 0); });

// ---------- 畫 ----------

function draw(force) {
  if (ui.composing) return;
  if (!force && selectingText()) return;  // 正在選逐字稿的字：不要重畫（選好的字會不見）
  const key = JSON.stringify([S && { ...S, now: 0 }, ui.menu, ui.editing, ui.confirm, ui.banner, ui.busy, ui.gone, ui.tab,
    ui.shape, ui.service, ui.count, ui.viewer && ui.viewer.name, ui.pick, ui.detail, ui.converting,
    ui.tview && ui.tview.path, ui.textsVer, ui.stopAsk, ui.copied, ui.langs, lang]);
  if (!force && key === lastKey) return;
  lastKey = key;
  // 重畫前記住游標在哪個輸入框，畫完放回去
  const focused = document.activeElement;
  const active = focused && focused.dataset ? focused.dataset.keep : null;
  const sel = active ? [focused.selectionStart, focused.selectionEnd, focused.scrollTop] : null;
  const scrolls = {};  // 逐字稿、進度捲到哪裡：重畫後放回去
  for (const el of document.querySelectorAll("[data-scroll]")) scrolls[el.dataset.scroll] = el.scrollTop;

  const main = document.getElementById("main");
  const right = document.getElementById("bar-right");
  const tabs = document.getElementById("tabs");
  const layer = document.getElementById("layer");
  right.replaceChildren();
  tabs.replaceChildren();
  layer.replaceChildren();
  mediaUsed = new Set();

  if (ui.gone) {
    main.replaceChildren(h("div", { class: "center" },
      h("h2", { text: t("app.gone_title") }),
      h("p", { text: t("app.gone_text", { icon: "AI 畫圖" }) })));
    return;
  }
  if (!S) return;
  langEl();

  let page, screen;
  if (S.blocked) { page = lockedPage(); screen = "locked"; }
  else if (S.flow) { page = flowPage(right); screen = `flow-${S.flow.phase}`; }
  else if (!S.accounts.length) { page = emptyPage(); screen = "empty"; }
  else {
    tabsEl(tabs);
    const job = S.jobs[ui.tab];
    if (ui.tab === "transcribe" && job && job.phase === "done" && job.transcript) { page = transcriptDonePage(job); screen = "done-transcribe"; }
    else if (ui.tab !== "transcribe" && job && job.phase === "done" && job.files.length) { page = donePage(job); screen = `done-${ui.tab}`; }
    else { page = homePage(right, job); screen = `home-${ui.tab}-${job ? job.phase : "form"}-${ui.editing}`; }
  }
  if (ui.confirm) screen += "-confirm";
  if (ui.viewer) screen += "-viewer";
  if (ui.tview) screen += "-tview";
  if (ui.stopAsk) screen += "-stop";
  if (ui.langs) screen += "-langs";
  main.replaceChildren(page);
  if (ui.confirm) layer.append(confirmDialog());
  else if (ui.viewer) layer.append(viewerEl());
  else if (ui.tview) layer.append(transcriptViewer());
  else if (ui.stopAsk) layer.append(stopDialog());
  for (const k of [...media.keys()]) if (!mediaUsed.has(k)) media.delete(k);
  for (const el of document.querySelectorAll("[data-scroll]")) {
    if (el.dataset.scroll in scrolls) el.scrollTop = scrolls[el.dataset.scroll];
  }

  for (const log of document.querySelectorAll(".log.follow")) {
    log.scrollTop = log.scrollHeight;
    log.classList.toggle("faded", log.scrollTop > 0);
  }
  if (active) {
    const el = document.querySelector(`[data-keep="${active}"]`);
    if (el) {
      el.focus();
      if (sel && el.setSelectionRange) { el.setSelectionRange(sel[0], sel[1]); el.scrollTop = sel[2]; }
    }
  }
  if (screen !== lastScreen) {
    lastScreen = screen;
    const auto = document.querySelector("[data-autofocus]");
    if (auto && !active) auto.focus();
  }
  tick();
}

// 圖、影片：同一個檔案用同一個元素（mode：thumb 縮圖、big 大圖）
function mediaEl(item, mode) {
  const key = `${mode}:${item.url}`;
  mediaUsed.add(key);
  if (media.has(key)) return media.get(key);
  let el;
  if (!item.video) {
    el = h("img", { src: item.url, alt: mode === "big" ? item.name : "", decoding: "async" });
  } else if (mode === "thumb") {
    el = h("video", { src: `${item.url}#t=0.5`, preload: "metadata", muted: true, tabindex: "-1" });
    el.muted = true;
  } else {
    el = h("video", { src: item.url, controls: true, preload: "metadata" });
    el.addEventListener("loadedmetadata", () => {
      if (Number.isFinite(el.duration)) { ui.durations[item.url] = Math.round(el.duration); draw(true); }
    });
  }
  media.set(key, el);
  return el;
}

function tabsEl(tabs) {
  for (const kind of ["draw", "video", "transcribe"]) {
    const job = S.jobs[kind];
    const busy = job && (job.phase === "running" || job.phase === "queued");
    tabs.append(h("button", { class: "tab" + (ui.tab === kind ? " on" : ""), "aria-pressed": ui.tab === kind ? "true" : "false",
      onclick: () => { ui.tab = kind; ui.banner = null; ui.menu = null; draw(true); } },
      t(`tab.${kind}`), busy ? h("span", { class: "tab-dot", title: t(`job.${kind}.doing`), "aria-label": t(`job.${kind}.doing`) }) : null));
  }
}

// ----- 首頁：左邊做事，右邊帳號 -----

function homePage(right, job) {
  right.append(S.updated ? t("bar.usage_at", { when: S.updated }) : t("bar.usage"));
  if (S.refreshing) right.append(` · ${t("bar.updating")}`);
  else right.append(" · ", h("button", { class: "link", text: t("bar.refresh"), onclick: () => act("/api/refresh") }));

  const kind = ui.tab;
  const left = [];
  if (ui.banner) left.push(bannerEl(ui.banner, () => { ui.banner = null; draw(true); }));
  for (const text of S.notices || []) {
    left.push(bannerEl({ tone: "info", icon: "ⓘ", title: t("notice.title"), text: lang === "zh-TW" ? text : t("notice.text") },
      () => act("/api/notices/clear")));
  }
  if (job && (job.phase === "running" || job.phase === "queued")) left.push(kind === "transcribe" ? transcribingCard(job) : runningCard(job));
  else if (job && job.phase === "failed") left.push(failCard(job));
  else if (kind === "transcribe") {
    if (job && job.phase === "stopped") {
      left.push(bannerEl({ tone: "info", icon: "■", title: t("tr.stopped"), text: t("tr.stopped_none") },
        () => act("/api/jobs/transcribe/clear")));
    }
    if (S.audio_error) {
      left.push(bannerEl({ tone: "bad", icon: "!", title: t("tr.bad_file"), text: S.audio_error,
        act: [{ label: t("tr.pick_other"), run: () => { act("/api/transcribe/dismiss"); pickAudio(); } }] }));
    }
    const out = outBanner(kind);
    if (out) left.push(out);
    left.push(transcribeForm(), transcriptsCard());
  } else {
    const out = outBanner(kind);
    if (out) left.push(out);
    left.push(formCard(kind), worksCard(kind));
  }
  return h("div", { class: "home" }, h("div", { class: "col left" }, left), h("div", { class: "col right" }, accountsColumn()));
}

function accountsColumn() {
  const items = [h("div", { class: "col-head" }, h("h3", { text: t("acct.column") }))];
  for (const a of S.accounts) items.push(accountCard(a));
  if (S.can_add) {
    items.push(h("button", { class: "btn dashed wide", disabled: ui.busy, onclick: () => act("/api/accounts/add") }, t("acct.add")));
  }
  return items;
}

function formCard(kind) {
  const key = `prompt-${kind}`;
  const shapes = h("div", { class: "row", role: "radiogroup", "aria-label": t("shape.label") }, h("span", { class: "label", text: t("shape.label") }),
    SHAPES[kind].map(([value, label]) => h("button", { class: "chip" + (ui.shape[kind] === value ? " on" : ""), role: "radio",
      "aria-checked": ui.shape[kind] === value ? "true" : "false", text: t(label),
      onclick: () => { ui.shape[kind] = value; draw(true); } })));
  const select = h("select", { class: "select", "aria-label": t("form.service"),
    onchange: (e) => { ui.service[kind] = e.target.value; draw(true); } },
  h("option", { value: "auto", text: t("form.auto") }),
  S.makers[kind].map((m) => h("option", { value: m.key, text: m.name })));
  select.value = ui.service[kind];
  const count = kind === "draw" ? ui.count.draw : 1;
  const counts = kind !== "draw" ? null : h("div", { class: "row", role: "radiogroup", "aria-label": t("form.count"), style: { marginTop: "10px" } },
    h("span", { class: "label", text: t("form.count") }),
    Array.from({ length: S.max_count || 4 }, (_, i) => i + 1).map((n) => h("button", {
      class: "chip n" + (count === n ? " on" : ""), role: "radio", "aria-checked": count === n ? "true" : "false", text: t("form.count_n", { n }),
      onclick: () => { ui.count.draw = n; draw(true); } })),
    count > 1 ? h("span", { class: "hint", text: handsText(kind, count) }) : null);
  return h("div", { class: "card" },
    h("h3", { text: w(kind, "ask") }),
    h("textarea", { class: "prompt", rows: 3, "data-keep": key, "data-autofocus": true, maxlength: 2000, placeholder: w(kind, "placeholder"),
      "aria-label": w(kind, "ask"), value: ui.drafts[key] || "",
      oninput: (e) => { ui.drafts[key] = e.target.value; },
      onkeydown: (e) => { if (e.key === "Enter" && e.ctrlKey && !e.isComposing) { e.preventDefault(); start(kind); } } }),
    h("div", { class: "row", style: { marginTop: "14px" } }, shapes),
    counts,
    h("div", { class: "row", style: { marginTop: "10px" } }, h("span", { class: "label", text: t("form.service") }), select,
      h("span", { class: "grow" }),
      h("button", { class: "btn primary big", disabled: ui.busy, onclick: () => start(kind) }, count > 1 ? t("form.draw_n", { n: count }) : w(kind, "start"))),
    h("div", { class: "hint", style: { marginTop: "10px" }, text: w(kind, "hint") }));
}

// 張數旁邊的小字：「2 個帳號同時畫，大約 2 分鐘」（跟 kit draw --count 分帳號的方式一樣）
function handsText(kind, count) {
  const key = ui.service[kind] === "auto" ? S.makers[kind][0].key : ui.service[kind];
  const hands = Math.max(1, Math.min(count, (S.hands || {})[key] || 1));
  const min = Math.ceil(count / hands);
  return hands > 1 ? t("form.hands_many", { hands, min }) : t("form.hands_one", { min });
}

// again：用上一次的描述再做一次；add：只補畫沒畫出來的那幾張（之前畫好的留著一起顯示）
async function start(kind, again, service, add) {
  const job = S.jobs[kind];
  const body = again && job
    ? { prompt: job.prompt, shape: job.shape, service: service || job.service,
        count: add ? job.missing.length : job.total, add: Boolean(add) }
    : { prompt: (ui.drafts[`prompt-${kind}`] || "").trim(), shape: ui.shape[kind], service: ui.service[kind],
        count: kind === "draw" ? ui.count.draw : 1 };
  if (!body.prompt) {
    ui.banner = { tone: "warn", icon: "✎", title: w(kind, "need"), text: t("form.need_text") };
    draw(true);
    return;
  }
  ui.banner = null;
  ui.detail = false;
  if (!add) ui.pick[kind] = 0;
  await act(`/api/jobs/${kind}/start`, body);
}

async function editAgain(kind) {
  const job = S.jobs[kind];
  if (job) {
    ui.drafts[`prompt-${kind}`] = job.prompt;
    ui.shape[kind] = job.shape;
    ui.service[kind] = job.service;
    if (kind === "draw") ui.count.draw = Math.min(job.total, S.max_count || 4);
  }
  ui.detail = false;
  await act(`/api/jobs/${kind}/clear`);
}

// 畫之前就知道每個帳號都用完了：先說最早什麼時候恢復（按鈕還是能按，可能已經恢復了）
function outBanner(kind) {
  const makers = S.makers[kind];
  const out = S.outlook[kind] || {};
  const sel = ui.service[kind] === "auto" ? makers[0].key : ui.service[kind];
  const o = out[sel];
  if (!o) return null;
  const name = makers.find((m) => m.key === sel).name;
  const alt = kind === "transcribe" ? null : makers.find((m) => m.key !== sel && !out[m.key] && S.usable[m.key]);
  if (alt) {
    const when = !o.when ? t("out.unknown") : o.who ? t("out.when_who", { when: o.when, who: o.who }) : t("out.when", { when: o.when });
    return bannerEl({ tone: "bad", icon: "⏳", title: t("out.title", { name }), text: t(`out.alt.${kind}`, { when, alt: alt.name }),
      act: [{ label: t("common.use", { name: alt.name }), run: () => { ui.service[kind] = alt.key; draw(true); } }] });
  }
  const spent = makers.filter((m) => out[m.key] && (m.key === sel || S.usable[m.key]));
  if (spent.length > 1) {
    const first = spent.filter((m) => out[m.key].ts).sort((a, b) => out[a.key].ts - out[b.key].ts)[0];
    const f = first ? out[first.key] : null;
    const text = !f ? t("out.unknown_dot") : f.who ? t("out.first_who", { when: f.when, who: f.who, name: first.name })
      : t("out.first", { when: f.when, name: first.name });
    return bannerEl({ tone: "bad", icon: "⏳", title: t("out.all"), text });
  }
  return bannerEl({ tone: "bad", icon: "⏳", title: t("out.title", { name }),
    text: !o.when ? t("out.unknown_dot") : o.who ? t("out.when_who_dot", { when: o.when, who: o.who }) : t("out.when_dot", { when: o.when }) });
}

function worksCard(kind) {
  const items = kind === "video" ? S.works.video : S.works.all;
  const head = h("div", { class: "row card-head" }, h("h3", { text: w(kind, "works") }), h("span", { class: "grow" }),
    h("button", { class: "btn ghost small", text: t("common.open_folder"), onclick: () => act("/api/works/folder") }));
  if (!items.length) {
    return h("div", { class: "card fill works-card" }, head,
      h("div", { class: "works-empty" }, h("img", { src: "/ui/empty-works.webp", alt: "" }),
        h("div", {}, h("h3", { text: w(kind, "empty") }), h("p", { class: "muted" }, w(kind, "empty1"), h("br"), w(kind, "empty2")))));
  }
  return h("div", { class: "card fill works-card" }, head,
    h("div", { class: "works" + (items.length > 4 ? " two" : "") }, items.map((item) =>
      h("button", { class: "thumb" + (item.video ? " vid" : ""), title: `${item.when} · ${item.name}`,
        "aria-label": t(item.video ? "works.video" : "works.image", { when: item.when }),
        onclick: () => { ui.viewer = item; draw(true); } }, mediaEl(item, "thumb"), h("span", { text: item.label })))));
}

function runningCard(job) {
  if (job.total > 1 && job.pieces) return batchCard(job);
  const queued = job.phase === "queued";
  const doing = w(job.kind, "doing");
  const title = queued
    ? h("h3", { text: queuedText(job) })
    : h("h3", { "data-since": job.started, "data-expect": EXPECT[job.kind], "data-text": doing, text: doing });
  const lines = job.lines.map((text, i) => {
    const now = !queued && i === job.lines.length - 1;
    return now
      ? h("div", { class: "now" }, `● ${text}`, tn("elapsed_paren", { t: h("span", { "data-since": job.started }) }))
      : h("div", { text: `– ${text}` });
  });
  return h("div", { class: "card fill job-card", "aria-live": "polite" },
    title,
    h("div", { class: "prompt-line", text: t("common.quote", { text: job.prompt }) }),
    h("div", { class: "progress" + (queued ? " paused" : "") }, h("i")),
    h("div", { class: "log follow" }, lines),
    h("div", { class: "grow-v" }),
    h("div", { class: "hint", text: w(job.kind, "wait") }));
}

// 「排隊中：等畫圖做完就開始」
const queuedText = (job) => t("run.queued", { what: t(`run.behind.${job.behind || "other"}`) });

// 一次畫好幾張：一張一行，畫好的那張馬上出現小圖
function batchCard(job) {
  const queued = job.phase === "queued";
  const made = job.pieces.filter((p) => p.state === "ok").length;
  const title = queued
    ? queuedText(job)
    : job.hands > 1
      ? t("batch.title_many", { total: job.total, hands: job.hands, min: Math.ceil((job.total - made) / job.hands) })
      : t("batch.title_one", { total: job.total, min: job.total - made });
  const rows = job.pieces.map((p) => {
    let pic, what, extra = null;
    if (p.state === "ok" && p.file) {
      pic = h("button", { class: "pic", "aria-label": t("batch.enlarge", { i: p.index }), onclick: () => { ui.viewer = p.file; draw(true); } },
        mediaEl(p.file, "thumb"));
      what = t("batch.ok");
      if (p.who) extra = h("span", { class: "muted small grow", text: p.who });
    } else if (p.state === "ok") {
      pic = h("div", { class: "pic" }, h("div", { class: "spin" }));
      what = t("batch.saving");
    } else if (p.state === "now") {
      pic = h("div", { class: "pic" }, h("div", { class: "spin" }));
      what = p.who ? t("batch.drawing_who", { who: p.who }) : t("batch.drawing");
      extra = h("span", { class: "muted small grow" }, tn("elapsed", { t: h("span", { "data-since": p.since }) }));
    } else if (p.state === "failed") {
      pic = h("div", { class: "pic" }, h("span", { class: "x", text: "!" }));
      what = t("batch.failed");
    } else {
      pic = h("div", { class: "pic" }, h("div", { class: "ring" }));
      what = queued ? t("batch.soon") : t("batch.wait");
    }
    return h("div", { class: `piece ${p.state}` }, pic, h("span", { class: "no", text: t("batch.no", { i: p.index }) }),
      h("span", { class: "what", text: what }), extra);
  });
  const last = job.lines.length ? job.lines[job.lines.length - 1] : "";
  return h("div", { class: "card fill job-card", "aria-live": "polite" },
    h("h3", { text: title }),
    h("div", { class: "prompt-line", text: t("common.quote", { text: job.prompt }) }),
    h("div", { class: "row count-bar" }, h("div", { class: "bar2" }, h("i", { style: { width: `${(made / job.total) * 100}%` } })),
      h("b", { text: t("batch.made", { made, total: job.total }) })),
    h("div", { class: "pieces" }, rows),
    h("div", { class: "grow-v" }),
    last ? h("div", { class: "hint ellipsis", title: last, text: t("batch.latest", { text: last }) }) : null,
    h("div", { class: "hint", text: t("batch.wait_hint") }));
}

function failCard(job) {
  const tr = job.kind === "transcribe";
  const again = (service) => (tr ? startTranscribe(true, service) : start(job.kind, true, service));
  const buttons = [h("button", { class: "btn primary big", "data-autofocus": true, disabled: ui.busy, onclick: () => again() }, t("common.retry"))];
  if (job.alt) buttons.push(h("button", { class: "btn", disabled: ui.busy, onclick: () => again(job.alt.key) }, t("common.use", { name: job.alt.name })));
  if (tr) buttons.push(h("button", { class: "btn ghost", onclick: () => anotherRecording() }, t("tr.other")));
  else buttons.push(h("button", { class: "btn ghost", onclick: () => editAgain(job.kind) }, t("fail.edit")));
  if (job.detail) {
    buttons.push(h("span", { class: "grow" }),
      h("button", { class: "link small", text: ui.detail ? t("fail.detail_hide") : t("fail.detail"), "aria-expanded": ui.detail ? "true" : "false",
        onclick: () => { ui.detail = !ui.detail; draw(true); } }));
  }
  return h("div", { class: "card fill job-card" },
    h("div", { class: "fail-head" }, h("div", { class: "xmark", text: "!" }),
      h("div", {}, h("h3", { text: job.title }), h("div", { class: "muted", text: job.text }))),
    h("div", { class: "prompt-line", text: tr ? audioLine(job) : t("common.quote", { text: job.prompt }) }),
    h("div", { class: "log", "data-scroll": "fail-log" }, job.lines.map((text) => h("div", { text: `– ${text}` }))),
    ui.detail ? h("pre", { class: "detail", text: job.detail }) : null,
    h("div", { class: "grow-v" }),
    h("div", { class: "row" }, buttons));
}

// ----- 畫好了 -----

function donePage(job) {
  const kind = job.kind;
  const files = job.files;
  const i = Math.min(ui.pick[job.kind] || 0, files.length - 1);
  const f = files[i];
  const stage = h("div", { class: "stage" }, h("div", { class: "preview" }, mediaEl(f, "big")));
  if (files.length > 1) {
    stage.append(h("div", { class: "strip" }, files.map((x, n) =>
      h("button", { class: "thumb" + (n === i ? " on" : "") + (x.video ? " vid" : ""), "aria-label": t("done.nth_of", { i: n + 1 }),
        onclick: () => { ui.pick[job.kind] = n; draw(true); } }, mediaEl(x, "thumb"), h("b", { text: String(n + 1) })))));
  }
  const meta = [job.winner, job.took ? t("done.took", { t: dur(job.took) }) : ""];
  if (f.video && ui.durations[f.url]) meta.push(t("done.video_len", { t: dur(ui.durations[f.url]) }));
  const batch = job.total > 1;
  const missing = (batch && job.missing) || [];
  const title = !batch ? w(kind, "made") : missing.length ? t("done.batch_some", { made: job.made, total: job.total })
    : t("done.batch_all", { total: job.total });
  const again = h("button", { class: "btn primary big", "data-autofocus": true, disabled: ui.busy, onclick: () => start(kind, true) },
    batch ? t("done.again_n", { n: job.total }) : w(kind, "again"));
  let top = [again];
  let bottom = [h("button", { class: "btn ghost", onclick: () => editAgain(kind) }, w(kind, "edit"))];
  let warn = null;
  if (missing.length) {
    const which = list(missing.map((m) => t("batch.no", { i: m.index })));
    // 沒畫出來的原因是 kit 印的中文：繁體中文照原樣，其他語言說可能的原因
    const why = lang !== "zh-TW" ? t("done.missing_why")
      : `${missing[0].why || t("done.no_image")}${/沒有(收到|給)/.test(missing[0].why || "沒有給") ? "：可能是描述被拒絕，或額度用完了" : ""}。`;
    warn = h("div", { class: "banner warn small-banner" }, h("span", { class: "icon", text: "⚠" }),
      h("div", {}, h("b", { text: t("done.missing", { which }) }), why));
    top = [h("button", { class: "btn primary big", "data-autofocus": true, disabled: ui.busy, onclick: () => start(kind, true, null, true) },
      t("done.fill", { n: missing.length }))];
    bottom = [h("div", { class: "row ghost-row" },
      h("button", { class: "btn ghost", disabled: ui.busy, onclick: () => start(kind, true) }, t("done.again_n", { n: job.total })),
      h("button", { class: "btn ghost", onclick: () => editAgain(kind) }, t("fail.edit")))];
  }
  return h("div", { class: "done-page" }, stage,
    h("div", { class: "side" },
      ui.banner ? bannerEl(ui.banner, () => { ui.banner = null; draw(true); }) : null,
      h("div", {}, h("h2", { text: title }), h("div", { class: "muted small", text: meta.filter(Boolean).join(" · ") })),
      warn,
      h("div", { class: "small muted fname", text: (files.length > 1 ? t("done.nth", { i: i + 1 }) : "") + t("done.fname", { name: f.name }) }),
      ...top,
      h("button", { class: "btn", onclick: () => act("/api/works/open", { name: f.name }) }, t("common.open")),
      h("button", { class: "btn", onclick: () => act("/api/works/reveal", { name: f.name }) }, t("common.open_folder")),
      pngButton(f),
      ...bottom));
}

// 「轉成 PNG」：只有 .webp 才有（舊版 PowerPoint 放不進 .webp）
function pngButton(f) {
  if (!f.webp) return null;
  if (f.png) {
    return h("div", { class: "png-done" }, t("png.done", { name: f.png }),
      h("button", { class: "link", text: t("common.open_folder"), onclick: () => act("/api/works/reveal", { name: f.png }) }));
  }
  const doing = ui.converting === f.name;
  return h("div", { class: "png-box" },
    h("button", { class: "btn", disabled: doing || ui.busy, onclick: () => toPng(f) }, doing ? t("png.doing") : t("png.button")),
    h("div", { class: "hint", text: t("png.hint") }));
}

// Chrome 本來就看得懂 .webp：畫到 canvas 再存成 PNG，不用另外裝東西
async function toPng(f) {
  ui.converting = f.name;
  draw(true);
  try {
    const img = new Image();
    img.src = f.url;
    await img.decode();
    const canvas = document.createElement("canvas");
    canvas.width = img.naturalWidth;
    canvas.height = img.naturalHeight;
    canvas.getContext("2d").drawImage(img, 0, 0);
    const blob = await new Promise((ok) => canvas.toBlob(ok, "image/png"));
    const data = await new Promise((ok, bad) => {
      const reader = new FileReader();
      reader.onload = () => ok(String(reader.result).split(",")[1]);
      reader.onerror = bad;
      reader.readAsDataURL(blob);
    });
    await act("/api/works/png", { name: f.name, data });
  } catch (e) {
    ui.banner = { tone: "bad", icon: "!", title: t("png.fail"), text: t("png.fail_text") };
  } finally {
    ui.converting = null;
    draw(true);
  }
}

// ----- 逐字稿（#25）-----

const pad2 = (n) => String(n).padStart(2, "0");
function hms(sec) {
  const s = Math.max(0, Math.round(sec));
  return `${pad2(Math.floor(s / 3600))}:${pad2(Math.floor((s % 3600) / 60))}:${pad2(s % 60)}`;
}
// 「3 小時 11 分」「25 分鐘」（跟 transcript.length_text 一樣）
function lengthText(sec) {
  const m = Math.max(1, Math.round(sec / 60));
  return m >= 60 ? t("tr.len_hm", { h: Math.floor(m / 60), m: m % 60 }) : t("tr.len_m", { m });
}
// 大約要等多久（跟 transcript.wait_minutes 一樣：一小時的錄音 2 到 5 分鐘）
function waitText(sec) {
  if (!sec) return "";
  if (sec <= (S.split_over || 1500)) return t("tr.wait_short");
  const hours = sec / 3600;
  const lo = Math.max(1, Math.round(hours * 2));
  return t("tr.wait_range", { lo, hi: Math.max(lo + 1, Math.ceil(hours * 5)) });
}
// 字數：繁體中文「1 萬 8 千字」「9 千字」；其他語言「18K characters」（Intl 的簡短寫法）
function charsText(n) {
  if (lang !== "zh-TW") return t("tr.chars", { n: new Intl.NumberFormat(lang, { notation: "compact" }).format(n) });
  if (n >= 10000) {
    const wan = Math.floor(n / 10000);
    const qian = Math.floor((n % 10000) / 1000);
    return qian ? `${wan} 萬 ${qian} 千字` : `${wan} 萬字`;
  }
  return n >= 1000 ? `${Math.floor(n / 1000)} 千字` : `${n} 字`;
}
// 很長的資料夾只留磁碟和最後兩層：「C:\…\專案\會議錄音」（完整的放在滑鼠移上去的說明）
function shortPath(p) {
  if (!p || p.length <= 34) return p;
  const bits = p.split("\\").filter(Boolean);
  return bits.length > 3 ? `${bits[0]}\\…\\${bits.slice(-2).join("\\")}` : p;
}
const sizeText = (bytes) => t("tr.size", { n: num(Math.max(1, Math.round(bytes / 1e6))) });
const audioLine = (job) => (job.audio ? t("tr.audio", { name: job.audio.name, len: job.duration ? lengthText(job.duration) : "" }).trim() : "");

function pickAudio() {
  ui.banner = null;
  act("/api/transcribe/pick");
}

// 「轉另一個錄音」「選別的錄音」：回到首頁、打開選檔案的視窗
async function anotherRecording() {
  ui.detail = false;
  await act("/api/jobs/transcribe/clear");
  pickAudio();
}

async function startTranscribe(again, service) {
  const job = S.jobs.transcribe;
  if (!again && !S.audio) {
    ui.banner = { tone: "warn", icon: "🎙", title: t("tr.need"), text: t("tr.need_text"), act: [{ label: t("tr.pick"), run: pickAudio }] };
    draw(true);
    return;
  }
  ui.banner = null;
  ui.detail = false;
  const body = again && job
    ? { again: true, service: service || job.service }
    : { note: (ui.drafts["note-transcribe"] || "").trim(), service: ui.service.transcribe };
  const r = await act("/api/jobs/transcribe/start", body);
  if (r && r.ok && !again) delete ui.drafts["note-transcribe"];
}

function transcribeForm() {
  const a = S.audio;
  let pick;
  if (S.picking) {
    pick = h("div", { class: "pick" }, h("div", { class: "mic" }, h("span", { class: "spin" })),
      h("div", { class: "what" }, h("div", { class: "fname", text: t("tr.picking") }), h("div", { class: "sub", text: t("tr.picking_sub") })),
      h("button", { class: "btn ghost small", text: t("tr.cant_see"), onclick: pickAudio }));
  } else if (a) {
    const sub = [shortPath(a.folder), sizeText(a.size), a.probing ? t("tr.reading_len") : a.duration ? lengthText(a.duration) : "",
      a.duration ? waitText(a.duration) : ""].filter(Boolean).join(t("common.dot"));
    pick = h("div", { class: "pick has" }, h("div", { class: "mic", text: "🎙\uFE0F" }),
      h("div", { class: "what" }, h("div", { class: "fname", text: a.name, title: a.path }), h("div", { class: "sub", text: sub })),
      h("button", { class: "btn ghost small", text: t("tr.change"), disabled: ui.busy, onclick: pickAudio }));
  } else {
    pick = h("div", { class: "pick" }, h("div", { class: "mic", text: "🎙\uFE0F" }),
      h("div", { class: "what" }, h("div", { class: "fname muted", text: t("tr.none") }), h("div", { class: "sub", text: t("tr.kinds") })),
      h("button", { class: "btn", text: t("tr.pick"), "data-autofocus": true, disabled: ui.busy, onclick: pickAudio }));
  }
  const key = "note-transcribe";
  const select = h("select", { class: "select", "aria-label": t("form.service"),
    onchange: (e) => { ui.service.transcribe = e.target.value; draw(true); } },
  h("option", { value: "auto", text: t("tr.auto") }),
  S.makers.transcribe.map((m) => h("option", { value: m.key, text: m.long ? m.name : t("tr.short_only", { name: m.name }) })));
  select.value = ui.service.transcribe;
  return h("div", { class: "card" },
    h("h3", { text: w("transcribe", "ask") }),
    pick,
    h("div", { class: "row nowrap", style: { marginTop: "14px" } }, h("span", { class: "label", text: t("tr.note") }),
      h("input", { class: "input note-in", "data-keep": key, maxlength: 2000, value: ui.drafts[key] || "",
        placeholder: t("tr.note_ph"), "aria-label": t("tr.note"),
        oninput: (e) => { ui.drafts[key] = e.target.value; } })),
    h("div", { class: "row", style: { marginTop: "10px" } }, h("span", { class: "label", text: t("form.service") }), select,
      h("span", { class: "grow" }),
      h("button", { class: "btn primary big", disabled: ui.busy || S.picking, onclick: () => startTranscribe() }, w("transcribe", "start"))),
    h("div", { class: "hint", style: { marginTop: "10px" }, text: w("transcribe", "hint") }));
}

function transcriptsCard() {
  const items = S.transcripts || [];
  const head = h("div", { class: "row card-head" }, h("h3", { text: w("transcribe", "works") }));
  if (!items.length) {
    return h("div", { class: "card fill works-card" }, head,
      h("div", { class: "works-empty" }, h("img", { src: "/ui/empty-transcripts.webp", alt: "" }),
        h("div", {}, h("h3", { text: w("transcribe", "empty") }),
          h("p", { class: "muted" }, w("transcribe", "empty1"), h("br"), w("transcribe", "empty2")))));
  }
  const open = (item) => { ui.tview = item; loadText(item.path); draw(true); };
  return h("div", { class: "card fill works-card" }, head,
    h("div", { class: "tlist", "data-scroll": "tlist" }, items.map((item) => {
      const sub = [shortPath(item.folder), item.chars ? charsText(item.chars) : "", item.missing ? t("tr.missing_n", { n: item.missing }) : "",
        item.pending ? t("tr.unfinished") : ""].filter(Boolean).join(t("common.dot"));
      return h("div", { class: "trow", role: "button", tabindex: "0", title: item.path, "aria-label": t("tr.preview", { name: item.name }),
        onclick: () => open(item), onkeydown: (e) => { if (e.key === "Enter") open(item); } },
      h("span", { class: "doc" }),
      h("div", { class: "tmain" }, h("b", { text: item.name }), h("span", { class: "muted small", text: sub })),
      h("span", { class: "when", text: whenText("d", item.at) }),
      h("button", { class: "btn ghost small", text: t("common.open"),
        onclick: (e) => { e.stopPropagation(); act("/api/transcripts/open", { path: item.path }); } }));
    })));
}

// 轉逐字稿中：短的錄音跟畫圖中一樣；長的錄音一段一格
function transcribingCard(job) {
  const parts = job.parts || [];
  const long = parts.length > 0;
  const wait = waitText(job.duration);
  let title;
  if (job.stage === "split") title = h("h3", { text: t("tr.splitting") });
  else if (long) title = h("h3", { text: t("tr.doing", { wait: wait || t("tr.wait_some") }) });
  else {
    const doing = t("tr.doing", { wait: wait || t("tr.wait_long") });
    title = h("h3", { "data-since": job.started, "data-expect": 240, "data-text": doing, text: doing });
  }
  const what = h("div", { class: "prompt-line", text: long ? t("tr.audio_split", { audio: audioLine(job), n: parts.length }) : audioLine(job) });
  const footer = h("div", { class: "row" }, h("div", { class: "hint", text: w("transcribe", "wait") }), h("span", { class: "grow" }),
    h("button", { class: "btn", disabled: job.stopped, onclick: () => { ui.stopAsk = true; draw(true); } }, job.stopped ? t("tr.stopping") : t("tr.stop")));
  if (!long) {
    const lines = job.lines.map((text, i) => (i === job.lines.length - 1 && job.phase === "running"
      ? h("div", { class: "now" }, `● ${text}`, tn("elapsed_paren", { t: h("span", { "data-since": job.started }) }))
      : h("div", { text: `– ${text}` })));
    return h("div", { class: "card fill job-card", "aria-live": "polite" }, title, what,
      h("div", { class: "progress" }, h("i")),
      h("div", { class: "log follow", "data-scroll": "tr-log" }, lines),
      h("div", { class: "grow-v" }), footer);
  }
  const made = parts.filter((p) => p.state === "ok").length;
  const segs = parts.map((p) => h("div", { class: `seg ${p.state}`, title: t("tr.part_span", { i: p.index, start: hms(p.start), end: hms(p.end) }) },
    p.state === "ok" ? "✓" : p.state === "failed" ? "!" : p.state === "now" ? h("span", { class: "spin light" }) : String(p.index)));
  const cur = parts.find((p) => p.state === "now");
  let nowLine = null;
  if (cur) {
    const doing = !job.now ? t("tr.switching") : job.now.who ? t("tr.now_who", { who: job.now.who, via: job.now.via }) : t("tr.now_via", { via: job.now.via });
    nowLine = h("div", { class: "nowline" }, t("tr.now", { i: cur.index, start: hms(cur.start), end: hms(cur.end) }), doing,
      tn("elapsed_paren", { t: h("span", { "data-since": cur.since || job.started }) }));
  }
  const end = parts[parts.length - 1].end;
  return h("div", { class: "card fill job-card", "aria-live": "polite" }, title, what,
    h("div", { class: "count-row" }, h("b", { text: t("tr.made", { made, total: parts.length }) }),
      h("span", { class: "muted small", text: t("tr.part_len", { m: Math.round((parts[0].end - parts[0].start) / 60) }) })),
    h("div", { class: "timeline" }, segs),
    h("div", { class: "tl-axis" }, h("span", { text: hms(0) }), h("span", { text: hms(end / 2) }), h("span", { text: hms(end) })),
    nowLine,
    h("div", { class: "log follow", "data-scroll": "tr-log" }, job.lines.slice(-12).map((text) => h("div", { text: `– ${text}` }))),
    h("div", { class: "grow-v" }), footer);
}

function stopDialog() {
  const job = S.jobs.transcribe;
  const close = () => { ui.stopAsk = false; draw(true); };
  if (!job || (job.phase !== "running" && job.phase !== "queued")) { ui.stopAsk = false; return h("div"); }
  const made = (job.parts || []).filter((p) => p.state === "ok").length;
  const keep = job.parts && job.parts.length ? (made ? t("tr.stop_keep", { n: made }) : t("tr.stop_none_parts")) : t("tr.stop_none");
  return h("div", { class: "overlay", onclick: (e) => { if (e.target.classList.contains("overlay")) close(); } },
    h("div", { class: "dialog", role: "dialog", "aria-modal": "true" },
      h("h3", { text: t("tr.stop_q") }),
      h("p", { text: keep }),
      h("p", { text: t("tr.stop_redo") }),
      h("div", { class: "row" },
        h("button", { class: "btn", text: t("tr.keep_going"), "data-autofocus": true, onclick: close }),
        h("button", { class: "btn danger", text: t("tr.stop"), onclick: () => { ui.stopAsk = false; act("/api/jobs/transcribe/stop"); } }))));
}

async function loadText(path, force) {
  const have = ui.texts[path];
  if (have && (have.loading || (!force && !have.error))) return;
  ui.texts[path] = { loading: true };
  try {
    const r = await api("/api/transcripts/read", { path });
    ui.texts[path] = r && r.ok ? { text: r.text, chars: r.chars, truncated: r.truncated } : { error: (r && r.error) || t("tr.cant_read") };
  } catch (e) {
    ui.texts[path] = { error: t("tr.cant_read") };
  }
  ui.textsVer++;
  draw(true);
}

async function copyText(path) {
  try {
    const r = await api("/api/transcripts/read", { path, full: true });
    if (!r || !r.ok) throw new Error("read");
    try {
      await navigator.clipboard.writeText(r.text);
    } catch (e) {  // 視窗沒有在最前面時 navigator.clipboard 不能用：用舊的方法
      const area = h("textarea", { style: { position: "fixed", left: "-9999px" } });
      area.value = r.text;
      document.body.append(area);
      area.select();
      const ok = document.execCommand("copy");
      area.remove();
      if (!ok) throw e;
    }
    ui.copied = path;
    draw(true);
    setTimeout(() => { if (ui.copied === path) { ui.copied = ""; draw(true); } }, 2500);
  } catch (e) {
    ui.banner = { tone: "bad", icon: "!", title: t("common.copy_fail"), text: t("tr.copy_fail_text") };
    draw(true);
  }
}

// 逐字稿的樣子：「──── 時間 ────」分隔線、[00:12:34] 淡色、「說話者 1：」粗體、沒轉出來的段落黃底
// （逐字稿是 kit 寫的中文：「（這一段沒轉出來）」這幾個字照原樣認）
const SPEAKER = /^((?:\[[\d:]+\]\s*)?)([^\s：:\[\]]{1,15}(?:\s?\d{1,2})?[：:])?\s*(.*)$/;
// 逐字稿是哪種字（不一定跟畫面同一個語言）：用對的字型，中文的會議在韓文、日文的畫面裡也是中文的字形
function textLang(text) {
  const s = text.slice(0, 8000);
  const count = (re) => (s.match(re) || []).length;
  if (count(/[\u3040-\u30ff]/g) > 20) return "ja";
  if (count(/[\uac00-\ud7af]/g) > 20) return "ko";
  if (count(/[\u4e00-\u9fff]/g) <= 20) return null;
  const hans = count(/[们这说为国会时来对开关门问发见过还没个]/g), hant = count(/[們這說為國會時來對開關門問發見過還沒個]/g);
  return hans > hant ? "zh-CN" : "zh-TW";
}

function docView(path) {
  const doc = ui.texts[path];
  if (!doc || doc.loading) return h("div", { class: "doc-view muted" }, t("tr.loading"));
  if (doc.error) return h("div", { class: "doc-view muted", text: doc.error });
  const key = `${path}|${doc.chars}|${doc.text.length}`;
  if (docs.has(key)) return docs.get(key);
  const out = h("div", { class: "doc-view", "data-scroll": `doc:${path}`, tabindex: "0" });
  const tl = textLang(doc.text);
  if (tl) out.setAttribute("lang", tl);
  for (const raw of doc.text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line) continue;
    const div = /^─+\s*(.+?)\s*─+$/.exec(line);
    if (div) { out.append(h("div", { class: "divider", text: div[1] })); continue; }
    if (/^（(這一段沒轉出來|還沒轉到這一段)）$/.test(line)) { out.append(h("div", { class: "gap", text: line })); continue; }
    const m = SPEAKER.exec(line);
    out.append(h("p", {}, m[1] ? h("span", { class: "t", text: m[1].trim() }) : null,
      m[2] ? h("span", { class: "who", text: m[2] }) : null, m[3]));
  }
  if (doc.truncated) out.append(h("p", { class: "muted small", text: t("tr.truncated") }));
  docs.clear();
  docs.set(key, out);
  return out;
}

function transcriptDonePage(job) {
  const tr = job.transcript;
  loadText(tr.path);
  const parts = job.parts || [];
  const missing = job.missing || [];
  let title = t("tr.done");
  if (job.stopped) title = t("tr.stopped");
  else if (missing.length) title = t("tr.done_missing", { n: missing.length });
  const meta = [job.stopped ? t("tr.made", { made: job.made, total: job.total }) : "", job.winner,
    job.took ? t("done.took", { t: dur(job.took) }) : ""].filter(Boolean).join(t("common.dot"));
  const warn = [];
  const banner = (icon, head, text) => h("div", { class: "banner warn small-banner" }, h("span", { class: "icon", text: icon }),
    h("div", {}, h("b", { text: head }), text));
  if (missing.length && !job.stopped) {
    const which = missing.length > 3 ? t("tr.parts_n", { n: missing.length }) : list(missing.map((p) => t("tr.part", { i: p.index })));
    warn.push(banner("⚠", t("tr.missing_title", { which }), t("tr.missing_text")));
  }
  if (job.stopped) warn.push(banner("■", t("tr.left_title", { n: job.total - job.made }), t("tr.left_text")));
  if (job.incomplete) warn.push(banner("⚠", t("tr.incomplete_title"), t("tr.incomplete_text")));
  const again = missing.length || job.stopped || job.incomplete;
  const notes = [];
  if (parts.length) notes.push(t("tr.note_speakers"));
  if (job.gemini) notes.push(t("tr.note_differs"));
  const got = ui.texts[tr.path];
  const chars = (got && got.chars) || tr.chars;
  let partsText = "";
  if (parts.length) {
    partsText = job.stopped ? t("tr.made", { made: job.made, total: parts.length })
      : missing.length ? t("tr.parts_missing", { n: parts.length, m: missing.length }) : t("tr.parts_n", { n: parts.length });
  }
  const head = [chars ? charsText(chars) : "", partsText].filter(Boolean).join(t("common.dot"));
  return h("div", { class: "done-page" },
    h("div", { class: "doc-wrap" },
      h("div", { class: "doc-head" }, h("b", { text: tr.name }), h("span", { class: "muted small", text: head })),
      docView(tr.path)),
    h("div", { class: "side" },
      ui.banner ? bannerEl(ui.banner, () => { ui.banner = null; draw(true); }) : null,
      h("div", {}, h("h2", { text: title }), h("div", { class: "muted small", text: meta })),
      ...warn,
      h("div", { class: "small muted fname", title: tr.path,
        text: tr.next_to_audio ? t("tr.fname_next", { name: tr.name }) : t("done.fname", { name: tr.name }) }),
      h("button", { class: "btn primary big", "data-autofocus": true, onclick: () => act("/api/transcripts/open", { path: tr.path }) }, t("tr.open")),
      again ? h("button", { class: "btn", disabled: ui.busy, onclick: () => startTranscribe(true) }, t("tr.again")) : null,
      h("button", { class: "btn", onclick: () => copyText(tr.path) }, ui.copied === tr.path ? t("common.copied") : t("tr.copy")),
      h("button", { class: "btn", onclick: () => act("/api/transcripts/reveal", { path: tr.path }) }, t("common.open_folder")),
      h("button", { class: "btn ghost", onclick: () => anotherRecording() }, t("tr.another")),
      notes.length ? h("div", { class: "side-note" }, notes.map((n) => h("div", { text: n }))) : null));
}

// 最近的逐字稿：點一下放大預覽
function transcriptViewer() {
  const tv = ui.tview;
  const close = () => { ui.tview = null; draw(true); };
  const got = ui.texts[tv.path];
  const chars = (got && got.chars) || tv.chars;
  const meta = [whenText("d", tv.at), chars ? charsText(chars) : "", shortPath(tv.folder)].filter(Boolean).join(t("common.dot"));
  return h("div", { class: "overlay", onclick: (e) => { if (e.target.classList.contains("overlay")) close(); } },
    h("div", { class: "viewer", role: "dialog", "aria-modal": "true", "aria-label": tv.name },
      h("div", { class: "doc-head" }, h("b", { text: tv.name }), h("span", { class: "muted small ellipsis", text: meta })),
      docView(tv.path),
      h("div", { class: "row viewer-bar" },
        h("button", { class: "btn", onclick: () => act("/api/transcripts/open", { path: tv.path }) }, t("tr.open")),
        h("button", { class: "btn", onclick: () => copyText(tv.path) }, ui.copied === tv.path ? t("common.copied") : t("tr.copy")),
        h("button", { class: "btn", onclick: () => act("/api/transcripts/reveal", { path: tv.path }) }, t("common.open_folder")),
        h("span", { class: "grow" }),
        h("button", { class: "btn ghost", "data-autofocus": true, onclick: close }, t("common.close")))));
}

function selectingText() {
  const sel = document.getSelection();
  if (!sel || sel.isCollapsed || !sel.anchorNode) return false;
  const el = sel.anchorNode.nodeType === 1 ? sel.anchorNode : sel.anchorNode.parentElement;
  return Boolean(el && el.closest(".doc-view"));
}

// ----- 最近的作品：放大來看 -----

function viewerEl() {
  const all = [...S.works.all, ...S.works.video];
  const x = all.find((item) => item.name === ui.viewer.name) || ui.viewer;
  const close = () => { ui.viewer = null; draw(true); };
  return h("div", { class: "overlay", onclick: (e) => { if (e.target.classList.contains("overlay")) close(); } },
    h("div", { class: "viewer", role: "dialog", "aria-modal": "true", "aria-label": x.name },
      h("div", { class: "preview" }, mediaEl(x, "big")),
      h("div", { class: "row viewer-bar" },
        h("div", { class: "viewer-info" }, h("b", { text: x.when }), h("div", { class: "small muted ellipsis", text: x.name })),
        h("span", { class: "grow" }),
        h("button", { class: "btn", onclick: () => act("/api/works/open", { name: x.name }) }, t("common.open")),
        h("button", { class: "btn", onclick: () => act("/api/works/reveal", { name: x.name }) }, t("common.open_folder")),
        x.webp && !x.png ? h("button", { class: "btn", disabled: ui.converting === x.name || ui.busy, onclick: () => toPng(x) },
          ui.converting === x.name ? t("png.doing") : t("png.button")) : null,
        x.png ? h("span", { class: "small muted", text: t("png.done", { name: x.png }).replace(/ · $/, "") }) : null,
        h("button", { class: "btn ghost", "data-autofocus": true, onclick: close }, t("common.close")))));
}

// ----- 帳號 -----

function accountCard(a) {
  const n = a.account;
  const head = h("div", { class: "acct-head" });
  if (ui.editing === n) {
    const key = `name-${n}`;
    if (!(key in ui.drafts)) ui.drafts[key] = a.name || "";
    const save = () => {
      const name = ui.drafts[key];
      delete ui.drafts[key];
      ui.editing = null;
      act(`/api/accounts/${n}/name`, { name });
    };
    head.append(
      h("input", { class: "input", "data-keep": key, "data-autofocus": true, maxlength: 20, value: ui.drafts[key],
        placeholder: t("acct.name_ph"), "aria-label": t("acct.name_label"),
        oninput: (e) => { ui.drafts[key] = e.target.value; },
        onkeydown: (e) => { if (e.key === "Enter" && !e.isComposing) save(); } }),
      h("button", { class: "btn small primary", text: t("acct.save"), onclick: save }));
  } else {
    head.append(h("span", { class: "acct-name", text: a.title, title: a.title }));
    if (a.disabled) head.append(h("span", { class: "tag", text: t("acct.disabled") }));
    else if (a.working) head.append(h("span", { class: "tag work", text: a.working }));
    else if (a.busy) head.append(h("span", { class: "tag busy", text: t("acct.reading") }));
    head.append(h("button", { class: "more" + (ui.menu === n ? " on" : ""), text: "⋯", "aria-label": t("acct.more"),
      onclick: () => { ui.menu = ui.menu === n ? null : n; draw(true); } }));
  }

  const card = h("div", { class: "acct" + (a.disabled ? " off" : "") + (a.working ? " working" : "") }, head);
  if (a.disabled) {
    card.append(h("div", { class: "svc-foot" }, t("acct.off_text"), " ",
      h("button", { class: "link", text: t("acct.enable"), onclick: () => act(`/api/accounts/${n}/enable`) })));
  }
  for (const s of a.services) {
    if (ui.tab === "video" && !s.video) continue;  // 這個服務不能做影片
    card.append(serviceRow(n, ui.tab === "video" ? { ...s, ...s.video } : s));
  }
  if (ui.menu === n) card.append(menuEl(a));
  return card;
}

function serviceRow(n, s) {
  const primary = s.name === S.primary;
  const top = h("div", { class: "svc-top" }, h("span", { class: "svc-name", text: s.name }),
    s.plan ? h("span", { class: "plan", text: s.plan }) : null,
    h("span", { class: `svc-word word-${s.tone}`, text: s.word }));
  const row = h("div", { class: "svc" }, top);
  if (s.bar !== null && s.bar !== undefined) {
    row.append(h("div", { class: `bar ${s.tone}` }, h("i", { style: { width: `${Math.max(0, Math.min(100, s.bar))}%` } })));
  }
  if (s.relogin && primary) {
    row.append(h("button", { class: "btn small", text: t("acct.relogin"), onclick: () => act(`/api/accounts/${n}/login`) }));
  }
  const foot = h("div", { class: "svc-foot" + (s.spent ? " spent" : "") }, s.foot);
  if (s.relogin && !primary) {
    foot.append(" · ", h("button", { class: "link", text: t("acct.login"), onclick: () => act(`/api/accounts/${n}/login`) }));
  }
  if (s.foot || foot.childNodes.length > 1) row.append(foot);
  return row;
}

function menuEl(a) {
  const n = a.account;
  const close = () => { ui.menu = null; };
  const items = [
    h("button", { text: t("acct.rename"), onclick: () => { close(); ui.editing = n; draw(true); } }),
  ];
  if (!a.disabled) {
    items.push(h("button", { text: t("acct.relogin"), onclick: () => { close(); act(`/api/accounts/${n}/login`); } }));
    items.push(h("button", { text: t("acct.disable"), onclick: () => { close(); act(`/api/accounts/${n}/disable`); } }));
  } else {
    items.push(h("button", { text: t("acct.enable"), onclick: () => { close(); act(`/api/accounts/${n}/enable`); } }));
  }
  items.push(h("button", { class: "del", text: t("acct.remove"),
    onclick: () => { close(); ui.confirm = { account: n, title: a.title === t("acct.only") ? t("acct.n", { n }) : a.title }; draw(true); } }));
  return h("div", { class: "menu", role: "menu" }, items);
}

function confirmDialog() {
  const c = ui.confirm;
  const remove = async () => {
    ui.confirm = null;
    const r = await act(`/api/accounts/${c.account}/remove`);
    if (r && r.code === "open") {
      ui.banner = { tone: "warn", icon: "🪟", title: t("remove.open_title", { who: c.title }), text: t("remove.open_text"),
        act: [{ label: t("remove.continue"), run: () => { ui.banner = null; ui.confirm = c; remove(); } }] };
    } else if (r && r.code === "failed") {
      ui.banner = { tone: "bad", icon: "!", title: t("remove.failed"), text: t("remove.failed_text") };
    } else if (r && r.ok) {
      ui.banner = null;
    }
    draw(true);
  };
  return h("div", { class: "overlay", onclick: (e) => { if (e.target.classList.contains("overlay")) { ui.confirm = null; draw(true); } } },
    h("div", { class: "dialog", role: "dialog", "aria-modal": "true" },
      h("h3", { text: t("remove.q", { who: c.title }) }),
      h("p", { text: t("remove.p1") }),
      h("p", { text: t("remove.p2") }),
      h("div", { class: "row" },
        h("button", { class: "btn", text: t("remove.cancel"), "data-autofocus": true, onclick: () => { ui.confirm = null; draw(true); } }),
        h("button", { class: "btn danger", text: t("remove.ok"), onclick: remove }))));
}

function bannerEl(b, dismiss) {
  const acts = (b.act || []).map((x) => h("button", { class: "btn" + (x.primary ? " primary" : ""), text: x.label, onclick: x.run }));
  if (!acts.length && dismiss) acts.push(h("button", { class: "btn ghost small", text: t("app.got_it"), onclick: dismiss }));
  return h("div", { class: `banner ${b.tone}` }, h("span", { class: "icon", text: b.icon }),
    h("div", {}, h("b", { text: b.title }), b.text), h("div", { class: "act" }, acts));
}

function emptyPage() {
  return h("div", { class: "center" },
    h("img", { class: "art", src: "/ui/empty-accounts.webp", alt: "" }),
    h("h2", { text: t("empty.title") }),
    h("p", { text: t("empty.text") }),
    ui.banner ? bannerEl(ui.banner, () => { ui.banner = null; draw(true); }) : null,
    h("button", { class: "btn primary big", disabled: ui.busy, "data-autofocus": true, onclick: () => act("/api/accounts/add") }, t("acct.add")));
}

// ----- 新增帳號／重新登入 -----

function flowPage(right) {
  const f = S.flow;
  if (f.phase === "waiting" || f.phase === "checking") {
    right.append(h("button", { class: "btn ghost", text: t("flow.cancel"), onclick: () => act("/api/login/cancel") }));
    const checking = f.phase === "checking";
    const steps = h("div", { class: "steps" + (checking ? " done" : "") },
      h("div", { class: "step" }, h("div", { class: "num", text: checking ? "✓" : "1" }), h("h4", { text: t("flow.s1") }),
        h("p", {}, t("flow.s1a"), h("br"), t("flow.s1b"))),
      h("div", { class: "step" }, h("div", { class: "num", text: checking ? "✓" : "2" }), h("span", { class: "opt tag", text: t("flow.optional") }),
        h("h4", { text: t("flow.s2") }),
        h("p", {}, t("flow.s2a"), h("br"), t("flow.s2b"))),
      h("div", { class: "step" }, h("div", { class: "num", text: checking ? "✓" : "3" }), h("h4", { text: t("flow.s3") }),
        h("p", {}, t("flow.s3a"), h("br"), t("flow.s3b"))));
    const wait = checking
      ? h("div", { class: "waitbar" }, h("span", { class: "spin" }), t("flow.checking"))
      : h("div", { class: "waitbar" }, h("span", { class: "spin" }), t("flow.waiting"),
        h("button", { class: "btn ghost", text: t("flow.reopen"), onclick: () => act("/api/login/reopen") }));
    return h("div", { class: "steps-page" },
      h("div", {}, h("h2", { text: f.new ? t("flow.new") : t("flow.relogin", { who: f.title }) }),
        h("p", { class: "muted", style: { margin: "4px 0 0" }, text: t("flow.opened") })),
      steps, wait,
      !checking && f.elapsed > 600 ? h("p", { class: "muted small", text: t("flow.still") }) : null,
      ui.banner ? bannerEl(ui.banner, () => { ui.banner = null; draw(true); }) : null);
  }
  if (f.phase === "ok") {
    const key = `finish-${f.account}`;
    if (!(key in ui.drafts)) ui.drafts[key] = f.name || "";
    const finish = () => {
      const name = ui.drafts[key];
      delete ui.drafts[key];
      ui.tab = "draw";
      act("/api/login/finish", { name });
    };
    return h("div", { class: "center" },
      h("div", { class: "check", text: "✓" }),
      h("h2", { text: f.new ? t("flow.ok_new", { n: f.account }) : t("flow.ok_again", { who: f.title }) }),
      h("div", { class: "result-list" }, f.lines.map((l) =>
        h("div", {}, h("span", { class: l.ok ? "ok" : "muted", text: l.ok ? "✓" : "－" }), h("span", { text: l.text })))),
      h("div", { class: "row" }, h("span", { class: "label", text: t("flow.name") }),
        h("input", { class: "input", "data-keep": key, maxlength: 20, value: ui.drafts[key], placeholder: t("flow.name_ph"),
          "aria-label": t("acct.name_label"), style: { width: "260px" },
          oninput: (e) => { ui.drafts[key] = e.target.value; }, onkeydown: (e) => { if (e.key === "Enter" && !e.isComposing) finish(); } })),
      h("button", { class: "btn primary big", text: t("flow.finish"), "data-autofocus": true, onclick: finish }));
  }
  if (f.phase === "fail") {
    return h("div", { class: "center" },
      h("div", { class: "xmark", text: "!" }),
      h("h2", { text: t("flow.fail") }),
      h("p", { text: f.message }),
      h("div", { class: "row" },
        h("button", { class: "btn", text: t("flow.discard"), onclick: () => act("/api/login/discard") }),
        h("button", { class: "btn primary big", text: t("common.retry"), "data-autofocus": true, onclick: () => act("/api/login/retry") })),
      h("p", { class: "small", text: t("flow.fail_note") }),
      ui.banner ? bannerEl(ui.banner, () => { ui.banner = null; draw(true); }) : null);
  }
  // error：登入視窗開不起來（沒有 Chrome、公司鎖住…；被鎖住的話會先顯示「被鎖住了」那一頁）
  return h("div", { class: "center" },
    h("div", { class: "xmark", text: "!" }),
    h("h2", { text: t("flow.error") }),
    h("p", { text: f.message }),
    S.pc_checking ? h("p", { class: "small", text: t("flow.checking_pc") }) : null,
    h("button", { class: "btn", text: t("flow.home"), onclick: () => act("/api/login/cancel") }));
}

// ----- 這台電腦被鎖住了（kit doctor 的結果） -----

// kit doctor 的問題（中文）：有代號的換成這個語言的說明（tools/doctor.ps1 的 Say-Bad）
function doctorWords(p) {
  const key = `doctor.${p.id}`;
  if (lang === "zh-TW" || !p.id || !(key in L)) return [p.problem, p.fix];
  const params = { ...(p.params || {}) };
  if (params.why) params.why = t(`doctor.why.${params.why}`);
  let fix = t(`${key}_fix`, params);
  if (p.id === "site" && params.proxy) fix += t("doctor.site_proxy", params);
  return [t(key, params), fix];
}

function lockedPage() {
  const problems = S.blocked;
  const byIT = problems.some((p) => /IT|公司/.test(p.problem + p.fix));  // doctor 的原文（中文）有沒有說要請 IT
  const words = problems.map(doctorWords);
  const copy = async (e) => {
    const text = `${t("lock.copy_head")}\n` + words.map(([problem, fix]) => `・${problem}\n  ${fix}`).join("\n");
    try { await navigator.clipboard.writeText(text); e.target.textContent = t("common.copied"); } catch (err) { e.target.textContent = t("common.copy_fail"); }
  };
  return h("div", { class: "center" },
    h("img", { class: "art sm", src: "/ui/locked.webp", alt: "" }),
    h("h2", { text: byIT ? t("lock.title_it") : t("lock.title") }),
    h("p", { text: byIT ? t("lock.text_it") : t("lock.text") }),
    h("div", { class: "doctor" }, words.map(([problem, fix]) =>
      h("div", { class: "item" }, h("span", { class: "x", text: "✗" }),
        h("div", {}, h("b", { text: problem }), h("span", { class: "muted small", text: fix }))))),
    h("div", { class: "row" },
      byIT ? h("button", { class: "btn", text: t("lock.copy"), onclick: copy }) : null,
      h("button", { class: "btn primary", disabled: S.pc_checking, text: S.pc_checking ? t("lock.checking") : (byIT ? t("lock.recheck_it") : t("lock.recheck")),
        onclick: () => act("/api/check-pc") })));
}

poll();
