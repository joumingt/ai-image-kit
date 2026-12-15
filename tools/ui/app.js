// 「AI 畫圖」視窗的畫面：每 1～2 秒問一次 /api/state，照狀態畫出來（畫面照 docs/設計稿/ 的稿子）。
// 使用者打的字（描述、帳號名字）一律用 textContent 放進去，不用 innerHTML。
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
};
const docs = new Map();  // 逐字稿的畫面留著重用：重畫時不重新排版、捲到哪裡留著
const media = new Map(); // 圖、影片的元素留著重用：重畫時不重新載入、不會閃
let mediaUsed = new Set();

const SHAPES = { draw: [["16:9", "橫的 16:9"], ["9:16", "直的 9:16"], ["1:1", "方形 1:1"]],
                 video: [["16:9", "橫的 16:9"], ["9:16", "直的 9:16"]] };
const WORDS = {
  draw: { ask: "想畫什麼？", start: "開始畫圖", doing: "畫圖中，大約要等一分鐘…", expect: 75, made: "畫好了！", again: "再畫一張",
          edit: "改一下描述再畫", works: "最近的作品", empty: "還沒有作品", tab: "畫圖",
          placeholder: "例如：一隻橘貓趴在窗邊曬太陽，溫暖寫實的風格",
          emptyText: ["在上面寫想畫什麼，按「開始畫圖」。", "畫好的圖會出現在這裡。"], wait: "可以先去做別的事，畫好了這裡會顯示。",
          hint: "ⓘ 不畫真實的人（明星、政治人物）和品牌商標，會被拒絕。" },
  video: { ask: "想做什麼影片？", start: "開始做影片", doing: "做影片中，大約要等 1 到 3 分鐘…", expect: 200, made: "影片做好了！",
           again: "再做一支", edit: "改一下描述再做", works: "最近的影片", empty: "還沒有影片", tab: "做影片",
           placeholder: "寫誰在做什麼、在哪裡，例如：一隻柴犬在海邊沙灘上奔跑，夕陽，鏡頭跟著牠跑",
           emptyText: ["在上面寫想做什麼影片，按「開始做影片」。", "做好的影片會出現在這裡。"], wait: "可以先去做別的事，做好了這裡會顯示。",
           hint: "ⓘ 一支大約 10 秒、有聲音，要等 1 到 3 分鐘。Muse 一支大約用掉每週的 2%；Gemini 一天能做幾支看方案。不做真實的人和品牌商標。" },
  transcribe: { ask: "要轉哪個錄音？", start: "開始轉逐字稿", tab: "逐字稿", works: "最近的逐字稿", empty: "還沒有逐字稿",
                emptyText: ["選一個錄音檔，按「開始轉逐字稿」。", "轉好的逐字稿會出現在這裡。"], wait: "可以先去做別的事，轉好了這裡會顯示。",
                hint: "ⓘ 錄音會上傳到你自己的 Gemini／Muse 帳號。逐字稿存在錄音旁邊（同名的 .txt）。" },
};

// ---------- 小工具 ----------

// 「帳號 3 」「帳號 2（公司的）」：數字後面接中文時空一格比較好讀（跟 kit.py 的 _d 一樣）
const sp = (title) => (/\d$/.test(title) ? `${title} ` : title);
const nowSec = () => Date.now() / 1000 + clock;
function dur(sec) {
  sec = Math.max(0, Math.floor(sec));
  if (sec < 60) return `${sec} 秒`;
  return sec % 60 ? `${Math.floor(sec / 60)} 分 ${sec % 60} 秒` : `${sec / 60} 分鐘`;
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
      ui.banner = { tone: "bad", icon: "!", title: "沒有做成", text: r.error };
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

function setState(next) {
  S = next;
  clock = S.now - Date.now() / 1000;
}

async function refreshNow() {
  try { setState(await api("/api/state")); } catch (e) { /* 下一輪再試 */ }
}

const running = () => S && Object.values(S.jobs || {}).some((j) => j && (j.phase === "running" || j.phase === "queued"));

let failures = 0;
async function poll() {
  try {
    setState(await api("/api/state"));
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
      el.textContent = sec > Number(el.dataset.expect) ? "比平常久一點，再等一下…" : el.dataset.text;
    } else {
      el.textContent = dur(sec);
    }
  }
}
setInterval(tick, 1000);

window.addEventListener("pagehide", () => navigator.sendBeacon("/api/bye", ""));
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  if (ui.viewer) { ui.viewer = null; draw(true); }
  else if (ui.tview) { ui.tview = null; draw(true); }
  else if (ui.stopAsk) { ui.stopAsk = false; draw(true); }
  else if (ui.confirm) { ui.confirm = null; draw(true); }
  else if (ui.menu !== null) { ui.menu = null; draw(true); }
  else if (ui.editing !== null) { ui.editing = null; draw(true); }
});
document.addEventListener("click", (e) => {
  if (ui.menu !== null && !e.target.closest(".menu") && !e.target.closest(".more")) { ui.menu = null; draw(true); }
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
    ui.tview && ui.tview.path, ui.textsVer, ui.stopAsk, ui.copied]);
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
      h("h2", { text: "這個視窗已經沒有在用了" }),
      h("p", { text: "請把它關掉，再從桌面上的「AI 畫圖」圖示打開。" })));
    return;
  }
  if (!S) return;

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
function mediaEl(w, mode) {
  const key = `${mode}:${w.url}`;
  mediaUsed.add(key);
  if (media.has(key)) return media.get(key);
  let el;
  if (!w.video) {
    el = h("img", { src: w.url, alt: mode === "big" ? w.name : "", decoding: "async" });
  } else if (mode === "thumb") {
    el = h("video", { src: `${w.url}#t=0.5`, preload: "metadata", muted: true, tabindex: "-1" });
    el.muted = true;
  } else {
    el = h("video", { src: w.url, controls: true, preload: "metadata" });
    el.addEventListener("loadedmetadata", () => {
      if (Number.isFinite(el.duration)) { ui.durations[w.url] = Math.round(el.duration); draw(true); }
    });
  }
  media.set(key, el);
  return el;
}

const TAB_BUSY = { draw: "畫圖中", video: "做影片中", transcribe: "轉逐字稿中" };
function tabsEl(tabs) {
  for (const kind of ["draw", "video", "transcribe"]) {
    const job = S.jobs[kind];
    const busy = job && (job.phase === "running" || job.phase === "queued");
    tabs.append(h("button", { class: "tab" + (ui.tab === kind ? " on" : ""), "aria-pressed": ui.tab === kind ? "true" : "false",
      onclick: () => { ui.tab = kind; ui.banner = null; ui.menu = null; draw(true); } },
      WORDS[kind].tab, busy ? h("span", { class: "tab-dot", title: TAB_BUSY[kind], "aria-label": TAB_BUSY[kind] }) : null));
  }
}

// ----- 首頁：左邊做事，右邊帳號 -----

function homePage(right, job) {
  right.append(S.updated ? `剩多少：${S.updated}` : "剩多少");
  if (S.refreshing) right.append(" · 更新中…");
  else right.append(" · ", h("button", { class: "link", text: "重新整理", onclick: () => act("/api/refresh") }));

  const kind = ui.tab;
  const left = [];
  if (ui.banner) left.push(bannerEl(ui.banner, () => { ui.banner = null; draw(true); }));
  for (const text of S.notices || []) {
    left.push(bannerEl({ tone: "info", icon: "ⓘ", title: "自動更新好了", text }, () => act("/api/notices/clear")));
  }
  if (job && (job.phase === "running" || job.phase === "queued")) left.push(kind === "transcribe" ? transcribingCard(job) : runningCard(job));
  else if (job && job.phase === "failed") left.push(failCard(job));
  else if (kind === "transcribe") {
    if (job && job.phase === "stopped") {
      left.push(bannerEl({ tone: "info", icon: "■", title: "停止了", text: "一段都還沒轉好，所以沒有留下逐字稿。" },
        () => act("/api/jobs/transcribe/clear")));
    }
    if (S.audio_error) {
      left.push(bannerEl({ tone: "bad", icon: "!", title: "不能轉這個檔案", text: S.audio_error,
        act: [{ label: "選別的錄音…", run: () => { act("/api/transcribe/dismiss"); pickAudio(); } }] }));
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
  const items = [h("div", { class: "col-head" }, h("h3", { text: "我的帳號" }))];
  for (const a of S.accounts) items.push(accountCard(a));
  if (S.can_add) {
    items.push(h("button", { class: "btn dashed wide", disabled: ui.busy, onclick: () => act("/api/accounts/add") }, "＋ 新增帳號"));
  }
  return items;
}

function formCard(kind) {
  const w = WORDS[kind];
  const key = `prompt-${kind}`;
  const shapes = h("div", { class: "row", role: "radiogroup", "aria-label": "形狀" }, h("span", { class: "label", text: "形狀" }),
    SHAPES[kind].map(([value, label]) => h("button", { class: "chip" + (ui.shape[kind] === value ? " on" : ""), role: "radio",
      "aria-checked": ui.shape[kind] === value ? "true" : "false", text: label,
      onclick: () => { ui.shape[kind] = value; draw(true); } })));
  const select = h("select", { class: "select", "aria-label": "用哪個",
    onchange: (e) => { ui.service[kind] = e.target.value; draw(true); } },
  h("option", { value: "auto", text: "自動（帳號輪流用）" }),
  S.makers[kind].map((m) => h("option", { value: m.key, text: m.name })));
  select.value = ui.service[kind];
  const count = kind === "draw" ? ui.count.draw : 1;
  const counts = kind !== "draw" ? null : h("div", { class: "row", role: "radiogroup", "aria-label": "張數", style: { marginTop: "10px" } },
    h("span", { class: "label", text: "張數" }),
    Array.from({ length: S.max_count || 4 }, (_, i) => i + 1).map((n) => h("button", {
      class: "chip n" + (count === n ? " on" : ""), role: "radio", "aria-checked": count === n ? "true" : "false", text: `${n} 張`,
      onclick: () => { ui.count.draw = n; draw(true); } })),
    count > 1 ? h("span", { class: "hint", text: handsText(kind, count) }) : null);
  return h("div", { class: "card" },
    h("h3", { text: w.ask }),
    h("textarea", { class: "prompt", rows: 3, "data-keep": key, "data-autofocus": true, maxlength: 2000, placeholder: w.placeholder,
      "aria-label": w.ask, value: ui.drafts[key] || "",
      oninput: (e) => { ui.drafts[key] = e.target.value; },
      onkeydown: (e) => { if (e.key === "Enter" && e.ctrlKey && !e.isComposing) { e.preventDefault(); start(kind); } } }),
    h("div", { class: "row", style: { marginTop: "14px" } }, shapes),
    counts,
    h("div", { class: "row", style: { marginTop: "10px" } }, h("span", { class: "label", text: "用哪個" }), select,
      h("span", { class: "grow" }),
      h("button", { class: "btn primary big", disabled: ui.busy, onclick: () => start(kind) }, count > 1 ? `畫 ${count} 張` : w.start)),
    h("div", { class: "hint", style: { marginTop: "10px" }, text: w.hint }));
}

// 張數旁邊的小字：「2 個帳號同時畫，大約 2 分鐘」（跟 kit draw --count 分帳號的方式一樣）
function handsText(kind, count) {
  const key = ui.service[kind] === "auto" ? S.makers[kind][0].key : ui.service[kind];
  const hands = Math.max(1, Math.min(count, (S.hands || {})[key] || 1));
  const min = Math.ceil(count / hands);
  return hands > 1 ? `${hands} 個帳號同時畫，大約 ${min} 分鐘` : `一個帳號一張一張畫，大約 ${min} 分鐘`;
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
    ui.banner = { tone: "warn", icon: "✎", title: kind === "draw" ? "先寫想畫什麼" : "先寫想做什麼影片",
      text: "在框裡寫一句話就可以，例如「一隻橘貓趴在窗邊曬太陽」。" };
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
  const verb = kind === "draw" ? "畫" : kind === "video" ? "做" : "轉";
  const alt = kind === "transcribe" ? null : makers.find((m) => m.key !== sel && !out[m.key] && S.usable[m.key]);
  if (alt) {
    const when = o.when ? `最早 ${o.when} 恢復${o.who ? `（${o.who}）` : ""}` : "恢復的時間看不到";
    return bannerEl({ tone: "bad", icon: "⏳", title: `每個帳號的 ${name} 都用完了`, text: `${when}。現在可以改用 ${alt.name} ${verb}。`,
      act: [{ label: `改用 ${alt.name}`, run: () => { ui.service[kind] = alt.key; draw(true); } }] });
  }
  const spent = makers.filter((m) => out[m.key] && (m.key === sel || S.usable[m.key]));
  if (spent.length > 1) {
    const first = spent.filter((m) => out[m.key].ts).sort((a, b) => out[a.key].ts - out[b.key].ts)[0];
    const f = first ? out[first.key] : null;
    const text = f ? `最早 ${f.when} 恢復（${f.who ? `${f.who} 的 ` : ""}${first.name}）。` : "恢復的時間看不到。";
    return bannerEl({ tone: "bad", icon: "⏳", title: "每個帳號都用完了", text });
  }
  return bannerEl({ tone: "bad", icon: "⏳", title: `每個帳號的 ${name} 都用完了`,
    text: o.when ? `最早 ${o.when} 恢復${o.who ? `（${o.who}）` : ""}。` : "恢復的時間看不到。" });
}

function worksCard(kind) {
  const w = WORDS[kind];
  const list = kind === "video" ? S.works.video : S.works.all;
  const head = h("div", { class: "row card-head" }, h("h3", { text: w.works }), h("span", { class: "grow" }),
    h("button", { class: "btn ghost small", text: "打開資料夾", onclick: () => act("/api/works/folder") }));
  if (!list.length) {
    return h("div", { class: "card fill works-card" }, head,
      h("div", { class: "works-empty" }, h("img", { src: "/ui/empty-works.webp", alt: "" }),
        h("div", {}, h("h3", { text: w.empty }), h("p", { class: "muted" }, w.emptyText[0], h("br"), w.emptyText[1]))));
  }
  return h("div", { class: "card fill works-card" }, head,
    h("div", { class: "works" + (list.length > 4 ? " two" : "") }, list.map((item) =>
      h("button", { class: "thumb" + (item.video ? " vid" : ""), title: `${item.when} · ${item.name}`,
        "aria-label": `${item.video ? "影片" : "圖"}：${item.when}，點一下放大`,
        onclick: () => { ui.viewer = item; draw(true); } }, mediaEl(item, "thumb"), h("span", { text: item.label })))));
}

function runningCard(job) {
  if (job.total > 1 && job.pieces) return batchCard(job);
  const w = WORDS[job.kind];
  const queued = job.phase === "queued";
  const title = queued
    ? h("h3", { text: `排隊中：等${job.behind || "上一件事"}做完就開始` })
    : h("h3", { "data-since": job.started, "data-expect": w.expect, "data-text": w.doing, text: w.doing });
  const lines = job.lines.map((text, i) => {
    const now = !queued && i === job.lines.length - 1;
    return now
      ? h("div", { class: "now" }, `● ${text}（已經 `, h("span", { "data-since": job.started }), "）")
      : h("div", { text: `– ${text}` });
  });
  return h("div", { class: "card fill job-card", "aria-live": "polite" },
    title,
    h("div", { class: "prompt-line", text: `「${job.prompt}」` }),
    h("div", { class: "progress" + (queued ? " paused" : "") }, h("i")),
    h("div", { class: "log follow" }, lines),
    h("div", { class: "grow-v" }),
    h("div", { class: "hint", text: w.wait }));
}

// 一次畫好幾張：一張一行，畫好的那張馬上出現小圖
function batchCard(job) {
  const queued = job.phase === "queued";
  const made = job.pieces.filter((p) => p.state === "ok").length;
  const title = queued
    ? `排隊中：等${job.behind || "上一件事"}做完就開始`
    : job.hands > 1
      ? `畫 ${job.total} 張中：${job.hands} 個帳號同時畫，大約要等 ${Math.ceil((job.total - made) / job.hands)} 分鐘…`
      : `畫 ${job.total} 張中：一張一張畫，大約要等 ${job.total - made} 分鐘…`;
  const rows = job.pieces.map((p) => {
    let pic, what, extra = null;
    if (p.state === "ok" && p.file) {
      pic = h("button", { class: "pic", "aria-label": `第 ${p.index} 張，點一下放大`, onclick: () => { ui.viewer = p.file; draw(true); } },
        mediaEl(p.file, "thumb"));
      what = "✓ 畫好了";
      if (p.who) extra = h("span", { class: "muted small grow", text: p.who });
    } else if (p.state === "ok") {
      pic = h("div", { class: "pic" }, h("div", { class: "spin" }));
      what = "✓ 畫好了，存檔中…";
    } else if (p.state === "now") {
      pic = h("div", { class: "pic" }, h("div", { class: "spin" }));
      what = p.who ? `${sp(p.who)}畫圖中…` : "畫圖中…";
      extra = h("span", { class: "muted small grow" }, "已經 ", h("span", { "data-since": p.since }));
    } else if (p.state === "failed") {
      pic = h("div", { class: "pic" }, h("span", { class: "x", text: "!" }));
      what = "沒畫出來";
    } else {
      pic = h("div", { class: "pic" }, h("div", { class: "ring" }));
      what = queued ? "等一下就開始" : "排隊中：等有帳號空下來";
    }
    return h("div", { class: `piece ${p.state}` }, pic, h("span", { class: "no", text: `第 ${p.index} 張` }),
      h("span", { class: "what", text: what }), extra);
  });
  const last = job.lines.length ? job.lines[job.lines.length - 1] : "";
  return h("div", { class: "card fill job-card", "aria-live": "polite" },
    h("h3", { text: title }),
    h("div", { class: "prompt-line", text: `「${job.prompt}」` }),
    h("div", { class: "row count-bar" }, h("div", { class: "bar2" }, h("i", { style: { width: `${(made / job.total) * 100}%` } })),
      h("b", { text: `畫好 ${made} / ${job.total} 張` })),
    h("div", { class: "pieces" }, rows),
    h("div", { class: "grow-v" }),
    last ? h("div", { class: "hint ellipsis", title: last, text: `最新：${last}` }) : null,
    h("div", { class: "hint", text: "可以先去做別的事，畫好一張就會先出現在這裡。" }));
}

function failCard(job) {
  const tr = job.kind === "transcribe";
  const again = (service) => (tr ? startTranscribe(true, service) : start(job.kind, true, service));
  const buttons = [h("button", { class: "btn primary big", "data-autofocus": true, disabled: ui.busy, onclick: () => again() }, "再試一次")];
  if (job.alt) buttons.push(h("button", { class: "btn", disabled: ui.busy, onclick: () => again(job.alt.key) }, `改用 ${job.alt.name}`));
  if (tr) buttons.push(h("button", { class: "btn ghost", onclick: () => anotherRecording() }, "選別的錄音"));
  else buttons.push(h("button", { class: "btn ghost", onclick: () => editAgain(job.kind) }, "改一下描述"));
  if (job.detail) {
    buttons.push(h("span", { class: "grow" }),
      h("button", { class: "link small", text: ui.detail ? "收起詳細訊息" : "詳細訊息", "aria-expanded": ui.detail ? "true" : "false",
        onclick: () => { ui.detail = !ui.detail; draw(true); } }));
  }
  return h("div", { class: "card fill job-card" },
    h("div", { class: "fail-head" }, h("div", { class: "xmark", text: "!" }),
      h("div", {}, h("h3", { text: job.title }), h("div", { class: "muted", text: job.text }))),
    h("div", { class: "prompt-line", text: tr ? audioLine(job) : `「${job.prompt}」` }),
    h("div", { class: "log", "data-scroll": "fail-log" }, job.lines.map((text) => h("div", { text: `– ${text}` }))),
    ui.detail ? h("pre", { class: "detail", text: job.detail }) : null,
    h("div", { class: "grow-v" }),
    h("div", { class: "row" }, buttons));
}

// ----- 畫好了 -----

function donePage(job) {
  const w = WORDS[job.kind];
  const files = job.files;
  const i = Math.min(ui.pick[job.kind] || 0, files.length - 1);
  const f = files[i];
  const stage = h("div", { class: "stage" }, h("div", { class: "preview" }, mediaEl(f, "big")));
  if (files.length > 1) {
    stage.append(h("div", { class: "strip" }, files.map((x, n) =>
      h("button", { class: "thumb" + (n === i ? " on" : "") + (x.video ? " vid" : ""), "aria-label": `第 ${n + 1} 個`,
        onclick: () => { ui.pick[job.kind] = n; draw(true); } }, mediaEl(x, "thumb"), h("b", { text: String(n + 1) })))));
  }
  const meta = [job.winner, job.took ? `用了 ${job.took}` : ""];
  if (f.video && ui.durations[f.url]) meta.push(`影片長 ${dur(ui.durations[f.url])}`);
  const batch = job.total > 1;
  const missing = (batch && job.missing) || [];
  const title = !batch ? w.made : missing.length ? `畫好 ${job.made} 張（共 ${job.total} 張）` : `${job.total} 張都畫好了！`;
  const again = h("button", { class: "btn primary big", "data-autofocus": true, disabled: ui.busy, onclick: () => start(job.kind, true) },
    batch ? `再畫 ${job.total} 張` : w.again);
  let top = [again];
  let bottom = [h("button", { class: "btn ghost", onclick: () => editAgain(job.kind) }, w.edit)];
  let warn = null;
  if (missing.length) {
    const which = missing.map((m) => `第 ${m.index} 張`).join("、");
    const why = missing[0].why || "每個帳號都沒有給圖";
    const guess = /沒有(收到|給)/.test(why) ? "：可能是描述被拒絕，或額度用完了" : "";
    warn = h("div", { class: "banner warn small-banner" }, h("span", { class: "icon", text: "⚠" }),
      h("div", {}, h("b", { text: `${which}沒畫出來` }), `${why}${guess}。`));
    top = [h("button", { class: "btn primary big", "data-autofocus": true, disabled: ui.busy, onclick: () => start(job.kind, true, null, true) },
      `補畫 ${missing.length} 張`)];
    bottom = [h("div", { class: "row ghost-row" },
      h("button", { class: "btn ghost", disabled: ui.busy, onclick: () => start(job.kind, true) }, `再畫 ${job.total} 張`),
      h("button", { class: "btn ghost", onclick: () => editAgain(job.kind) }, "改一下描述"))];
  }
  return h("div", { class: "done-page" }, stage,
    h("div", { class: "side" },
      ui.banner ? bannerEl(ui.banner, () => { ui.banner = null; draw(true); }) : null,
      h("div", {}, h("h2", { text: title }), h("div", { class: "muted small", text: meta.filter(Boolean).join(" · ") })),
      warn,
      h("div", { class: "small muted fname", text: `${files.length > 1 ? `第 ${i + 1} 張 · ` : ""}檔名：${f.name}` }),
      ...top,
      h("button", { class: "btn", onclick: () => act("/api/works/open", { name: f.name }) }, "打開"),
      h("button", { class: "btn", onclick: () => act("/api/works/reveal", { name: f.name }) }, "打開資料夾"),
      pngButton(f),
      ...bottom));
}

// 「轉成 PNG」：只有 .webp 才有（舊版 PowerPoint 放不進 .webp）
function pngButton(f) {
  if (!f.webp) return null;
  if (f.png) {
    return h("div", { class: "png-done" }, `已轉好：${f.png} · `,
      h("button", { class: "link", text: "打開資料夾", onclick: () => act("/api/works/reveal", { name: f.png }) }));
  }
  const doing = ui.converting === f.name;
  return h("div", { class: "png-box" },
    h("button", { class: "btn", disabled: doing || ui.busy, onclick: () => toPng(f) }, doing ? "轉換中…" : "轉成 PNG"),
    h("div", { class: "hint", text: "舊版 PowerPoint 放不進 .webp，轉成 PNG 就可以" }));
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
    ui.banner = { tone: "bad", icon: "!", title: "轉不成 PNG", text: "再試一次看看。" };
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
  return m >= 60 ? `${Math.floor(m / 60)} 小時 ${m % 60} 分` : `${m} 分鐘`;
}
// 大約要等多久（跟 transcript.wait_minutes 一樣：一小時的錄音 2 到 5 分鐘）
function waitText(sec) {
  if (!sec) return "";
  if (sec <= (S.split_over || 1500)) return "大約要等一兩分鐘";
  const hours = sec / 3600;
  const lo = Math.max(1, Math.round(hours * 2));
  return `大約要等 ${lo} 到 ${Math.max(lo + 1, Math.ceil(hours * 5))} 分鐘`;
}
// 「1 萬 8 千字」「9 千字」
function charsText(n) {
  if (n >= 10000) {
    const w = Math.floor(n / 10000);
    const q = Math.floor((n % 10000) / 1000);
    return q ? `${w} 萬 ${q} 千字` : `${w} 萬字`;
  }
  return n >= 1000 ? `${Math.floor(n / 1000)} 千字` : `${n} 字`;
}
// 很長的資料夾只留磁碟和最後兩層：「C:\…\專案\會議錄音」（完整的放在滑鼠移上去的說明）
function shortPath(p) {
  if (!p || p.length <= 34) return p;
  const bits = p.split("\\").filter(Boolean);
  return bits.length > 3 ? `${bits[0]}\\…\\${bits.slice(-2).join("\\")}` : p;
}
const sizeText = (bytes) => `${Math.max(1, Math.round(bytes / 1e6))} MB`;
// 「今天 14:20」「昨天」「12/11」（跟最近的作品一樣）
function whenLabel(ts) {
  const at = new Date(ts * 1000);
  const today = new Date(nowSec() * 1000);
  const day = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const diff = Math.round((day(today) - day(at)) / 86400000);
  if (diff === 0) return `今天 ${pad2(at.getHours())}:${pad2(at.getMinutes())}`;
  if (diff === 1) return "昨天";
  return `${at.getMonth() + 1}/${at.getDate()}`;
}
const audioLine = (job) => job.audio ? `「${job.audio.name}」${job.duration ? lengthText(job.duration) : ""}` : "";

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
    ui.banner = { tone: "warn", icon: "🎙", title: "先選要轉的錄音檔", text: "按「選錄音檔…」，在跳出來的視窗選一個錄音。",
      act: [{ label: "選錄音檔…", run: pickAudio }] };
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
  const w = WORDS.transcribe;
  const a = S.audio;
  let pick;
  if (S.picking) {
    pick = h("div", { class: "pick" }, h("div", { class: "mic" }, h("span", { class: "spin" })),
      h("div", { class: "what" }, h("div", { class: "fname", text: "在跳出來的視窗選錄音檔…" }),
        h("div", { class: "sub", text: "選好按「開啟」；不轉了就按「取消」。" })),
      h("button", { class: "btn ghost small", text: "看不到那個視窗？", onclick: pickAudio }));
  } else if (a) {
    const sub = [shortPath(a.folder), sizeText(a.size), a.probing ? "長度讀取中…" : a.duration ? lengthText(a.duration) : "",
      a.duration ? waitText(a.duration) : ""].filter(Boolean).join(" · ");
    pick = h("div", { class: "pick has" }, h("div", { class: "mic", text: "🎙\uFE0F" }),
      h("div", { class: "what" }, h("div", { class: "fname", text: a.name, title: a.path }), h("div", { class: "sub", text: sub })),
      h("button", { class: "btn ghost small", text: "換一個", disabled: ui.busy, onclick: pickAudio }));
  } else {
    pick = h("div", { class: "pick" }, h("div", { class: "mic", text: "🎙\uFE0F" }),
      h("div", { class: "what" }, h("div", { class: "fname muted", text: "還沒選錄音" }),
        h("div", { class: "sub", text: "m4a、mp3、wav… 都可以，最多 500 MB" })),
      h("button", { class: "btn", text: "選錄音檔…", "data-autofocus": true, disabled: ui.busy, onclick: pickAudio }));
  }
  const key = "note-transcribe";
  const select = h("select", { class: "select", "aria-label": "用哪個",
    onchange: (e) => { ui.service.transcribe = e.target.value; draw(true); } },
  h("option", { value: "auto", text: "自動（先用 Gemini）" }),
  S.makers.transcribe.map((m) => h("option", { value: m.key, text: m.long ? m.name : `${m.name}（只能轉幾分鐘內的短錄音）` })));
  select.value = ui.service.transcribe;
  return h("div", { class: "card" },
    h("h3", { text: w.ask }),
    pick,
    h("div", { class: "row nowrap", style: { marginTop: "14px" } }, h("span", { class: "label", text: "另外的要求" }),
      h("input", { class: "input note-in", "data-keep": key, maxlength: 2000, value: ui.drafts[key] || "",
        placeholder: "可以不寫。例如：說話的是王經理和陳小姐", "aria-label": "另外的要求",
        oninput: (e) => { ui.drafts[key] = e.target.value; } })),
    h("div", { class: "row", style: { marginTop: "10px" } }, h("span", { class: "label", text: "用哪個" }), select,
      h("span", { class: "grow" }),
      h("button", { class: "btn primary big", disabled: ui.busy || S.picking, onclick: () => startTranscribe() }, w.start)),
    h("div", { class: "hint", style: { marginTop: "10px" }, text: w.hint }));
}

function transcriptsCard() {
  const w = WORDS.transcribe;
  const list = S.transcripts || [];
  const head = h("div", { class: "row card-head" }, h("h3", { text: w.works }));
  if (!list.length) {
    return h("div", { class: "card fill works-card" }, head,
      h("div", { class: "works-empty" }, h("img", { src: "/ui/empty-transcripts.webp", alt: "" }),
        h("div", {}, h("h3", { text: w.empty }), h("p", { class: "muted" }, w.emptyText[0], h("br"), w.emptyText[1]))));
  }
  const open = (t) => { ui.tview = t; loadText(t.path); draw(true); };
  return h("div", { class: "card fill works-card" }, head,
    h("div", { class: "tlist", "data-scroll": "tlist" }, list.map((t) => {
      const sub = [shortPath(t.folder), t.chars ? charsText(t.chars) : "", t.missing ? `少了 ${t.missing} 段` : "",
        t.pending ? "還沒轉完" : ""].filter(Boolean).join(" · ");
      return h("div", { class: "trow", role: "button", tabindex: "0", title: t.path, "aria-label": `${t.name}，點一下預覽`,
        onclick: () => open(t), onkeydown: (e) => { if (e.key === "Enter") open(t); } },
      h("span", { class: "doc" }),
      h("div", { class: "tmain" }, h("b", { text: t.name }), h("span", { class: "muted small", text: sub })),
      h("span", { class: "when", text: whenLabel(t.at) }),
      h("button", { class: "btn ghost small", text: "打開",
        onclick: (e) => { e.stopPropagation(); act("/api/transcripts/open", { path: t.path }); } }));
    })));
}

// 轉逐字稿中：短的錄音跟畫圖中一樣；長的錄音一段一格
function transcribingCard(job) {
  const w = WORDS.transcribe;
  const parts = job.parts || [];
  const long = parts.length > 0;
  const wait = waitText(job.duration);
  let title;
  if (job.stage === "split") title = h("h3", { text: "先看錄音有多長（很長的話切成幾段）…" });
  else if (long) title = h("h3", { text: `轉逐字稿中，${wait || "要等一下"}…` });
  else {
    const doing = `轉逐字稿中，${wait || "錄音越長要等越久"}…`;
    title = h("h3", { "data-since": job.started, "data-expect": 240, "data-text": doing, text: doing });
  }
  const what = h("div", { class: "prompt-line", text: audioLine(job) + (long ? `，切成 ${parts.length} 段，一段一段轉` : "") });
  const footer = h("div", { class: "row" }, h("div", { class: "hint", text: w.wait }), h("span", { class: "grow" }),
    h("button", { class: "btn", disabled: job.stopped, onclick: () => { ui.stopAsk = true; draw(true); } }, job.stopped ? "停止中…" : "停止"));
  if (!long) {
    const lines = job.lines.map((text, i) => (i === job.lines.length - 1 && job.phase === "running"
      ? h("div", { class: "now" }, `● ${text}（已經 `, h("span", { "data-since": job.started }), "）")
      : h("div", { text: `– ${text}` })));
    return h("div", { class: "card fill job-card", "aria-live": "polite" }, title, what,
      h("div", { class: "progress" }, h("i")),
      h("div", { class: "log follow", "data-scroll": "tr-log" }, lines),
      h("div", { class: "grow-v" }), footer);
  }
  const made = parts.filter((p) => p.state === "ok").length;
  const segs = parts.map((p) => h("div", { class: `seg ${p.state}`, title: `第 ${p.index} 段：${hms(p.start)}～${hms(p.end)}` },
    p.state === "ok" ? "✓" : p.state === "failed" ? "!" : p.state === "now" ? h("span", { class: "spin light" }) : String(p.index)));
  const cur = parts.find((p) => p.state === "now");
  const nowLine = cur
    ? h("div", { class: "nowline" }, `● 第 ${cur.index} 段（${hms(cur.start)}～${hms(cur.end)}）：`,
      job.now ? `${job.now.who ? `${job.now.who} 的 ` : ""}${job.now.via} 轉逐字稿中` : "換帳號再轉…",
      "（已經 ", h("span", { "data-since": cur.since || job.started }), "）")
    : null;
  const end = parts[parts.length - 1].end;
  return h("div", { class: "card fill job-card", "aria-live": "polite" }, title, what,
    h("div", { class: "count-row" }, h("b", { text: `轉好 ${made} / ${parts.length} 段` }),
      h("span", { class: "muted small", text: `一段大約 ${Math.round((parts[0].end - parts[0].start) / 60)} 分鐘` })),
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
  const keep = job.parts && job.parts.length
    ? (made ? `已經轉好的 ${made} 段會留在逐字稿裡，還沒轉的段落標「（還沒轉到這一段）」。` : "一段都還沒轉好，所以不會留下逐字稿。")
    : "這個錄音還沒轉好，所以不會留下逐字稿。";
  return h("div", { class: "overlay", onclick: (e) => { if (e.target.classList.contains("overlay")) close(); } },
    h("div", { class: "dialog", role: "dialog", "aria-modal": "true" },
      h("h3", { text: "要停止轉逐字稿嗎？" }),
      h("p", { text: keep }),
      h("p", { text: "停止之後要補，就要再轉一次整個錄音。" }),
      h("div", { class: "row" },
        h("button", { class: "btn", text: "繼續轉", "data-autofocus": true, onclick: close }),
        h("button", { class: "btn danger", text: "停止", onclick: () => { ui.stopAsk = false; act("/api/jobs/transcribe/stop"); } }))));
}

async function loadText(path, force) {
  const have = ui.texts[path];
  if (have && (have.loading || (!force && !have.error))) return;
  ui.texts[path] = { loading: true };
  try {
    const r = await api("/api/transcripts/read", { path });
    ui.texts[path] = r && r.ok ? { text: r.text, chars: r.chars, truncated: r.truncated } : { error: (r && r.error) || "讀不到" };
  } catch (e) {
    ui.texts[path] = { error: "讀不到" };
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
    } catch (e) {
      const t = h("textarea", { style: { position: "fixed", left: "-9999px" } });
      t.value = r.text;
      document.body.append(t);
      t.select();
      const ok = document.execCommand("copy");
      t.remove();
      if (!ok) throw e;
    }
    ui.copied = path;
    draw(true);
    setTimeout(() => { if (ui.copied === path) { ui.copied = ""; draw(true); } }, 2500);
  } catch (e) {
    ui.banner = { tone: "bad", icon: "!", title: "複製不了", text: "可以按「打開逐字稿」，在記事本裡全選、複製。" };
    draw(true);
  }
}

// 逐字稿的樣子：「──── 時間 ────」分隔線、[00:12:34] 淡色、「說話者 1：」粗體、沒轉出來的段落黃底
const SPEAKER = /^((?:\[[\d:]+\]\s*)?)([^\s：:\[\]]{1,15}(?:\s?\d{1,2})?[：:])?\s*(.*)$/;
function docView(path) {
  const t = ui.texts[path];
  if (!t || t.loading) return h("div", { class: "doc-view muted" }, "讀取中…");
  if (t.error) return h("div", { class: "doc-view muted", text: t.error });
  const key = `${path}|${t.chars}|${t.text.length}`;
  if (docs.has(key)) return docs.get(key);
  const out = h("div", { class: "doc-view", "data-scroll": `doc:${path}`, tabindex: "0" });
  for (const raw of t.text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line) continue;
    const div = /^─+\s*(.+?)\s*─+$/.exec(line);
    if (div) { out.append(h("div", { class: "divider", text: div[1] })); continue; }
    if (/^（(這一段沒轉出來|還沒轉到這一段)）$/.test(line)) { out.append(h("div", { class: "gap", text: line })); continue; }
    const m = SPEAKER.exec(line);
    out.append(h("p", {}, m[1] ? h("span", { class: "t", text: m[1].trim() }) : null,
      m[2] ? h("span", { class: "who", text: m[2] }) : null, m[3]));
  }
  if (t.truncated) out.append(h("p", { class: "muted small", text: "（畫面上只放前面的部分；按「打開逐字稿」看整份）" }));
  docs.clear();
  docs.set(key, out);
  return out;
}

function transcriptDonePage(job) {
  const tr = job.transcript;
  loadText(tr.path);
  const parts = job.parts || [];
  const missing = job.missing || [];
  let title = "逐字稿好了！";
  if (job.stopped) title = "停止了";
  else if (missing.length) title = `好了，少了 ${missing.length} 段`;
  const meta = [job.stopped ? `轉好 ${job.made} / ${job.total} 段` : "", job.winner, job.took ? `用了 ${job.took}` : ""]
    .filter(Boolean).join(" · ");
  const warn = [];
  if (missing.length && !job.stopped) {
    const which = missing.length > 3 ? `${missing.length} 段` : `第 ${missing.map((p) => p.index).join("、")} 段`;
    warn.push(h("div", { class: "banner warn small-banner" }, h("span", { class: "icon", text: "⚠" }),
      h("div", {}, h("b", { text: `${which}沒轉出來` }), "黃底的地方。可以晚一點再轉一次整個錄音（新的會存成 -2）。")));
  }
  if (job.stopped) {
    warn.push(h("div", { class: "banner warn small-banner" }, h("span", { class: "icon", text: "■" }),
      h("div", {}, h("b", { text: `還有 ${job.total - job.made} 段沒轉` }), "要補的話，再轉一次整個錄音。")));
  }
  if (job.incomplete) {
    warn.push(h("div", { class: "banner warn small-banner" }, h("span", { class: "icon", text: "⚠" }),
      h("div", {}, h("b", { text: "逐字稿可能少了後面的部分" }), "請它接著寫了很多次，還是沒寫到錄音結束。可以再轉一次比對。")));
  }
  const again = missing.length || job.stopped || job.incomplete;
  const notes = [];
  if (parts.length) notes.push("ⓘ 說話者是一段一段編號的：不同段的「說話者 1」不一定是同一個人。");
  if (job.gemini) notes.push("ⓘ 每次轉都不太一樣，重要的會議可以再轉一次比對。");
  const t = ui.texts[tr.path];
  const chars = (t && t.chars) || tr.chars;
  const head = [chars ? charsText(chars) : "",
    parts.length ? (job.stopped ? `轉好 ${job.made} / ${parts.length} 段` : `${parts.length} 段${missing.length ? `（少 ${missing.length} 段）` : ""}`) : ""]
    .filter(Boolean).join(" · ");
  return h("div", { class: "done-page" },
    h("div", { class: "doc-wrap" },
      h("div", { class: "doc-head" }, h("b", { text: tr.name }), h("span", { class: "muted small", text: head })),
      docView(tr.path)),
    h("div", { class: "side" },
      ui.banner ? bannerEl(ui.banner, () => { ui.banner = null; draw(true); }) : null,
      h("div", {}, h("h2", { text: title }), h("div", { class: "muted small", text: meta })),
      ...warn,
      h("div", { class: "small muted fname", text: `檔名：${tr.name}${tr.next_to_audio ? "（存在錄音旁邊）" : ""}`, title: tr.path }),
      h("button", { class: "btn primary big", "data-autofocus": true, onclick: () => act("/api/transcripts/open", { path: tr.path }) }, "打開逐字稿"),
      again ? h("button", { class: "btn", disabled: ui.busy, onclick: () => startTranscribe(true) }, "再轉一次整個錄音") : null,
      h("button", { class: "btn", onclick: () => copyText(tr.path) }, ui.copied === tr.path ? "複製好了" : "複製全部文字"),
      h("button", { class: "btn", onclick: () => act("/api/transcripts/reveal", { path: tr.path }) }, "打開資料夾"),
      h("button", { class: "btn ghost", onclick: () => anotherRecording() }, "轉另一個錄音"),
      notes.length ? h("div", { class: "side-note" }, notes.map((n) => h("div", { text: n }))) : null));
}

// 最近的逐字稿：點一下放大預覽
function transcriptViewer() {
  const t = ui.tview;
  const close = () => { ui.tview = null; draw(true); };
  const got = ui.texts[t.path];
  const meta = [whenLabel(t.at), got && got.chars ? charsText(got.chars) : t.chars ? charsText(t.chars) : "", shortPath(t.folder)]
    .filter(Boolean).join(" · ");
  return h("div", { class: "overlay", onclick: (e) => { if (e.target.classList.contains("overlay")) close(); } },
    h("div", { class: "viewer", role: "dialog", "aria-modal": "true", "aria-label": t.name },
      h("div", { class: "doc-head" }, h("b", { text: t.name }), h("span", { class: "muted small ellipsis", text: meta })),
      docView(t.path),
      h("div", { class: "row viewer-bar" },
        h("button", { class: "btn", onclick: () => act("/api/transcripts/open", { path: t.path }) }, "打開逐字稿"),
        h("button", { class: "btn", onclick: () => copyText(t.path) }, ui.copied === t.path ? "複製好了" : "複製全部文字"),
        h("button", { class: "btn", onclick: () => act("/api/transcripts/reveal", { path: t.path }) }, "打開資料夾"),
        h("span", { class: "grow" }),
        h("button", { class: "btn ghost", "data-autofocus": true, onclick: close }, "關閉"))));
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
  const w = all.find((x) => x.name === ui.viewer.name) || ui.viewer;
  const close = () => { ui.viewer = null; draw(true); };
  return h("div", { class: "overlay", onclick: (e) => { if (e.target.classList.contains("overlay")) close(); } },
    h("div", { class: "viewer", role: "dialog", "aria-modal": "true", "aria-label": w.name },
      h("div", { class: "preview" }, mediaEl(w, "big")),
      h("div", { class: "row viewer-bar" },
        h("div", { class: "viewer-info" }, h("b", { text: w.when }), h("div", { class: "small muted ellipsis", text: w.name })),
        h("span", { class: "grow" }),
        h("button", { class: "btn", onclick: () => act("/api/works/open", { name: w.name }) }, "打開"),
        h("button", { class: "btn", onclick: () => act("/api/works/reveal", { name: w.name }) }, "打開資料夾"),
        w.webp && !w.png ? h("button", { class: "btn", disabled: ui.converting === w.name || ui.busy, onclick: () => toPng(w) },
          ui.converting === w.name ? "轉換中…" : "轉成 PNG") : null,
        w.png ? h("span", { class: "small muted", text: `已轉好：${w.png}` }) : null,
        h("button", { class: "btn ghost", "data-autofocus": true, onclick: close }, "關閉"))));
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
        placeholder: "例如：公司的", "aria-label": "帳號名字",
        oninput: (e) => { ui.drafts[key] = e.target.value; },
        onkeydown: (e) => { if (e.key === "Enter" && !e.isComposing) save(); } }),
      h("button", { class: "btn small primary", text: "好了", onclick: save }));
  } else {
    head.append(h("span", { class: "acct-name", text: a.title, title: a.title }));
    if (a.disabled) head.append(h("span", { class: "tag", text: "已停用" }));
    else if (a.working) head.append(h("span", { class: "tag work", text: a.working }));
    else if (a.busy) head.append(h("span", { class: "tag busy", text: "讀取中…" }));
    head.append(h("button", { class: "more" + (ui.menu === n ? " on" : ""), text: "⋯", "aria-label": "更多動作",
      onclick: () => { ui.menu = ui.menu === n ? null : n; draw(true); } }));
  }

  const card = h("div", { class: "acct" + (a.disabled ? " off" : "") + (a.working ? " working" : "") }, head);
  if (a.disabled) {
    card.append(h("div", { class: "svc-foot" }, "不拿來畫圖、也不查剩多少。",
      h("button", { class: "link", text: "恢復使用", onclick: () => act(`/api/accounts/${n}/enable`) })));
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
    row.append(h("button", { class: "btn small", text: "重新登入", onclick: () => act(`/api/accounts/${n}/login`) }));
  }
  const foot = h("div", { class: "svc-foot" + (s.spent ? " spent" : "") }, s.foot);
  if (s.relogin && !primary) {
    foot.append(" · ", h("button", { class: "link", text: "登入", onclick: () => act(`/api/accounts/${n}/login`) }));
  }
  if (s.foot || foot.childNodes.length > 1) row.append(foot);
  return row;
}

function menuEl(a) {
  const n = a.account;
  const close = () => { ui.menu = null; };
  const items = [
    h("button", { text: "取名字", onclick: () => { close(); ui.editing = n; draw(true); } }),
  ];
  if (!a.disabled) {
    items.push(h("button", { text: "重新登入", onclick: () => { close(); act(`/api/accounts/${n}/login`); } }));
    items.push(h("button", { text: "暫時不用（停用）", onclick: () => { close(); act(`/api/accounts/${n}/disable`); } }));
  } else {
    items.push(h("button", { text: "恢復使用", onclick: () => { close(); act(`/api/accounts/${n}/enable`); } }));
  }
  items.push(h("button", { class: "del", text: "移除這個帳號…",
    onclick: () => { close(); ui.confirm = { account: n, title: a.title === "我的帳號" ? `帳號 ${n}` : a.title }; draw(true); } }));
  return h("div", { class: "menu", role: "menu" }, items);
}

function confirmDialog() {
  const c = ui.confirm;
  const remove = async () => {
    ui.confirm = null;
    const r = await act(`/api/accounts/${c.account}/remove`);
    if (r && r.code === "open") {
      ui.banner = { tone: "warn", icon: "🪟", title: `${sp(c.title)}專用的 Chrome 視窗還開著`,
        text: "登入用的那個視窗開著的時候，沒辦法移除。請把它關掉（右上角的 ✕），再按「繼續」。",
        act: [{ label: "繼續", run: () => { ui.banner = null; ui.confirm = c; remove(); } }] };
    } else if (r && r.code === "failed") {
      ui.banner = { tone: "bad", icon: "!", title: "沒有移除成功",
        text: "請確認那個帳號的 Chrome 視窗都關掉了再試一次；還是不行的話，重新開機後再試。" };
    } else if (r && r.ok) {
      ui.banner = null;
    }
    draw(true);
  };
  return h("div", { class: "overlay", onclick: (e) => { if (e.target.classList.contains("overlay")) { ui.confirm = null; draw(true); } } },
    h("div", { class: "dialog", role: "dialog", "aria-modal": "true" },
      h("h3", { text: `要移除「${c.title}」嗎？` }),
      h("p", { text: "這個帳號在這台電腦的登入會一起拿掉（放到資源回收筒，後悔還可以拿回來）。" }),
      h("p", { text: "你的 Muse、Google 帳號本身不會被刪掉；畫好的圖也都還在。" }),
      h("div", { class: "row" },
        h("button", { class: "btn", text: "先不要", "data-autofocus": true, onclick: () => { ui.confirm = null; draw(true); } }),
        h("button", { class: "btn danger", text: "移除", onclick: remove }))));
}

function bannerEl(b, dismiss) {
  const acts = (b.act || []).map((x) => h("button", { class: "btn" + (x.primary ? " primary" : ""), text: x.label, onclick: x.run }));
  if (!acts.length && dismiss) acts.push(h("button", { class: "btn ghost small", text: "知道了", onclick: dismiss }));
  return h("div", { class: `banner ${b.tone}` }, h("span", { class: "icon", text: b.icon }),
    h("div", {}, h("b", { text: b.title }), b.text), h("div", { class: "act" }, acts));
}

function emptyPage() {
  return h("div", { class: "center" },
    h("img", { class: "art", src: "/ui/empty-accounts.webp", alt: "" }),
    h("h2", { text: "歡迎！先新增一個帳號" }),
    h("p", { text: "登入你的 Muse（和 Google，想用 Gemini 的話），就可以開始畫圖。大約 2 分鐘。" }),
    ui.banner ? bannerEl(ui.banner, () => { ui.banner = null; draw(true); }) : null,
    h("button", { class: "btn primary big", disabled: ui.busy, "data-autofocus": true, onclick: () => act("/api/accounts/add") }, "＋ 新增帳號"));
}

// ----- 新增帳號／重新登入 -----

function flowPage(right) {
  const f = S.flow;
  if (f.phase === "waiting" || f.phase === "checking") {
    right.append(h("button", { class: "btn ghost", text: "取消", onclick: () => act("/api/login/cancel") }));
    const checking = f.phase === "checking";
    const steps = h("div", { class: "steps" + (checking ? " done" : "") },
      h("div", { class: "step" }, h("div", { class: "num", text: checking ? "✓" : "1" }), h("h4", { text: "登入 Muse" }),
        h("p", {}, "在新視窗的 Muse 分頁登入。", h("br"), "這是專門給 AI 用的 Chrome，裡面什麼都沒登入是正常的。")),
      h("div", { class: "step" }, h("div", { class: "num", text: checking ? "✓" : "2" }), h("span", { class: "opt tag", text: "可以跳過" }),
        h("h4", { text: "登入 Google" }),
        h("p", {}, "想用 Gemini 的話，在 Gemini 分頁登入 Google。", h("br"), "跳出「要登入 Chrome 嗎」按「不用了」。")),
      h("div", { class: "step" }, h("div", { class: "num", text: checking ? "✓" : "3" }), h("h4", { text: "把視窗整個關掉" }),
        h("p", {}, "登入好了，按新視窗右上角的 ✕，整個關掉。", h("br"), "關掉後這裡會自動檢查。")));
    const wait = checking
      ? h("div", { class: "waitbar" }, h("span", { class: "spin" }), "檢查登入、看還剩多少，大約要 20 秒…")
      : h("div", { class: "waitbar" }, h("span", { class: "spin" }), "等你登入好、把那個視窗關掉…",
        h("button", { class: "btn ghost", text: "視窗不見了？再打開一次", onclick: () => act("/api/login/reopen") }));
    return h("div", { class: "steps-page" },
      h("div", {}, h("h2", { text: f.new ? "新增帳號" : `重新登入${f.title}` }),
        h("p", { class: "muted", style: { margin: "4px 0 0" }, text: "已經幫你打開一個新的 Chrome 視窗，照下面三步做：" })),
      steps, wait,
      !checking && f.elapsed > 600 ? h("p", { class: "muted small", text: "還在等你。登入好記得把視窗關掉。" }) : null,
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
      h("h2", { text: f.new ? `登入成功！這是帳號 ${f.account}` : `${sp(f.title)}登入好了` }),
      h("div", { class: "result-list" }, f.lines.map((l) =>
        h("div", {}, h("span", { class: l.ok ? "ok" : "muted", text: l.ok ? "✓" : "－" }), h("span", { text: l.text })))),
      h("div", { class: "row" }, h("span", { class: "label", text: "幫它取個名字" }),
        h("input", { class: "input", "data-keep": key, maxlength: 20, value: ui.drafts[key], placeholder: "例如：公司的（可以不填）",
          "aria-label": "帳號名字", style: { width: "260px" },
          oninput: (e) => { ui.drafts[key] = e.target.value; }, onkeydown: (e) => { if (e.key === "Enter" && !e.isComposing) finish(); } })),
      h("button", { class: "btn primary big", text: "完成，開始畫圖", "data-autofocus": true, onclick: finish }));
  }
  if (f.phase === "fail") {
    return h("div", { class: "center" },
      h("div", { class: "xmark", text: "!" }),
      h("h2", { text: "好像還沒登入" }),
      h("p", { text: f.message }),
      h("div", { class: "row" },
        h("button", { class: "btn", text: "先不要了", onclick: () => act("/api/login/discard") }),
        h("button", { class: "btn primary big", text: "再試一次", "data-autofocus": true, onclick: () => act("/api/login/retry") })),
      h("p", { class: "small", text: "要在跳出來的「新的」Chrome 視窗裡登入，不是你平常用的 Chrome。" }),
      ui.banner ? bannerEl(ui.banner, () => { ui.banner = null; draw(true); }) : null);
  }
  // error：登入視窗開不起來（沒有 Chrome、公司鎖住…；被鎖住的話會先顯示「被鎖住了」那一頁）
  return h("div", { class: "center" },
    h("div", { class: "xmark", text: "!" }),
    h("h2", { text: "登入用的視窗開不起來" }),
    h("p", { text: f.message }),
    S.pc_checking ? h("p", { class: "small", text: "正在檢查這台電腦…" }) : null,
    h("button", { class: "btn", text: "回到首頁", onclick: () => act("/api/login/cancel") }));
}

// ----- 這台電腦被鎖住了（kit doctor 的結果） -----

function lockedPage() {
  const problems = S.blocked;
  const byIT = problems.some((p) => /IT|公司/.test(p.problem + p.fix));
  const copy = async (e) => {
    const text = "AI 畫圖懶人包需要開放下面這些：\n" + problems.map((p) => `・${p.problem}\n  ${p.fix}`).join("\n");
    try { await navigator.clipboard.writeText(text); e.target.textContent = "複製好了"; } catch (err) { e.target.textContent = "複製不了"; }
  };
  return h("div", { class: "center" },
    h("img", { class: "art sm", src: "/ui/locked.webp", alt: "" }),
    h("h2", { text: byIT ? "這台電腦被公司鎖住了" : "這台電腦還不能用懶人包" }),
    h("p", { text: byIT ? "懶人包要用的東西被擋住，需要請公司的 IT 幫忙開放：" : "照下面的說明處理好，再按「重新檢查」：" }),
    h("div", { class: "doctor" }, problems.map((p) =>
      h("div", { class: "item" }, h("span", { class: "x", text: "✗" }),
        h("div", {}, h("b", { text: p.problem }), h("span", { class: "muted small", text: p.fix }))))),
    h("div", { class: "row" },
      byIT ? h("button", { class: "btn", text: "複製給 IT 的說明", onclick: copy }) : null,
      h("button", { class: "btn primary", disabled: S.pc_checking, text: S.pc_checking ? "檢查中…" : (byIT ? "IT 弄好了，重新檢查" : "重新檢查"),
        onclick: () => act("/api/check-pc") })));
}

poll();
