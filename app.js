/* 台股當沖選股工具 — 前端邏輯
 * 資料由 GitHub Actions 每個交易日更新（data/ 下的靜態 JSON），
 * 手續費折數等個人設定存於 localStorage，復盤損益於前端即時重算。 */
"use strict";

if (window.Chart) Chart.defaults.font.family = 'Outfit, -apple-system, "PingFang TC", "Noto Sans TC", sans-serif';
const $ = (s) => document.querySelector(s);
const fmt = (n) => (n == null ? "–" : Number(n).toLocaleString("zh-TW"));
const fmt2 = (n) => (n == null ? "–" : Number(n).toLocaleString("zh-TW", { maximumFractionDigits: 2 }));
const signCls = (n) => (n > 0 ? "up" : n < 0 ? "down" : "flat");
const signTxt = (n) => (n > 0 ? "+" : "");
const ic = (name) => `<svg class="ic" aria-hidden="true"><use href="#i-${name}"/></svg>`;   // 圖示 sprite 在 index.html
const md = (iso) => (iso ? `${+iso.slice(5, 7)}/${+iso.slice(8, 10)}` : "–");

/* ---------- 個人設定 ---------- */
const DEFAULT_SETTINGS = { discount: 2.8, minFee: 20, lots: 1 };
let settings = { ...DEFAULT_SETTINGS, ...JSON.parse(localStorage.getItem("sp_settings") || "{}") };

/* ---------- 費用模型（與後端 review.py 一致） ---------- */
const FEE_RATE = 0.001425, DT_TAX = 0.0015;
function tradeNet(buy, sell, lots) {
  const sh = lots * 1000;
  const disc = settings.discount / 10;
  const feeB = Math.max(Math.floor(buy * sh * FEE_RATE * disc), settings.minFee);
  const feeS = Math.max(Math.floor(sell * sh * FEE_RATE * disc), settings.minFee);
  const tax = Math.floor(sell * sh * DT_TAX);
  const gross = Math.trunc((sell - buy) * sh);
  return { gross, fees: feeB + feeS + tax, net: gross - feeB - feeS - tax };
}
// side-aware：做多＝買 fill 賣 exit；做空＝賣 fill 買 exit（先賣後買，稅課在賣出=fill）
function sideNet(side, fill, exit, lots) {
  return side === "short" ? tradeNet(exit, fill, lots) : tradeNet(fill, exit, lots);
}

/* ---------- 資料載入 ---------- */
let DB = { picks: null, market: null, reviews: null, strategies: null, priceModel: null, config: null, swing: null, opening: null, openingReviews: null, revenue: null };
let stratMeta = {}; // id -> {name, desc, candidate}

async function loadJSON(path) {
  const r = await fetch(`${path}?t=${Date.now()}`);
  if (!r.ok) throw new Error(`${path} ${r.status}`);
  return r.json();
}

async function boot() {
  try {
    const [picks, market, reviews, strategies] = await Promise.all([
      loadJSON("data/latest/picks.json"),
      loadJSON("data/latest/market.json"),
      loadJSON("data/reviews.json"),
      loadJSON("data/latest/strategies.json"),
    ]);
    const priceModel = await loadJSON("data/latest/price_model.json").catch(() => null); // 舊部署可能還沒有
    const config = await loadJSON("data/latest/config_snapshot.json").catch(() => null);   // 風控預設值
    const swing = await loadJSON("data/swing/state.json").catch(() => null);               // 波段模組（崩跌反彈）
    const opening = await loadJSON("data/opening/latest.json").catch(() => null);          // 開盤書（當沖主名單）
    const revenue = await loadJSON("data/swing/revenue.json").catch(() => null);           // 月營收動能組合（波段底倉）
    DB = { picks, market, reviews, strategies, priceModel, config, swing, opening, revenue, openingReviews: null };
    (market.strategies || []).forEach((s) => (stratMeta[s.id] = s));
    Object.entries(strategies.meta || {}).forEach(([id, m]) => (stratMeta[id] = { id, ...m }));
    $("#dataDate").textContent = `${md(market.date)} 收盤資料，${md(market.updated_at)} ${(market.updated_at || "").slice(11, 16)} 更新`;
    renderOpening();
    renderPicks();
    initCustomForm();
    renderReview();
    renderPriceModel();
    renderStrategies();
    renderSwing();
    if (opening) loadJSON("data/opening/reviews.json").then((r) => { DB.openingReviews = r; renderOpeningReview(); }).catch(() => null);   // 檔案較大，首屏後再載
  } catch (e) {
    $("#dataDate").textContent = "資料載入失敗";
    $("#picksInfo").innerHTML = `⚠️ 尚無資料或載入失敗（${e.message}）。首次部署請先執行資料回補 Workflow。`;
  }
}

/* ---------- 分頁 ---------- */
const pendingCharts = {}; // 圖表必須等分頁可見才建立（隱藏容器中 Chart.js 會得到 0 尺寸）
function chartWhenVisible(tab, draw) {
  if (document.querySelector(`#panel-${tab}`).classList.contains("active")) draw();
  else pendingCharts[tab] = draw;
}
let legacyDraw = null;   // 舊版復盤圖表收在 <details> 裡，展開時才有尺寸可畫
function chartWhenLegacyOpen(draw) {
  legacyDraw = draw;
  if ($("#legacyReview").open && $("#panel-review").classList.contains("active")) draw();
}
$("#legacyReview").addEventListener("toggle", () => { if ($("#legacyReview").open && legacyDraw) legacyDraw(); });
document.querySelectorAll(".tab").forEach((btn) =>
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b === btn));
    document.querySelectorAll(".panel").forEach((p) => p.classList.toggle("active", p.id === `panel-${btn.dataset.tab}`));
    const tab = btn.dataset.tab;
    if (pendingCharts[tab]) { pendingCharts[tab](); delete pendingCharts[tab]; }
    window.scrollTo({ top: 0 });
  })
);

/* ---------- 頂欄／分頁高度 → CSS 變數（快速跳轉列與桌機側欄的 sticky 位移）---------- */
function syncStickyTop() {
  const tb = document.querySelector(".topbar"), tabs = $("#tabs");
  if (!tb || !tabs) return;
  const tabsAtTop = getComputedStyle(tabs).position === "sticky";   // 手機：分頁在底部；桌機：分頁黏在頂欄下
  document.documentElement.style.setProperty("--topbar-h", `${tb.offsetHeight}px`);
  document.documentElement.style.setProperty("--sticky-top", `${tb.offsetHeight + (tabsAtTop ? tabs.offsetHeight : 0)}px`);
}
window.addEventListener("resize", syncStickyTop);
if (window.ResizeObserver) new ResizeObserver(syncStickyTop).observe(document.querySelector(".topbar"));
syncStickyTop();

/* ---------- 波段頁：快速跳轉列＋T1/T2 篩選 ---------- */
document.querySelectorAll("#swingNav button").forEach((b) => b.addEventListener("click", () => {
  const el = document.getElementById(b.dataset.target);
  if (!el) return;
  if (el.tagName === "DETAILS") el.open = true;
  el.scrollIntoView({ behavior: "smooth", block: "start" });
}));
document.querySelectorAll("#swingTierFilter button").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll("#swingTierFilter button").forEach((x) => x.classList.toggle("active", x === b));
  const ev = $("#swingEvents");
  ev.classList.remove("only-T1", "only-T2");
  if (b.dataset.f !== "all") ev.classList.add(`only-${b.dataset.f}`);
}));
let swingNavRaf = 0;
window.addEventListener("scroll", () => {
  // 捲動時標示目前所在段落
  if (swingNavRaf || !$("#panel-swing").classList.contains("active")) return;
  swingNavRaf = requestAnimationFrame(() => {
    swingNavRaf = 0;
    const off = (parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--sticky-top")) || 57) + 70;
    let cur = null;
    document.querySelectorAll("#swingNav button").forEach((b) => {
      const el = document.getElementById(b.dataset.target);
      if (el && el.getBoundingClientRect().top <= off) cur = b;
    });
    document.querySelectorAll("#swingNav button").forEach((b) => b.classList.toggle("active", b === cur));
  });
}, { passive: true });

/* ---------- 表格點擊排序（table.sortable；每格 data-v 為原始值，空值永遠排最後）---------- */
document.addEventListener("click", (e) => {
  const th = e.target.closest("table.sortable thead th");
  if (!th || !th.dataset.sort) return;
  const table = th.closest("table"), tbody = table.tBodies[0];
  if (!tbody) return;
  const idx = [...th.parentNode.children].indexOf(th);
  const type = th.dataset.sort;
  const first = th.dataset.first || (type === "text" ? "asc" : "desc");   // 數字／日期預設大到小、文字 A→Z
  const dir = th.dataset.dir ? (th.dataset.dir === "asc" ? "desc" : "asc") : first;
  table.querySelectorAll("thead th").forEach((x) => delete x.dataset.dir);
  th.dataset.dir = dir;
  const key = (r) => {
    const c = r.cells[idx];
    const raw = c ? (c.dataset.v ?? c.textContent.trim()) : "";
    if (raw === "" || raw === "–") return null;
    if (type === "num") { const n = parseFloat(raw); return Number.isFinite(n) ? n : null; }
    return raw;
  };
  const sgn = dir === "asc" ? 1 : -1;
  [...tbody.rows].map((r, i) => ({ r, i, k: key(r) }))
    .sort((a, b) => {
      if (a.k === null || b.k === null) return a.k === null && b.k === null ? a.i - b.i : a.k === null ? 1 : -1;
      const c = type === "num" ? a.k - b.k : String(a.k).localeCompare(String(b.k), "zh-Hant");
      return c ? c * sgn : a.i - b.i;
    })
    .forEach(({ r }) => tbody.appendChild(r));
});

/* ---------- 共用：個股卡片 ---------- */
function riskBadgeHtml(p) {
  // 今日選股的事前風險標註：以建議張數計「觸停損最壞虧損」，比照復盤的風險閘門口徑
  const rk = riskParams();
  if (!rk.enabled || p.entry == null || p.stop == null || p.entry === p.stop) return "";
  const side = p.side || "long";
  const lots = sizeLots({ fill_price: p.entry, stop: p.stop, side }, rk);
  const worst = -sideNet(side, p.entry, p.stop, lots).net;
  const worst1 = lots === 1 ? worst : -sideNet(side, p.entry, p.stop, 1).net;
  if (worst1 > rk.daily_loss_limit)
    return `<div class="risk-line block">🛑 一張最壞 −${fmt(worst1)}，超過日限 −${fmt(rk.daily_loss_limit)}（風控會跳過此單）</div>`;
  if (worst > rk.daily_loss_limit * 0.5)
    return `<div class="risk-line warn">⚠️ 建議 ${lots} 張・最壞 −${fmt(worst)}（吃掉大半日限額度）</div>`;
  return `<div class="risk-line ok">🛡️ 建議 ${lots} 張・最壞 −${fmt(worst)}</div>`;
}
function sparkline(closes, w = 96, h = 30) {
  if (!closes || closes.length < 2) return "";
  const min = Math.min(...closes), max = Math.max(...closes), rng = max - min || 1;
  const pts = closes.map((c, i) =>
    `${(i / (closes.length - 1) * w).toFixed(1)},${(h - 2 - (c - min) / rng * (h - 4)).toFixed(1)}`).join(" ");
  const up = closes[closes.length - 1] >= closes[0];
  return `<svg class="spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true"
    title="近 ${closes.length} 日收盤走勢"><polyline points="${pts}" fill="none"
    stroke="${up ? "var(--up)" : "var(--down)"}" stroke-width="1.5" stroke-linejoin="round"/></svg>`;
}
function exitRuleHtml(p) {
  // 出場規則必須用完整句子寫在卡片上：移動停利／時間停損的出場價是盤中才決定的，
  // 復盤會出現卡片四個價位以外的數字（例：9/18 全友停利 55.1 地板、實際追高回落於 57.9 出場）
  if (!p.trail_dist && p.tstop_bar == null) return "";
  const short = p.side === "short";
  // 開盤回檔掛單：掛價開盤後才定，停利價以「掛價∓距離」表達
  const pb = p.entry_mode === "pullback" && p.pb_dist != null;
  const tgt = pb ? (short ? `掛價−${fmt2(Math.abs(p.entry - p.target))}` : `掛價+${fmt2(Math.abs(p.target - p.entry))}`) : fmt2(p.target);
  const parts = [];
  if (p.trail_dist)
    parts.push(short
      ? `觸及回補價 <b>${tgt}</b> 後<b>不立刻回補</b>，改追蹤盤中低點、反彈 <b>${fmt2(p.trail_dist)}</b> 元時回補（${tgt} 為天花板，最差在此回補）`
      : `觸及停利 <b>${tgt}</b> 後<b>不立刻賣</b>，改追蹤盤中高點、回落 <b>${fmt2(p.trail_dist)}</b> 元時賣出（${tgt} 為地板，最差在此賣）`);
  if (p.tstop_bar != null)
    parts.push(`<b>${tstopTime(p.tstop_bar)}</b> 前仍未觸及${short ? "回補價" : "停利"} → 以當時市價出場`);
  return `<div class="exit-rule">⏱ 出場規則：${parts.join("；")}。<span class="muted">這兩種出場價盤中才決定，復盤會出現卡片以外的數字。</span></div>`;
}
function entryRuleHtml(p) {
  // 進場紀律（執行層規則）：開盤 09:00 與 10:00 各看一眼即可執行。
  // 依據：5 條 walk-forward 路徑類別記帳——10:00 後才成交的單 5/5 路徑負期望；
  // 空單開盤緩衝不足 0.5R 者 4/5 路徑負期望（0.25~0.5R 為 5/5）。
  if (p.entry_mode === "pullback" && p.pb_dist != null) {
    // 開盤回檔掛單（2026-11-02 採納）：掛價以「開盤價」為錨，開盤前只知道作廢門檻與距離
    const short = p.side === "short";
    const tDist = Math.abs(p.entry - p.target), sDist = Math.abs(p.stop - p.entry);
    const ref = p.close ?? p.prev_close;
    const ex = ref != null
      ? (short
        ? `例：若開盤＝昨收 ${fmt2(ref)} → 掛 ${fmt2(ref + p.pb_dist)}、回補約 ${fmt2(ref + p.pb_dist - tDist)}、停損約 ${fmt2(ref + p.pb_dist + sDist)}`
        : `例：若開盤＝昨收 ${fmt2(ref)} → 掛 ${fmt2(ref - p.pb_dist)}、停利約 ${fmt2(ref - p.pb_dist + tDist)}、停損約 ${fmt2(ref - p.pb_dist - sDist)}`)
      : "";
    const parts = [short
      ? `09:00 看開盤價：開盤 <b>≤ ${fmt2(p.entry)}</b> 才做（高於此價＝隔夜反向跳空，<b>作廢</b>）；掛空單在 <b>開盤價 + ${fmt2(p.pb_dist)}</b>（等反彈再空，不追開盤）`
      : `09:00 看開盤價：開盤 <b>≥ ${fmt2(p.entry)}</b> 才做（低於此價＝隔夜反向跳空，<b>作廢</b>）；掛買單在 <b>開盤價 − ${fmt2(p.pb_dist)}</b>（等回檔再買，不追開盤）`,
      short
      ? `回補停利＝掛價 − <b>${fmt2(tDist)}</b>、停損＝掛價 + <b>${fmt2(sDist)}</b>（整組計畫隨掛價等距平移）`
      : `停利＝掛價 + <b>${fmt2(tDist)}</b>、停損＝掛價 − <b>${fmt2(sDist)}</b>（整組計畫隨掛價等距平移）`];
    if (p.cutoff_bar != null) parts.push(`掛單只到 <b>${tstopTime(p.cutoff_bar)}</b>，屆時未成交即<b>撤單</b>`);
    return `<div class="exit-rule entry-rule">🚦 進場紀律（開盤回檔掛單）：${parts.join("；")}。${ex ? `<span class="muted">${ex}。</span>` : ""}<span class="muted">依據：21 條 walk-forward 路徑同路徑重放，做空側 20～21 條改善（2026-11-02 採納）。</span></div>`;
  }
  if (p.min_cushion == null && p.cutoff_bar == null) return "";
  const short = p.side === "short";
  const parts = [];
  if (p.min_cushion) {
    const gate = short ? p.entry - p.min_cushion : p.entry + p.min_cushion;
    parts.push(short
      ? `09:00 開盤價須 <b>≤ ${fmt2(Math.round(gate * 100) / 100)}</b> 才掛空單，高於此價即<b>作廢</b>（開盤離掛價太近＝反彈空間不足）`
      : `09:00 開盤價須 <b>≥ ${fmt2(Math.round(gate * 100) / 100)}</b> 才掛買單，低於此價即<b>作廢</b>（開盤離掛價太近＝回檔空間不足）`);
  }
  if (p.cutoff_bar != null)
    parts.push(`掛單只到 <b>${tstopTime(p.cutoff_bar)}</b>，屆時未成交即<b>撤單</b>（晚成交的單沒有時間發酵）`);
  return `<div class="exit-rule entry-rule">🚦 進場紀律：${parts.join("；")}。</div>`;
}
function pullbackGrid(p) {
  // 開盤回檔掛單的價格格：開盤前只能給「作廢門檻」與三個距離（掛價開盤後才定）
  const short = p.side === "short";
  const tDist = Math.abs(p.entry - p.target), sDist = Math.abs(p.stop - p.entry);
  return short
    ? `<div><div class="lb" title="09:00 開盤價高於此價＝隔夜反向跳空，整單作廢">開盤 ≤ 此價才做</div><div class="v tp">${fmt2(p.entry)}</div></div>
       <div><div class="lb" title="掛空價＝開盤價＋此距離（等反彈再空，不追開盤）">掛空＝開盤 +</div><div class="v tp">${fmt2(p.pb_dist)}</div></div>
       <div><div class="lb" title="${p.trail_dist ? `觸及後啟動移動停利：追蹤盤中低點、反彈 ${fmt2(p.trail_dist)} 元才回補（此價為最差回補價）` : "回補停利價＝掛價減此距離"}">${p.trail_dist ? "移停啟動＝掛價 −" : "回補＝掛價 −"}</div><div class="v buy">${fmt2(tDist)}</div></div>
       <div><div class="lb" title="停損價＝掛價加此距離">停損＝掛價 +</div><div class="v ah">${fmt2(sDist)}</div></div>`
    : `<div><div class="lb" title="09:00 開盤價低於此價＝隔夜反向跳空，整單作廢">開盤 ≥ 此價才做</div><div class="v buy">${fmt2(p.entry)}</div></div>
       <div><div class="lb" title="掛買價＝開盤價－此距離（等回檔再買，不追開盤）">掛買＝開盤 −</div><div class="v buy">${fmt2(p.pb_dist)}</div></div>
       <div><div class="lb">${p.trail_dist ? "移停啟動＝掛價 +" : "停利＝掛價 +"}</div><div class="v tp">${fmt2(tDist)}</div></div>
       <div><div class="lb">停損＝掛價 −</div><div class="v sl">${fmt2(sDist)}</div></div>`;
}
function stockCard(p, rank) {
  const tags = (p.strategies || [])
    .map((id) => `<span class="tag" title="${stratMeta[id]?.desc || ""}">${stratMeta[id]?.name || id}</span>`)
    .join("");
  const chg = p.chg_pct;
  const short = p.side === "short";
  const sideBadge = `<span class="badge ${short ? "sside" : "lside"}" title="${short ? "做空：放空掛高、回補在低（現股當沖先賣後買）" : "做多：掛低買進、停利在高"}">${short ? "🔻 做空" : "🔺 做多"}</span>`;
  const bo = p.entry_mode === "breakout";
  const boBadge = bo ? `<span class="badge bo" title="突破追價單：價格「穿越」觸發價才進場（非掛單等回檔）——請用券商條件單設定觸發價、觸發後市價追入；若跳空開盤已越過停利價則放棄不追">⚡突破</span>` : "";
  const pb = p.entry_mode === "pullback" && p.pb_dist != null;
  const pbBadge = pb ? `<span class="badge bo" title="開盤回檔掛單：09:00 看開盤價——高於作廢門檻就不做；否則掛在開盤價＋回檔距（等反彈再空、不追開盤），停利／停損隨掛價等距平移。依據：21 條 walk-forward 路徑同路徑重放，做空側 20～21 條改善（2026-11-02 採納）">🎯開盤回檔</span>` : "";
  const grid = short
    ? (bo
      ? `<div><div class="lb">跌破觸發 追空</div><div class="v tp">${fmt2(p.entry)}</div></div>
         <div><div class="lb">回補停利</div><div class="v buy">${fmt2(p.target)}</div></div>
         <div><div class="lb">停損</div><div class="v ah">${fmt2(p.stop)}</div></div>
         <div><div class="lb">逆勢賣出 NH</div><div class="v sl">${fmt2(p.cdp_base?.nh ?? "")}</div></div>`
      : `<div><div class="lb" title="開盤若已高於此價（跳空穿價），依紀律作廢此單——「更好的空點」是隔夜動能反向的軋空起點，10 路徑實證均 −326/筆">建議放空 NH</div><div class="v tp">${fmt2(p.entry)}</div></div>
       <div><div class="lb" title="${p.trail_dist ? `這不是出場目標：觸及後啟動移動停利，追蹤盤中低點、反彈 ${fmt2(p.trail_dist)} 元才回補（此價為最差回補價）；實際平均賺賠見頁首「實際賺賠結構」` : "回補停利價"}">${p.trail_dist ? "移停啟動 NL" : "回補停利 NL"}</div><div class="v buy">${fmt2(p.target)}</div></div>
       <div><div class="lb">停損 AH</div><div class="v ah">${fmt2(p.stop)}</div></div>
       <div><div class="lb">破底加碼 AL</div><div class="v sl">${fmt2(p.cdp_base?.al ?? p.target)}</div></div>`)
    : (bo
      ? `<div><div class="lb">漲穿觸發 追買</div><div class="v buy">${fmt2(p.entry)}</div></div>
         <div><div class="lb">停利</div><div class="v tp">${fmt2(p.target)}</div></div>
         <div><div class="lb">停損</div><div class="v sl">${fmt2(p.stop)}</div></div>
         <div><div class="lb">逆勢買進 NL</div><div class="v ah">${fmt2(p.cdp_base?.nl ?? "")}</div></div>`
      : `<div><div class="lb" title="開盤若已低於此價（跳空穿價），依紀律作廢此單——「更便宜」的開盤價是隔夜動能反向的接刀，10 路徑實證均 −326/筆">建議買進 NL</div><div class="v buy">${fmt2(p.entry ?? p.cdp?.nl)}</div></div>
       <div><div class="lb" title="${p.trail_dist ? `這不是出場目標：觸及後啟動移動停利，追蹤盤中高點、回落 ${fmt2(p.trail_dist)} 元才賣出（此價為最差賣價）；實際平均賺賠見頁首「實際賺賠結構」` : "停利價"}">${p.trail_dist ? "移停啟動 NH" : "停利 NH"}</div><div class="v tp">${fmt2(p.target ?? p.cdp?.nh)}</div></div>
       <div><div class="lb">停損 AL</div><div class="v sl">${fmt2(p.stop ?? p.cdp?.al)}</div></div>
       <div><div class="lb">順勢突破 AH</div><div class="v ah">${fmt2(p.ah ?? p.cdp?.ah)}</div></div>`);
  return `<div class="card${p.shadow ? " dim" : ""}">
    <div class="head">
      ${rank ? `<span class="rank">#${rank}</span>` : ""}
      <span class="code">${p.code}</span><span class="name">${p.name}</span>
      <span class="mkt">${p.market === "tpex" ? "上櫃" : "上市"}</span>
      ${sideBadge}${boBadge}${pbBadge}${p.book === "opposite" ? `<span class="badge shadow" title="反方向候補：僅在開盤方向與主方向相反（全市場漲跌家數占比門檻）時使用；虛擬追蹤、不計損益、不餵學習">🔁 反向候補</span>` : p.shadow ? `<span class="badge shadow" title="書層級汰弱：做多主方向單最近 20 個復盤日已實現淨損益為負，依 6 條 walk-forward 路徑實證暫停執行；名單照列、照模擬（虛擬追蹤），滾動值轉正即自動恢復">📵 虛擬追蹤・不執行</span>` : ""}
      ${p.counter ? `<span class="badge ct" title="逆勢配額：與大盤環境主方向相反、以更嚴門檻（活躍命中 ≥3）選出的實驗性標的——環境判定可能錯、強勢股也可能逆勢走，信心自酌">逆勢</span>` : ""}
      ${p._dupMain ? `<span class="badge dup" title="和上方主名單的逆勢單是同一檔、同一筆交易（逆勢配額本來就是從這個方向挑最強的最多 2 檔）——兩份名單擇一使用，不要重複下單">＝上方逆勢單</span>` : ""}
      ${p.fallback ? `<span class="badge fb" title="未達完整門檻（活躍策略命中不足），為湊滿觀察名單的遞補標的，信心較低">遞補</span>` : ""}
      <span class="score" title="綜合分數（策略權重加總）">${p.score}</span>
    </div>
    <div class="px">收盤 <b>${fmt2(p.close)}</b>
      <span class="${signCls(chg)}">${signTxt(chg)}${fmt2(chg)}%</span>${sparkline(p.spark)}</div>
    <div class="tags">${tags || '<span class="muted small">未觸發計分策略</span>'}</div>
    <div class="price-grid">${pb ? pullbackGrid(p) : grid}</div>
    <div class="meta">
      <span>月均振幅 ${fmt2(p.amp_avg)}%</span>
      <span>成交 ${fmt(p.vol_lots)} 張</span>
      ${p.dt_ratio != null ? `<span>當沖率 ${fmt2(p.dt_ratio)}%</span>` : ""}
      ${p.breakeven_ticks != null ? `<span>回本約 ${p.breakeven_ticks} 檔</span>` : ""}
    </div>
    ${entryRuleHtml(p)}
    ${exitRuleHtml(p)}
    ${riskBadgeHtml(p)}
  </div>`;
}

/* ---------- Tab 1 今日選股 ---------- */
const shiftTxt = (v) => (v > 0 ? `+${v}` : `${v}`) + "R";
// 時間停損 bar index → 時刻（bar 0 = 09:00 開盤後第一根 5 分K；24=11:00、30=11:30、36=12:00）
const tstopTime = (bar) => {
  const mins = 9 * 60 + bar * 5;
  return `${String(Math.floor(mins / 60)).padStart(2, "0")}:${String(mins % 60).padStart(2, "0")}`;
};
function renderPicks() {
  const d = DB.picks;
  const mainPicks = (d.picks || []).filter((p) => p.book !== "opposite");   // 主方向＋逆勢配額
  const oppPicks = (d.picks || []).filter((p) => p.book === "opposite");    // 反方向候補（虛擬追蹤）
  const n = mainPicks.length;
  const sh = d.price_shifts || {};
  const shifted = ["entry", "target", "stop"].some((k) => sh[k]);
  // 出場引擎摘要依名單方向取偏移組：全空單日印空方引擎（多空各自迭代，時停時點可能不同）
  const shE = mainPicks.some((p) => p.side !== "short") ? sh : (sh.short || sh);
  const exitMode = (shE.trail || shE.tstop != null)
    ? `、出場引擎：移動停利 ${shE.trail ? shE.trail + "R" : "關"}／時間停損 ${shE.tstop != null ? tstopTime(shE.tstop) : "關"}（A/B 實證擇優）` : "";
  const rk = riskParams();
  const rg = d.regime || DB.market?.breadth || null;
  const book = d.regime?.book || (d.picks?.[0]?.side) || "long";   // 今日建議單方向
  // 事前風險總覽：全下（依建議張數）觸停損的最壞合計（side-aware）
  let riskSummary = "";
  if (rk.enabled && n) {
    const worstSum = mainPicks.reduce((s, p) => {
      if (p.entry == null || p.stop == null || p.entry === p.stop) return s;
      const lots = sizeLots({ fill_price: p.entry, stop: p.stop, side: p.side }, rk);
      return s + -sideNet(p.side, p.entry, p.stop, lots).net;
    }, 0);
    riskSummary = `<br>🛡️ 依建議張數全下、全部觸停損的最壞合計約 <b>−${fmt(worstSum)}</b>；你的日限 <b>−${fmt(rk.daily_loss_limit)}</b>——盤中實際請依風險閘門順序進場（超額即停，卡片有逐檔標註）。`;
  }
  const nFb = mainPicks.filter((p) => p.fallback).length;
  const nCt = mainPicks.filter((p) => p.counter).length;
  // 主方向 0 檔：說明原因（否則「空方環境→做空為主」卻只看到做多的逆勢單，容易誤會）
  const nMainSide = mainPicks.filter((p) => !p.counter).length;
  const bookTxt = book === "short" ? "做空" : "做多";
  const sideW = Object.entries(d.weights_used || {}).filter(([k]) => (book === "short") === k.startsWith("s_"));
  const sideOff = sideW.length > 0 && sideW.every(([, v]) => !v);
  const whyEmpty = [sideOff ? `${book === "short" ? "空方" : "多方"} ${sideW.length} 個策略近期期望值全為負、已全數停用（汰弱留強，表現回升會自動重新啟用）` : "",
    rg?.flip ? "今天是環境翻向日，主方向不遞補" : ""].filter(Boolean).join("；");
  const emptyMainTxt = n && !nMainSide && rg?.enabled
    ? `<br>⚪ <b>主方向（${bookTxt}）今日 0 檔</b>：${whyEmpty || "無符合門檻的標的"}——系統今天不建議${bookTxt}，名單只剩逆勢配額。` : "";
  const nShort = mainPicks.filter((p) => p.side === "short").length;
  const nLong = n - nShort;
  // 大盤環境徽章：市場寬度（上漲家數比）5 日均，≥0.5 多方主做多、<0.5 空方主做空
  const regimeChip = rg && rg.breadth_ma != null
    ? `<span class="badge ${rg.bull ? "on" : "off"}" title="市場寬度＝全市場上漲家數比的 5 日均；≥50% 多方環境以做多為主、<50% 空方環境以做空為主，另保留少量更嚴門檻的逆勢配額">${rg.bull ? "🌤 多方環境 → 做多為主" : "⛈ 空方環境 → 做空為主"}｜寬度5MA ${(rg.breadth_ma * 100).toFixed(0)}%</span> ` : "";
  // 書層級汰弱橫幅：做多主方向單滾動 20 日為負 → 本日做多主方向單只虛擬追蹤、不執行
  const bgI = rg?.book_gate;
  const gateLine = bgI?.paused
    ? `<div class="health cold">📵 <b>做多主方向書暫停執行</b>：最近 ${bgI.window} 個復盤日做多主方向單合計 <b>${signTxt(bgI.roll)}${fmt(bgI.roll)}</b>（&lt;${fmt(bgI.below)}）。6 條 walk-forward 路徑反事實：此時停做多主方向單全部改善（+875～+51,192、回撤全部縮小）。名單照列並虛擬追蹤（卡片標 📵、復盤不計損益），滾動值轉正自動恢復；做空與逆勢單不受影響。</div>`
    : (bgI && bgI.roll != null ? `<div class="health warm">做多主方向書運作中：最近 ${bgI.window} 復盤日做多主方向單合計 <b>${signTxt(bgI.roll)}${fmt(bgI.roll)}</b>（轉負即暫停執行）</div>` : "");
  // 翻向日護欄徽章：主方向與前一復盤日不同＝方向可信度最低的日子（10 路徑有 9 條翻向日均為負）
  const flipChip = rg?.flip
    ? `<span class="badge ct" title="主方向與前一交易日相反（寬度 5MA 貼近 50% 的震盪期最常見）——跨 10 條 walk-forward 路徑有 9 條在翻向日平均虧損，故本日主方向名單自動縮編、不遞補；請自行斟酌再縮小部位">⚠️ 環境翻向日｜名單已縮編</span> ` : "";
  // 隔夜訊號徽章（清晨校正）：美股收盤加權（費半50%+S&P30%+NASDAQ20%），突破門檻且與寬度相反時翻轉環境
  const on = rg?.overnight;
  const onChip = on && on.w != null
    ? `<span class="badge ${rg.overnight_flip ? "flip" : "cand"}" title="隔夜訊號＝美股收盤加權（費半 ${on.sox ?? "–"}%／S&P ${on.gspc ?? "–"}%／NASDAQ ${on.ixic ?? "–"}%）；美股價格已消化 Fed、財報、地緣等隔夜消息，與台股當日寬度相關 0.40。清晨 05:10 排程抓取後自動校正環境判定">🌙 隔夜 ${on.w > 0 ? "+" : ""}${on.w}%${rg.overnight_flip ? `｜⚡ 清晨校正：隔夜訊號翻轉環境 → ${rg.book === "long" ? "改做多" : "改做空"}` : ""}</span> ` : "";
  const mixTxt = n
    ? `本日名單：${nLong ? `🔺做多 <b>${nLong}</b> 檔` : ""}${nLong && nShort ? "＋" : ""}${nShort ? `🔻做空 <b class="down">${nShort}</b> 檔（現股當沖先賣後買）` : ""}${nCt
        ? `，其中 <b>${nCt}</b> 檔為<b>逆勢配額</b>（與大盤環境反向、門檻更嚴，實驗性質信心自酌）` : ""}` : "";
  const shS = sh.short || {};
  const priceLine = (shifted || exitMode || nShort)
    ? `<br>📐 價格模型（多空各自迭代）：${nLong ? `做多 進${shiftTxt(sh.entry ?? 0)}/停利${shiftTxt(sh.target ?? 0)}/停損${shiftTxt(sh.stop ?? 0)}` : ""}${nLong && nShort ? "；" : ""}${nShort ? (shS.mode === "pullback" ? `做空 🎯開盤回檔掛單：開盤 ≤ NH−${shS.entry ?? 0}R 才做、掛 開盤價+${shS.pb}R（回補 NL−${shS.target ?? 0}R／停損 AH−${shS.stop ?? 0}R 隨掛價平移）` : `做空 進−${shS.entry ?? 0}R/回補−${shS.target ?? 0}R/停損−${shS.stop ?? 0}R`) : ""}${exitMode}` : "";
  // 系統健康度（誠實透明）：近 20 個復盤日的已實現績效——冷streak時直接警示使用者，
  // 勝過任何假裝有 edge 的優化（連4日虧損的正確第一反應是縮部位，不是加碼調參）
  let healthLine = "";
  if (DB.reviews?.length) {
    const tail = [...DB.reviews].sort((a, b) => a.date.localeCompare(b.date)).slice(-20);
    const hn = tail.reduce((s, r) => s + (r.summary?.net || 0), 0);
    const hf = tail.reduce((s, r) => s + (r.summary?.n_filled || 0), 0);
    const hw = tail.reduce((s, r) => s + (r.summary?.n_wins || 0), 0);
    const wr = hf ? (hw / hf * 100).toFixed(0) : "–";
    healthLine = hn < 0
      ? `<div class="health cold">🥶 <b>系統冷streak警示</b>：近 ${tail.length} 個復盤日合計 <b>−${fmt(-hn)}</b> 元（勝率 ${wr}%）——系統近期沒有優勢。此時的誠實建議是<b>縮小部位或觀望</b>，等汰弱留強與價格模型自我修正回暖，而不是照單全收。</div>`
      : `<div class="health warm">💚 系統健康度：近 ${tail.length} 個復盤日合計 <b>+${fmt(hn)}</b> 元（勝率 ${wr}%）</div>`;
  }
  // 實際賺賠結構（近 40 復盤日、依方向）：卡片上的名目停利／停損距離不代表實際賺賠——
  // 「停利」是移停啟動點、多數輸單由時間停損以小額帶出、停損是災難保險。這裡印真實數字。
  let realLine = "";
  if (DB.reviews?.length) {
    const tail40 = [...DB.reviews].sort((a, b) => a.date.localeCompare(b.date)).slice(-40);
    const seg = ["long", "short"].map((sd) => {
      const tr = tail40.flatMap((r) => r.picks.filter((p) => p.filled && (p.side || "long") === sd));
      if (tr.length < 5) return "";
      const w = tr.filter((p) => p.net > 0), l = tr.filter((p) => p.net <= 0);
      const aw = w.length ? w.reduce((s, p) => s + p.net, 0) / w.length : 0;
      const al = l.length ? l.reduce((s, p) => s + p.net, 0) / l.length : 0;
      const po = al ? aw / -al : 0;
      const ev = tr.reduce((s, p) => s + p.net, 0) / tr.length;
      const cnt = (r) => tr.filter((p) => p.exit_reason === r).length;
      return `${sd === "short" ? "🔻做空" : "🔺做多"} ${tr.length} 筆：勝率 <b>${(w.length / tr.length * 100).toFixed(0)}%</b>・平均賺 <b class="up">+${fmt(Math.round(aw))}</b>／平均賠 <b class="down">${fmt(Math.round(al))}</b>・賺賠比 <b class="${po >= 1.2 ? "up" : po < 1 ? "down" : ""}">${po.toFixed(2)}</b>・每筆期望 <b class="${signCls(ev)}">${signTxt(ev)}${fmt(Math.round(ev))}</b>・出場：移停/停利 ${cnt("trail") + cnt("target")}、時停 ${cnt("timeout")}、停損 ${cnt("stop")}`;
    }).filter(Boolean);
    if (seg.length)
      realLine = `<div class="health stats">📏 <b>實際賺賠結構</b>（近 ${tail40.length} 復盤日）——卡片的名目停利／停損距離不是實際賺賠：「停利」只是移停啟動點、多數輸單由時間停損小額帶出、停損是災難保險。真實數字：<br>${seg.join("<br>")}</div>`;
  }
  const dawnAt = d.dawn_at ? `（${d.dawn_at.slice(11, 16)} 校正）` : "";
  const dawnNote = d.dawn_corrected
    ? `<br>⚡ <b>清晨校正版</b>${dawnAt}：美股收盤後隔夜訊號與台股寬度判定相反，環境已翻轉、建議單已依新方向重出（晚間初版作廢）。${
        d.dawn_late ? `<br>⚠️ <b>此次校正在開盤後才完成</b>（排程被延遲）——若你已依晚間初版進場，請自行判斷是否調整，不要事後拿這份名單回推早盤決策。` : ""}` : "";
  $("#picksInfo").innerHTML = healthLine + realLine + gateLine + (n
    ? `${regimeChip}${flipChip}${onChip}📅 <b>${d.generated_on}</b> 收盤後產生 · 適用<b>下一交易日</b>盤中 · 共 <b>${n}</b> 檔${nFb
        ? `（含遞補 ${nFb} 檔，訊號較弱）` : ""}${dawnNote}${mixTxt ? `<br>${mixTxt}` : ""}${emptyMainTxt}
       <br>已排除處置股／注意股／非當沖標的／反向 ETF／不可放空者（做空單）／1張風險超日限者／流動性與波動不足者。${priceLine}${riskSummary}`
    : `${regimeChip}${flipChip}${onChip}本日${book === "short" ? "空方環境下亦" : ""}無符合門檻的標的（${whyEmpty || "可能連續假期後資料待更新，或基礎濾網過嚴"}）。可到「自訂選股」自行研究。`);
  // 反方向候補名單：僅在開盤方向與主方向相反時使用（全市場漲跌家數＝使用者 09:01 可觀察的代理）
  const dbI = rg?.dual_book;
  const thrPct = Math.round(((dbI?.open_breadth_thr ?? 0.7) * 100));
  // 逆勢配額與反向名單取自同一方向、同一套分數 → 最強的幾檔必然兩邊都有（同一筆交易，不是加倍）
  const mainKeys = new Set(mainPicks.map((p) => `${p.code}|${p.side}`));
  const isDup = (p) => mainKeys.has(`${p.code}|${p.side}`);
  const nDup = oppPicks.filter(isDup).length;
  const oppHtml = oppPicks.length ? `<div class="notice" style="grid-column:1/-1;margin-top:10px">🔁 <b>反方向候補名單（${oppPicks[0].side === "short" ? "🔻 做空" : "🔺 做多"} ${oppPicks.length} 檔）——只在開盤方向與主方向相反時使用</b><br>
      開盤後看全市場<b>漲跌家數</b>：${rg?.book === "short" ? `上漲家數占比 <b>≥ ${thrPct}%</b>（主方向判空卻普遍開高）` : `上漲家數占比 <b>≤ ${100 - thrPct}%</b>（主方向判多卻普遍開低）`} → 主方向判錯，改用此名單（同樣的掛單／作廢／出場規則）；否則不用。<br>
      ${nDup ? `🔗 其中 <b>${nDup}</b> 檔（標「＝上方逆勢單」）和上方主名單的逆勢單是<b>同一筆交易</b>：逆勢配額本來就是從同一方向挑最強、門檻更嚴（命中 ≥3 個策略）的最多 2 檔，所以會和這份名單的前段重疊——兩份名單擇一使用，不要重複下單。<br>` : ""}
      <span class="muted small">依據：4 條 walk-forward 路徑的影子雙書重放，開盤方向相反日反向名單優於主向名單 4/4（+3.6k～+30k）；但門檻敏感、四路徑共用同一段市場歷史——故先列為候補並<b>虛擬追蹤</b>（復盤不計損益、不餵學習），累積三個月前瞻證據後複審。</span></div>` + oppPicks.map((p, i) => stockCard({ ...p, _dupMain: isDup(p) }, i + 1)).join("") : "";
  $("#picksList").innerHTML = (mainPicks.map((p, i) => stockCard(p, i + 1)).join("") ||
    `<div class="empty">今日無推薦標的</div>`) + oppHtml;

  const w = d.weights_used || {};
  $("#strategyExplain").innerHTML = Object.values(stratMeta)
    .map((s) => `<div class="s-item"><b>${s.name}</b>
      <span class="muted small">（目前權重 ${w[s.id] ?? 1}${w[s.id] === 0 ? "，已停用" : ""}）</span>
      <p>${s.desc}</p></div>`).join("");
}

/* ---------- Tab 2 自訂選股 ---------- */
const FILTER_KEY = "sp_filter";
function initCustomForm() {
  $("#stratChecks").innerHTML = Object.values(stratMeta)
    .map((s) => `<label class="chk" title="${s.desc}"><input type="checkbox" value="${s.id}" checked>${s.name}</label>`)
    .join("");
  const saved = JSON.parse(localStorage.getItem(FILTER_KEY) || "null");
  if (saved) applyFilterValues(saved);
  $("#btnScreen").addEventListener("click", runCustomScreen);
  $("#btnSaveFilter").addEventListener("click", () => {
    localStorage.setItem(FILTER_KEY, JSON.stringify(readFilterValues()));
    $("#customInfo").innerHTML = "已儲存為此裝置的預設條件（下次開啟自動套用）";
  });
  $("#btnResetFilter").addEventListener("click", () => {
    localStorage.removeItem(FILTER_KEY);
    applyFilterValues({ priceMin: 10, priceMax: 1000, volWin: "5", volMin: 2000, ampMin: 2.5, dtMin: 0,
      twse: true, tpex: true, excl: true, dtOk: true, minHits: "1", strategies: Object.keys(stratMeta) });
    runCustomScreen();
  });
  runCustomScreen();
}
function readFilterValues() {
  return {
    priceMin: +$("#fPriceMin").value || 0, priceMax: +$("#fPriceMax").value || 99999,
    volWin: $("#fVolWin").value, volMin: +$("#fVolMin").value || 0,
    ampMin: +$("#fAmpMin").value || 0, dtMin: +$("#fDtMin").value || 0,
    twse: $("#fTwse").checked, tpex: $("#fTpex").checked,
    excl: $("#fExcl").checked, dtOk: $("#fDtOk").checked,
    minHits: $("#fMinHits").value,
    strategies: [...document.querySelectorAll("#stratChecks input:checked")].map((i) => i.value),
  };
}
function applyFilterValues(f) {
  $("#fPriceMin").value = f.priceMin; $("#fPriceMax").value = f.priceMax;
  $("#fVolWin").value = f.volWin; $("#fVolMin").value = f.volMin;
  $("#fAmpMin").value = f.ampMin; $("#fDtMin").value = f.dtMin;
  $("#fTwse").checked = f.twse; $("#fTpex").checked = f.tpex;
  $("#fExcl").checked = f.excl; $("#fDtOk").checked = f.dtOk;
  $("#fMinHits").value = f.minHits;
  document.querySelectorAll("#stratChecks input").forEach((i) => (i.checked = f.strategies.includes(i.value)));
}
function runCustomScreen() {
  const f = readFilterValues();
  const rows = DB.market.stocks.filter((m) => {
    if (m.close < f.priceMin || m.close > f.priceMax) return false;
    const vol = f.volWin === "3" ? m.vol_ma3_incl_lots : m.vol_ma5_incl_lots;
    if ((vol || 0) < f.volMin) return false;
    if ((m.amp_avg || 0) < f.ampMin) return false;
    if (f.dtMin > 0 && !(m.dt_ratio >= f.dtMin)) return false;
    if (!f.twse && m.market === "twse") return false;
    if (!f.tpex && m.market === "tpex") return false;
    if (f.excl && (m.flags?.punish || m.flags?.notice)) return false;
    if (f.dtOk && m.flags?.dt_ok === false) return false;
    const hits = (m.strategies || []).filter((id) => f.strategies.includes(id));
    m._hits = hits;
    m._score = m.score || 0;
    return hits.length >= +f.minHits;
  });
  rows.sort((a, b) => b._score - a._score || b.amp_avg - a.amp_avg);
  const top = rows.slice(0, 30);
  $("#customInfo").innerHTML = `符合條件 <b>${rows.length}</b> 檔${rows.length > 30 ? "，顯示綜合分數前 30 檔" : ""} ·
    條件：${f.priceMin}–${f.priceMax} 元、近${f.volWin}日均量 ≥ ${fmt(f.volMin)} 張、月均振幅 ≥ ${f.ampMin}%${f.dtMin ? `、當沖率 ≥ ${f.dtMin}%` : ""}`;
  $("#customList").innerHTML = top.map((m) =>
    stockCard({ ...m, strategies: m._hits, score: m._score }, null)).join("") ||
    `<div class="empty">沒有符合條件的標的，試著放寬條件</div>`;
}

/* ---------- Tab 3 每日復盤（含每日虧損風控層）---------- */
let pnlChart;
const RISK_DEFAULTS = { enabled: true, daily_loss_limit: 10000, max_consecutive_losses: 3,
  position_sizing: "risk_parity", per_trade_risk: 2500, max_lots: 4, lots: 1 };
function riskParams() {
  return { ...RISK_DEFAULTS, ...(DB.config?.risk || {}), ...(settings.risk || {}) };
}
function sizeLots(p, rk) {
  // 部位風險預算：每筆風險 ≈ per_trade_risk，張數 = 預算 / |進場−停損| /1000，夾在 [1, max_lots]
  const dist = Math.abs((p.fill_price ?? p.entry) - p.stop);   // 做多停損在下、做空在上，取絕對距離
  if (rk.position_sizing === "risk_parity" && dist > 0) {
    return Math.max(1, Math.min(rk.max_lots, Math.round(rk.per_trade_risk / (dist * 1000))));
  }
  return Math.max(1, Math.round(rk.lots || settings.lots || 1));
}
/* 同時算 raw（每筆固定張數全開）與 managed（部位風險預算＋每日虧損斷路器）。
   斷路器：依綜合分數（信心）順序進場，當日累計實現虧損 ≤ −上限、或連虧 N 筆 → 停開新倉。 */
function recomputeDay(day, limitOverride) {
  const rk = riskParams();
  const limit = limitOverride != null ? limitOverride : rk.daily_loss_limit;
  const lots0 = settings.lots;
  let rawNet = 0, rawWins = 0, filled = 0;
  const rawByCode = {};
  day.picks.forEach((p) => {
    if (!p.filled) return;
    const r = sideNet(p.side, p.fill_price, p.exit_price, lots0);
    rawNet += r.net; filled++; if (r.net > 0) rawWins++;
    rawByCode[p.code] = r.net;
  });
  const order = day.picks.filter((p) => p.filled).slice()
    .sort((a, b) => (b.score || 0) - (a.score || 0));
  let mNet = 0, taken = 0, skipped = 0, mWins = 0, consec = 0, halted = false;
  const ann = {};
  order.forEach((p) => {
    const lots = rk.enabled ? sizeLots(p, rk) : lots0;
    const r = sideNet(p.side, p.fill_price, p.exit_price, lots);
    if (rk.enabled) {
      if (halted) { skipped++; ann[p.code] = { taken: false, lots, reason: "consec" }; return; }
      // 進場前風險閘門：這筆觸停損的最大淨虧損必須 ≤ 當日剩餘額度，否則不進場。
      // 因實際出場價不優於停損價，故此規則在數學上保證單日淨虧損永不超過上限。
      const worstLoss = -sideNet(p.side, p.fill_price, p.stop, lots).net;   // 觸停損的最大虧損（含費用，正值）
      const remaining = limit + mNet;                                // 剩餘可承受虧損（limit 可為 Infinity）
      if (worstLoss > remaining) { skipped++; ann[p.code] = { taken: false, lots, reason: "budget" }; return; }
    }
    mNet += r.net; taken++;
    if (r.net > 0) { mWins++; consec = 0; }
    else { consec++; if (consec >= rk.max_consecutive_losses) halted = true; }
    ann[p.code] = { taken: true, lots, net: r.net };
  });
  const rows = day.picks.map((p) => ({ ...p, _net: p.filled ? rawByCode[p.code] : null, _m: ann[p.code] }));
  return { rows, net: mNet, rawNet, filled, wins: mWins, taken, skipped, halted,
    winRate: taken ? (mWins / taken) * 100 : null,
    rawWinRate: filled ? (rawWins / filled) * 100 : null };
}

/* 敏感度：在指定每日上限下，跑完整個復盤期並匯總（累計損益、勝率、最慘單日、最大回撤、報酬÷回撤）。
   其餘風控參數（部位大小、連虧停手）沿用目前設定，只變動「每日上限」以隔離其效果。 */
function aggregateAtLimit(days, limit) {
  let cum = 0, peak = 0, maxDD = 0, taken = 0, wins = 0, worst = 0;
  days.forEach((d) => {
    const r = recomputeDay(d, limit);
    cum += r.net;
    peak = Math.max(peak, cum);
    maxDD = Math.max(maxDD, peak - cum);
    taken += r.taken; wins += r.wins;
    worst = Math.min(worst, r.net);
  });
  const score = maxDD > 0 ? cum / maxDD : (cum > 0 ? Infinity : 0);   // Calmar 式：報酬÷最大回撤
  return { limit, net: cum, winRate: taken ? (wins / taken) * 100 : null, worst, maxDD, score };
}
function renderRiskSensitivity(days) {
  const host = $("#riskSensitivity");
  const rk = riskParams();
  if (!rk.enabled || !days.length) { host.innerHTML = ""; return; }
  const limits = [10000, 15000, 20000, 30000, Infinity];
  const rows = limits.map((L) => aggregateAtLimit(days, L));
  // 風險調整最佳只在「有上限」的組合中挑（不推薦「無上限」＝等於拿掉風控）
  const capped = rows.filter((r) => isFinite(r.limit));
  const best = capped.reduce((a, b) => (b.score > a.score ? b : a));
  const fmtL = (L) => (isFinite(L) ? "$" + fmt(L) : "無上限");
  const scoreTxt = (s) => (isFinite(s) ? s.toFixed(2) : "∞");
  const trs = rows.map((r) => {
    const cls = [r.limit === best.limit ? "best" : "", r.limit === rk.daily_loss_limit ? "cur" : ""].join(" ");
    return `<tr class="${cls}">
      <td>${fmtL(r.limit)}${r.limit === rk.daily_loss_limit ? " ◀目前" : ""}${r.limit === best.limit ? " ⭐" : ""}</td>
      <td class="${signCls(r.net)}">${signTxt(r.net)}${fmt(r.net)}</td>
      <td>${r.winRate == null ? "–" : r.winRate.toFixed(0) + "%"}</td>
      <td class="down">${fmt(r.worst)}</td>
      <td class="down">-${fmt(r.maxDD)}</td>
      <td><b>${scoreTxt(r.score)}</b></td>
    </tr>`;
  }).join("");
  const canApply = best.limit !== rk.daily_loss_limit;
  host.innerHTML = `<details class="explain">
    <summary>📊 每日上限敏感度分析（風險調整後最佳：<b>${fmtL(best.limit)}</b>）</summary>
    <div class="tbl-wrap"><table class="trades sens">
      <tr><th>每日虧損上限</th><th>累計損益</th><th>勝率</th><th>最慘單日</th><th>最大回撤</th><th>報酬÷回撤</th></tr>
      ${trs}</table></div>
    <p class="muted small">「報酬÷回撤」＝累計淨損益 ÷ 最大回撤（Calmar 式，越高越好）。純看累計損益幾乎必然「上限越高越賺」
    ——因為放行更多正期望值的單。⭐ 為<b>有上限</b>組合中風險調整最佳者（刻意不推薦「無上限」＝等於拿掉風控）。
    ${canApply ? `<button class="btn" id="btnApplyBestLimit" style="margin-top:8px">一鍵套用 ${fmtL(best.limit)} 為每日上限</button>` : "（⭐ 已是你目前的設定）"}</p>
    <p class="muted small">⚠️ <b>這正是「別把每日上限交給優化器」的活教材</b>：目前僅 ${days.length} 天樣本，少數幾筆尾部大賺（被低上限跳過的贏家）
    會主導結果，常讓「無上限」連風險調整比都偏高——但那不代表真的該拿掉風控，只代表樣本太少、不可盡信。每日上限是你能承受多少單日虧損的<b>風險偏好</b>，
    此表供你看清取捨，數字由你拍板；待復盤天數累積夠多，這裡的結論才會穩定。</p>
  </details>`;
  const btn = $("#btnApplyBestLimit");
  if (btn) btn.addEventListener("click", () => {
    settings.risk = { ...rk, daily_loss_limit: best.limit };
    localStorage.setItem("sp_settings", JSON.stringify(settings));
    renderReview();
  });
}
function renderReview() {
  const days = [...DB.reviews].sort((a, b) => a.date.localeCompare(b.date));
  if (!days.length) {
    $("#reviewStats").innerHTML = "";
    $("#reviewList").innerHTML = `<div class="empty">尚無復盤紀錄。系統每天收盤後會自動用實際行情驗證前一日的建議單。</div>`;
    return;
  }
  const rk = riskParams();
  const daily = days.map((d) => ({ date: d.date, ...recomputeDay(d), raw: d }));
  let cumM = 0, cumR = 0;
  const cumManaged = [], cumRaw = [];
  daily.forEach((d) => { cumManaged.push(cumM += d.net); cumRaw.push(cumR += d.rawNet); });
  const totNet = cumM, totRaw = cumR;
  const totTaken = daily.reduce((s, d) => s + d.taken, 0);
  const totWins = daily.reduce((s, d) => s + d.wins, 0);
  const haltDays = daily.filter((d) => d.halted).length;
  const worstM = Math.min(...daily.map((d) => d.net));
  const rawBreach = daily.filter((d) => d.rawNet < -rk.daily_loss_limit).length;
  const mBreach = daily.filter((d) => d.net < -rk.daily_loss_limit).length;

  // 大賺小賠儀表板：以風控後實際進場的每筆淨損益計
  const mNets = [];
  const reasonAgg = {};   // 出場原因分佈（風控後實際進場的單）
  daily.forEach((d) => d.rows.forEach((p) => {
    if (!p._m?.taken) return;
    mNets.push(p._m.net);
    const r = reasonAgg[p.exit_reason] || (reasonAgg[p.exit_reason] = { n: 0, net: 0 });
    r.n++; r.net += p._m.net;
  }));
  const mW = mNets.filter((x) => x > 0), mL = mNets.filter((x) => x <= 0);
  const avgW = mW.length ? mW.reduce((a, b) => a + b, 0) / mW.length : null;
  const avgL = mL.length ? -mL.reduce((a, b) => a + b, 0) / mL.length : null;
  const payoff = avgW != null && avgL ? avgW / avgL : null;
  const pf = mL.length ? mW.reduce((a, b) => a + b, 0) / -mL.reduce((a, b) => a + b, 0) : null;
  const expectPer = mNets.length ? Math.round(mNets.reduce((a, b) => a + b, 0) / mNets.length) : null;
  let ddPeak = 0, mdd = 0;   // 最大回撤（風控後累計曲線）
  cumManaged.forEach((c) => { ddPeak = Math.max(ddPeak, c); mdd = Math.min(mdd, c - ddPeak); });

  $("#reviewStats").innerHTML = `
    <div class="stat"><div class="lb">累計淨損益<span class="muted">（風控後）</span></div><div class="v ${signCls(totNet)}">${signTxt(totNet)}${fmt(totNet)}</div></div>
    <div class="stat"><div class="lb">總勝率<span class="muted">（風控後）</span></div><div class="v">${totTaken ? ((totWins / totTaken) * 100).toFixed(1) : "–"}%</div></div>
    <div class="stat"><div class="lb">賺賠比<span class="muted">（均賺/均賠）</span></div><div class="v ${payoff != null ? (payoff >= 1.2 ? "up" : payoff < 1 ? "down" : "") : ""}">${payoff != null ? payoff.toFixed(2) : "–"}</div></div>
    <div class="stat"><div class="lb">獲利因子<span class="muted">（總賺/總賠）</span></div><div class="v ${pf != null ? (pf >= 1 ? "up" : "down") : ""}">${pf != null ? pf.toFixed(2) : "–"}</div></div>
    <div class="stat"><div class="lb">每筆期望值</div><div class="v ${signCls(expectPer)}">${expectPer != null ? signTxt(expectPer) + fmt(expectPer) : "–"}</div></div>
    <div class="stat"><div class="lb">最大回撤<span class="muted">（風控後）</span></div><div class="v ${mdd < 0 ? "down" : ""}">${fmt(mdd)}</div></div>
    <div class="stat"><div class="lb">最慘單日<span class="muted">（風控後）</span></div><div class="v ${signCls(worstM)}">${signTxt(worstM)}${fmt(worstM)}</div></div>
    <div class="stat"><div class="lb">觸發斷路器</div><div class="v">${haltDays} 天</div></div>
    <div class="stat"><div class="lb">5分K核實</div><div class="v">${(() => { const a = daily.reduce((s, d) => s + (d.raw.summary?.n_intraday || 0), 0), b = daily.reduce((s, d) => s + d.raw.summary.n_picks, 0); return b ? Math.round(a / b * 100) + "%" : "–"; })()}</div></div>
    <div class="stat"><div class="lb">復盤天數</div><div class="v">${daily.length}</div></div>`;

  // 出場原因分佈條：寬度=筆數占比、顏色=該原因總損益方向（一眼看出錢從哪賺、往哪虧）
  const reasonLabel = { target: "停利", trail: "移動停利", stop: "停損", timeout: "時間停損", close: "收盤沖銷" };
  const totalTakenN = Object.values(reasonAgg).reduce((s, r) => s + r.n, 0);
  $("#exitDist").innerHTML = totalTakenN ? `<div class="dist-title muted small">出場原因分佈（風控後 ${totalTakenN} 筆・寬度=筆數占比・紅=該類合計為賺、綠=賠）</div>
    <div class="dist-bar">${Object.entries(reasonAgg).sort((a, b) => b[1].n - a[1].n).map(([k, r]) =>
      `<i class="${r.net >= 0 ? "gain" : "loss"}" style="flex:${r.n}" title="${reasonLabel[k] || k}：${r.n} 筆、合計 ${signTxt(r.net)}${fmt(r.net)}"></i>`).join("")}</div>
    <div class="dist-legend small">${Object.entries(reasonAgg).sort((a, b) => b[1].n - a[1].n).map(([k, r]) =>
      `<span><i class="${r.net >= 0 ? "gain" : "loss"}"></i>${reasonLabel[k] || k} ${Math.round(r.n / totalTakenN * 100)}%・${signTxt(r.net)}${fmt(r.net)}</span>`).join("")}</div>` : "";

  $("#riskNote").innerHTML = rk.enabled
    ? `🛡️ 已套用每日虧損風控：部位<b>${rk.position_sizing === "risk_parity" ? `風險預算 ${fmt(rk.per_trade_risk)} 元/筆` : `固定 ${rk.lots} 張`}</b>、
       單日累計虧損觸及 <b>−${fmt(rk.daily_loss_limit)}</b> 或連虧 <b>${rk.max_consecutive_losses}</b> 筆即停開新倉。
       單日虧損破 ${fmt(rk.daily_loss_limit)} 的天數：<b class="down">原始 ${rawBreach} 天 → 風控後 ${mBreach} 天</b>；
       未套風控的累計損益為 ${signTxt(totRaw)}${fmt(totRaw)}（每筆固定 ${settings.lots} 張）。可在右上角設定調整。`
    : `⚠️ 每日虧損風控已關閉，顯示為每筆固定 ${settings.lots} 張全開的原始結果。可在右上角設定開啟。`;

  renderRiskSensitivity(days);

  const css = getComputedStyle(document.documentElement);
  const cUp = css.getPropertyValue("--up").trim(), cDown = css.getPropertyValue("--down").trim();
  chartWhenLegacyOpen(() => {
  if (pnlChart) pnlChart.destroy();
  pnlChart = new Chart($("#pnlChart"), {
    data: {
      labels: daily.map((d) => d.date.slice(5)),
      datasets: [
        { type: "line", label: "累計（風控後）", data: cumManaged, borderColor: css.getPropertyValue("--gold").trim(),
          backgroundColor: "transparent", tension: 0.25, pointRadius: 0, borderWidth: 2, yAxisID: "y1" },
        { type: "line", label: "累計（未風控）", data: cumRaw, borderColor: "#a3a8d4",
          borderDash: [4, 4], backgroundColor: "transparent", tension: 0.25, pointRadius: 0, borderWidth: 1.5, yAxisID: "y1" },
        { type: "bar", label: "單日（風控後）", data: daily.map((d) => d.net),
          backgroundColor: daily.map((d) => (d.net >= 0 ? cUp + "cc" : cDown + "cc")), yAxisID: "y" },
      ],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: { legend: { labels: { color: "#b9bce0", boxWidth: 12, font: { size: 11 } } } },
      scales: {
        x: { ticks: { color: "#a3a8d4", font: { size: 10 }, maxTicksLimit: 10 }, grid: { color: "#343d6e" } },
        y: { ticks: { color: "#a3a8d4", font: { size: 10 } }, grid: { color: "#343d6e" } },
        y1: { position: "right", ticks: { color: "#ffc85c", font: { size: 10 } }, grid: { display: false } },
      },
    },
  });
  });

  $("#reviewList").innerHTML = forwardEvidenceHtml() + [...daily].reverse().map((d, idx) => {
    const reasonTxt = { target: "停利", trail: "移動停利", stop: "停損", timeout: "時間停損", close: "收盤沖銷", nofill: "未成交" };
    // 出場價若不是卡片上的價位，就把它是怎麼來的寫出來（移動停利=高/低點回撤、時間停損=該時刻市價）
    const exitTxt = (p) => {
      if (p.exit_reason === "trail" && p.trail_dist) {
        const peak = p.side === "short" ? p.exit_price - p.trail_dist : p.exit_price + p.trail_dist;
        return p.side === "short"
          ? `移動停利（低點約 ${fmt2(peak)} 反彈 ${fmt2(p.trail_dist)}）`
          : `移動停利（高點約 ${fmt2(peak)} 回落 ${fmt2(p.trail_dist)}）`;
      }
      if (p.exit_reason === "timeout" && p.tstop_bar != null) return `時間停損（${tstopTime(p.tstop_bar)} 市價）`;
      return reasonTxt[p.exit_reason] || p.exit_reason;
    };
    const rows = d.rows.map((p) => {
      const sm = p.side === "short" ? '<span class="down" title="做空">🔻</span> ' : "";
      // 當時建議的完整價位（做空鏡像：進場為賣價、突破參考為下方 AL 側；突破模式=穿越觸發追價）
      const isBo = p.entry_mode === "breakout";
      const isPb = p.entry_mode === "pullback" && p.pb_dist != null;   // 開盤回檔掛單：掛價開盤後才定（order/target_eff/stop_eff）
      const shownEntry = isPb ? (p.order ?? p.entry) : p.entry;
      const shownTarget = isPb ? (p.target_eff ?? p.target) : p.target;
      const shownStop = isPb ? (p.stop_eff ?? p.stop) : p.stop;
      const tl = !!p.trail_dist;   // 有移動停利時，「停利價」其實是移停啟動點，不是出場目標
      const lb = p.side === "short"
        ? (isBo ? { e: "⚡跌破追空", t: tl ? "移停啟動" : "回補停利", s: "停損", a: "逆勢賣出" }
           : isPb ? { e: p.order != null ? "🎯開盤回檔掛空" : "🎯回檔掛空（參考）", t: tl ? "移停啟動" : "回補停利", s: "停損", a: "作廢門檻(開盤≤)" }
                : { e: "放空", t: tl ? "移停啟動" : "回補停利", s: "停損", a: "順勢跌破" })
        : (isBo ? { e: "⚡漲穿追買", t: tl ? "移停啟動" : "停利", s: "停損", a: "逆勢買進" }
           : isPb ? { e: p.order != null ? "🎯開盤回檔掛買" : "🎯回檔掛買（參考）", t: tl ? "移停啟動" : "停利", s: "停損", a: "作廢門檻(開盤≥)" }
                : { e: "買進 NL", t: tl ? "移停啟動 NH" : "停利 NH", s: "停損 AL", a: "突破 AH" });
      const refPx = isBo ? (p.side === "short" ? p.cdp_base?.nh : p.cdp_base?.nl) : isPb ? p.entry : p.ah;
      const planLine = `<div class="plan muted small">${lb.e} ${fmt2(shownEntry)}・${lb.t} ${fmt2(shownTarget)}・${lb.s} ${fmt2(shownStop)}${refPx != null ? `・${lb.a} ${fmt2(refPx)}` : ""}${isPb ? `・回檔距 ${fmt2(p.pb_dist)}` : ""}${p.trail_dist ? `・移停 ${fmt2(p.trail_dist)}` : ""}${p.tstop_bar != null ? `・時停 ${tstopTime(p.tstop_bar)}` : ""}${p.cutoff_bar != null ? `・掛單至 ${tstopTime(p.cutoff_bar)}` : ""}${p.min_cushion ? `・開盤緩衝 ≥${fmt2(p.min_cushion)}` : ""}</div>`;
      const nameCell = `${sm}${p.code} ${p.name}${planLine}`;
      if (!p.filled) {
        const reasonHypo = { target: "觸及停利", trail: "移動停利", stop: "觸及停損", timeout: "時間停損", close: "收盤沖銷" };
        const voidLabel = { gapvoid: "開盤穿價作廢", cushionvoid: "開盤緩衝不足作廢", expired: "逾時撤單", nofill: "未觸價" };
        if (p.touch_only) {
          const hypo = p.hypo_reason
            ? `；若排到隊：${reasonHypo[p.hypo_reason] || p.hypo_reason} ${signTxt(p.hypo_ret_pct)}${fmt2(p.hypo_ret_pct)}%`
            : "";
          return `<tr class="dim"><td>${nameCell}</td><td>${fmt2(shownEntry)}</td>
          <td colspan="3">⚠️ 觸價未穿——排隊未必成交（保守記未成交${hypo}）</td><td>–</td></tr>`;
        }
        if (p.exit_reason === "cushionvoid" || p.exit_reason === "expired") {
          const raw = p.raw;
          const rawTxt = raw
            ? `；若仍進場：${reasonHypo[raw.exit_reason] || raw.exit_reason} <span class="${signCls(raw.net)}">${signTxt(raw.net)}${fmt(raw.net)}</span>`
            : "（原本也不會成交）";
          const why = p.exit_reason === "cushionvoid"
            ? `🚫 開盤 ${fmt2(p.day_open)} 離掛價太近（緩衝不足）——依進場紀律作廢`
            : `⏰ ${p.cutoff_bar != null ? tstopTime(p.cutoff_bar) : ""} 前未成交——依進場紀律撤單`;
          return `<tr class="dim"><td>${nameCell}</td><td>${fmt2(shownEntry)}</td>
          <td colspan="3">${why}${rawTxt}</td><td>–</td></tr>`;
        }
        if (p.exit_reason === "opposite") {
          const raw = p.raw;
          const rawTxt = (raw && !p.raw_reason)
            ? `若執行：${reasonHypo[raw.exit_reason] || raw.exit_reason} <span class="${signCls(raw.net)}">${signTxt(raw.net)}${fmt(raw.net)}</span>（虛擬，不計入損益）`
            : `原本也不會進場（${voidLabel[p.raw_reason] || p.raw_reason || "未成交"}）`;
          return `<tr class="dim"><td>${nameCell}</td><td>${fmt2(shownEntry)}</td>
          <td colspan="3">🔁 反方向候補（開盤方向相反時才用；虛擬追蹤）——${rawTxt}</td><td>–</td></tr>`;
        }
        if (p.exit_reason === "bookgate") {
          const raw = p.raw;
          const rawTxt = (raw && !p.raw_reason)
            ? `若執行：${reasonHypo[raw.exit_reason] || raw.exit_reason} <span class="${signCls(raw.net)}">${signTxt(raw.net)}${fmt(raw.net)}</span>（虛擬，不計入損益）`
            : `原本也不會進場（${voidLabel[p.raw_reason] || p.raw_reason || "未成交"}）`;
          return `<tr class="dim"><td>${nameCell}</td><td>${fmt2(shownEntry)}</td>
          <td colspan="3">📵 做多主方向書停用中（滾動 20 日為負）——名單虛擬追蹤、不執行；${rawTxt}</td><td>–</td></tr>`;
        }
        if (p.exit_reason === "gapvoid") {
          const gapTxt = isPb
            ? `🚫 開盤 ${fmt2(p.day_open)} ${p.side === "short" ? "高於" : "低於"}作廢門檻 ${fmt2(p.entry)}（隔夜反向跳空）——依紀律不做`
            : `🚫 開盤 ${fmt2(p.day_open)} 已穿掛價——依紀律作廢（隔夜動能反向，「更便宜」是接刀；10路徑實證穿價開盤成交均 −326/筆）`;
          return `<tr class="dim"><td>${nameCell}</td><td>${fmt2(shownEntry)}</td>
          <td colspan="3">${gapTxt}</td><td>–</td></tr>`;
        }
        const gaveUp = isBo && (p.side === "short" ? p.day_open <= p.target : p.day_open >= p.target);
        const noFillTxt = gaveUp
          ? `未進場（開盤 ${fmt2(p.day_open)} 已越過停利價，不追）`
          : isBo
            ? (p.side === "short" ? `未觸發（最低 ${fmt2(p.day_low)} 未跌破觸發價）` : `未觸發（最高 ${fmt2(p.day_high)} 未漲穿觸發價）`)
            : (p.side === "short" ? `未成交（最高 ${fmt2(p.day_high)} 未觸賣價）` : `未成交（最低 ${fmt2(p.day_low)} 未觸價）`);
        return `<tr class="dim"><td>${nameCell}</td><td>${fmt2(shownEntry)}</td>
        <td colspan="3">${noFillTxt}</td><td>–</td></tr>`;
      }
      const m = p._m || {};
      if (!m.taken) {
        const why = m.reason === "consec" ? "🛑 連虧停手" : "🛑 超出當日風險額度";
        return `<tr class="dim"><td>${nameCell}</td><td>${fmt2(p.fill_price)}</td>
        <td>${fmt2(p.exit_price)}</td><td colspan="2">${why}</td>
        <td class="muted">(未取 ${signTxt(p._net)}${fmt(p._net)})</td></tr>`;
      }
      return `<tr><td>${nameCell}</td><td>${fmt2(p.fill_price)}</td>
        <td>${fmt2(p.exit_price)}</td><td>${exitTxt(p)}</td>
        <td>${m.lots} 張</td>
        <td class="${signCls(m.net)}">${signTxt(m.net)}${fmt(m.net)}</td></tr>`;
    }).join("");
    const nIntra = d.raw.summary?.n_intraday;
    return `<details class="day-block" ${idx === 0 ? "open" : ""}>
      <summary><span class="d">${d.date}</span>
        <span class="s">${d.taken}/${d.filled} 筆進場${d.skipped ? `（斷路器跳過 ${d.skipped}）` : ""} · 勝率 ${d.winRate == null ? "–" : d.winRate.toFixed(0) + "%"}${nIntra ? ` · 5分K核實 ${nIntra}` : ""}</span>
        <span class="pnl ${signCls(d.net)}">${signTxt(d.net)}${fmt(d.net)}</span></summary>
      <div class="tbl-wrap"><table class="trades">
        <tr><th>標的</th><th>進場</th><th>出場</th><th>原因</th><th>張數</th><th>淨損益</th></tr>
        ${rows}</table></div>
    </details>`;
  }).join("");
}

/* ---------- 前瞻實證（復盤頁）：自採納日起累積 book_gate／dual_book 的實際結果並自動判定 ---------- */
function forwardEvidenceHtml() {
  const cfg = DB.config || {};
  const bg = cfg.book_gate || {}, db = cfg.dual_book || {};
  const adopted = db.adopted || bg.adopted;
  if (!adopted || !DB.reviews?.length) return "";
  const days = [...DB.reviews].filter((r) => r.date >= adopted).sort((a, b) => a.date.localeCompare(b.date));
  const thr = db.open_breadth_thr ?? 0.7, needDays = db.min_contra_days ?? 10, reviewAfter = db.review_after_days ?? 90;
  const due = new Date(adopted); due.setDate(due.getDate() + reviewAfter);
  const dueTxt = due.toISOString().slice(0, 10);
  // book_gate：暫停期間的虛擬做多主方向單
  let gDays = 0, gN = 0, gFilled = 0, gRaw = 0;
  // dual_book：相反日 vs 其他日，反向名單 raw vs 主向實際
  let contraDays = 0, cMain = 0, cOpp = 0, cOppFilled = 0, otherDays = 0, oMain = 0, oOpp = 0;
  for (const r of days) {
    const picks = r.picks || [];
    const gated = picks.filter((p) => p.exit_reason === "bookgate");
    if (gated.length) { gDays++; gN += gated.length; gated.forEach((p) => { if (p.raw && !p.raw_reason) { gFilled++; gRaw += p.raw.net; } }); }
    const opp = picks.filter((p) => p.book === "opposite");
    if (!opp.length || !r.mkt || r.mkt.open_up_ratio == null) continue;
    const mains = picks.filter((p) => p.book !== "opposite" && !p.counter);
    const nLong = mains.filter((p) => p.side !== "short").length;
    const book = mains.length ? (nLong * 2 >= mains.length ? "long" : "short") : (opp[0].side === "short" ? "long" : "short");
    const ratio = r.mkt.open_up_ratio;
    const contra = (book === "short" && ratio >= thr) || (book === "long" && ratio <= 1 - thr);
    const mainNet = picks.filter((p) => p.book !== "opposite" && p.filled).reduce((s, p) => s + p.net, 0);
    const oppNet = opp.reduce((s, p) => s + ((p.raw && !p.raw_reason) ? p.raw.net : 0), 0);
    if (contra) { contraDays++; cMain += mainNet; cOpp += oppNet; cOppFilled += opp.filter((p) => p.raw && !p.raw_reason).length; }
    else { otherDays++; oMain += mainNet; oOpp += oppNet; }
  }
  const verdictDual = contraDays >= needDays
    ? (cOpp > cMain ? `<b class="up">✅ 前瞻證據支持：相反日反向名單 ${signTxt(cOpp)}${fmt(cOpp)} vs 主向 ${signTxt(cMain)}${fmt(cMain)}（${contraDays} 天）——可複審是否自動化</b>`
                      : `<b class="down">❌ 前瞻證據不支持：相反日反向名單 ${signTxt(cOpp)}${fmt(cOpp)} vs 主向 ${signTxt(cMain)}${fmt(cMain)}（${contraDays} 天）——維持不自動切換</b>`)
    : `累積中：相反日 ${contraDays}/${needDays} 天（反向名單 ${signTxt(cOpp)}${fmt(cOpp)} vs 主向 ${signTxt(cMain)}${fmt(cMain)}）`;
  const verdictGate = gDays
    ? `暫停 ${gDays} 天、虛擬做多主方向單 ${gN} 檔（若執行會成交 ${gFilled} 筆、淨 <b class="${signCls(gRaw)}">${signTxt(gRaw)}${fmt(gRaw)}</b>）——${gRaw < 0 ? "停做是對的" : "停做少賺了這些"}`
    : "尚未有暫停日";
  // 開盤回檔掛單（做空，2026-11-02 採納）：採納後可執行空單的實況 vs 回測基準
  const pbc = cfg.pullback_entry || {};
  let pbLine = "";
  if (pbc.adopted) {
    let n = 0, voids = 0, exp = 0, fills = 0, net = 0, wins = 0;
    for (const r of DB.reviews) {
      if (r.date < pbc.adopted) continue;
      for (const p of (r.picks || [])) {
        if (p.entry_mode !== "pullback" || p.shadow) continue;
        n++;
        if (p.filled) { fills++; net += p.net; wins += p.net > 0 ? 1 : 0; }
        else if (p.exit_reason === "gapvoid") voids++;
        else if (p.exit_reason === "expired") exp++;
      }
    }
    pbLine = `<br><b>做空開盤回檔掛單</b>（自 ${pbc.adopted}）：${n
      ? `${n} 檔 → 開盤跳空作廢 ${voids}、未反彈到掛價 ${exp}、成交 <b>${fills}</b>（${Math.round(fills / n * 100)}%）、淨 <b class="${signCls(net)}">${signTxt(net)}${fmt(net)}</b>${fills ? `、勝率 ${Math.round(wins / fills * 100)}%、每檔期望 ${signTxt(Math.round(net / n))}${fmt(Math.round(net / n))}` : ""}——回測基準：成交約 35～45%、每檔期望 +150～+200`
      : "尚無採納後的空單復盤"}`;
  }
  return `<div class="notice" style="margin-bottom:12px">📌 <b>前瞻實證追蹤</b>（自 ${adopted} 起累積 ${days.length} 個復盤日；預定複審日 <b>${dueTxt}</b>${new Date() >= due ? "——<b class=\"up\">已到期，請複審</b>" : ""}）<br>
    <b>做多書汰弱</b>：${verdictGate}<br>
    <b>反方向候補</b>（相反日＝全市場開盤上漲占比 ≥${Math.round(thr * 100)}% 且主向為空，或 ≤${Math.round((1 - thr) * 100)}% 且主向為多）：${verdictDual}${pbLine}<br>
    <span class="muted small">非相反日對照：主向 ${signTxt(oMain)}${fmt(oMain)}、反向名單（若用）${signTxt(oOpp)}${fmt(oOpp)}（${otherDays} 天）——反向名單應只在相反日較好，否則規則無效。採納依據見 README「2026-10-22 迭代」。</span></div>`;
}

/* ---------- 價格模型（每日復盤頁）---------- */
function renderPriceModel() {
  const pm = DB.priceModel;
  if (!pm || !pm.stats) return; // 尚未產生價格模型 → 區塊保持隱藏
  const s = pm.stats, sh = pm.shifts || {};
  $("#priceModelCard").hidden = false;
  $("#priceModelInfo").innerHTML =
    `進出場建議價＝CDP 基準價＋偏移 ×「訊號日振幅 R」，偏移與<b>出場引擎</b>（地板式移動停利、多時點時間停損）
     每日依最近 <b>${pm.window_days}</b> 個復盤日重放 A/B 實證、績效明顯改善才切換（防止雜訊抖動）。
     目前：${sh.mode === "breakout" ? "進場模式 <b>⚡突破追價</b>（漲穿 AH−eR 觸發追買）· " : ""}進場 <b>${shiftTxt(sh.entry ?? 0)}</b> · 停利 <b>${shiftTxt(sh.target ?? 0)}</b> ·
     停損 <b>${shiftTxt(sh.stop ?? 0)}</b> · 移動停利 <b>${sh.trail ? sh.trail + "R" : "關"}</b> ·
     時間停損 <b>${sh.tstop != null ? tstopTime(sh.tstop) : "關"}</b>
     ${s.net != null && s.net_baseline != null ? `｜窗口淨損益 <b>${fmt(s.net)}</b> vs 原始 CDP <b>${fmt(s.net_baseline)}</b> 元` : ""}`;
  const frCls = s.fill_target == null ? "" : (s.fill_rate ?? 0) >= s.fill_target ? "up" : "down";
  const tRate = (s.target_rate ?? 0) + (s.trail_rate ?? 0);
  $("#priceModelStats").innerHTML = `
    <div class="stat"><div class="lb">掛單成交率${s.fill_target != null ? `（目標 ≥${s.fill_target}%）` : ""}</div>
      <div class="v ${frCls}">${s.fill_rate ?? "–"}%</div></div>
    <div class="stat"><div class="lb">賺賠比（窗口）</div><div class="v ${s.payoff != null ? (s.payoff >= 1.2 ? "up" : s.payoff < 1 ? "down" : "") : ""}">${s.payoff ?? "–"}</div></div>
    <div class="stat"><div class="lb">停利出場占比${s.trail_rate ? "（含移動）" : ""}</div><div class="v up">${s.fill_rate != null ? tRate.toFixed(1) : "–"}%</div></div>
    <div class="stat"><div class="lb">停損出場占比</div><div class="v down">${s.stop_rate ?? "–"}%</div></div>
    ${s.timeout_rate ? `<div class="stat"><div class="lb">時間停損占比</div><div class="v">${s.timeout_rate}%</div></div>` : ""}
    <div class="stat"><div class="lb">掛價過低錯失率</div><div class="v">${s.runaway_rate ?? "–"}%</div></div>`;
  // 空方價格模型（獨立偏移與統計）
  const ss = pm.short_stats, shS = pm.short_shifts || {};
  if (ss && ss.n_picks) {
    const sfrCls = ss.fill_target == null ? "" : (ss.fill_rate ?? 0) >= ss.fill_target ? "up" : "down";
    $("#priceModelInfo").innerHTML += `<br>🔻 <b>空方（獨立迭代）</b>：${shS.mode === "breakout"
      ? `<b>⚡突破追價</b>（跌破 AL+<b>${shS.entry ?? 0}R</b> 觸發追空）· 回補 AL−<b>${shS.target ?? 0}R</b> · 停損 進場+<b>${(0.5 - (shS.stop ?? 0)).toFixed(2)}R</b>`
      : shS.mode === "pullback"
      ? `<b>🎯開盤回檔掛空</b>（開盤 ≤ NH−<b>${shS.entry ?? 0}R</b> 才做；掛 開盤價+<b>${shS.pb}R</b>、掛單至 ${tstopTime(shS.cutoff ?? 12)}）· 回補／停損＝NL−<b>${shS.target ?? 0}R</b>／AH−<b>${shS.stop ?? 0}R</b> 隨掛價等距平移`
      : `放空 NH−<b>${shS.entry ?? 0}R</b> ·
      回補 NL−<b>${shS.target ?? 0}R</b> · 停損 AH−<b>${shS.stop ?? 0}R</b>`} · 移動停利 <b>${shS.trail ? shS.trail + "R" : "關"}</b> ·
      時間停損 <b>${shS.tstop != null ? tstopTime(shS.tstop) : "關"}</b>
      ｜窗口：成交率 <b class="${sfrCls}">${ss.fill_rate ?? "–"}%</b> · 賺賠比 <b>${ss.payoff ?? "–"}</b> ·
      淨損益 <b>${fmt(ss.net)}</b> vs 原始 CDP <b>${fmt(ss.net_baseline)}</b> 元`;
  }
  const log = pm.log || [];
  $("#priceModelLog").innerHTML = log.length
    ? [...log].reverse().slice(0, 10).map((l) => `<div class="log-item"><span class="d">${l.date}</span>${l.msg}</div>`).join("")
    : "尚無調整紀錄（樣本累積中，窗口成交滿門檻後開始搜尋）";
}

/* ---------- Tab 4 策略績效 ---------- */
let stratChart;
function renderStrategies() {
  const d = DB.strategies;
  const stats = d.stats || {};
  $("#stratInfo").innerHTML = `評估窗口：最近 <b>${d.window_days}</b> 個復盤日（累計 ${d.review_days} 日） ·
    每日收盤後自動重算：期望值轉負的策略停用（汰弱），績效好的策略加權（留強），直接影響隔日「今日選股」排序。
    <br><b>候選策略池</b>：新策略以權重 0 虛擬追蹤（觸發照記、不計分），樣本足夠且期望值實證轉正才自動納入計分；轉負會退回觀察區。`;
  const list = Object.entries(stats)
    .map(([id, s]) => ({ id, name: stratMeta[id]?.name || id, desc: stratMeta[id]?.desc || "", ...s }))
    .sort((a, b) => (b.weight || 0) - (a.weight || 0) || (b.win_rate || 0) - (a.win_rate || 0));

  chartWhenVisible("strategy", () => {
    if (stratChart) stratChart.destroy();
    stratChart = new Chart($("#stratChart"), {
      type: "bar",
      data: {
        labels: list.map((s) => s.name),
        datasets: [{ label: "勝率 %", data: list.map((s) => s.win_rate ?? 0),
          backgroundColor: list.map((s) => (s.enabled ? "#ffc85ccc" : "#5a64a0cc")) }],
      },
      options: {
        indexAxis: "y", responsive: true, maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          x: { max: 100, ticks: { color: "#a3a8d4" }, grid: { color: "#343d6e" } },
          y: { ticks: { color: "#b9bce0", font: { size: 11 } }, grid: { display: false } },
        },
      },
    });
  });

  $("#stratList").innerHTML = list.map((s) => `<div class="card s-card">
    <div class="s-head"><span class="s-name">${s.name}</span>
      ${s.candidate ? `<span class="badge cand" title="候選策略：虛擬追蹤，實證有效自動轉正">候選</span>` : ""}
      <span class="badge ${s.enabled ? "on" : "off"}">${s.enabled ? "啟用中" : s.candidate ? "觀察中" : "已停用"}</span>
      <span class="badge w">權重 ${s.weight}</span></div>
    <div class="s-desc">${s.desc}</div>
    <div class="bar"><i style="width:${Math.min(s.win_rate || 0, 100)}%"></i></div>
    <div class="s-meta">
      <span>勝率 <b>${s.win_rate == null ? "樣本不足" : s.win_rate + "%"}</b></span>
      <span>交易 ${s.trades} 筆</span>
      <span>單筆均損益 ${s.avg_net == null ? "–" : signTxt(s.avg_net) + fmt(s.avg_net) + " 元"}</span>
      <span>期望值 ${s.expectancy == null ? "–" : signTxt(s.expectancy) + s.expectancy + "%"}</span>
    </div>
  </div>`).join("");

  const log = d.log || [];
  $("#evolveLog").innerHTML = log.length
    ? [...log].reverse().slice(0, 30).map((l) => `<div class="log-item"><span class="d">${l.date}</span>${l.msg}</div>`).join("")
    : "尚無調整紀錄（樣本累積中，策略達 8 筆成交後開始評估）";
}


/* ---------- 波段（崩跌反彈波段模組） ---------- */
// 研究依據 docs/swing_research.md：持股 ≥1 週、+15% 的機會集中在「市場急跌後的反彈日」；
// 平時所有動能／突破型態皆無正期望，故模組平時待命、只在閘門開啟日產單。
let swingChart = null;
const pctTxt = (v, d = 2) => (v == null ? "–" : `${v > 0 ? "+" : ""}${Number(v).toFixed(d)}%`);
const SWING_REASON = {
  target: "✅ 停利", trail: "📈 鎖利後移停出場", stop: "🛑 停損", stop_lock: "🛑 跌停延後停損", time: "⏱ 時間出場",
  limitup: "⛔ 開盤漲停買不到", nobar: "⛔ 無交易", open: "📌 持有中", pending: "🕘 待隔日開盤進場",
};
const TIER_TIP = {
  T1: "T1＝深跌日進場：等權 5 日跌幅達門檻、當日沒有反彈確認（2012～2026 重放平均僅 +2.5%，2026-12-23 起停用）",
  T2: "T2＝反彈確認日進場：深跌後當日等權反彈 ≥ +3%（2012～2026 重放、只做深跌後漲停：平均 +13%、勝率 72%、9/9 次事件為正）",
};
const tierBadge = (t) => (t ? `<span class="badge ${t === "T2" ? "t2" : "t1"}" title="${TIER_TIP[t] || ""}">${t}</span>` : "");
function tierSplitHtml(bt) {
  // 依訊號日閘門層級拆分的已平倉績效（T1 深跌日 vs T2 反彈確認日）
  if (!bt) return "";
  return ["T1", "T2"].map((t) => {
    const st = bt[t];
    if (!st || !st.n_closed) return "";
    return `${tierBadge(t)} ${st.n_closed} 筆・勝率 ${st.win_rate}%・單筆均 <span class="${signCls(st.mean_ret_pct)}">${pctTxt(st.mean_ret_pct)}</span>・權益貢獻 <span class="${signCls(st.contrib_pct)}">${pctTxt(st.contrib_pct)}</span>`;
  }).filter(Boolean).join("<br>");
}
function swingSetupBadge(s) {
  const R = DB.swing.rules.setups || {};
  return (s.setups || [s.setup]).map((k) => `<span class="badge setup" title="${(R[k] || {}).desc || ""}">${(R[k] || {}).name || k}</span>`).join(" ");
}
function swingDecayText(ex) {
  // 地板遞減（2026-12-11 採納）：未鎖利者第 start 日之後地板每天降 pp 點、最低 target_min_pct
  return ex && ex.floor_decay_pp
    ? `<b>未鎖利者第 ${ex.floor_decay_start + 1} 日起地板每天降 ${ex.floor_decay_pp} 點</b>（最低 +${ex.target_min_pct ?? 8}%，碰到當天地板的處理同上）；` : "";
}
function swingExitText(ex, pct) {
  // 出場規則句子（卡片／持倉／說明共用）。鎖利移停模式（2026-11-05 採納）：目標價是「地板」不是賣點
  const p = pct ?? ex.target_pct;
  if (ex.lock_trail_pct) {
    const floorDesc = ex.target_mode === "retrace"
      ? `（地板＝回到起跌高點的 ${Math.round((ex.retrace_r ?? 0.5) * 100)}%，夾在 ${ex.target_min_pct ?? 8}～${ex.target_max_pct ?? 30}%，每檔不同）`
      : "（地板）";
    return `成交後停損 = 成交價 −${ex.stop_pct}%（跳空以開盤價出場、跌停鎖死順延次日開盤）；<b>第 ${ex.min_hold_days} 日起</b>觸及成交價 +${p}%${floorDesc}<b>不賣</b>，改追蹤收盤高點、回落 <b>${ex.lock_trail_pct}%</b> 出場（最差在地板賣；當天收盤守不住地板則直接在地板賣）；${swingDecayText(ex)}未觸及地板者第 ${ex.max_hold_days} 日收盤<b>市價出場</b>，鎖利後最多持有 ${ex.max_hold_locked ?? ex.max_hold_days} 日。`;
  }
  return `成交後停損 = 成交價 −${ex.stop_pct}%（跳空以開盤價出場、跌停鎖死順延次日開盤）；<b>第 ${ex.min_hold_days} 日起</b>觸及成交價 +${p}% 停利；第 ${ex.max_hold_days} 日收盤未出場則<b>市價出場</b>。`;
}
function swingSignalCard(s, rules, tier) {
  const ex = s.rules || rules.exit;
  const taken = s.taken;
  const badge = s.blocked ? `<span class="badge off">🚧 斷路器暫停</span>`
    : taken ? `<span class="badge taken">建議進場</span>` : `<span class="badge wait">候補（槽位已滿）</span>`;
  return `<div class="card${taken ? "" : " dim"}">
    <div class="head"><span class="rank">#${s.rank}</span><span class="code">${s.code}</span><span class="name">${s.name}</span>
      <span class="mkt">${s.market === "tpex" ? "上櫃" : "上市"}</span>${tierBadge(tier)}${badge}</div>
    <div class="px">收盤 <b>${fmt2(s.close)}</b> <span class="${signCls(s.chg_pct)}">${pctTxt(s.chg_pct)}</span></div>
    <div class="tags">${swingSetupBadge(s)}
      <span class="tag">離 60 日高 ${s.drawdown_pct == null ? "–" : "−" + Number(s.drawdown_pct).toFixed(1) + "%"}${s.hi_days < 60 ? `（僅 ${s.hi_days} 日資料）` : ""}</span>
      <span class="tag">5 日 ${pctTxt(s.drop5_pct, 1)}</span>
      <span class="tag">20 日均成交值 ${(s.val_ma / 1e8).toFixed(1)} 億</span>
      ${s.vol_ratio != null ? `<span class="tag" title="訊號日成交量／前 20 日均量——實證量比低者反彈較佳">量比 ${Number(s.vol_ratio).toFixed(1)}</span>` : ""}
      ${s.score != null ? `<span class="tag" title="綜合分（同日分位數加權）：離高點深度 ${s.score_parts?.drawdown ?? "–"}／低量比 ${s.score_parts?.low_vol_ratio ?? "–"}／成交值 ${s.score_parts?.val_ma ?? "–"}">綜合分 ${s.score}</span>` : ""}</div>
    <div class="price-grid g3">
      <div><div class="lb">開盤價上限（漲停）</div><div class="v ah">${fmt2(s.limit_up_next)}</div></div>
      <div><div class="lb">參考停損（−${ex.stop_pct}%）</div><div class="v sl">${fmt2(s.ref_stop)}</div></div>
      <div><div class="lb">${ex.lock_trail_pct ? "參考鎖利地板" : "參考停利"}（+${s.ref_target_pct ?? ex.target_pct}%）</div><div class="v tp">${fmt2(s.ref_target)}</div></div>
    </div>
    <div class="exit-rule">執行：隔日 09:00 <b>開盤市價買進</b>；開盤價 ≥ <b>${fmt2(s.limit_up_next)}</b>（漲停）即<b>放棄</b>。
      ${swingExitText(ex, s.ref_target_pct)}
      <span class="muted">參考價以今日收盤推算，實際以成交價為準。</span></div>
  </div>`;
}
function swingCandList(cands, tier, G) {
  // 候補（未進場）收合成精簡表：閘門日常有上百檔訊號，全展開成卡片會讓手機捲很久
  if (!cands.length) return "";
  const why = tier === "T1" && G.t1_max_new ? `T1 日新進場上限 ${G.t1_max_new} 檔` : "槽位已滿";
  const rows = cands.map((s) => `<tr><td class="lf" data-v="${s.rank}">${s.rank}</td>
    <td class="lf" data-v="${s.code}"><b>${s.code}</b> ${s.name}<div class="plan muted">${(s.setups || [s.setup]).map((k) => (DB.swing.rules.setups[k] || {}).name || k).join("＋")}</div></td>
    <td data-v="${s.close}">${fmt2(s.close)}</td><td data-v="${s.chg_pct ?? ""}" class="${signCls(s.chg_pct)}">${pctTxt(s.chg_pct)}</td>
    <td data-v="${s.drawdown_pct ?? ""}">${s.drawdown_pct == null ? "–" : "−" + Number(s.drawdown_pct).toFixed(1) + "%"}</td><td data-v="${s.drop5_pct ?? ""}">${pctTxt(s.drop5_pct, 1)}</td>
    <td data-v="${s.vol_ratio ?? ""}">${s.vol_ratio != null ? Number(s.vol_ratio).toFixed(1) : "–"}</td><td data-v="${s.score ?? ""}">${s.score ?? "–"}</td></tr>`).join("");
  return `<details class="cand-list"><summary>候補 ${cands.length} 檔（${why}，未進場；點開看精簡清單）</summary>
    <div class="tbl-wrap"><table class="trades sortable"><thead><tr><th class="lf" data-sort="num" data-first="asc">#</th><th class="lf" data-sort="text">股票／型態</th><th data-sort="num">收盤</th><th data-sort="num">漲跌</th><th data-sort="num">離 60 日高</th><th data-sort="num">5 日</th><th data-sort="num" data-first="asc">量比</th><th data-sort="num">綜合分</th></tr></thead>
    <tbody>${rows}</tbody></table></div></details>`;
}
function swingScoreCell(t) {
  // 綜合分：建議當時的分數；綜合分上線前（2026-10-20 前）的舊訊號以現行公式回算並標「≈」
  const sc = t.score ?? t.score_bf;
  if (sc == null) return { v: "", html: "–" };
  const rk = t.rank ? `<div class="plan muted">當時第 ${t.rank} 名</div>` : "";
  if (t.score != null) {
    const pt = t.score_parts ? `離高深度 ${t.score_parts.drawdown}／低量比 ${t.score_parts.low_vol_ratio}／成交值 ${t.score_parts.val_ma}（同日分位數）` : "";
    return { v: sc, html: `<b title="${pt}">${Number(sc).toFixed(1)}</b>${rk}` };
  }
  return { v: sc, html: `<span class="score-bf" title="此訊號產生時尚未使用綜合分（當時依離 60 日高深度排序）；≈ 為以現行公式回算的同日分位數，供分析對照">≈${Number(sc).toFixed(1)}</span>${rk}` };
}
function swingPlanCell(ref, act, tag) {
  // 建議時的參考價（依訊號日收盤）為主；依實際成交價計算的觸發價不同時列在下方
  const main = ref ?? act;
  if (main == null) return { v: "", html: "–" };
  const sub = act != null && ref != null && Math.abs(act - ref) > 1e-9 ? `<div class="plan muted">成交後 ${fmt2(act)}</div>` : "";
  return { v: main, html: `<b>${fmt2(main)}</b>${tag ? ` <span class="muted small">${tag}</span>` : ""}${sub}` };
}
function swingVsPlan(t) {
  // 最終結果與計畫的差異（出場價 vs 依成交價計算的停損／停利）
  if (t.status !== "closed") return "";
  const tg = t.floor ?? t.target, sp = t.stop0 ?? t.stop;
  if ((t.reason === "stop" || t.reason === "stop_lock") && sp) {
    const slip = (t.exit / sp - 1) * 100;
    return slip < -0.05 ? `低於停損價 ${Math.abs(slip).toFixed(1)}%${t.reason === "stop_lock" ? "（跌停鎖死順延）" : "（跳空開低）"}` : "停損價出場";
  }
  if (t.reason === "target" && t.floor_eff && t.fill) {
    const over = (t.exit / t.floor_eff - 1) * 100;
    return `地板已降至 +${((t.floor_eff / t.fill - 1) * 100).toFixed(1)}%${over > 0.05 ? `，開盤高於地板 +${over.toFixed(1)}%` : "，在地板賣出"}`;
  }
  if (t.reason === "target" && tg) {
    const over = (t.exit / tg - 1) * 100;
    return over > 0.05 ? `開盤高於停利價 +${over.toFixed(1)}%` : "停利價出場";
  }
  if (t.reason === "trail" && tg) return `鎖利後回落出場，高於地板 ${pctTxt((t.exit / tg - 1) * 100, 1)}`;
  if (t.reason === "time" && tg) return `到期收盤出場，距停利 ${pctTxt((t.exit / tg - 1) * 100, 1)}`;
  return "";
}
function swingTradesTable(rows) {
  // 每格帶 data-v（排序用的原始值）；表頭 data-sort＝num／date／text
  const tr = rows.map((t) => {
    const st = t.status;
    const exitV = st === "closed" ? t.exit : st === "open" ? t.last : "";
    const exitTxt = st === "closed" ? `${fmt2(t.exit)}<div class="plan muted">${t.exit_date}</div>`
      : st === "open" ? `${fmt2(t.last)}<div class="plan muted">${t.last_date} 現價</div>` : "–";
    const retV = st === "closed" || st === "open" ? t.ret_pct : "";
    const ret = retV !== "" ? `<span class="${signCls(t.ret_pct)}">${pctTxt(t.ret_pct)}</span>` : "–";
    const reasonKey = st === "closed" || st === "unfilled" ? t.reason : st;
    const reason = st === "closed" ? SWING_REASON[t.reason] || t.reason
      : st === "unfilled" ? (SWING_REASON[t.reason] || t.reason) + (t.open_next != null ? `<div class="plan muted">開 ${fmt2(t.open_next)} ≥ 漲停 ${fmt2(t.limit_up)}</div>` : "")
      : SWING_REASON[st];
    const sc = swingScoreCell(t);
    const rl = t.rules || DB.swing.rules.exit;
    const lockMode = !!rl.lock_trail_pct;
    const stopC = swingPlanCell(t.ref_stop, t.stop0 ?? (st === "closed" || st === "open" ? t.stop : null), `−${rl.stop_pct}%`);
    const tgtPct = t.ref_target_pct ?? rl.target_pct;
    const tgtC = swingPlanCell(t.ref_target, st === "closed" || st === "open" ? t.target : null,
      tgtPct != null ? `+${Number(tgtPct).toFixed(0)}%${lockMode ? " 地板" : ""}` : "");
    const vs = swingVsPlan(t);
    const ext = (st === "closed" || st === "open") && t.mfe_pct != null
      ? `<div class="plan muted">最高 ${pctTxt(t.mfe_pct, 1)}｜最低 ${pctTxt(t.mae_pct, 1)}</div>` : "";
    return `<tr class="${st === "unfilled" ? "dim" : ""}" data-tier="${t.tier || ""}">
      <td class="lf sticky-col" data-v="${t.code}"><b>${t.code}</b> ${t.name}${tierBadge(t.tier)}<div class="plan muted">${(t.setups || [t.setup]).map((k) => (DB.swing.rules.setups[k] || {}).name || k).join("＋")}</div></td>
      <td data-v="${t.signal_date}">${t.signal_date}</td>
      <td data-v="${sc.v}">${sc.html}</td>
      <td data-v="${t.fill ?? ""}">${t.fill != null ? fmt2(t.fill) : "–"}${t.fill_date && t.fill != null ? `<div class="plan muted">${t.fill_date}</div>` : ""}</td>
      <td data-v="${stopC.v}">${stopC.html}</td>
      <td data-v="${tgtC.v}">${tgtC.html}</td>
      <td data-v="${exitV ?? ""}">${exitTxt}</td>
      <td class="lf" data-v="${reasonKey || ""}">${reason}${vs ? `<div class="plan muted">${vs}</div>` : ""}</td>
      <td data-v="${t.days ?? ""}">${t.days != null ? t.days : "–"}</td>
      <td data-v="${retV ?? ""}">${ret}${ext}</td>
      <td data-v="${st === "closed" ? t.net : ""}" class="${st === "closed" ? signCls(t.net) : ""}">${st === "closed" ? signTxt(t.net) + fmt(t.net) : "–"}</td>
    </tr>`;
  }).join("");
  return `<div class="tbl-wrap"><table class="trades sortable">
    <thead><tr><th class="lf sticky-col" data-sort="text">股票／型態</th><th data-sort="date">訊號日</th><th data-sort="num" title="建議當時的綜合分（≈＝綜合分上線前的舊訊號，以現行公式回算）">綜合分</th><th data-sort="num">成交</th>
      <th data-sort="num" title="建議當時卡片上的參考停損（依訊號日收盤 −7%）；下方小字＝依實際成交價計算、實際觸發用的停損">建議停損</th>
      <th data-sort="num" title="建議當時卡片上的參考停利（舊規則 +15%、第 5 日起）或鎖利地板（新規則，依離高點空間 8～30%）；下方小字＝依實際成交價計算">建議停利／地板</th>
      <th data-sort="num">出場／現價</th><th class="lf" data-sort="text">結果</th><th data-sort="num">持有日</th><th data-sort="num">報酬</th><th data-sort="num">1 張淨損益</th></tr></thead>
    <tbody>${tr}</tbody></table></div>`;
}
function swingFreshHtml(sw) {
  // 持倉價位的時效：資料日（收盤）→ 適用的交易日；過了「適用日隔天 08:30」仍未前進＝更新延遲
  const D = sw.generated_on;
  if (!D) return "";
  const DAY = 86400e3, wk = "日一二三四五六";
  const tpNow = new Date(Date.now() + 8 * 3600e3);              // 以 UTC 欄位表示台北時間
  const atMidnight = (iso) => Date.UTC(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +iso.slice(8, 10));
  const nextWeekday = (t) => { let x = t + DAY; while ([0, 6].includes(new Date(x).getUTCDay())) x += DAY; return x; };
  const A = nextWeekday(atMidnight(D));                         // 適用日（下一個平日）
  const staleAt = nextWeekday(A) + 8.5 * 3600e3;                // 適用日隔天 08:30 前應已更新到適用日收盤
  const fmtD = (t) => { const d = new Date(t); return `${String(d.getUTCMonth() + 1).padStart(2, "0")}/${String(d.getUTCDate()).padStart(2, "0")}（${wk[d.getUTCDay()]}）`; };
  const up = sw.updated_at ? new Date(sw.updated_at) : null;
  const upTp = up ? new Date(up.getTime() + 8 * 3600e3) : null;
  const late = up && up.getTime() + 8 * 3600e3 > A + 8.5 * 3600e3;
  const upTxt = upTp ? `${String(upTp.getUTCMonth() + 1).padStart(2, "0")}/${String(upTp.getUTCDate()).padStart(2, "0")} ${String(upTp.getUTCHours()).padStart(2, "0")}:${String(upTp.getUTCMinutes()).padStart(2, "0")}` : "–";
  const stale = tpNow.getTime() >= staleAt;
  return `<div class="pos-fresh">價位依 <b>${D.slice(5).replace("-", "/")} 收盤</b>計算・適用 <b>${fmtD(A)}</b> 盤中・更新於 ${upTxt}${late ? ` <span class="down">（晚於開盤）</span>` : ""}</div>` +
    (stale ? `<div class="notice small stale-warn">⚠️ <b>資料可能尚未更新</b>：現在已過 ${fmtD(nextWeekday(A))} 08:30，價位仍是 ${D.slice(5).replace("-", "/")} 收盤版（若 ${fmtD(A).slice(0, 5)} 是交易日，代表每日更新被延遲）。
       未鎖利的單停損與地板不受影響（成交當天就固定）；只有「已鎖利」的單要自己用最新收盤更新移停水位＝max(地板, 鎖利後最高收盤 × 0.92)。</div>` : "");
}
function swingPositionsTable(P, EX) {
  // 持倉專用表：每檔的「停損／移停」與「鎖利地板」直接成欄，附距現價百分比與位置條（停損 → 地板）
  const setupTxt = (p) => (p.setups || [p.setup]).map((k) => (DB.swing.rules.setups[k] || {}).name || k).join("＋");
  const dist = (px, now) => (px != null && now ? (px / now - 1) * 100 : null);
  const clamp = (x) => Math.min(100, Math.max(0, x));
  const rows = P.map((p) => {
    const rl = p.rules || EX, lockMode = !!rl.lock_trail_pct, now = p.last;
    const goalPx = p.target_next ?? p.target;   // 未鎖利：下一交易日適用的地板（地板遞減規則下每天更新）
    const decayed = !p.locked && p.target_next != null && p.target != null && p.target_next < p.target - 1e-9;
    const stopD = dist(p.stop, now), tgtD = dist(goalPx, now);
    const sc = swingScoreCell(p);
    // 防守價：未鎖利＝停損；已鎖利＝移停水位（max(地板, 收盤高點 × (1 − 移停%))）
    const guard = p.locked
      ? `<b class="gold" title="鎖利後的移停水位＝max(地板, 收盤高點 × (1 − ${rl.lock_trail_pct}%))">🔒 ${fmt2(p.stop)}</b><div class="plan muted">移停・距 ${pctTxt(stopD, 1)}</div>`
      : `<b class="down" title="停損＝成交價 −${rl.stop_pct}%；跌破即出場（跳空以開盤價）">${fmt2(p.stop)}</b><div class="plan muted">距 ${pctTxt(stopD, 1)}</div>`;
    // 目標：新規則＝鎖利地板（觸及且收盤守住即鎖利）；舊規則＝固定停利
    const goalPct = decayed ? p.target_next_pct : p.target_pct;
    const goalLb = lockMode ? `鎖利地板${goalPct ? ` +${Number(goalPct).toFixed(0)}%` : ""}${decayed ? `（原 +${Number(p.target_pct).toFixed(0)}%，每天降 ${rl.floor_decay_pp} 點）` : ""}`
      : `停利 +${rl.target_pct}%${rl.min_hold_days > 1 ? `（第 ${rl.min_hold_days} 日起）` : ""}`;
    const goal = p.locked
      ? `<b class="up" title="已鎖利：最差在地板價賣出">✅ ${fmt2(p.floor ?? p.target)}</b><div class="plan muted">已鎖利</div>`
      : `<b class="up" title="${goalLb}（相對成交價）">${decayed ? "⬇ " : ""}${fmt2(goalPx)}</b><div class="plan muted">差 ${pctTxt(tgtD, 1)}<span class="hide-sm">（${goalLb}）</span></div>`;
    // 位置條：未鎖利＝停損 → 地板（│成交價、●現價）；已鎖利＝地板 → 收盤高點
    const lo = p.locked ? (p.floor ?? p.target) : p.stop;
    const hi = p.locked ? Math.max(p.peak ?? now, now) : goalPx;
    const posPct = hi > lo ? clamp((now - lo) / (hi - lo) * 100) : 50;
    const fillPct = !p.locked && hi > lo ? clamp((p.fill - lo) / (hi - lo) * 100) : null;
    const barTip = p.locked
      ? `地板 ${fmt2(lo)} ←→ 收盤高點 ${fmt2(hi)}；現價 ${fmt2(now)}`
      : `停損 ${fmt2(lo)} ←→ ${lockMode ? "鎖利地板" : "停利"} ${fmt2(hi)}；成交 ${fmt2(p.fill)}、現價 ${fmt2(now)}`;
    const bar = `<div class="pbar${p.locked ? " locked" : ""}" title="${barTip}">${fillPct != null ? `<i class="fp" style="left:${fillPct}%"></i>` : ""}<i class="np" style="left:${posPct}%"></i></div>`;
    const status = p.lock ? `<span class="down">⚠️ 跌停鎖死・次日開盤出場</span>`
      : p.locked ? `🔒 已鎖利・高點 ${fmt2(p.peak)}`
      : lockMode ? "未鎖利"
      : (p.days < rl.min_hold_days ? `第 ${rl.min_hold_days} 日起可停利` : "可停利");
    return `<tr data-tier="${p.tier || ""}">
      <td class="lf sticky-col" data-v="${p.code}"><b>${p.code}</b> ${p.name}${tierBadge(p.tier)}<div class="plan muted hide-sm">${setupTxt(p)}</div></td>
      <td data-v="${p.ret_pct ?? ""}"><b class="${signCls(p.ret_pct)}">${pctTxt(p.ret_pct)}</b><div class="plan muted">現價 ${fmt2(now)}</div></td>
      <td data-v="${stopD ?? ""}">${guard}</td>
      <td data-v="${p.locked ? -1 : (tgtD ?? "")}">${goal}</td>
      <td data-v="${posPct.toFixed(1)}">${bar}<div class="plan muted">${status}</div></td>
      <td data-v="${p.fill}">${fmt2(p.fill)}<div class="plan muted">${p.fill_date}</div></td>
      <td data-v="${p.remaining_days ?? ""}">${p.days} 日<div class="plan muted">剩 ${p.remaining_days} 日</div></td>
      <td data-v="${sc.v}">${sc.html}</td>
      <td data-v="${p.signal_date}">${p.signal_date}</td>
    </tr>`;
  }).join("");
  // 頂部重點：平均未實現、最接近停損、最接近地板、鎖利檔數
  const withD = P.map((p) => ({ p, sd: dist(p.stop, p.last), td: p.locked ? null : dist(p.target_next ?? p.target, p.last) }));
  const nearStop = withD.filter((x) => x.sd != null).sort((a, b) => b.sd - a.sd)[0];
  const nearGoal = withD.filter((x) => x.td != null).sort((a, b) => a.td - b.td)[0];
  const avg = P.reduce((a, p) => a + (p.ret_pct || 0), 0) / P.length;
  const sum = `<div class="pos-sum">
    <span>平均未實現 <b class="${signCls(avg)}">${pctTxt(avg)}</b></span>
    ${nearStop ? `<span>最接近停損：<b>${nearStop.p.code} ${nearStop.p.name}</b> 距 <b class="down">${pctTxt(nearStop.sd, 1)}</b></span>` : ""}
    ${nearGoal ? `<span>最接近地板：<b>${nearGoal.p.code} ${nearGoal.p.name}</b> 差 <b class="up">${pctTxt(nearGoal.td, 1)}</b></span>` : ""}
    <span>已鎖利 <b>${P.filter((p) => p.locked).length}</b>／${P.length}</span>
    ${P.some((p) => p.lock) ? `<span class="down">⚠️ 有部位跌停鎖死，次日開盤出場</span>` : ""}</div>`;
  const ruleTxt = EX.lock_trail_pct
    ? `<b>停損</b>：跌破即出場（跳空以開盤價）。<b>鎖利地板</b>：第 ${EX.min_hold_days} 日起盤中觸及且收盤守住即鎖利，之後追蹤收盤高點、回落 ${EX.lock_trail_pct}% 出場（最差在地板賣）；觸及但收盤守不住則當天在地板賣。${EX.floor_decay_pp ? `未鎖利者第 ${EX.floor_decay_start + 1} 日起地板每天降 ${EX.floor_decay_pp} 點（最低 +${EX.target_min_pct ?? 8}%）。` : ""}未鎖利最多持有 ${EX.max_hold_days} 日、鎖利後 ${EX.max_hold_locked ?? EX.max_hold_days} 日。`
    : `<b>停損</b>：跌破即出場。<b>停利</b>：第 ${EX.min_hold_days} 日起觸及即賣；最多持有 ${EX.max_hold_days} 日。`;
  return sum + `<div class="tbl-wrap"><table class="trades sortable pos-table">
    <thead><tr><th class="lf sticky-col" data-sort="text">股票</th><th data-sort="num">報酬<span class="hide-sm">／現價</span></th>
      <th data-sort="num" title="現價距停損（或鎖利後的移停水位）的百分比；點擊排序＝最接近停損的在前">停損<span class="hide-sm">／移停</span></th>
      <th data-sort="num" data-first="asc" title="現價距鎖利地板的百分比；點擊排序＝最接近地板的在前"><span class="hide-sm">鎖利</span>地板</th>
      <th data-sort="num" title="左端＝停損、右端＝鎖利地板；│＝成交價、●＝現價（鎖利後改為 地板 → 收盤高點）">位置／狀態</th>
      <th data-sort="num">成交</th><th data-sort="num" data-first="asc">持有／剩餘</th><th data-sort="num">綜合分</th><th data-sort="date">訊號日</th></tr></thead>
    <tbody>${rows}</tbody></table></div>
    <div class="notice small pos-rule">${ruleTxt}<br><b>每天會變的</b>：已鎖利單的移停水位（隨收盤高點上移）、鎖利狀態與剩餘天數${EX.floor_decay_pp ? `；未鎖利單的地板第 ${EX.floor_decay_start + 1} 日起每天降 ${EX.floor_decay_pp} 點（標 ⬇，2026-12-11 起的新訊號適用）` : ""}。未鎖利單的停損（成交價 −${EX.stop_pct}%）在成交當天就固定。<br><span class="muted">位置條：左端＝停損、右端＝鎖利地板，<span class="gold">│</span>＝成交價、●＝現價；鎖利後改為「地板 → 收盤高點」。表頭可點擊排序。</span></div>`;
}
function swingStatCards(st, extra = "") {
  if (!st || !st.n_closed) return `<div class="stat"><div class="lb">已平倉</div><div class="v">0 筆</div></div>${extra}`;
  return `<div class="stat"><div class="lb">已平倉</div><div class="v">${st.n_closed} 筆</div></div>
    <div class="stat"><div class="lb">勝率 / 達標率</div><div class="v">${st.win_rate}% / ${st.hit_rate}%</div></div>
    <div class="stat"><div class="lb">單筆平均</div><div class="v ${signCls(st.mean_ret_pct)}">${pctTxt(st.mean_ret_pct)}</div></div>
    <div class="stat"><div class="lb">權益貢獻（每檔 ${DB.swing.rules.position_pct}%）</div><div class="v ${signCls(st.contrib_pct)}">${pctTxt(st.contrib_pct)}</div></div>${extra}`;
}
function swingIdleHtml(I) {
  // 閒置資金停泊（2026-12-15 採納）：閘門沒開時，反彈單以外的資金放 0050；0050 收盤跌破半年線改現金、站回再買
  if (!I) return "";
  const head = `<h3 class="swing-h3">0050／現金停泊（波段資金的 ${I.share_pct ?? 100}%）</h3>`;
  if (I.state !== "park" && I.state !== "cash") return head + `<div class="notice small">${I.etf} 資料未滿 ${I.ma_days} 日，暫時無法判斷半年線，閒置資金先放現金。</div>`;
  const park = I.state === "park", R = I.record || {};
  const d5 = (s) => (s ? s.slice(5).replace("-", "/") : "–");
  const since = I.changed ? `今天收盤${park ? "站上" : "跌破"}半年線`
    : I.since === R.from ? `${d5(I.since)} 起（可計算起點）` : `${d5(I.since)} 收盤${park ? "站上" : "跌破"}後至今`;
  const pct2 = (v) => `${Number(v).toFixed(2)}%`;
  const stats = `<div class="stat-row">
    <div class="stat${park ? " gauge-open" : ""}"><div class="lb">現在放哪裡（${d5(I.date)} 收盤判斷）</div><div class="v">${park ? `停泊 ${I.etf}` : "放現金"}</div><div class="note">${since}</div></div>
    <div class="stat"><div class="lb">${I.etf} 收盤／半年線</div><div class="v">${fmt2(I.close)} <span class="px-sub">／ ${fmt2(I.ma)}</span></div><div class="note">半年線＝${I.ma_days} 日均線（未還原收盤，同一般看盤軟體）</div></div>
    <div class="stat"><div class="lb">距半年線</div><div class="v ${signCls(I.dist_pct)}">${pctTxt(I.dist_pct)}</div><div class="note">${park ? "收盤跌破就改放現金" : "收盤站上就買回 " + I.etf}</div></div>
    <div class="stat"><div class="lb">停泊期間 ${I.etf} 報酬（${I.adopted ? d5(I.adopted) + " 前為回算" : "回算"}）</div><div class="v ${signCls(R.park_ret_pct)}">${pctTxt(R.park_ret_pct, 1)}</div><div class="note">${R.bh_from ? `同期一直抱 ${I.etf}：<span class="${signCls(R.bh_ret_pct)}">${pctTxt(R.bh_ret_pct, 1)}</span><br>` : ""}${d5(R.bh_from || R.from)} 起・切換 ${R.n_switches} 次</div></div>
  </div>`;
    const acts = `<div class="notice"><b>下一交易日開盤要做</b>：
    <ul class="idle-acts">${(I.actions || []).map((a) => `<li>${a.text}</li>`).join("")}</ul>
    <span class="small muted">反彈單每筆用總資金 ${I.position_pct}%（總資金＝現金＋停泊的 ${I.etf}＋持倉市值）。切換成本：買進手續費 ${pct2(I.fee_pct)}、賣出手續費 ${pct2(I.fee_pct)}＋ETF 證交稅 ${pct2(I.tax_pct)}。</span></div>`;
  const perRows = (I.periods || []).map((p) => `<tr>
      <td class="lf" data-v="${p.buy_date}">${p.buy_date}${p.since_data_start ? `<div class="plan muted">可計算起點已在半年線上</div>` : `<div class="plan muted">${p.start} 收盤站上</div>`}</td>
      <td data-v="${p.buy}">${fmt2(p.buy)}</td>
      <td data-v="${p.sell_date || "9999"}">${p.done ? `${p.sell_date}<div class="plan muted">${p.end} 收盤跌破</div>` : p.end ? `下一交易日開盤賣出<div class="plan muted">${p.end} 收盤跌破</div>` : "停泊中"}</td>
      <td data-v="${p.sell}">${fmt2(p.sell)}${p.done ? "" : `<div class="plan muted">最新收盤</div>`}</td>
      <td data-v="${p.days}">${p.days} 日</td>
      <td data-v="${p.net_pct}"><b class="${signCls(p.net_pct)}">${pctTxt(p.net_pct)}</b></td></tr>`).join("");
  const swRows = (I.switches || []).map((s) => `<tr>
      <td class="lf" data-v="${s.date}">${s.date}${s.live ? "" : ` <span class="muted">回算</span>`}</td>
      <td>${s.to === "park" ? "站上 → 隔天買 " + I.etf : "跌破 → 隔天賣出改現金"}</td>
      <td data-v="${s.close}">${fmt2(s.close)}</td><td data-v="${s.ma}">${fmt2(s.ma)}</td>
      <td data-v="${s.dist_pct}" class="${signCls(s.dist_pct)}">${pctTxt(s.dist_pct)}</td></tr>`).join("");
  const log = `<details class="day-block">
    <summary><span class="d">停泊紀錄</span><span class="s">${R.from} 起可計算・停泊 ${R.park_days} 日・切換 ${R.n_switches} 次</span>
      <span class="pnl ${signCls(R.park_ret_pct)}">${pctTxt(R.park_ret_pct, 1)}</span></summary>
    <div class="notice small" style="margin:0 10px 10px">以官方日K計算（${I.adopted || "採納"} 以前為回算）：買賣價＝判斷日隔天開盤，含手續費與證交稅、<b>不含配息</b>。快照從 2026-02-23 開始，滿 ${I.ma_days} 日才有半年線。</div>
    <div class="tbl-wrap"><table class="trades sortable"><thead><tr><th class="lf" data-sort="date">買進日</th><th data-sort="num">買價</th><th data-sort="date">賣出日</th><th data-sort="num">賣價</th><th data-sort="num">持有</th><th data-sort="num">淨報酬</th></tr></thead>
      <tbody>${perRows || `<tr><td class="lf" colspan="6">尚無停泊紀錄</td></tr>`}</tbody></table></div>
    <div class="tbl-wrap"><table class="trades sortable"><thead><tr><th class="lf" data-sort="date">判斷日（收盤）</th><th data-sort="text">切換</th><th data-sort="num">${I.etf} 收盤</th><th data-sort="num">半年線</th><th data-sort="num">距離</th></tr></thead>
      <tbody>${swRows || `<tr><td class="lf" colspan="5">可計算以來沒有切換</td></tr>`}</tbody></table></div>
  </details>`;
  return head + stats + acts + log;
}
function swingHeroHtml(sw, takenN) {
  // 第一眼：三塊資金下一個開盤各要不要動
  const v = DB.revenue, I = sw.idle, g = sw.gauge, nP = (sw.positions || []).length;
  const reb = v?.actions?.kind === "rebalance", open = sw.today.state === "open" && takenN > 0, sw2 = !!I?.changed;
  const lock = (sw.positions || []).some((p) => p.lock), todo = [reb, sw2, open || lock].filter(Boolean).length;
  const tile = (go, on, lb, t, note) => `<button type="button" class="sleeve${on ? " todo" : ""}" data-go="${go}"><span class="lb">${lb}</span><b>${t}</b><span class="note">${note}</span></button>`;
  return `<header class="hero mini h-swing"><div class="hero-in"><p class="eyebrow">依 ${md(g.date)} 收盤資料，下一個開盤要做的事</p>
    <h2>${todo ? `波段有 ${todo} 件事要做` : "波段續抱，不用動作"}</h2>
    <div class="sleeves">${v?.targets?.length ? tile("swingRevenue", reb, `營收組合，資金 ${v.share_pct}%`, reb ? `賣 ${v.actions.sell.length} 檔、買 ${v.actions.buy.length} 檔` : "續抱", `下次換股約 ${md(v.next_rebalance)}`) : ""}
      ${I && (I.state === "park" || I.state === "cash") ? tile("swingIdle", sw2, `停泊，資金 ${I.share_pct ?? 100}%`, sw2 ? (I.state === "park" ? `買進 ${I.etf}` : `賣出 ${I.etf}`) : I.state === "park" ? `續抱 ${I.etf}` : "放現金", `${I.etf} 距半年線 ${pctTxt(I.dist_pct)}`) : ""}
      ${tile("swingGateSec", open || lock, "崩跌反彈單", open ? `買進 ${takenN} 檔` : lock ? "有部位要出場" : nP ? `持有 ${nP} 檔` : g.state === "warn" ? "接近開啟" : "待命", open ? "開盤市價買進" : "平均一年約一次")}</div></div></header>`;
}
function renderSwing() {
  const sw = DB.swing;
  const gauge = $("#swingGauge"), todayBox = $("#swingToday"), posBox = $("#swingPositions");
  const sumBox = $("#swingSummary"), evBox = $("#swingEvents"), explain = $("#swingExplain");
  if (!sw) {
    gauge.innerHTML = "";
    todayBox.innerHTML = `<div class="empty">尚無波段資料（下一次每日更新後產生）</div>`;
    return;
  }
  const g = sw.gauge, R = sw.rules, G = R.gate, EX = R.exit;
  const meta = { open: ["", "閘門開啟", "open"], warn: ["", "預警", "warn"], idle: ["", "待命", "idle"], na: ["", "資料不足", "idle"] };
  const [ico, txt, cls] = meta[g.state] || meta.na;
  gauge.innerHTML = `
    <div class="stat"><div class="lb">等權 5 日報酬</div><div class="v ${signCls(g.mkt5)}">${pctTxt(g.mkt5)}</div></div>
    <div class="stat"><div class="lb">當日等權</div><div class="v ${signCls(g.ew)}">${pctTxt(g.ew)}</div></div>
    <div class="stat"><div class="lb">漲跌家數寬度 5MA</div><div class="v">${g.breadth5 == null ? "–" : Number(g.breadth5).toFixed(2)}</div></div>
    <div class="stat gauge-${cls}"><div class="lb">閘門（${g.date}）</div><div class="v">${ico} ${txt}${g.tier ? ` <span class="badge tier">${g.tier}</span>` : ""}</div></div>`;

  // 壓力計走勢圖：等權 5 日報酬 vs 閘門門檻
  chartWhenVisible("swing", () => {
    const ctx = $("#swingChart");
    if (swingChart) swingChart.destroy();
    const H = sw.history.filter((h) => h.mkt5 != null);
    swingChart = new Chart(ctx, {
      type: "line",
      data: {
        labels: H.map((h) => h.date.slice(5)),
        datasets: [
          { label: "等權 5 日報酬 %", data: H.map((h) => h.mkt5), borderColor: "#8fbeff", backgroundColor: "rgba(125,180,255,.15)", fill: true, tension: .25, pointRadius: H.map((h) => (h.state === "open" ? 4 : 0)), pointBackgroundColor: "#5bd9a6" },
          { label: G.t1_enabled === false ? `T2 門檻 ${G.mkt5_le_rebound}%（且當日 ≥ +${G.rebound_day_ge}%）` : `T1 門檻 ${G.mkt5_le}%`, data: H.map(() => (G.t1_enabled === false ? G.mkt5_le_rebound : G.mkt5_le)), borderColor: "rgba(255,122,122,.8)", borderDash: [6, 4], pointRadius: 0, borderWidth: 1 },
          { label: `預警 ${G.warn_mkt5_le}%`, data: H.map(() => G.warn_mkt5_le), borderColor: "rgba(255,200,92,.8)", borderDash: [4, 4], pointRadius: 0, borderWidth: 1 },
        ],
      },
      options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { labels: { color: "#b9bce0", boxWidth: 10 } } },
        scales: { x: { ticks: { color: "#b9bce0", maxTicksLimit: 8 }, grid: { color: "#343d6e" } }, y: { ticks: { color: "#b9bce0" }, grid: { color: "#343d6e" } } } },
    });
  });

  // 今日建議單
  const T = sw.today;
  const takenN = T.signals.filter((s) => s.taken).length;
  const t1Note = G.t1_enabled === false ? "（T1 已關閉，只在反彈確認日出單）"
    : (G.t1_setups?.length || G.t1_max_new) ? `（T1 日限制：${G.t1_setups?.length ? `只出 ${G.t1_setups.join("/")}` : ""}${G.t1_setups?.length && G.t1_max_new ? "、" : ""}${G.t1_max_new ? `新進場最多 ${G.t1_max_new} 檔` : ""}——3 年 A/B：T1 日單勝率 43%、T2 日 94%，容量要留給反彈確認日）` : "";
  const gateRule = G.t1_enabled === false
    ? `閘門規則：等權 5 日報酬 ≤ ${G.mkt5_le_rebound}% 且當日 ≥ +${G.rebound_day_ge}%（反彈確認日）${G.t2_setups?.length ? `，只買「${G.t2_setups.map((k) => (R.setups[k] || {}).name || k).join("／")}」` : ""}。`
    : `閘門規則：等權 5 日報酬 ≤ ${G.mkt5_le}%（T1 深跌），或 ≤ ${G.mkt5_le_rebound}% 且當日 ≥ +${G.rebound_day_ge}%（T2 反彈確認）${t1Note}。`;
  if (T.state === "open") {
    todayBox.innerHTML = `<div class="notice"><b>${T.date} 閘門開啟（${T.tier === "T2" ? "T2 反彈確認日" : "T1 深跌"}）</b>：以下為<b>隔日開盤市價買進</b>的波段建議單，
      共 ${T.signals.length} 檔，依<b>綜合分</b>（離 60 日高深度／低量比／成交值，同日分位數加權）排序，取前 ${takenN} 檔（槽位上限 ${g.cap_today}${T.tier === "T2" && g.cap_today > g.max_positions ? `，反彈確認日由 ${g.max_positions} 擴大` : ""}${T.tier === "T1" && T.t1_cap ? `；T1 日新進場上限 ${T.t1_cap} 檔` : ""}，已用 ${g.open_positions}），其餘候補。
      ${T.breaker ? `<br>🚧 斷路器：本事件最近兩批進場多數停損${R.breaker.block_entries ? "，已暫停 T1 新單" : "（僅提醒，未阻擋）"}。` : ""}
      <br><span class="small">${gateRule}</span></div>
      <div class="cards">${T.signals.filter((s) => s.taken || s.blocked).map((s) => swingSignalCard(s, R, T.tier)).join("")}</div>
      ${swingCandList(T.signals.filter((s) => !s.taken && !s.blocked), T.tier, G)}`;
  } else {
    const warn = T.state === "warn" ? `<b>預警</b>：等權 5 日已跌 ${pctTxt(g.mkt5)}，接近閘門。` : "";
    const idleTxt = sw.idle && (sw.idle.state === "park" || sw.idle.state === "cash")
      ? `<br>停泊部分：<b>${sw.idle.state === "park" ? `停泊 ${sw.idle.etf}` : "放現金"}</b>（${sw.idle.etf} ${sw.idle.state === "park" ? "在" : "跌破"}半年線${sw.idle.changed ? "，今天剛切換" : ""}；見下方）` : "";
    todayBox.innerHTML = `<div class="notice">${warn || "<b>待命</b>：閘門未開啟，今日沒有波段建議單。"}
      反彈單只在市場急跌後的反彈日出（平均一年約一次）。平時資金一半放月營收動能組合、一半停泊 0050 或現金。${idleTxt}<br><span class="small">${gateRule}</span></div>`;
  }
  $("#swingHero").innerHTML = swingHeroHtml(sw, takenN);
  document.querySelectorAll("#swingHero .sleeve").forEach((b) => b.addEventListener("click", () => document.getElementById(b.dataset.go).scrollIntoView({ behavior: "smooth", block: "start" })));
  $("#swingRevenue").innerHTML = swingRevenueHtml(DB.revenue);
  $("#swingIdle").innerHTML = swingIdleHtml(sw.idle);

  // 持倉
  const P = sw.positions || [];
  $("#navTodayCnt").textContent = T.state === "open" ? String(takenN) : "";
  $("#navPosCnt").textContent = P.length ? String(P.length) : "";
  posBox.innerHTML = `<h3 class="swing-h3">模擬持倉（${P.length}/${g.max_positions}）</h3>${swingFreshHtml(sw)}` +
    (P.length ? swingPositionsTable(P, EX) : `<div class="notice small">目前無持倉。</div>`);

  // 總覽與事件
  const S = sw.summary || {};
  sumBox.innerHTML = swingStatCards(S, `<div class="stat"><div class="lb">事件 / 閘門日</div><div class="v">${S.n_events || 0} / ${S.n_gate_days || 0}</div></div>
    <div class="stat"><div class="lb">資金需求（現行規則）</div><div class="v">${Math.max(R.max_positions, R.t2_max_positions || 0) * R.position_pct}%</div>
      <div class="note">最多 ${Math.max(R.max_positions, R.t2_max_positions || 0)} 檔 × 每檔 ${R.position_pct}%${S.peak_open ? `<br>歷史最高同時 ${S.peak_open} 檔${S.peak_open_date ? `（${S.peak_open_date}${S.peak_open_cap ? `，當時上限 ${S.peak_open_cap} 檔` : ""}）` : ""}` : ""}${sw.idle?.enabled ? `<br>其餘資金依半年線停泊 ${sw.idle.etf} 或放現金` : ""}</div></div>`);
  const split = tierSplitHtml(S.by_tier);
  $("#swingTierSplit").hidden = !split;
  $("#swingTierSplit").innerHTML = split ? `<b>依進場日層級</b>（T1＝深跌日、T2＝反彈確認日；滑過徽章看說明）<br>${split}
    <div class="muted" style="margin-top:4px">表格表頭可點擊排序（再點一次反向）。綜合分為建議當時的分數；標「≈」者為 2026-10-20 綜合分上線前的訊號（當時依離 60 日高深度排序），以現行公式回算供對照。</div>` : "";
  const EV = sw.events || [];
  evBox.innerHTML = EV.length ? EV.map((e, i) => {
    const st = e.stats || {};
    const line = st.n_closed ? `勝率 ${st.win_rate}%・達標 ${st.hit_rate}%・單筆均 <span class="${signCls(st.mean_ret_pct)}">${pctTxt(st.mean_ret_pct)}</span>・權益貢獻 <span class="${signCls(st.contrib_pct)}">${pctTxt(st.contrib_pct)}</span>` : "尚未平倉";
    const dayRows = e.days.map((d) => `<tr><td class="lf" data-v="${d.date}">${d.date}</td><td data-v="${d.tier || ""}">${tierBadge(d.tier) || "–"}</td><td data-v="${d.mkt5 ?? ""}" class="${signCls(d.mkt5)}">${pctTxt(d.mkt5)}</td><td data-v="${d.ew ?? ""}" class="${signCls(d.ew)}">${pctTxt(d.ew)}</td><td data-v="${d.n_signals}">${d.n_signals}</td><td data-v="${d.n_taken}">${d.n_taken}${d.cap != null ? `<div class="plan muted">上限 ${d.cap}・既有 ${d.open_before ?? 0}</div>` : ""}</td><td class="lf">${d.breaker ? "🚧" : ""}</td></tr>`).join("");
    return `<details class="day-block"${i === 0 ? " open" : ""}>
      <summary><span class="d">事件 #${e.id} ${e.start}${e.end !== e.start ? ` ～ ${e.end}` : ""}</span>
        <span class="s">閘門 ${e.days.length} 日・訊號 ${e.n_signals}・進場 ${e.n_taken}（買不到 ${e.n_unfilled}）</span>
        <span class="pnl ${signCls(st.contrib_pct)}">${st.n_closed ? pctTxt(st.contrib_pct) : ""}</span></summary>
      <div class="notice small" style="margin:0 10px 10px">${line}${st.n_closed ? `・持有 ≥5 日 ${st.hold5_rate}%・1 張合計 <span class="${signCls(st.net_ntd)}">${signTxt(st.net_ntd)}${fmt(st.net_ntd)}</span>` : ""}${tierSplitHtml(st.by_tier) ? `<br>${tierSplitHtml(st.by_tier)}` : ""}</div>
      <div class="tbl-wrap"><table class="trades sortable"><thead><tr><th class="lf" data-sort="date">閘門日</th><th data-sort="text">層級</th><th data-sort="num">等權 5 日</th><th data-sort="num">當日</th><th data-sort="num">訊號</th><th data-sort="num">取用</th><th class="lf"></th></tr></thead><tbody>${dayRows}</tbody></table></div>
      ${swingTradesTable(e.trades)}
    </details>`;
  }).join("") : `<div class="empty">尚無事件（資料期間內市場未出現急跌）。</div>`;

  explain.innerHTML = `
    <div class="s-item"><b>波段資金怎麼分</b><p>平時：一半放<b>月營收動能組合</b>（每月換股）、一半停泊 0050（跌破半年線改現金）。崩跌後出現反彈確認日時，每筆反彈單撥出總資金 ${R.position_pct}%（先用停泊那一半，不夠再賣營收組合名次最後的）。
      2013～2026 重放（11 種換股日取中位數、含成本）：年化 +33%、最大回撤 −31%、夏普 1.55；改版前（只有反彈單＋0050 半年線）是 +24%、−22%、1.31。</p></div>
    <div class="s-item"><b>反彈單的閘門</b><p>流動股（20 日均成交值 ≥5,000 萬、股價 10～1,000）等權日報酬近 5 日累計 ≤ ${G.mkt5_le_rebound}%，且當日 ≥ +${G.rebound_day_ge}%（反彈確認日）。
      2012～2026 年有 9 次這樣的事件（2015-08、2020-03、2021-05、2022-06、2022-10、2024-08、2025-04、2026-07、2026-11），只買「深跌後漲停」每次事件合計都賺、單筆均 +13%、勝率 72%。
      ${G.t1_enabled === false ? `<b>深跌日（T1）進場自 ${G.t1_off_adopted || "2026-12-23"} 起停用</b>：2012～2026 重放 40 筆平均只有 +2.5%，還佔走反彈日的名額；停用後每筆平均從 +9.5% 升到 +13.1%。` : `T1 日${G.t1_setups?.length ? `只出 ${G.t1_setups.join("/")}` : "不限型態"}${G.t1_max_new ? `、新進場最多 ${G.t1_max_new} 檔` : ""}。`}
      （<a href="https://github.com/kenhuangads/stock-pick/blob/main/docs/structure_research_2026-12-22.md" target="_blank" rel="noopener">研究</a>）</p></div>
    <div class="s-item"><b>型態與排序</b><p>${Object.values(R.setups).map((s) => `${s.name}：${s.desc}`).join("；")}。同股同日兩者皆符合以前者計。<b>排序＝綜合分</b>：同日分位數加權「離 60 日高深度（被殺最深的先反彈，ρ +0.38）／量比低（量能失控的反彈日反而弱，ρ −0.17）／20 日均成交值大（閘門內 ρ +0.25）」；
      法人買賣超經檢驗無排序力（ρ ≈ 0）、20 日報酬與深度重疊、融資增減偏噪音，皆不採用。日內排序力本就有限（ρ 0.1～0.2）——閘門對不對遠比挑哪幾檔重要。
      排除處置股、ETF、持倉中或 ${R.dedup_days} 日內剛交易過的股票。</p></div>
    <div class="s-item"><b>進出場與模擬</b><p>隔日開盤市價進場，開盤即漲停視為買不到；${swingExitText(EX)}${EX.lock_trail_pct ? ` <span class="muted">2026-11-05 採納：原「第 5 日起 +15% 停利」的第 5 日限制來自需求而非實證；改成地板後移停在 3 年引擎重放 4 事件中 3 事件改善、官方與實際 64 筆反事實皆優（<a href="https://github.com/kenhuangads/stock-pick/blob/main/docs/swing_exit_research_2026-11-05.md" target="_blank" rel="noopener">研究</a>）。</span>` : ""}${EX.floor_decay_pp ? ` <span class="muted">2026-12-11 採納地板遞減：漲 20% 以上卻差幾點沒碰到地板、到第 10 日又吐回的單（如 7711、3450）改在降低後的地板賣出或鎖利；3 年 3/3 事件、2026 官方 2/2 事件、實際 87 筆反事實皆改善，停損寬度／持有天數／跳空濾網等其他改法跨事件不一致不採用（<a href="https://github.com/kenhuangads/stock-pick/blob/main/docs/swing_exit_research_2026-11-05.md#地板遞減" target="_blank" rel="noopener">研究</a>）。</span>` : ""}
      日K悲觀順序（同日先停損）。成本：手續費 ×2 ＋ 證交稅 0.3%（非當沖）。最多 ${R.max_positions} 檔、每檔權益 ${R.position_pct}%（${R.max_positions} 檔滿倉＝${R.max_positions * R.position_pct}%，可於 \`swing.position_pct\` 調整）${R.t2_max_positions > R.max_positions ? `；反彈確認日（T2）槽位可擴大到 ${R.t2_max_positions} 檔，需預留這部分資金` : ""}。</p></div>
    ${sw.idle?.enabled ? `<div class="s-item"><b>0050 停泊（${sw.idle.adopted || ""} 起；2026-12-23 起占一半）</b><p>規則：停泊部分放 ${sw.idle.etf}；${sw.idle.etf} 收盤跌破半年線（${sw.idle.ma_days} 日均線）就下一交易日開盤賣出改放現金，站回再買；閘門開時每筆反彈單從 ${sw.idle.etf} 撥出總資金 ${sw.idle.position_pct}%，出場後若仍在半年線上就買回。
      研究（逐日模擬、訊號隔天才換）：3 年 +338%（只放現金 +75%、0050 一直抱 +241%）、2026-05～12 官方 +31.6%（只放現金 +29.2%、0050 一直抱 −10%），最大回撤 −21%～−22%（只放現金 −5%～−20%）。
      <b>多出來的報酬來自承擔大盤漲跌，不是選股優勢</b>；3 年樣本是強多頭，盤整或緩跌時半年線會來回切換、被巴。季線（60 日）對換倉時機太敏感，不採用。
      同時檢驗過的「放寬閘門」（35 組參數）與「法人連買」皆無效（<a href="https://github.com/kenhuangads/stock-pick/blob/main/docs/swing_idle_research_2026-12-15.md" target="_blank" rel="noopener">研究</a>）。</p></div>` : ""}
    <div class="s-item"><b>限制</b><p>2012～2026 年也只有 9 次反彈事件；反彈後可能二次探底（2026-11-09 進場的單全部停損）。反彈日隔天部分股票鎖漲停買不到，實際容量比表格小。長期資料只含目前仍上市櫃的公司，績效會略為高估。
      完整研究：<a href="https://github.com/kenhuangads/stock-pick/blob/main/docs/swing_research.md" target="_blank" rel="noopener">docs/swing_research.md</a>。</p></div>`;
}

/* ---------- 開盤書（當沖主名單，2026-12-22 採納） ---------- */
// 研究依據 docs/structure_research_2026-12-22.md：高波動流動股「開盤→收盤」2012～2026 每年都是負的 → 放空為主；
// 只有隔夜美股大跌的恐慌開盤才做多。進場＝開盤價、出場＝停損或收盤，沒有盤中判斷。
const OPEN_MODE = {   // [主標, 說明]
  short: ["今天做：開盤放空", (R) => `名單前 ${R.max_exec} 檔，收盤前全部補回。今天若休市就不用做。`],
  long: ["今天做：開盤做多", (R) => `恐慌開盤，買名單前 ${R.max_exec} 檔，收盤前全部賣出。今天若休市就不用做。`],
  none: ["今天不做當沖", () => "隔夜美股跌 2～3%，放空和做多都沒有優勢。"],
  pending: ["等清晨定方向", () => "平日清晨 05:10 起，美股收盤後更新。過去 11 年約九成的日子是放空，可以先看名單。"],
};
const pct1 = (v) => (v == null ? "–" : `${v > 0 ? "+" : ""}${Number(v).toFixed(1)}%`);
let openView = null;   // 使用者切換查看的名單（short/long）
function openWorst(p, lots) {
  // 觸停損時的最壞虧損（依使用者折數與張數）
  return -sideNet(p.side, p.close, p.ref_stop, lots).net;
}
function openRowsHtml(list, R, fitSet, limit) {
  const S = list[0]?.side === "long" ? "買" : "放空";
  const rows = list.map((p, i) => {
    const isS = p.side === "short", w = openWorst(p, settings.lots);
    const why = isS
      ? `昨日盤中 ${pct1(p.o2c1_pct)}，近 20 日隔夜平均 ${pct1(p.on20_pct)}，量比 ${p.volr ?? "–"}`
      : `昨日 ${pct1(p.chg_pct)}，量比 ${p.volr ?? "–"}`;
    const band = isS ? `${fmt2(p.open_min)}～${fmt2(p.open_max)}` : `${fmt2(p.open_max)} 以下`;
    return `<tr class="${i < R.max_exec ? "in" : ""}${i === R.max_exec - 1 ? " cut" : ""}">
      <td class="c-name" data-v="${p.rank}"><div class="stock"><span class="rk">${p.rank}</span><div><span class="nm">${p.name}</span> ${p.code}${fitSet.has(p.code) ? ` <span class="badge fit" title="依名次累計，全部停損也不超過你的每日虧損上限">日限內</span>` : ""}<div class="plan muted">${p.market === "tpex" ? "上櫃" : "上市"}，昨收 ${fmt2(p.close)}（<span class="${signCls(p.chg_pct)}">${pct1(p.chg_pct)}</span>）</div></div></div></td>
      <td class="c-band" data-l="可${S}的開盤價" data-v="${p.open_max}"><span class="big">${band}</span></td>
      <td data-l="停損（平盤開出時）" data-v="${p.ref_stop}"><span class="big">${fmt2(p.ref_stop)}</span></td>
      <td data-l="${settings.lots} 張停損約虧" data-v="${w}"><span class="big">${fmt(w)}</span>${limit > 0 ? `<div class="lossbar" title="滿格＝每日虧損上限 ${fmt(limit)}"><i class="${w > limit ? "over" : ""}" style="width:${Math.min(100, w / limit * 100).toFixed(0)}%"></i></div>` : ""}</td>
      <td class="why" data-l="入選依據" data-v="${p.score}">${why}</td></tr>`;
  }).join("");
  return `<div class="open-list"><table class="trades sortable open-table"><thead><tr><th data-sort="num" data-first="asc">名次</th>
    <th data-sort="num">可${S}的開盤價</th><th data-sort="num">停損</th><th data-sort="num">${settings.lots} 張約虧</th><th class="lf" data-sort="num">入選依據</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}
/* 隔夜美股刻度：三個區間寬 1:1:2，指針位置依門檻內插 */
function openGaugeHtml(o, mode) {
  const R = o.rules, lo = R.long_overnight_le, hi = R.short_overnight_gt, known = mode !== "pending" && o.w != null;
  const pos = !known ? 0 : o.w <= lo ? 25 - (lo - o.w) / 2 * 25 : o.w <= hi ? 25 + (o.w - lo) / (hi - lo) * 25 : 50 + (o.w - hi) / 4 * 50;
  const z = (k, a, b) => `<div class="${known && mode === k ? "on" : ""}">${a}<b>${b}</b></div>`;
  return `<div class="g"><div class="g-head"><b>隔夜美股加權</b><span>${!known ? "清晨更新" : o.overnight?.holiday ? "美股休市，視為 0" : `費半 ${pct1(o.overnight?.sox)}`}</span></div>
    <div class="zones"${known ? "" : ' style="margin-top:12px"'}>${known ? `<span class="mk" style="left:${Math.max(11, Math.min(89, pos)).toFixed(1)}%">${pctTxt(o.w)}</span>` : ""}
      ${z("long", `≤ ${lo}%`, "做多")}${z("none", `${lo}～${hi}%`, "不做")}${z("short", `&gt; ${hi}%`, `放空前 ${R.max_exec} 檔`)}</div></div>`;
}
function renderOpening() {
  const o = DB.opening, box = $("#openingBox");
  if (!o) { box.innerHTML = ""; $("#legacyPicks").open = true; $("#legacyReview").open = true; return; }
  const R = o.rules, dawn = o.dawn_at || "";
  // 方向只對定案當天有效：遇休市或週末，過了那天就等下個交易日清晨重算
  const todayTw = new Date(Date.now() + 8 * 3600e3).toISOString().slice(0, 10);
  const stale = !!dawn && dawn.slice(0, 10) < todayTw, mode = stale ? "pending" : (OPEN_MODE[o.mode] ? o.mode : "pending");
  const decided = mode === "short" || mode === "long";
  const side = openView || (decided ? mode : "short"), list = o[side] || [], isS = side === "short";
  const [title, sub] = OPEN_MODE[mode];
  const rk = riskParams(), top = list.slice(0, R.max_exec), worst = top.reduce((s, p) => s + openWorst(p, settings.lots), 0);
  let bud = rk.daily_loss_limit; const fitSet = new Set();
  if (rk.enabled) top.forEach((p) => { const w = openWorst(p, settings.lots); if (w <= bud) { bud -= w; fitSet.add(p.code); } });
  const eyebrow = mode === "pending" ? (stale ? `${md(dawn)} 的方向已過期，下個交易日清晨重算` : `依 ${md(o.generated_on)} 收盤資料`)
    : `${md(dawn)} ${dawn.slice(11, 16)} 定案，依 ${md(o.generated_on)} 收盤資料`;
  const steps = isS
    ? [["08:55", "先看試撮價，心裡有個底。"],
       ["09:00", `依名次放空 <b>${R.max_exec} 檔</b>（現股當沖先賣）。只做開在區間內的（昨收～昨收 +${R.gap_hi_pct}%），不符合就換下一名。`],
       ["成交後", `馬上掛停損：<b>成交價 × ${(1 + R.stop_pct / 100).toFixed(2)}</b>。不設停利。`],
       ["13:25", `還沒停損的，<b>掛漲停價補回</b>，會以收盤價成交。空單當天一定要補完。`]]
    : [["09:00", `依名次買進 <b>${R.max_exec} 檔</b>。開盤漲停的跳過。`],
       ["成交後", `馬上掛停損：<b>成交價 × ${(1 - R.stop_pct / 100).toFixed(2)}</b>。不設停利。`],
       ["13:25", `還沒停損的，<b>掛跌停價賣出</b>，會以收盤價成交。`]];
  const st = o.stats || {}, L = st.live || {}, B = st.backfill || {}, T20 = st.last20 || {};
  const cell = (lb, v, note, cls = "") => `<div class="stat"><div class="lb">${lb}</div><div class="v ${cls}">${v}</div><div class="note">${note}</div></div>`;
  const money = (x) => `${signTxt(x)}${fmt(x)}`;
  box.innerHTML = `<header class="hero"><div class="hero-in hero-2"><div><p class="eyebrow">${eyebrow}</p><h2>${title}</h2><p>${sub(R)}</p></div>${openGaugeHtml(o, mode)}</div></header>
    ${o.dawn_late && !stale ? `<div class="risk-line warn">${ic("alert")}這次方向在開盤後才更新（排程延遲），請不要拿來回推早上的決策。</div>` : ""}
    ${mode === "none" ? "" : `<ol class="day"${isS ? "" : ' style="--n:3"'}>${steps.map(([t, x]) => `<li><span class="t">${t}</span><p>${x}</p></li>`).join("")}</ol>`}
    <div class="open-body"><div class="open-main">
      <div class="sec-head"><h3 class="swing-h3">${isS ? "放空名單" : "恐慌開盤做多名單"}</h3>
        <div class="seg" role="group" aria-label="切換名單"><button type="button" data-side="short" aria-pressed="${isS}" class="${isS ? "active" : ""}">放空 ${o.short.length}</button><button type="button" data-side="long" aria-pressed="${!isS}" class="${isS ? "" : "active"}">做多 ${o.long.length}</button></div></div>
      ${mode === "none" ? `<div class="risk-line block">${ic("pause")}今天不做，名單只供查看。</div>` : decided && side !== mode ? `<div class="risk-line block">${ic("alert")}這不是今天的方向，只供查看。</div>` : ""}
      <div class="risk-line ${worst > rk.daily_loss_limit ? "warn" : "ok"}" style="margin-bottom:12px">${ic("shield")}前 ${top.length} 檔各 ${settings.lots} 張，全部停損約虧 <b>${fmt(worst)}</b> 元。${rk.enabled ? `你的每日上限是 ${fmt(rk.daily_loss_limit)} 元，依名次約做得下 <b>${fitSet.size}</b> 檔，已標「日限內」。` : ""}</div>
      ${openRowsHtml(list, R, fitSet, rk.enabled ? rk.daily_loss_limit : 0)}
      <div class="notice small" style="margin-top:12px">黃底名次是前 ${R.max_exec} 檔，其餘遞補。已排除處置股、注意股、不可當沖或暫停先賣後買的股票、ETF，以及 1 張停損就超過日限的高價股。昨天盤中漲越多、近 20 日越常開高的排越前面，這類股票開盤後較容易回吐。昨天漲停的排最後，因為可能再鎖漲停、補不回來。</div>
    </div>
    <div class="stat-row open-stats">
        ${cell(`上線後，${md(R.adopted)} 起`, L.n ? money(L.net) : "累積中", L.n ? `${L.n} 筆，每筆 ${pctTxt(L.avg_ret_pct)}` : "第一筆復盤後顯示", L.n ? signCls(L.net) : "")}
        ${T20.n ? cell("近 20 日（含回算）", money(T20.net), `${T20.n} 筆，每筆 ${pctTxt(T20.avg_ret_pct)}`, signCls(T20.net)) : ""}
        ${cell("2026 回算", money(B.net), `${B.n} 筆，每筆 ${pctTxt(B.avg_ret_pct)}，各 1 張`, signCls(B.net))}
        ${cell("2015～2026 研究", "每筆 +0.39%", "樣本外、已扣成本。近兩年約 +0.16%", "up")}
    </div></div>`;
  box.querySelectorAll(".seg button").forEach((b) => b.addEventListener("click", () => { openView = b.dataset.side; renderOpening(); }));
}

/* 開盤書復盤：損益依使用者折數／張數即時重算 */
const OPEN_WHY = { close: "收盤出場", stop: "停損", lock: "鎖死（含罰則）", gap_low: "開低於區間，不做", gap_high: "開高於區間，不做" };
let openChart = null, openRange = "all";
function renderOpeningReview() {
  const box = $("#openReview"), all = DB.openingReviews;
  if (!DB.opening || !all?.length) { box.innerHTML = ""; return; }
  const live = all.filter((d) => !d.backfill);
  const days = openRange === "live" ? live : openRange === "20" ? all.slice(-20) : all;
  const rk = riskParams(), lots = settings.lots;
  let c1 = 0, c2 = 0; const cumA = [], cumB = [], bars = [], rets = []; let win = 0, stop = 0, act = 0, worst = 0, pk = 0, mdd = 0, notional = 0, n2 = 0, worst2 = 0;
  days.forEach((d) => {
    let net = 0, net2 = 0, bud = rk.daily_loss_limit, used = 0;
    d.picks.forEach((r) => {
      if (r.status !== "exec") return;
      r._net = sideNet(r.side, r.fill, r.exit, lots).net;
      net += r._net; rets.push(r._net / (r.fill * lots * 1000) * 100); win += r._net > 0; stop += r.why === "stop"; used += r.fill * lots * 1000;
      const w = -sideNet(r.side, r.fill, r.stop, lots).net;
      if (w <= bud) { bud -= w; net2 += r._net; n2++; r._fit = true; } else r._fit = false;
    });
    d._net = net; if (d.n_exec) { act++; notional += used; }
    c1 += net; c2 += net2; pk = Math.max(pk, c1); mdd = Math.min(mdd, c1 - pk); worst = Math.min(worst, net); worst2 = Math.min(worst2, net2);
    cumA.push(c1); cumB.push(c2); bars.push(net);
  });
  const n = rets.length, avg = n ? rets.reduce((a, b) => a + b, 0) / n : 0;
  const S = (lb, v, note = "", cls = "") => `<div class="stat"><div class="lb">${lb}</div><div class="v ${cls}">${v}</div>${note ? `<div class="note">${note}</div>` : ""}</div>`;
  const list = [...days].reverse().slice(0, 40).map((d, i) => {
    const rows = d.picks.filter((r) => r.status !== "nodata").map((r) => {
      const gap = (r.open / r.close - 1) * 100, ex = r.status === "exec";
      return `<tr class="${ex ? "" : "dim"}"><td class="lf sticky-col" data-v="${r.rank}"><span class="rank">${r.rank}</span> <b>${r.code}</b> ${r.name}</td><td data-v="${r.close}">${fmt2(r.close)}</td>
        <td data-v="${gap}">${fmt2(r.open)}<div class="plan ${signCls(gap)}">${pct1(gap)}</div></td>
        <td data-v="${r.stop ?? ""}">${r.stop != null ? fmt2(r.stop) : "–"}</td><td data-v="${r.exit ?? ""}">${r.exit != null ? fmt2(r.exit) : "–"}</td>
        <td class="lf">${r.status === "reserve" ? "候補（已滿）" : OPEN_WHY[r.why] || r.why}${ex && rk.enabled && !r._fit ? ` <span class="muted">超日限</span>` : ""}</td>
        <td data-v="${ex ? r._net : ""}" class="${ex ? signCls(r._net) : ""}">${ex ? `<b>${signTxt(r._net)}${fmt(r._net)}</b><div class="plan">${pctTxt(r.ret_pct)}</div>` : "–"}</td></tr>`;
    }).join("");
    return `<details class="day-block"${i === 0 ? " open" : ""}><summary><span class="d">${d.date}</span><span class="s">${{ short: "放空", long: "做多", none: "不做" }[d.mode]}・隔夜 ${pctTxt(d.w)}${d.n_exec ? `・執行 ${d.n_exec}（賺 ${d.n_win}・停損 ${d.n_stop}）` : ""}${d.backfill ? "・回算" : ""}</span>
      <span class="pnl ${signCls(d._net)}">${d.n_exec ? signTxt(d._net) + fmt(d._net) : "–"}</span></summary>
      ${rows ? `<div class="tbl-wrap"><table class="trades sortable"><thead><tr><th class="lf sticky-col" data-sort="num" data-first="asc">名次／股票</th><th data-sort="num">昨收</th><th data-sort="num">開盤</th><th data-sort="num">停損</th><th data-sort="num">出場</th><th class="lf">結果</th><th data-sort="num">淨損益</th></tr></thead><tbody>${rows}</tbody></table></div>` : ""}</details>`;
  }).join("");
  const LV = live.map((d) => d.picks.filter((r) => r.status === "exec").map((r) => sideNet(r.side, r.fill, r.exit, lots).net)).flat();
  const lvNet = LV.reduce((a, b) => a + b, 0), lvWin = LV.filter((x) => x > 0).length;
  const hero = `<header class="hero mini h-review"><div class="hero-in"><p class="eyebrow">開盤書上線後 ${live.length} 個交易日，各 ${lots} 張</p>
    ${LV.length ? `<h2 class="hero-num ${signCls(lvNet)}">${signTxt(lvNet)}${fmt(lvNet)}</h2><p>${LV.length} 筆，賺 ${lvWin} 筆、賠 ${LV.length - lvWin} 筆。滿 60 個交易日每筆平均仍為負，就重新檢討。</p>` : `<h2>等第一筆復盤</h2><p>下一個交易日收盤後就會出現。</p>`}</div></header>`;
  box.innerHTML = `${hero}<div class="sec-head"><h3 class="swing-h3">開盤書復盤</h3><div class="seg" role="group" aria-label="期間">
      ${[["all", "全部"], ["live", `上線後 ${live.length} 日`], ["20", "近 20 日"]].map(([k, t]) => `<button type="button" data-r="${k}" class="${openRange === k ? "active" : ""}">${t}</button>`).join("")}</div></div>
    <div class="stat-row">${S(`累計淨損益（各 ${lots} 張）`, `${signTxt(c1)}${fmt(c1)}`, `${act} 個交易日、${n} 筆`, signCls(c1))}${S("每筆平均", pctTxt(avg), `勝率 ${n ? (win / n * 100).toFixed(0) : "–"}%・停損 ${n ? (stop / n * 100).toFixed(0) : "–"}%`, signCls(avg))}
      ${S("最大回撤", fmt(mdd), `最差單日 ${fmt(worst)}`, mdd < 0 ? "down" : "")}${S(`遵守日限 −${fmt(rk.daily_loss_limit)}`, `${signTxt(c2)}${fmt(c2)}`, `${n2} 筆・最差單日 ${fmt(worst2)}`, signCls(c2))}
      ${S("平均每日動用", act ? `${(notional / act / 10000).toFixed(0)} 萬` : "–", "放空金額合計")}</div>
    <div class="chart-card"><canvas id="openChart"></canvas></div>
    <div class="notice small">進場是開盤價、出場只有停損或收盤，先後沒有歧義，所以用官方日K就能精確重放（停損多算 1 檔滑價）。${R_ADOPT()} 之前是把規則套回 2026 年官方行情的<b>回算</b>，不是當時真的有給這份名單；排序權重只用 2012～2025 年的資料訓練。</div>
    ${list || `<div class="empty">上線後的第一筆復盤會在下一個交易日收盤後出現。</div>`}`;
  box.querySelectorAll(".seg button").forEach((b) => b.addEventListener("click", () => { openRange = b.dataset.r; renderOpeningReview(); }));
  chartWhenVisible("review", () => {
    if (openChart) openChart.destroy();
    const el = $("#openChart"); if (!el) return;
    openChart = new Chart(el, {
      data: { labels: days.map((d) => d.date.slice(5)), datasets: [
        { type: "line", label: `累計（全部 ${DB.opening.rules.max_exec} 檔）`, data: cumA, borderColor: "#ffc85c", backgroundColor: "transparent", tension: .25, pointRadius: 0, borderWidth: 2, yAxisID: "y1" },
        { type: "line", label: "累計（遵守日限）", data: cumB, borderColor: "#8fbeff", borderDash: [4, 4], backgroundColor: "transparent", tension: .25, pointRadius: 0, borderWidth: 1.5, yAxisID: "y1" },
        { type: "bar", label: "單日", data: bars, backgroundColor: bars.map((v) => (v >= 0 ? "#ff7a7acc" : "#5bd9a6cc")), yAxisID: "y" }] },
      options: { responsive: true, maintainAspectRatio: false, interaction: { mode: "index", intersect: false }, plugins: { legend: { labels: { color: "#b9bce0", boxWidth: 12, font: { size: 11 } } } },
        scales: { x: { ticks: { color: "#a3a8d4", font: { size: 10 }, maxTicksLimit: 10 }, grid: { color: "#343d6e" } }, y: { ticks: { color: "#a3a8d4", font: { size: 10 } }, grid: { color: "#343d6e" } }, y1: { position: "right", ticks: { color: "#b9bce0", font: { size: 10 } }, grid: { drawOnChartArea: false } } } },
    });
  });
}
const R_ADOPT = () => DB.opening?.rules?.adopted || "採納日";

/* ---------- 月營收動能組合（波段底倉，2026-12-22 採納） ---------- */
function swingRevenueHtml(v) {
  if (!v) return "";
  const head = `<h3 class="swing-h3">月營收動能組合（波段資金的 ${v.share_pct}%）</h3>`;
  if (!v.targets?.length) return head + `<div class="notice small">尚無名單（等待月營收資料）。</div>`;
  const reb = v.actions?.kind === "rebalance", st = v.stats || {}, w = (v.share_pct / v.n).toFixed(1);
  const S = (lb, x, note, cls = "") => `<div class="stat"><div class="lb">${lb}</div><div class="v ${cls}">${x}</div><div class="note">${note}</div></div>`;
  const chips = (L) => L.map((t) => `<b>${t.code}</b> ${t.name}`).join("、");
  const act = reb
    ? `<div class="notice"><b>下一交易日開盤要做</b>：<ul class="idle-acts">${v.actions.sell.length ? `<li>賣出 ${v.actions.sell.length} 檔：${chips(v.actions.sell)}</li>` : ""}<li>買進 ${v.actions.buy.length} 檔，<b>每檔約波段總資金的 ${w}%</b>（可用盤中零股）：${chips(v.actions.buy)}</li></ul><span class="small muted">開盤漲停買不到的就跳過，那份資金留現金到下次換股。</span></div>`
    : `<div class="notice">續抱，不用動作。下次換股約 <b>${v.next_rebalance}</b>（每月 10 日營收公告截止後的第一個交易日收盤選股、隔天開盤換）。</div>`;
  const H = new Map((v.holdings || []).map((h) => [h.code, h]));
  const extra = (v.holdings || []).filter((h) => !v.targets.some((t) => t.code === h.code));
  const row = (t, h) => `<tr><td class="lf sticky-col" data-v="${t.rank}"><span class="rank">${t.rank}</span> <b>${t.code}</b> ${t.name}${!h ? ` <span class="badge wait">待買</span>` : ""}</td>
    <td data-v="${t.yoy ?? ""}" class="${signCls(t.yoy)}">${pct1(t.yoy)}</td><td data-v="${t.rr ?? ""}">${t.rr ?? "–"}</td><td data-v="${t.hi ?? ""}">${t.hi == null ? "–" : t.hi + "%"}</td>
    <td data-v="${h?.last ?? t.close}">${fmt2(h?.last ?? t.close)}</td><td data-v="${h?.buy_px ?? ""}">${h ? `${fmt2(h.buy_px)}<div class="plan muted">${h.buy_date}</div>` : "–"}</td>
    <td data-v="${h?.ret_pct ?? ""}" class="${signCls(h?.ret_pct)}">${h ? pctTxt(h.ret_pct) : "–"}</td></tr>`;
  const tbl = `<div class="tbl-wrap"><table class="trades sortable"><thead><tr><th class="lf sticky-col" data-sort="num" data-first="asc">名次／股票</th><th data-sort="num">營收年增</th><th data-sort="num" title="近 3 月平均營收 ÷ 近 12 月平均營收">近3月／近12月</th><th data-sort="num" title="收盤價占一年內最高價的比例">占一年高</th><th data-sort="num">收盤</th><th data-sort="num">買進</th><th data-sort="num">報酬</th></tr></thead>
    <tbody>${v.targets.map((t) => row(t, H.get(t.code))).join("")}${extra.map((h) => row(h, h)).join("")}</tbody></table></div>`;
  const tr = (v.trades || []).slice(0, 60).map((t) => `<tr><td class="lf" data-v="${t.code}"><b>${t.code}</b> ${t.name}</td><td data-v="${t.buy_date}">${t.buy_date}</td><td data-v="${t.sell_date}">${t.sell_date}</td><td data-v="${t.days}">${t.days}</td><td data-v="${t.ret_pct}" class="${signCls(t.ret_pct)}">${pctTxt(t.ret_pct)}</td></tr>`).join("");
  return head + `<div class="stat-row">${S("目前依據", `${v.month} 營收`, `從 ${v.n_universe} 檔流動股選 ${v.n} 檔`)}${S("下次換股", `約 ${v.next_rebalance.slice(5).replace("-", "/")}`, "每月一次")}
    ${st.days ? S("上線後報酬", pctTxt(st.ret_pct), `同期 0050 ${pctTxt(st.bench_pct)}（皆未計股利）`, signCls(st.ret_pct)) : S("上線後報酬", "尚未開始", `${v.adopted} 開盤建倉`)}${S("研究（2013～2026）", "年化 +33%", "最差路徑 +28%；最大回撤約 −40%", "up")}</div>
    ${act}${tbl}${tr ? `<details class="day-block"><summary><span class="d">已換出的交易</span><span class="s">${v.trades.length} 筆・勝率 ${st.win_rate}%・單筆均 ${pctTxt(st.avg_trade_pct)}</span></summary><div class="tbl-wrap"><table class="trades sortable"><thead><tr><th class="lf" data-sort="text">股票</th><th data-sort="date">買進</th><th data-sort="date">賣出</th><th data-sort="num">持有日</th><th data-sort="num">淨報酬</th></tr></thead><tbody>${tr}</tbody></table></div></details>` : ""}
    <div class="notice small">怎麼選：營收年增率、近 3 月營收相對近 12 月、股價離一年高點多近，三項名次平均取前 ${v.n}。<b>要整籃買</b>：獲利集中在少數大漲股，拿掉最好的 5% 交易後單筆幾乎不賺。崩跌時它會跟著大盤跌（2026-11 那波回算約 −21%），所以只放一半資金。</div>`;
}


/* ---------- 設定 ---------- */
$("#btnSettings").addEventListener("click", () => {
  $("#sDiscount").value = settings.discount;
  $("#sMinFee").value = settings.minFee;
  $("#sLots").value = settings.lots;
  const rk = riskParams();
  $("#sRiskEnabled").checked = rk.enabled;
  $("#sDailyLimit").value = rk.daily_loss_limit;
  $("#sMaxConsec").value = rk.max_consecutive_losses;
  $("#sSizing").value = rk.position_sizing;
  $("#sPerTradeRisk").value = rk.per_trade_risk;
  $("#sMaxLots").value = rk.max_lots;
  $("#settingsDlg").showModal();
});
$("#btnSaveSettings").addEventListener("click", () => {
  settings = {
    ...settings,
    discount: Math.max(0.1, +$("#sDiscount").value || DEFAULT_SETTINGS.discount),
    minFee: Math.max(0, +$("#sMinFee").value || 0),
    lots: Math.max(1, Math.round(+$("#sLots").value || 1)),
    risk: {
      enabled: $("#sRiskEnabled").checked,
      daily_loss_limit: Math.max(0, +$("#sDailyLimit").value || 10000),
      max_consecutive_losses: Math.max(1, Math.round(+$("#sMaxConsec").value || 3)),
      position_sizing: $("#sSizing").value === "fixed" ? "fixed" : "risk_parity",
      per_trade_risk: Math.max(0, +$("#sPerTradeRisk").value || 2500),
      max_lots: Math.max(1, Math.round(+$("#sMaxLots").value || 4)),
    },
  };
  localStorage.setItem("sp_settings", JSON.stringify(settings));
  $("#settingsDlg").close();
  if (DB.reviews) renderReview();
  renderOpening(); renderOpeningReview();
});
$("#btnCancelSettings").addEventListener("click", () => $("#settingsDlg").close());

boot();
