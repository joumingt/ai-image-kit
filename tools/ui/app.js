// 「AI 畫圖」視窗的畫面：每 2 秒問一次 /api/state，照狀態畫出來（畫面照 design/mockup.html）。
// 使用者打的字（帳號名字）一律用 textContent 放進去，不用 innerHTML。
"use strict";

let S = null;            // 伺服器給的狀態
let lastKey = "";        // 上次畫的內容（一樣就不重畫，免得打字被打斷）
let lastScreen = "";     // 上次是哪個畫面（換畫面時才把游標放到預設的按鈕）
const ui = {
  menu: null,            // 開著 ⋯ 選單的帳號
  editing: null,         // 正在改名字的帳號
  confirm: null,         // 要確認移除的帳號 {account, title}
  banner: null,          // 頁面上方的提示條 {tone, icon, title, text, act: [{label, run, primary}]}
  drafts: {},            // 輸入框裡打到一半的字
  busy: false,           // 正在送出動作
  gone: false,           // 服務已經結束了
};

// ---------- 小工具 ----------

// 「帳號 3 」「帳號 2（公司的）」：數字後面接中文時空一格比較好讀（跟 kit.py 的 _d 一樣）
const sp = (title) => (/\d$/.test(title) ? `${title} ` : title);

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

async function refreshNow() {
  try { S = await api("/api/state"); } catch (e) { /* 下一輪再試 */ }
}

let failures = 0;
async function poll() {
  try {
    S = await api("/api/state");
    failures = 0;
    draw();
  } catch (e) {
    if (++failures >= 3 && !ui.gone) { ui.gone = true; draw(true); }
  }
  if (!ui.gone) setTimeout(poll, S && S.flow ? 1000 : 2000);
}

window.addEventListener("pagehide", () => navigator.sendBeacon("/api/bye", ""));
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  if (ui.confirm) { ui.confirm = null; draw(true); }
  else if (ui.menu !== null) { ui.menu = null; draw(true); }
  else if (ui.editing !== null) { ui.editing = null; draw(true); }
});
document.addEventListener("click", (e) => {
  if (ui.menu !== null && !e.target.closest(".menu") && !e.target.closest(".more")) { ui.menu = null; draw(true); }
});

// ---------- 畫 ----------

function draw(force) {
  const key = JSON.stringify([S, ui.menu, ui.editing, ui.confirm, ui.banner, ui.busy, ui.gone]);
  if (!force && key === lastKey) return;
  lastKey = key;
  // 重畫前記住游標在哪個輸入框，畫完放回去
  const active = document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.keep : null;
  const sel = active ? [document.activeElement.selectionStart, document.activeElement.selectionEnd] : null;

  const main = document.getElementById("main");
  const right = document.getElementById("bar-right");
  const layer = document.getElementById("layer");
  right.replaceChildren();
  layer.replaceChildren();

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
  else { page = accountsPage(right); screen = `accounts-${ui.editing}`; }
  if (ui.confirm) screen += "-confirm";
  main.replaceChildren(page);
  if (ui.confirm) layer.append(confirmDialog());

  if (active) {
    const el = document.querySelector(`[data-keep="${active}"]`);
    if (el) { el.focus(); if (sel && el.setSelectionRange) el.setSelectionRange(sel[0], sel[1]); }
  }
  if (screen !== lastScreen) {
    lastScreen = screen;
    const auto = document.querySelector("[data-autofocus]");
    if (auto && !active) auto.focus();
  }
}

// ----- 帳號 -----

function accountsPage(right) {
  right.append(S.updated ? `剩多少：${S.updated}` : "剩多少");
  if (S.refreshing) right.append(" · 更新中…");
  else right.append(" · ", h("button", { class: "link", text: "重新整理", onclick: () => act("/api/refresh") }));

  const top = [];
  if (ui.banner) top.push(bannerEl(ui.banner, () => { ui.banner = null; draw(true); }));
  for (const text of S.notices || []) {
    top.push(bannerEl({ tone: "info", icon: "ⓘ", title: "自動更新好了", text },
      () => act("/api/notices/clear")));
  }
  const cards = S.accounts.map(accountCard);
  if (S.can_add) {
    cards.push(h("button", { class: "btn dashed add-tile", disabled: ui.busy, onclick: () => act("/api/accounts/add") }, "＋ 新增帳號"));
  }
  return h("div", { class: "page" }, top,
    h("div", { class: "page-head" }, h("h2", { text: "我的帳號" }),
      h("span", { class: "muted small", text: "條越滿代表剩越多。畫圖時會自己挑剩最多的帳號。" })),
    h("div", { class: "cards" }, cards));
}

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
        onkeydown: (e) => { if (e.key === "Enter") save(); } }),
      h("button", { class: "btn small primary", text: "好了", onclick: save }));
  } else {
    head.append(h("span", { class: "acct-name", text: a.title, title: a.title }));
    if (a.disabled) head.append(h("span", { class: "tag", text: "已停用" }));
    else if (a.busy) head.append(h("span", { class: "tag busy", text: "讀取中…" }));
    head.append(h("button", { class: "more" + (ui.menu === n ? " on" : ""), text: "⋯", "aria-label": "更多動作",
      onclick: () => { ui.menu = ui.menu === n ? null : n; draw(true); } }));
  }

  const card = h("div", { class: "acct" + (a.disabled ? " off" : "") }, head);
  if (a.disabled) {
    card.append(h("div", { class: "svc-foot" }, "不拿來畫圖、也不查剩多少。",
      h("button", { class: "link", text: "恢復使用", onclick: () => act(`/api/accounts/${n}/enable`) })));
  }
  for (const s of a.services) card.append(serviceRow(n, s));
  if (ui.menu === n) card.append(menuEl(a));
  return card;
}

function serviceRow(n, s) {
  const primary = s.name === S.primary;
  const top = h("div", { class: "svc-top" }, h("span", { class: "svc-name", text: s.name }),
    s.plan ? h("span", { class: "plan", text: s.plan }) : null,
    h("span", { class: `svc-word word-${s.tone}`, text: s.word }));
  const row = h("div", { class: "svc" }, top);
  if (s.bar !== null) {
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
    const finish = () => { const name = ui.drafts[key]; delete ui.drafts[key]; act("/api/login/finish", { name }); };
    return h("div", { class: "center" },
      h("div", { class: "check", text: "✓" }),
      h("h2", { text: f.new ? `登入成功！這是帳號 ${f.account}` : `${sp(f.title)}登入好了` }),
      h("div", { class: "result-list" }, f.lines.map((l) =>
        h("div", {}, h("span", { class: l.ok ? "ok" : "muted", text: l.ok ? "✓" : "－" }), h("span", { text: l.text })))),
      h("div", { class: "row" }, h("span", { class: "label", text: "幫它取個名字" }),
        h("input", { class: "input", "data-keep": key, maxlength: 20, value: ui.drafts[key], placeholder: "例如：公司的（可以不填）",
          "aria-label": "帳號名字", style: { width: "260px" },
          oninput: (e) => { ui.drafts[key] = e.target.value; }, onkeydown: (e) => { if (e.key === "Enter") finish(); } })),
      h("button", { class: "btn primary big", text: "完成", "data-autofocus": true, onclick: finish }));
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
