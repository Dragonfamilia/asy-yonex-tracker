"use strict";

const state = { data: null, filter: "ALL", sort: "priority", q: "" };
const $ = (id) => document.getElementById(id);

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function safeUrl(u) {
  return /^https?:\/\//i.test(u || "") ? u : "#";
}

function fmtPrice(p) {
  return p ? `${Number(p).toLocaleString("ko-KR")}원` : "가격 확인 필요";
}

function fmtDate(iso) {
  if (!iso) return "-";
  return new Date(iso).toLocaleString("ko-KR", { dateStyle: "long", timeStyle: "short", timeZone: "Asia/Seoul" });
}

function relTime(iso) {
  if (!iso) return "";
  const diff = (Date.now() - new Date(iso).getTime()) / 1000;
  if (diff < 3600) return `${Math.max(1, Math.round(diff / 60))}분 전`;
  if (diff < 86400) return `${Math.round(diff / 3600)}시간 전`;
  return `${Math.round(diff / 86400)}일 전`;
}

function stockBadge(p) {
  if (p.last_alert_event === "RESTOCK" && p.stock_status === "IN_STOCK") {
    return '<span class="badge restock">🔥 재입고 포착!</span>';
  }
  if (p.stock_status === "IN_STOCK") return '<span class="badge instock">🟢 구매 가능</span>';
  if (p.stock_status === "SOLD_OUT") return '<span class="badge soldout">품절 (재입고 감시 중)</span>';
  return '<span class="badge soldout">재고 확인 필요</span>';
}

function renderStats(d) {
  const s = d.summary;
  $("stats").innerHTML = `
    <div class="stat urgent"><div class="label">🚨 긴급 한정판</div><div class="value">${s.urgent_limited}건</div></div>
    <div class="stat instock"><div class="label">🟢 지금 구매 가능</div><div class="value">${s.in_stock}건</div></div>
    <div class="stat"><div class="label">🏸 일반 신상</div><div class="value">${s.general_new}건</div></div>
    <div class="stat"><div class="label">📰 블로그·뉴스 소식</div><div class="value">${s.feeds_count}건</div></div>`;
}

function priorityLabel(p) {
  if (p.priority <= 1) return "1순위 · 공식 인스타";
  if (p.priority <= 2) return "2순위 · 요넥스 공식몰";
  if (p.priority <= 3) return "3순위 · 전문몰/블로그/뉴스";
  return "4순위 · 백업";
}

function productCard(p) {
  const urgent = p.grade === "URGENT_LIMITED";
  const soldout = p.stock_status === "SOLD_OUT";
  const prioText = priorityLabel(p);
  const prioCls = p.priority <= 2 ? "" : "p2";
  const img = p.image_url
    ? `<img src="${esc(safeUrl(p.image_url))}" alt="${esc(p.title)}" loading="lazy" onerror="this.style.display='none'" />`
    : '<span class="thumb-placeholder">상품 이미지 없음</span>';
  const orig = p.original_price && p.price && p.original_price > p.price
    ? `<span class="orig-price">${fmtPrice(p.original_price)}</span>` : "";
  const reasons = (p.reasons || []).slice(0, 3).map((r) => `<span class="reason-pill">${esc(r)}</span>`).join("");
  const btnCls = soldout ? "soldout" : (urgent ? "urgent" : "");
  const btnText = soldout ? "🔍 상품 페이지에서 재입고 확인" : "🛒 구매 페이지 바로가기";

  return `
    <article class="card ${urgent ? "urgent" : ""} ${soldout ? "soldout" : ""}">
      <div class="thumb-wrap">
        <span class="prio-tag ${prioCls}">${prioText}</span>
        ${img}
      </div>
      <div class="card-body">
        <div class="badges">
          <span class="badge ${urgent ? "urgent" : "general"}">${esc(p.grade_ko)}</span>
          ${stockBadge(p)}
        </div>
        <h3 class="p-title">${esc(p.title)}</h3>
        <div class="p-mall">${esc(p.mall)} · 한정판 점수 ${p.score}점</div>
        <div class="price-row"><span class="price">${fmtPrice(p.price)}</span>${orig}</div>
        ${reasons ? `<div class="reasons">${reasons}</div>` : ""}
        <div class="meta">최근 확인: ${relTime(p.last_seen)}${p.snippet ? ` · ${esc(p.snippet)}` : ""}</div>
        <a class="buy-btn ${btnCls}" href="${esc(safeUrl(p.url))}" target="_blank" rel="noopener noreferrer">${btnText}</a>
      </div>
    </article>`;
}

function renderProducts() {
  const d = state.data;
  if (!d) return;
  const q = state.q.trim().toLowerCase();
  let list = (d.products || []).filter((p) => {
    if (state.filter === "URGENT" && p.grade !== "URGENT_LIMITED") return false;
    if (state.filter === "IN_STOCK" && p.stock_status !== "IN_STOCK") return false;
    if (state.filter === "GENERAL" && p.grade !== "GENERAL_NEW") return false;
    if (q && !p.title.toLowerCase().includes(q) && !p.mall.toLowerCase().includes(q)) return false;
    return true;
  });

  const sorters = {
    priority: (a, b) => (a.grade === "URGENT_LIMITED" ? 0 : 1) - (b.grade === "URGENT_LIMITED" ? 0 : 1)
      || (a.stock_status === "IN_STOCK" ? 0 : 1) - (b.stock_status === "IN_STOCK" ? 0 : 1)
      || a.priority - b.priority || b.score - a.score,
    score: (a, b) => b.score - a.score || a.priority - b.priority,
    price_asc: (a, b) => (a.price || 9999999) - (b.price || 9999999),
    recent: (a, b) => (b.first_seen || "").localeCompare(a.first_seen || ""),
  };
  list = list.slice().sort(sorters[state.sort]);
  $("product-grid").innerHTML = list.map(productCard).join("");
  $("empty-products").hidden = list.length > 0;
}

function renderFeeds(d) {
  const feeds = d.feeds || [];
  $("feed-list").innerHTML = feeds.map((f) => {
    const kindKo = { blog: "네이버 블로그", news: "뉴스", social: "공식 인스타" }[f.kind] || "소식";
    const urgent = f.grade === "URGENT_LIMITED";
    return `
      <li class="feed-item">
        <div class="badges" style="margin-bottom:8px;">
          <span class="badge ${urgent ? "urgent" : "general"}">${esc(f.grade_ko)}</span>
          <span class="badge general">${kindKo} · ${f.priority}순위</span>
        </div>
        <a href="${esc(safeUrl(f.url))}" target="_blank" rel="noopener noreferrer">${esc(f.title)}</a>
        ${f.snippet ? `<p class="feed-snippet">${esc(f.snippet)}</p>` : ""}
        <div class="meta">${esc(f.mall)} · 점수 ${f.score}점 · ${relTime(f.published_at || f.last_seen)}</div>
      </li>`;
  }).join("");
  $("empty-feeds").hidden = feeds.length > 0;
}

function renderSources(d) {
  const rows = (d.sources || []).map((s) => {
    let st;
    const note = s.message ? ` — ${esc(s.message)}` : "";
    if (s.status === "ok") st = `<span class="st-ok">정상</span> · ${s.items}건 수집${note}`;
    else if (s.status === "sample") st = `<span class="st-ok">샘플 검증</span> · ${s.items}건 로드${note}`;
    else if (s.status === "blocked") st = `<span class="st-blocked">접근 제한 (직접 확인 필요)</span>${note}`;
    else if (s.status === "skipped") st = `<span class="st-skipped">비활성</span>${note}`;
    else st = `<span class="st-blocked">오류</span>${note}`;
    return `<li><strong>${esc(s.label)}</strong> : ${st}</li>`;
  }).join("");
  const tg = d.telegram_configured
    ? '<span class="st-ok">연동됨</span>'
    : '<span class="st-skipped">토큰 미설정 (GitHub Secrets에 TELEGRAM_BOT_TOKEN·CHAT_ID 추가 시 자동 발송)</span>';
  $("sources-panel").innerHTML = `
    <h2 class="sec-title">감시 채널 및 알림 상태</h2>
    <ul class="source-list">
      <li><strong>Telegram 봇 알림</strong> : ${tg}</li>
      ${rows}
    </ul>
    <p class="meta" style="margin-top:12px;">이번 실행: 원본 ${d.summary.raw_collected}건 수집 · 노이즈 ${d.summary.noise_filtered}건 자동 제외</p>`;
}

function bind() {
  $("filter-chips").addEventListener("click", (e) => {
    const btn = e.target.closest(".chip");
    if (!btn) return;
    state.filter = btn.dataset.filter;
    document.querySelectorAll("#filter-chips .chip").forEach((c) => {
      const on = c === btn;
      c.classList.toggle("active", on);
      c.setAttribute("aria-pressed", String(on));
    });
    renderProducts();
  });
  $("sort").addEventListener("change", (e) => { state.sort = e.target.value; renderProducts(); });
  $("search").addEventListener("input", (e) => { state.q = e.target.value; renderProducts(); });
}

function nextScheduleText() {
  // KST scheduled slots: 03:17, 09:17, 15:17, 21:17
  const nowKst = new Date(Date.now() + 9 * 3600 * 1000);
  const minsNow = nowKst.getUTCHours() * 60 + nowKst.getUTCMinutes();
  const slots = [3 * 60 + 17, 9 * 60 + 17, 15 * 60 + 17, 21 * 60 + 17];
  let next = slots.find((s) => s > minsNow);
  let dayPrefix = "오늘";
  if (next === undefined) {
    next = slots[0];
    dayPrefix = "내일";
  }
  const h = Math.floor(next / 60), m = next % 60;
  const ampm = h < 12 ? "오전" : "오후";
  const h12 = h % 12 || 12;
  return `${dayPrefix} ${ampm} ${h12}:${String(m).padStart(2, "0")}경`;
}

async function loadLatest() {
  try {
    const res = await fetch(`data/latest.json?t=${Date.now()}`, { cache: "no-store" });
    if (!res.ok) throw new Error(res.status);
    state.data = await res.json();
    $("updated").textContent =
      `마지막 감시: ${fmtDate(state.data.generated_at)} (한국 시간) · 다음 자동 감시: ${nextScheduleText()} (6시간 간격)`;
    renderStats(state.data);
    renderProducts();
    renderFeeds(state.data);
    renderSources(state.data);
  } catch (err) {
    $("updated").textContent = "데이터를 불러오지 못했습니다. 잠시 후 자동으로 다시 시도합니다.";
    console.error(err);
  }
}

async function main() {
  bind();
  await loadLatest();
  // Auto-refresh dashboard data every 5 minutes so an open browser tab stays up to date
  setInterval(loadLatest, 5 * 60 * 1000);
}

main();
