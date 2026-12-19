/* 오른쪽 패널의 화면: 뉴스, 공시, 공시·기사 대조, 종합 분석, 보고서, 비교, 보관함. 모두 #view 안에 그린다.
   대화(chat.js)와는 noteJob(대화에 작업 카드 더하기)과 주소(#뒤)로만 이어진다. */
const $ = (s, el=document) => el.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const pct = (x, d=1) => (x*100).toFixed(d) + "%";
const num = n => Number(n).toLocaleString("ko-KR");
const COLORS = {"일치":"#22c55e","정정 후 일치":"#06b6d4","불일치":"#ef4444","판단불가":"#d1d5db"};
const LABELS = ["일치","정정 후 일치","불일치","판단불가"];
const badge = l => `<span class="badge b-${esc(l.split(" ")[0])}">${esc(l)}</span>`;
function won(v){
  if (v == null) return "-";
  const jo = v/1e12, eok = v/1e8;
  if (jo >= 1) return jo.toFixed(jo >= 10 ? 1 : 2).replace(/\.?0+$/,"") + "조";
  return num(Math.round(eok)) + "억";
}
const dartLink = r => `<a href="https://dart.fss.or.kr/dsaf001/main.do?rcpNo=${esc(r)}" target="_blank" rel="noopener">${esc(r)}</a>`;
async function api(path, opt){ const r = await fetch(path, opt); if(!r.ok){ let m; try{m=(await r.json()).detail}catch{m=r.statusText} throw Object.assign(new Error(m), {status:r.status}) } return r.json(); }

const state = {stats:null, news:null, disc:null, newsFilter:{company:"",label:"",q:"",part:""}, discFilter:{company:"",status:"",q:"",part:"",from:"",to:""}};
/* part, from, to 는 대화의 "더 보기"에서 온 조건이다. 기업을 직접 고르면 지운다 */
const partText = f => [f.part && `'${f.part}'`, f.from && `${f.from}부터`, f.to && `${f.to}까지`].filter(Boolean).join(" ");

function stackBar(counts){
  const total = LABELS.reduce((a,k)=>a+(counts[k]||0),0) || 1;
  return `<div class="stack">${LABELS.map(k=>`<i style="width:${(counts[k]||0)/total*100}%;background:${COLORS[k]}" title="${k} ${counts[k]||0}"></i>`).join("")}</div>
  <div class="legend">${LABELS.map(k=>`<span><i style="background:${COLORS[k]}"></i>${k} ${num(counts[k]||0)}</span>`).join("")}</div>`;
}

/* ---------------- 실시간 뉴스 ---------------- */
async function renderNews(){
  const s = state.stats.news, e = s.engine_test;
  state.news ??= await api("/api/news");
  const companies = [...new Set(state.news.map(a=>a.company).filter(Boolean))].sort();
  $("#view").innerHTML = `
  <h1>실시간 뉴스</h1>
  <p class="lead">2026년 공급계약 공시를 다룬 기사를 모아, 기사 속 숫자·상대방·기간을 공시 원문과 하나씩 대조했습니다.</p>
  <div class="grid kpis">
    <div class="card kpi"><div class="k">검증한 기사</div><div class="v">${num(s.articles)}</div><div class="s">${s.date_range[0]} ~ ${s.date_range[1]}</div></div>
    <div class="card kpi"><div class="k">공시 사건</div><div class="v">${num(s.events)}</div><div class="s">체결·정정·해지 묶음</div></div>
    <div class="card kpi"><div class="k">대상 기업</div><div class="v">${num(s.companies)}</div><div class="s">조선·건설·방산 등</div></div>
    <div class="card kpi"><div class="k">대조한 주장</div><div class="v">${num(s.claims)}</div><div class="s">판정률 ${pct(s.decided_rate)}</div></div>
  </div>
  <div class="grid two">
    <div class="card">
      <h3>기사 주장 교차검증 결과</h3>
      <div class="hero-num"><b>${pct(s.consistent_rate_decided)}</b><span>판정한 주장 중 공시와 일치 (정정 반영 포함)</span></div>
      ${stackBar(s.claim_labels)}
      <h3 style="margin-top:18px">기사 단위</h3>
      ${stackBar(s.article_labels)}
      <div class="note">판정: Claude Opus 교차검증 · 주장마다 근거 공시 접수번호가 붙습니다. 판단불가 = 전망·추정이거나 대응 공시 값이 없는 주장.</div>
    </div>
    <div class="card">
      <h3>엔진 성능 · ${esc(e.run)}</h3>
      <div class="metrics">
        <div class="metric"><b>${pct(e.decided_precision)}</b><span>숫자 판정 정밀도</span></div>
        <div class="metric"><b>${e.as_of_violations}건</b><span>미래 공시 참조 (as-of 위반)</span></div>
        <div class="metric"><b>${pct(e.citation_validity,0)}</b><span>근거 인용 유효성</span></div>
        <div class="metric"><b>${pct(e.metamorphic_pass_rate)}</b><span>변형 테스트 통과율</span></div>
      </div>
      <div class="note">사람·다른 회사 모델 없이 만든 독립 지표 (규칙 숫자 정답 macro-F1 ${e.gold_macro_f1}). 통과 기준 v2 통과.</div>
    </div>
  </div>
  <div class="tools">
    <select id="nf-co"><option value="">전체 기업</option>${companies.map(c=>`<option ${c===state.newsFilter.company?"selected":""}>${esc(c)}</option>`).join("")}</select>
    ${["",...LABELS].map(l=>`<button class="chip ${state.newsFilter.label===l?"on":""}" data-l="${l}">${l||"전체"}</button>`).join("")}
    <input type="search" id="nf-q" placeholder="제목·요약 검색" value="${esc(state.newsFilter.q)}">
    <span class="count" id="nf-count"></span>
  </div>
  <div class="list" id="nlist"></div>`;
  $("#nf-co").onchange = ev => { Object.assign(state.newsFilter, {company:ev.target.value, part:""}); drawNews(); };
  $("#nf-q").oninput = ev => { state.newsFilter.q = ev.target.value.trim(); drawNews(); };
  document.querySelectorAll(".chip[data-l]").forEach(b => b.onclick = () => {
    state.newsFilter.label = b.dataset.l;
    document.querySelectorAll(".chip[data-l]").forEach(x=>x.classList.toggle("on", x===b)); drawNews(); });
  drawNews();
}
function drawNews(){
  const f = state.newsFilter;
  const rows = state.news.filter(a => (!f.company || a.company===f.company) && (!f.part || (a.company||"").includes(f.part)) && (!f.label || a.label===f.label)
    && (!f.q || (a.title||"").includes(f.q) || (a.text||"").includes(f.q)));
  $("#nf-count").textContent = `${partText(f)} ${num(rows.length)}건`;
  $("#nlist").innerHTML = rows.slice(0, 200).map(a => `
    <div class="item" data-id="${a.id}">
      <div class="top"><span class="co">${esc(a.company)}</span><span>${esc((a.published_at||a.as_of).slice(0,16).replace("T"," "))}</span>
        <span>주장 ${a.n_claims}개</span>${badge(a.label)}</div>
      <div class="t">${esc(a.title)}</div><div class="d">${esc(a.text)}</div>
    </div>`).join("") + (rows.length>200 ? `<div class="empty">앞 200건만 표시합니다. 기업·판정으로 좁혀 보세요.</div>` : "")
    || `<div class="empty">조건에 맞는 기사가 없습니다.</div>`;
  document.querySelectorAll("#nlist .item").forEach(el => el.onclick = ev => {
    if (ev.composedPath().some(x => x.classList?.contains("detail"))) return; toggleArticle(el); });  // 누른 버튼이 이미 화면에서 빠졌을 수 있다
}
async function toggleArticle(el){
  const open = $(".detail", el); if (open){ open.remove(); return; }
  const a = await api(`/api/news/${el.dataset.id}`);
  const d = document.createElement("div"); d.className = "detail";
  d.innerHTML = `
    <table><thead><tr><th>항목</th><th>기사 표현</th><th>판정</th><th>사유</th><th>근거 공시</th></tr></thead><tbody>
    ${a.claims.map(c=>`<tr><td>${esc(c.field)}</td><td><b>${esc(c.span)}</b></td><td>${badge(c.label)}</td>
      <td>${esc(c.reason)}${c.corrected_after?` <span class="badge b-정정">사후 정정 있음</span>`:""}</td>
      <td>${c.evidence.map(e=>`${dartLink(e.rcept_no)}<br><span style="color:var(--muted);font-size:12px">${esc(e.field)}: ${esc(e.value)}</span>`).join("<br>")||"-"}</td></tr>`).join("")}
    </tbody></table>
    <div class="tools" style="margin:12px 0 0">
      <a class="btn ghost" href="${esc(a.url)}" target="_blank" rel="noopener">기사 원문</a>
      <button class="btn" id="eng-${a.id}">xcheck 엔진으로 다시 검증</button>
      <button class="btn ghost" id="rep-${a.id}">영향 보고서 만들기 (최대 ${REPORT_CAP.news})</button>
      <span class="note" style="margin:0">기준일 ${esc(a.as_of)} · 기준일 이후 공시는 근거로 쓰지 않습니다</span>
    </div><p class="note">영향 보고서는 이 기사의 제목과 요약만 읽고 공시와 맞춰 봅니다. 본문 전체로 만들려면 대화에 본문을 붙여 넣으세요.</p><div id="repout-${a.id}" role="status"></div><div id="engout-${a.id}"></div>`;
  el.appendChild(d);
  const rep = $(`#rep-${a.id}`);
  rep.onclick = async () => { rep.disabled = true; try{ await startReport({article_id: a.id}, `#repout-${a.id}`); }finally{ rep.disabled = false; } };
  $(`#eng-${a.id}`).onclick = () => runEngine(a.id);
}
async function runEngine(id){
  const btn = $(`#eng-${id}`), out = $(`#engout-${id}`);
  btn.disabled = true; out.innerHTML = `<div class="note dots">엔진이 공시와 대조하는 중</div>`;
  try{
    const r = await api(`/api/news/${id}/engine`, {method:"POST"});
    out.innerHTML = `<h3 style="margin:14px 0 8px;font-size:13px">엔진 판정 (verify)</h3><table><thead><tr><th>항목</th><th>기사 표현</th><th>판정</th><th>사유</th><th>근거</th></tr></thead><tbody>
      ${r.verdicts.map(v=>`<tr><td>${esc(v.claim.field)}</td><td><b>${esc(v.claim.span)}</b></td><td>${badge(v.label)}</td><td>${esc(v.reason)}</td>
      <td>${v.evidence.map(e=>dartLink(e.rcept_no)).join("<br>")||"-"}</td></tr>`).join("")}</tbody></table>`;
  }catch(err){ out.innerHTML = `<div class="note" style="color:var(--bad)">엔진 실행 실패: ${esc(err.message)}</div>`; }
  btn.disabled = false;
}

/* ---------------- 실시간 공시 ---------------- */
async function renderDisc(){
  const s = state.stats.disclosures;
  state.disc ??= await api("/api/disclosures");
  state.news ??= await api("/api/news");
  const companies = [...new Set(state.disc.map(f=>f.company).filter(Boolean))].sort();
  const months = Object.entries(s.by_month), maxM = Math.max(...months.map(m=>m[1]));
  const W = 560, H = 170, bw = W / months.length;
  const chart = `<svg viewBox="0 0 ${W} ${H+24}">${months.map(([m,c],i)=>{
      const h = c/maxM*(H-18);
      return `<rect x="${i*bw+6}" y="${H-h}" width="${bw-12}" height="${h}" rx="4" fill="#1d4ed8" opacity=".85"/>
        <text x="${i*bw+bw/2}" y="${H-h-5}" text-anchor="middle" font-size="11" fill="#4b5563">${c}</text>
        <text x="${i*bw+bw/2}" y="${H+16}" text-anchor="middle" font-size="11" fill="#9ca3af">${+m.slice(5)}월</text>`}).join("")}</svg>`;
  const maxT = s.top_companies[0]?.amount_krw || 1;
  $("#view").innerHTML = `
  <h1>실시간 공시</h1>
  <p class="lead">2026년 DART 단일판매·공급계약 공시(체결·정정·해지)입니다. 행을 누르면 그 공시를 다룬 기사와 판정이 열립니다.</p>
  <div class="grid kpis">
    <div class="card kpi"><div class="k">공급계약 공시</div><div class="v">${num(s.filings)}</div><div class="s">체결 ${s.status["체결"]} · 정정 ${s.status["정정"]} · 해지 ${s.status["해지"]}</div></div>
    <div class="card kpi"><div class="k">공시 기업</div><div class="v">${num(s.companies)}</div><div class="s">${s.date_range[0]} ~ ${s.date_range[1]}</div></div>
    <div class="card kpi"><div class="k">체결 계약금액 합계</div><div class="v">${won(s.signed_amount_krw)}원</div><div class="s">체결 공시 기준</div></div>
    <div class="card kpi"><div class="k">기사로 보도된 공시</div><div class="v">${pct(s.with_news_rate,0)}</div><div class="s">${num(s.with_news)}건에 교차검증 기사 연결</div></div>
  </div>
  <div class="grid two">
    <div class="card chart"><h3>월별 공시 수</h3>${chart}</div>
    <div class="card"><h3>체결 계약금액 상위 기업</h3>
      ${s.top_companies.map(t=>`<div class="hbar"><span>${esc(t.company)}</span><div class="track"><div class="fill" style="width:${t.amount_krw/maxT*100}%"></div></div><span class="val">${won(t.amount_krw)}</span></div>`).join("")}
    </div>
  </div>
  <div class="tools">
    <select id="df-co"><option value="">전체 기업</option>${companies.map(c=>`<option ${c===state.discFilter.company?"selected":""}>${esc(c)}</option>`).join("")}</select>
    ${["","체결","정정","해지"].map(l=>`<button class="chip ${state.discFilter.status===l?"on":""}" data-s="${l}">${l||"전체"}</button>`).join("")}
    <input type="search" id="df-q" placeholder="계약명·상대방 검색" value="${esc(state.discFilter.q)}">
    <span class="count" id="df-count"></span>
  </div>
  <div class="tablewrap"><table><thead><tr><th>접수일</th><th>기업</th><th>구분</th><th>계약명</th><th>상대방</th><th class="num">계약금액</th><th class="num">매출 대비</th><th>기간</th><th class="num">기사</th></tr></thead><tbody id="dbody"></tbody></table></div>`;
  $("#df-co").onchange = ev => { Object.assign(state.discFilter, {company:ev.target.value, part:"", from:"", to:""}); drawDisc(); };
  $("#df-q").oninput = ev => { state.discFilter.q = ev.target.value.trim(); drawDisc(); };
  document.querySelectorAll(".chip[data-s]").forEach(b => b.onclick = () => {
    state.discFilter.status = b.dataset.s;
    document.querySelectorAll(".chip[data-s]").forEach(x=>x.classList.toggle("on", x===b)); drawDisc(); });
  drawDisc();
}
function drawDisc(){
  const f = state.discFilter;
  const rows = state.disc.filter(r => (!f.company || r.company===f.company) && (!f.part || (r.company||"").includes(f.part)) && (!f.from || r.date >= f.from) && (!f.to || r.date <= f.to) && (!f.status || r.status===f.status)
    && (!f.q || (r.contract_name||"").includes(f.q) || (r.counterparty||"").includes(f.q)));
  $("#df-count").textContent = `${partText(f)} ${num(rows.length)}건`;
  $("#dbody").innerHTML = rows.map(r => `<tr data-r="${r.rcept_no}">
    <td style="white-space:nowrap">${r.date}<br>${dartLink(r.rcept_no)}</td><td style="white-space:nowrap"><b>${esc(r.company)}</b></td>
    <td>${badge(r.status)}${r.orig_rcept_no?`<div class="note" style="margin:4px 0 0">원공시 ${esc(r.orig_rcept_no)}</div>`:""}</td>
    <td>${esc(r.contract_name)}</td><td>${esc(r.counterparty)}</td>
    <td class="num">${won(r.amount_krw)}</td><td class="num">${r.sales_ratio!=null?r.sales_ratio+"%":"-"}</td>
    <td style="white-space:nowrap;font-size:12px;color:var(--sub)">${r.start_date||""}${r.end_date?" ~ "+r.end_date:""}</td>
    <td class="num">${r.n_articles?`<span class="badge b-체결">${r.n_articles}</span>`:"-"}</td></tr>`).join("")
    || `<tr><td colspan="9" class="empty">조건에 맞는 공시가 없습니다.</td></tr>`;
  document.querySelectorAll("#dbody tr[data-r]").forEach(tr => tr.onclick = () => toggleFiling(tr));
}
function toggleFiling(tr){
  const nx = tr.nextElementSibling;
  if (nx && nx.classList.contains("sub-row")){ nx.remove(); return; }
  const arts = state.news.filter(a => a.rcept_nos.includes(tr.dataset.r));
  const sub = document.createElement("tr"); sub.className = "sub-row";
  sub.innerHTML = `<td colspan="9">${arts.length ? arts.map(a=>`<div style="display:flex;gap:10px;align-items:center;margin:4px 0">
      ${badge(a.label)}<span style="color:var(--muted);font-size:12px">${esc((a.published_at||"").slice(0,10))}</span>
      <a href="${esc(a.url)}" target="_blank" rel="noopener">${esc(a.title)}</a></div>`).join("")
    : `<span class="note">이 공시에 연결된 교차검증 기사가 없습니다.</span>`}</td>`;
  tr.after(sub);
}

/* ---------------- 공시·기사 대조 ---------------- */
const STAGE_NAME = {company:"기업 찾기", filings:"공시(DART)", articles:"기사(NAVER)", verdicts:"판정(LLM)"};
function stepText(s){
  const i = s.info || {};
  if (s.stage === "company") return `${i.corp_name||"기업"} 찾음`;
  if (s.stage === "filings") return `공시 ${i.filings}건 찾음`;
  if (s.stage === "articles") return `기사 ${i.articles}건`;
  if (s.stage === "verdicts") return `판정 ${i.done}/${i.total}`;
  return s.stage;
}
function drawSteps(j, running){
  /* 진행: 공시 N건 찾음 → 기사 M건 → 판정 k/M (steps 는 단계마다 마지막 info) */
  const steps = j.steps || [];
  if (!steps.length) return running ? `<div class="empty dots">분석을 시작하는 중</div>` : "";
  const trail = steps.map(s => esc(stepText(s))).join(" → ");
  return `<div class="note" style="margin:0 0 10px;font-size:13px">${trail}${running?` <span class="dots"></span>`:""}</div>`;
}
const JUDGE_STATUS = {cached:"캐시", judged:"", skipped:"비용 상한으로 생략", failed:"판정 실패", unjudged:"판정 안 함(LLM 키 없음)", prior:"이전 판정"};
function drawJudgment(j){
  const tag = `<span class="badge" style="background:${j.source==="opus"?"#efe7fb":"var(--line,#eee)"};color:var(--sub)">${esc(j.source_label||j.source)}</span>${j.status==="prior"&&j.as_of?` <span class="note" style="margin:0">기준일 ${esc(j.as_of)}</span>`:""}`;
  if (!j.verdicts || !j.verdicts.length){
    const why = j.status==="failed" ? `${JUDGE_STATUS.failed}: ${j.error||""}` : (JUDGE_STATUS[j.status] || "판정할 주장 없음");
    return `<div class="note" style="margin:4px 0">${tag} ${esc(why)}</div>`;
  }
  return `<div style="margin:4px 0">${tag}${j.status==="cached"?` <span class="note" style="margin:0">${JUDGE_STATUS.cached}</span>`:""}
    <table style="margin-top:4px"><tbody>${j.verdicts.map(v=>`<tr><td style="white-space:nowrap">${esc(v.claim.field)}</td><td><b>${esc(v.claim.span)}</b></td><td>${badge(v.label)}</td>
      <td>${esc(v.reason)}${v.corrected_after?` <span class="badge b-정정">사후 정정 있음</span>`:""}${(v.evidence||[]).length?`<div class="note" style="margin:2px 0 0">근거 ${v.evidence.map(e=>`<a href="${esc(e.url)}" target="_blank" rel="noopener">${esc(e.rcept_no)}</a>`).join(", ")}</div>`:""}</td></tr>`).join("")}</tbody></table></div>`;
}
function drawArticles(c){
  if (!c.articles || !c.articles.length) return "";
  return `<div style="margin-top:10px;border-top:1px solid var(--line,#eee);padding-top:8px">
    <div class="note" style="margin:0 0 4px">관련 기사 ${c.articles.length}건 (공시일 0~3일)</div>
    ${c.articles.map(a=>`<div style="margin:8px 0">
      <div style="display:flex;gap:8px;align-items:center;font-size:13px"><span style="color:var(--muted)">${esc((a.published_at||"").slice(0,10))}</span>
        <a href="${esc(a.url)}" target="_blank" rel="noopener">${esc(a.title)}</a></div>
      <div style="display:flex;gap:12px;flex-wrap:wrap">${(a.judgments||[]).map(j=>`<div style="flex:1 1 320px;min-width:0">${drawJudgment(j)}</div>`).join("")}</div></div>`).join("")}</div>`;
}
function drawAnalysis(a, running){
  const co = a.company;
  const st = a.articles || {};
  const extra = [st.found!=null?`기사 ${st.found}건`:"", a.skipped_articles?`기사 ${a.skipped_articles}건은 비용 상한으로 생략`:"",
    (a.prior_labels||{}).articles?`이전 판정(Opus) 기사 ${a.prior_labels.articles}건`:"",
    ...(a.skipped||[]).map(x=>`건너뜀 · ${x}`)].filter(Boolean);
  const head = `<div class="card" style="margin-bottom:12px"><h3>${esc(co.corp_name)} <span style="color:var(--muted)">${esc(co.stock_code)}</span></h3>
    <div class="note">${a.since} ~ ${a.as_of} 단일판매·공급계약 공시 · 공시 ${a.filings.reduce((n,c)=>n+c.filings.length,0)}건 (계약 ${a.filings.length}개)</div>${extra.length?`<div class="note">${extra.map(esc).join(" · ")}</div>`:""}${a.daily_cap_reached?`<div class="note" style="color:var(--bad,#b42318)">${esc(a.notice||"오늘 비용 상한에 닿아 새 판정은 내일 가능합니다.")}</div>`:""}</div>`;
  if (a.no_contract_filings){
    return head + `<div class="card"><h3>검증 대상 공시 없음</h3><p class="note">이 기간에 단일판매·공급계약 공시가 없습니다. 최근 공시:</p>
      ${a.recent_filings.length ? `<table><thead><tr><th>접수일</th><th>제목</th></tr></thead><tbody>${a.recent_filings.map(r=>`<tr><td style="white-space:nowrap">${r.date}</td><td><a href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.title)}</a></td></tr>`).join("")}</tbody></table>` : `<p class="note">최근 공시도 없습니다.</p>`}</div>`;
  }
  return head + a.filings.map(c => `<div class="card" style="margin-bottom:10px">
    <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">${badge(c.status)}<b>${esc(c.contract_name||"(계약명 없음)")}</b>
      <span style="color:var(--sub)">${esc(c.counterparty||"")}</span><span style="margin-left:auto;font-weight:600">${won(c.amount_krw)}원</span></div>
    <div class="note" style="margin-top:6px">${c.sales_ratio!=null?`매출 대비 ${c.sales_ratio}% · `:""}${c.start_date||""}${c.end_date?" ~ "+c.end_date:""}</div>
    <div style="margin-top:6px">${c.filings.map(f=>`<div style="display:flex;gap:8px;align-items:center;font-size:13px;margin:2px 0">
      <span style="color:var(--muted)">${f.rcept_dt}</span>${badge(f.status)}<a href="${esc(f.url)}" target="_blank" rel="noopener">${esc(f.rcept_no)}</a>
      ${f.amount_before!=null?`<span class="note" style="margin:0">계약금액 ${won(f.amount_before)} → ${won(f.amount_krw)}</span>`:""}${f.before_window?`<span class="note" style="margin:0">(분석 기간 이전)</span>`:""}</div>`).join("")}${c.original_note?`<div class="note" style="margin:2px 0">${esc(c.original_note)}</div>`:""}</div>
    ${c.pending ? `<div class="note" style="margin-top:8px">${running===false?"판정 못 함 (분석이 중간에 멈춤)":"관련 기사 "+(c.articles||[]).length+"건 판정 중"}${running?` <span class="dots"></span>`:""}</div>` : drawArticles(c)}
  </div>`).join("");
}

/* ---------------- 종합 분석 ---------------- */
const RESEARCH_CAP = "$1.20";
const SECTIONS = [["news_regulation","뉴스·규제"],["filings_finance","공시·재무"],["business_impact","사업 영향"],["conflicts","어긋나는 점"],["unknowns","확인 못 한 점"]];
const ENDED_NAME = {completed:"끝까지 조사함", max_calls:"호출 횟수 상한까지 조사함", max_tokens:"출력 한도에서 메모가 잘림",
  budget:"조사 금액이 떨어져 멈춤", time:"조사 시간이 지나 멈춤", failed:"오류로 멈춤"};
const STOPPED_EARLY = ["budget","time","max_tokens"];
const AGENT_MARK = {waiting:["○","대기"], running:["◐","진행 중"], done:["✓","끝남"], stopped:["■","일찍 멈춤"], failed:["✕","실패"]};
const usd = v => "$" + Number(v||0).toFixed(2);
const dur = s => { s = Math.max(0, Math.round(s)); return s < 60 ? `${s}초` : `${Math.floor(s/60)}분 ${s%60}초`; };
function safeUrl(u){ try{ const x = new URL(u); return ["http:","https:"].includes(x.protocol) ? x : null; }catch{ return null; } }

/* 출처: 나온 차례대로 번호를 붙인다. 계산 근거는 주소가 없으므로 입력 자료의 링크로 잇는다 */
function sourceBook(evidence){
  const by = new Map((evidence||[]).map(e => [e.id, e])), order = [];
  const no = e => { if (!order.includes(e)) order.push(e); return order.indexOf(e) + 1; };
  const title = e => String(e.title||"").replace(/^\[날짜 확인 안 됨\]\s*/, "") || "(제목 없음)";
  const leaves = (e, seen = new Set()) => (e.inputs||[]).flatMap(id => {
    const x = by.get(id); if (!x || seen.has(id)) return []; seen.add(id);
    return safeUrl(x.url) ? [x] : leaves(x, seen); });
  const link = (e, body, key, cls="") => { const n = no(e), u = safeUrl(e.url);
    return `<a class="${cls}" data-k="${esc(key+e.id)}" href="${esc(u.href)}" target="_blank" rel="noopener noreferrer" title="${esc(title(e))}" aria-label="출처 ${n}: ${esc(title(e))} (새 창)">${body ?? `${n} ${esc(e.kind)}`}</a>`; };
  const inputs = (e, key) => { const xs = leaves(e); return xs.length ? `입력 ${xs.map(x => link(x, null, key+e.id)).join(", ")}` : ((e.inputs||[]).length ? "입력 자료에 링크 없음" : "링크 없음"); };
  const cite = (id, key) => { const e = by.get(id);
    if (!e) return `<span class="cite">${esc(id)} 자료 정보 없음</span>`;
    return safeUrl(e.url) ? link(e, null, key, "cite") : `<span class="cite">${no(e)} ${esc(e.kind)} · ${inputs(e, key)}</span>`; };
  return {
    cites: (ids, key) => `<div class="cites">${[...new Set(ids||[])].map(id => cite(id, key)).join("")}</div>`,
    /* 글 속의 [E1] 을 같은 번호로 바꾼다. 대괄호 밖의 E1 은 회사 이름일 수 있어 그대로 둔다 */
    text: (t, key) => esc(t).replace(/\[(E\d+(?:\s*,\s*E\d+)*)\]/g, (all, ids) => { const es = ids.split(/\s*,\s*/).map(i => by.get(i));
      return es.every(Boolean) ? `[${es.map(e => safeUrl(e.url) ? link(e, String(no(e)), key+"t") : no(e)).join(", ")}]` : all; }),
    list: key => { if (!order.length) return "";
      let rows = ""; for (let i = 0; i < order.length; i++){ const e = order[i], u = safeUrl(e.url);  // 계산의 입력이 뒤에 더해질 수 있다
        rows += `<li class="utext">${i+1}. ${u ? link(e, esc(title(e)), key) : `<b>${esc(title(e))}</b>`}
          <div class="small">${esc(e.kind)} · ${esc(e.date || "날짜 확인 안 됨")} · ${u ? esc(u.hostname) : inputs(e, key)}</div>
          ${e.excerpt ? `<q>${esc(e.excerpt)}${e.truncated ? "…" : ""}</q>` : ""}</li>`; }
      return `<details data-k="${esc(key)}src"><summary>출처 ${order.length}건</summary><ol class="srcs">${rows}</ol></details>`; }
  };
}
const kindTag = s => s.kind === "사실" ? `<span class="kind">사실</span>` : `<span class="kind view">해석</span>`;
function drawReport(res, key="r"){
  /* 보고서 본문: 한 줄 결론 → 세 영역 → 어긋나는 점 → 확인 못 한 점 → 출처. 저장된 예시에도 그대로 쓸 수 있다 */
  const book = sourceBook(res.evidence), p = res.report, gaps = new Set((res.missing||[]).map(m => m.area));
  /* 확인 못 한 점에는 종류를 달지 않는다: 사실도 해석도 아니고, 근거 검사에서 옮겨 온 문장은 모두 '해석' 이라 구분에 뜻이 없다 */
  const row = (s, k, bare) => `<li ${bare ? 'class="bare"' : ""}>${bare ? "" : kindTag(s)}<div class="utext">${book.text(s.text, k)}${(s.evidence_ids||[]).length ? book.cites(s.evidence_ids, k) : bare ? "" : `<div class="cites">붙은 출처 없음</div>`}</div></li>`;
  const none = (k, name) => k === "conflicts" ? "보고서가 짚은 어긋나는 점이 없습니다." : k === "unknowns" ? "따로 적힌 것이 없습니다."
    : gaps.has(name) ? "조사가 중간에 멈춰 적힌 내용이 없습니다." : "적힌 내용이 없습니다.";
  const c = p.conclusion;
  return `<section><h3>한 줄 결론</h3><p class="rconc utext">${book.text(c.text, key+"c")}</p><div class="rrow" style="margin-top:0">${kindTag(c)}${(c.evidence_ids||[]).length ? book.cites(c.evidence_ids, key+"c") : `<span class="small">붙은 출처 없음</span>`}</div></section>
    ${SECTIONS.map(([k, name]) => `<section class="rsec"><h3>${name}</h3>${(p[k]||[]).length ? `<ul>${p[k].map((s, i) => row(s, `${key}${k}${i}`, k === "unknowns")).join("")}</ul>` : `<p class="small" style="margin-top:4px">${none(k, name)}</p>`}</section>`).join("")}
    <p class="rbox small">사실 문장에 조회한 출처가 붙어 있는지, 문장 속 수치가 그 출처에 있는지는 코드로 맞춰 봤습니다. 문장의 뜻이 출처와 맞는지는 확인하지 않았으니 링크를 열어 확인하세요. 뉴스는 제목과 요약만 읽었습니다.</p>
    ${book.list(key)}`;
}
const tok = u => Object.entries(u).reduce((n, [k, v]) => n + (k.endsWith("_tokens") ? v : 0), 0);  // 캐시로 읽고 쓴 토큰 포함
function drawUsage(res){
  const rows = Object.entries(res.usage_by_agent || {}); if (!rows.length) return "";
  return `<div class="xscroll"><table><thead><tr><th>에이전트</th><th class="num">호출</th><th class="num">토큰</th><th class="num">비용</th><th class="num">응답 대기</th></tr></thead><tbody>
    ${rows.map(([n, u]) => `<tr><td>${esc(n === "single" ? "단일 에이전트" : n)}</td><td class="num">${num(u.calls)}</td><td class="num">${num(tok(u))}</td><td class="num">$${Number(u.cost_usd).toFixed(3)}</td><td class="num">${dur(u.seconds)}</td></tr>`).join("")}</tbody></table></div>`;
}
function drawMemos(res, open){
  /* 보고서가 없을 때의 조사 메모(근거 검사 전) */
  const fs = res?.findings || []; if (!fs.length) return "";
  const book = sourceBook(res.evidence);
  return `<details data-k="memos" ${open?"open":""}><summary>지금까지의 조사 메모 ${fs.length}건 (근거 검사 전)</summary>
    <p class="small" style="margin-top:6px">근거 검사를 거치지 않은 글입니다. 보고서의 내용과 다를 수 있습니다.</p>
    ${fs.map((f, i) => `<section class="rsec"><h3>${esc(f.agent)}${f.round > 1 ? " · 추가 조사" : ""}</h3><p class="small">${esc(ENDED_NAME[f.ended]||f.ended)} · 모은 자료 ${num(f.evidence_total||0)}건</p>
      <p class="memo utext">${f.memo ? book.text(f.memo, "m"+i) : "메모 없이 끝났습니다."}</p>${(f.evidence_ids||[]).length ? `<details data-k="m${i}src"><summary>본 자료${f.evidence_total > f.evidence_ids.length ? ` (${num(f.evidence_total)}건 중 ${f.evidence_ids.length}건)` : ` ${f.evidence_ids.length}건`}</summary>${book.cites(f.evidence_ids, "m"+i)}</details>` : ""}</section>`).join("")}</details>`;
}

/* 진행판 */
function researchSteps(j){
  const names = ["계획","첫 조사","점검",...(j.round > 1 ? ["추가 조사"] : []),"종합"];
  const at = j.stage === "조사" ? (j.round > 1 ? "추가 조사" : "첫 조사") : j.stage;
  return {names, i: j.status === "done" ? names.length : names.indexOf(at)};
}
function agentState(a, j){
  if (a.status === "done" && STOPPED_EARLY.includes(a.ended)) return ["stopped", ENDED_NAME[a.ended]];
  if (a.status === "done") return ["done", a.name === "메인" ? "보고서를 씀" : ENDED_NAME[a.ended] || ""];
  if (a.status === "failed") return ["failed", ENDED_NAME.failed];
  if (a.status === "running") return ["running", a.activity || ""];
  if (j.status !== "running") return a.name === "메인" ? ["stopped","다음 단계로 가지 못함"] : ["waiting","시작하지 않음"];
  return ["waiting", a.name !== "메인" ? "과제를 기다리는 중" : j.stage === "조사" ? "담당들의 조사를 기다리는 중" : "차례를 기다리는 중"];
}
function drawBoard(j, live){
  if (!j.agents) return `<p class="small dots" style="margin-top:12px">진행 상태를 불러오는 중</p>`;
  const {names, i} = researchSteps(j);
  return `<ol class="rsteps" aria-label="진행 단계">${names.map((n, k) => `<li ${k===i?'aria-current="step"':""}>${k<i ? "✓ " : k===i ? (j.status==="error" ? "✕ " : "▸ ") : ""}${n}${k<i ? `<span class="sr"> 끝남</span>` : k===i ? (j.status==="error" ? " (여기서 멈춤)" : live ? " 중" : "") : ""}</li>`).join("")}</ol>
    <ul class="agents" aria-label="에이전트별 상태">${j.agents.map(a => { const [st, text] = agentState(a, j), [mark, label] = AGENT_MARK[st];
      return `<li><b>${esc(a.name)}</b><span class="st st-${st}${live?" live":""}"><i aria-hidden="true">${mark}</i>${label}</span><span class="act small">${a.round > 1 && a.name !== "메인" ? "추가 조사 · " : ""}${esc(text)}</span></li>`; }).join("")}</ul>`;
}

/* 화면 */
const rbox = (tone, title, text, more="") => `<div class="rbox ${tone}"><b>${esc(title)}</b>${text?`<p class="utext">${esc(text)}</p>`:""}${more}</div>`;
/* ---------------- 단일·멀티 비교 (저장된 예시) ---------------- */
/* 저장본(GET /api/research-example)만 읽는다. LLM 을 부르지 않고, 키나 다른 데이터가 없어도 열린다 */
async function renderCompare(){
  const x = await api("/api/research-example"), s = x.runs.single, c = x.runs.centralized;
  const sum = (run, f) => Object.values(run.usage_by_agent).reduce((n, u) => n + f(u), 0);
  const rows = [["비용", r => usd(r.cost_usd)], ["걸린 시간", r => dur(r.seconds)], ["토큰 (캐시 포함)", r => num(sum(r, tok))],
    ["LLM 호출", r => `${num(sum(r, u => u.calls))}회`], ["모은 자료", r => `${num(r.evidence_total)}건`]];
  const times = f => (f(c) / f(s)).toFixed(1);
  const card = (run, key, name, how) => `<section class="card" aria-labelledby="cmp-${key}"><h2 id="cmp-${key}">${name}</h2><p class="rmeta">${how}</p>
    <div style="margin-top:16px">${drawReport(run, key)}</div><details><summary>에이전트별 비용</summary>${drawUsage(run)}</details></section>`;
  $("#view").innerHTML = `<div id="compare"><h1>단일·멀티 비교</h1>
    <p class="lead utext">${esc(x.company.name)} · “${esc(x.question)}” 같은 질문을 두 방식으로 한 번씩 조사한 결과입니다.</p>
    <div class="card"><div class="rbox info" style="margin-top:0"><b>저장된 예시입니다</b><p>${esc(s.started_at.slice(0,16).replace("T"," "))}에 실제로 실행한 결과이고, 지금 새로 조사한 것이 아닙니다.</p></div>
      <p class="rmeta">기준일 ${esc(x.as_of)} · 모델 ${esc([...new Set([...s.models, ...c.models])].join(", "))} · 실행당 비용 상한 ${usd(x.cap_usd)}${usd(x.cap_usd) === RESEARCH_CAP ? "" : ` (지금은 ${RESEARCH_CAP})`} · 코드 ${esc(x.commit)}</p>
      <div class="xscroll"><table><thead><tr><th></th><th class="num">단일</th><th class="num">멀티</th></tr></thead><tbody>${rows.map(([n, f]) => `<tr><td>${n}</td><td class="num">${f(s)}</td><td class="num">${f(c)}</td></tr>`).join("")}</tbody></table></div>
      <p style="margin:12px 0 0">이 예시에서 멀티는 비용이 단일의 ${times(r => r.cost_usd)}배, 시간이 ${times(r => r.seconds)}배 들었습니다.</p>
      ${x.notes.length ? `<h3 style="margin-top:16px">보고서에서 다른 점</h3><ul style="margin:4px 0 0;padding-left:18px">${x.notes.map(n => `<li class="utext">${esc(n)}</li>`).join("")}</ul><p class="small" style="margin-top:4px">Claude가 두 보고서를 읽고 적었습니다. 독립된 평가가 아닙니다.</p>` : ""}
      <div class="rbox warn"><b>예시 하나로 어느 방식이 더 정확한지 알 수 없습니다</b><p>기업 하나를 한 번씩만 실행했고 정답과 맞춰 채점하지 않았습니다.</p></div></div>
    <div class="pair">${card(s, "s", "단일", "에이전트 하나가 모든 자료를 조사하고 보고서를 씁니다.")}${card(c, "c", "멀티", "메인이 과제를 나누고, 전문 에이전트 셋이 동시에 조사합니다. 메인이 점검한 뒤 보고서를 씁니다.")}</div></div>`;
}

/* 챗봇 답의 마크다운 */
function md(t){
  const lines = esc(t).split("\n"); let html = "", i = 0;
  const inline = s => s.replace(/\*\*(.+?)\*\*/g,"<b>$1</b>").replace(/`(.+?)`/g,"<code>$1</code>")
    .replace(/\[(\d{14})\]/g, (_,r)=>`[${dartLink(r)}]`);
  while (i < lines.length){
    const l = lines[i];
    if (/^\|.*\|\s*$/.test(l) && i+1 < lines.length && /^\|[\s:|-]+\|\s*$/.test(lines[i+1])){
      const cells = r => r.trim().replace(/^\||\|$/g,"").split("|").map(c=>inline(c.trim()));
      html += `<table><thead><tr>${cells(l).map(c=>`<th>${c}</th>`).join("")}</tr></thead><tbody>`; i += 2;
      while (i < lines.length && /^\|.*\|\s*$/.test(lines[i])) html += `<tr>${cells(lines[i++]).map(c=>`<td>${c}</td>`).join("")}</tr>`;
      html += "</tbody></table>"; continue;
    }
    if (/^\s*[-*] /.test(l)){ html += "<ul>"; while (i < lines.length && /^\s*[-*] /.test(lines[i])) html += `<li>${inline(lines[i++].replace(/^\s*[-*] /,""))}</li>`; html += "</ul>"; continue; }
    if (/^#{1,4} /.test(l)){ html += `<p><b>${inline(l.replace(/^#+ /,""))}</b></p>`; i++; continue; }
    if (l.trim()) html += `<p>${inline(l)}</p>`; i++;
  }
  return html;
}
/* ---------------- 갱신 상태 ---------------- */
// 챗봇이 수동 갱신을 시작했으면 끝날 때까지 상단 상태 줄을 따라 고친다(5초 간격, 최대 10분)
async function followRefresh(){
  if (state.followingRefresh) return;
  state.followingRefresh = true;
  try{
    for (let i = 0; i < 120; i++){
      const f = await api("/api/refresh");
      state.stats = {...(state.stats || await api("/api/stats")), refresh: f};
      drawSnap();
      if (i > 0 && !f.running) break;
      await new Promise(r => setTimeout(r, 5000));
    }
    state.stats = await api("/api/stats");  // 새 공시 기간까지 다시
    drawSnap();
  }catch(_){ /* 상태 줄은 다음 화면 이동 때 다시 읽는다 */ }
  finally{ state.followingRefresh = false; }
}
function hm(iso){ return iso ? iso.slice(5,16).replace("T"," ") : ""; }
function snapText(st){
  const r = st.disclosures.date_range, f = st.refresh || {};
  let t = `공시 ${r[0]} ~ ${r[1]}`;
  if (f.enabled){
    t += f.running ? " · 갱신 중…" : (f.last_success_at ? ` · ${hm(f.last_success_at)} 갱신` : " · 첫 갱신 대기");
    if (!f.running && f.next_run) t += ` · 다음 ${hm(f.next_run)}`;
  } else t += " · 자동 갱신 꺼짐";
  if (f.cost) t += ` · 오늘 비용 $${f.cost.spent_usd.toFixed(2)} / 남은 $${f.cost.remaining_usd.toFixed(2)}`;
  return t;
}

/* ---------------- 보고서 에이전트 ---------------- */
/* 주소: #report/<id>. 돈이 드는 요청은 기사의 보고서 버튼, 가치평가로 이어가기, "이 전제로 계산" 버튼뿐이다 */
const REPORT_CAP = {valuation:"$1.20", news:"$0.60"};
const CHOICE = [["pessimistic","비관"],["neutral","중립"],["optimistic","낙관"]];
const RSTATUS = {running:"만드는 중", waiting:"시나리오 선택 대기", done:"완성", error:"실패", expired:"선택 기한 지남"};
const FIELD = {tax:"세율 (%)", sales_to_capital:"매출/투하자본 (배)", rf:"무위험이자율 (%)", mrp:"시장위험프리미엄 (%)", beta:"베타", cost_of_debt:"차입 이자율 (%)", terminal_growth:"영구성장률 (%)"};
const jpost = (path, body) => api(path, {method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify(body)});
const p1 = v => v == null ? "-" : `${Number(v).toFixed(1)}%`;
const perShare = v => v == null ? "계산 안 됨" : `${num(Math.round(v))}원`;
const money = v => v == null ? "-" : (v < 0 ? "-" : "") + won(Math.abs(v));
const rstate = {gen:0, draft:{}};

async function startReport(body, box = "#rp-msg"){
  const from = location.hash, go = $("#rp-go"), say = html => { const o = $(box); if (o) o.innerHTML = html; };
  if (go) go.disabled = true; say(`<p class="rbox small dots">확인하는 중</p>`);
  try{
    const a = await jpost("/api/reports", body);
    if (a.report){
      noteJob({kind:"report", id:a.report.id, title:`${a.report.company.corp_name} ${a.report.kind === "news" ? "뉴스 영향 보고서" : "가치평가 보고서"}`});
      if (location.hash === from) location.hash = `report/${a.report.id}`;  // 기다리는 동안 다른 화면으로 갔으면 그대로 둔다
      else say(`<p class="rbox info">보고서를 만들고 있습니다. <a href="#report/${esc(a.report.id)}">열기</a></p>`);
      return; }
    const list = a.candidates || a.similar || [];
    say(`<div class="rbox ${list.length ? "info" : "warn"}"><b>${esc(a.message || (a.candidates ? "어느 기업의 보고서를 만들까요?" : "맞는 상장사를 찾지 못했습니다"))}</b>
      ${list.length ? `<div class="rrow">${list.map(c => `<button type="button" class="chip" data-code="${esc(c.stock_code)}">${esc(c.corp_name)} ${esc(c.stock_code)}</button>`).join("")}</div>` : ""}</div>`);
    document.querySelectorAll(`${box} [data-code]`).forEach(b => b.onclick = () => startReport({...body, stock_code: b.dataset.code}, box));
  }catch(e){ say(`<div class="rbox bad">${esc(e.message)}</div>`); }
  finally{ if (go) go.disabled = false; }
}

async function showReportDoc(id, gen){
  let said = "";
  for (let misses = 0;;){
    let d;
    try{ d = await api(`/api/reports/${encodeURIComponent(id)}`); misses = 0; }
    catch(e){ if (e.status || ++misses > 5) throw e; await new Promise(r => setTimeout(r, 4000)); if (gen !== rstate.gen) return; continue; }
    if (gen !== rstate.gen) return;
    if (d.status !== "running") return drawDoc(d);
    const html = drawRunning(d); if (html !== said){ said = html; $("#view").innerHTML = html; }
    await new Promise(r => setTimeout(r, 2500)); if (gen !== rstate.gen) return;
  }
}
const docHead = d => `<h1>${esc(d.company.corp_name)} ${d.kind === "news" ? "뉴스 영향 보고서" : "가치평가 보고서"}</h1>
  <p class="lead">${esc(d.company.stock_code)} · 기준일 ${esc(d.as_of)}${d.status === "done" ? ` · 비용 $${Number(d.cost_usd).toFixed(2)}` : ""}</p>`;
function drawRunning(d){
  const ST = {running:"● 진행 중", done:"✓ 끝남", failed:"✕ 멈춤"};
  return `<div id="report">${docHead(d)}<div class="card"><h2 role="status">${esc(d.stage)} 단계</h2><p class="small">몇 분 걸립니다. 창을 닫아도 계속되고, 목록에서 다시 열 수 있습니다.</p>
    ${d.agents.length ? `<ul class="agents">${d.agents.map(a => `<li><b>${esc(a.name)}</b><span class="st st-${a.status}">${ST[a.status]}</span><span class="act small">${esc(a.activity || "")}</span></li>`).join("")}</ul>` : ""}</div>${drawPast(d)}</div>`;
}
/* 과거 실적: 코드가 DART 에서 읽어 정리한 값 */
function drawPast(d){
  const b = d.baseline; if (!b || !b.years.length) return "";
  const last = b.years[b.years.length-1], cap = y => y.equity == null || y.debt == null || y.non_operating == null ? null : y.equity + y.debt - y.non_operating;
  const line = (name, f) => `<tr><td>${name}</td>${b.years.map((y, i) => `<td class="num">${f(y, b.years[i-1])}</td>`).join("")}</tr>`;
  const items = (key, name) => `<h3 style="margin-top:10px">${name}</h3><ul style="margin:4px 0 0;padding-left:18px">${(last.items[key]||[]).map(([n, v]) => `<li class="small">${esc(n)} ${money(v)}</li>`).join("") || `<li class="small">없음</li>`}</ul>`;
  return `<section class="card"><h2>과거 실적</h2><div class="xscroll"><table><thead><tr><th>${esc(b.scope)} 재무제표</th>${b.years.map(y => `<th class="num">${y.year}</th>`).join("")}</tr></thead><tbody>
    ${line("매출", y => money(y.revenue))}${line("매출 성장률", (y, p) => p && p.revenue && y.revenue ? p1((y.revenue/p.revenue-1)*100) : "-")}${line("영업이익", y => money(y.operating_profit))}
    ${line("영업이익률", y => y.revenue && y.operating_profit != null ? p1(y.operating_profit/y.revenue*100) : "-")}${line("투하자본", y => money(cap(y)))}${line("부채(차입금·사채·리스)", y => money(y.debt))}</tbody></table></div>
    ${b.notes.length ? `<ul style="margin:10px 0 0;padding-left:18px">${b.notes.map(n => `<li class="small">${esc(n)}</li>`).join("")}</ul>` : ""}
    <details><summary>${last.year}년 말 부채와 영업 밖 자산에 넣은 계정</summary>${items("debt","부채")}${items("non_operating","영업 밖 자산 (장부가)")}<p class="small" style="margin-top:8px">유통주식수 ${b.shares ? num(b.shares) + "주" : "확인 못 함"}${b.shares_date ? ` (${esc(b.shares_date)}, 보통주와 우선주 합계)` : ""} · 원문 ${b.sources.map(s => `<a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.name)}</a>`).join(", ")}</p></details></section>`;
}
const sentenceList = (rows, book, key) => `<ul>${rows.map((s, i) => `<li>${kindTag(s)}<div class="utext">${book.text(s.text, key+i)}${s.evidence_ids.length ? book.cites(s.evidence_ids, key+i) : ""}</div></li>`).join("")}</ul>`;
function drawText(d, names){
  const book = sourceBook(d.evidence), t = d.text, c = t.conclusion;
  const parts = names.filter(([k]) => (t[k]||[]).length).map(([k, name]) => `<section class="rsec"><h3>${name}</h3>${k === "effects" ? `<ul>${t.effects.map((e, i) => `<li style="display:block"><b>${esc(e.driver)}: ${esc(e.direction)}</b><div class="utext">${book.text(e.reason.text, "ef"+i)}${book.cites(e.reason.evidence_ids, "ef"+i)}</div></li>`).join("")}</ul>` : sentenceList(t[k], book, k)}</section>`).join("");
  return {head:`<p class="rconc utext">${book.text(c.text, "c")}</p>${book.cites(c.evidence_ids, "c")}`, body: parts, sources: book.list("rp")};
}
function assumptionForm(a, last){
  const path = last ? `<div class="xscroll wide"><table><thead><tr><th></th>${[1,2,3,4,5].map(i => `<th class="num">${last+i}년</th>`).join("")}</tr></thead><tbody>${[["growth","매출 성장률 (%)"],["margin","영업이익률 (%)"]].map(([k, n]) =>
    `<tr><td>${n}</td>${a[k].map((v, i) => `<td class="num"><input type="number" step="any" data-path="${k}" data-i="${i}" value="${v}" aria-label="${n} ${i+1}년째"></td>`).join("")}</tr>`).join("")}</tbody></table></div>` : "";
  return `${path}<div class="fields">${Object.entries(FIELD).map(([k, n]) => `<label>${n}<input type="number" step="any" data-f="${k}" value="${a[k]}"></label>`).join("")}
    <label>현재 주가 (원, 선택)<input type="number" step="any" min="0" data-f="price" value="${a.price ?? ""}"></label></div>`;
}
const lastYear = d => d.baseline.years[d.baseline.years.length-1].year;
/* 입력칸 가운데 from 과 달라진 것만 */
function readChanges(from){
  const out = {};
  /* 비운 칸은 0 이 아니라 원래 값으로 되돌린다. 현재 주가만 비울 수 있다 */
  document.querySelectorAll("#report :is([data-f],[data-path])").forEach(i => { if (i.value.trim() === "" && i.dataset.f !== "price") i.value = i.dataset.f ? from[i.dataset.f] : from[i.dataset.path][+i.dataset.i]; });
  document.querySelectorAll("#report [data-f]").forEach(i => { const v = i.value.trim() === "" ? null : Number(i.value); if (v !== (from[i.dataset.f] ?? null)) out[i.dataset.f] = v; });
  for (const k of ["growth","margin"]){ const row = [...document.querySelectorAll(`#report [data-path=${k}]`)].map(i => Number(i.value)); if (row.length && row.some((v, i) => v !== from[k][i])) out[k] = row; }
  return out;
}

function drawDoc(d){
  if (d.status === "waiting") return drawChoice(d);
  if (d.status !== "done"){
    $("#view").innerHTML = `<div id="report">${docHead(d)}<div class="rbox ${d.status === "error" ? "bad" : "warn"}"><b>${d.status === "error" ? `${esc(d.error?.stage || "")} 단계에서 멈췄습니다` : "시나리오를 고를 수 있는 7일이 지났습니다"}</b><p>${esc(d.error?.message || "새로 시작하세요.")}</p></div>${drawPast(d)}</div>`;
    return;
  }
  d.kind === "news" ? drawNewsDoc(d) : drawValuation(d);
}
async function drawNewsDoc(d){
  const t = drawText(d, [["facts","뉴스가 전한 내용"],["checked","공시와 맞춰 본 결과"],["scale","규모"],["effects","가치평가에서 바뀌는 가정"],["unknowns","확인하지 못한 점"]]);
  $("#view").innerHTML = `<div id="report">${docHead(d)}<section class="card">${t.head}${d.news.summary ? `<div class="rbox">기사 본문이 아니라 제목과 검색 요약만 읽고 만든 보고서입니다.</div>` : ""}${d.missing ? `<div class="rbox warn">조사가 중간에 멈췄습니다: ${esc(d.missing)}</div>` : ""}${t.body}</section>
    <section class="card noprint"><h2>가치평가로 이어가기</h2><div id="rp-saved"></div><div class="rrow"><button class="btn" id="rp-go">이 뉴스를 넣어 가치평가 시작 (최대 ${REPORT_CAP.valuation})</button><button class="btn ghost" onclick="window.print()">인쇄 · PDF 저장</button></div><div id="rp-msg" role="status"></div></section>
    ${drawPast(d)}<section class="card"><details><summary>${d.news.summary ? "읽은 기사 요약" : "보낸 뉴스"}</summary><p class="memo utext">${esc(d.news.text)}</p></details>${t.sources}<p class="small" style="margin-top:12px">문장의 수치가 붙은 출처에 있는지는 코드로 맞춰 봤습니다. 문장의 뜻이 맞는지는 링크를 열어 확인하세요.</p></section></div>`;
  $("#rp-go").onclick = () => startReport({from_report: d.id});
  const gen = rstate.gen, saved = (await api("/api/reports")).find(r => r.kind === "valuation" && r.status === "done" && r.per_share != null && r.company.stock_code === d.company.stock_code);
  if (saved && gen === rstate.gen && $("#rp-saved")) $("#rp-saved").innerHTML = `<p class="small">저장된 가치평가(${esc(saved.as_of)}, 주당 ${perShare(saved.per_share)})가 있습니다. <a href="#report/${esc(saved.id)}">열어서 가정을 바꾸면</a> 주당 가치가 얼마나 달라지는지 무료로 계산합니다.</p>`;
}

function drawChoice(d){
  const draft = rstate.draft[d.id] ??= {choices: d.choices ? [...d.choices] : d.menu.topics.map(() => null), base: null};
  const book = sourceBook(d.evidence), pp = v => `${v > 0 ? "+" : ""}${v}%p`;
  $("#view").innerHTML = `<div id="report">${docHead(d)}
    ${d.error ? `<div class="rbox bad" style="margin-bottom:14px"><b>${esc(d.error.stage)} 단계에서 멈췄습니다</b><p>${esc(d.error.message)} 고른 값은 남아 있으니 다시 시도할 수 있습니다.</p></div>` : ""}
    ${d.missing ? `<div class="rbox warn" style="margin-bottom:14px">조사가 중간에 멈춘 영역이 있습니다: ${esc(d.missing)}</div>` : ""}
    <section class="card"><h2>쟁점마다 시나리오를 하나씩 고르세요</h2><p class="small">고른 시나리오가 이 평가의 전제가 됩니다. 결과를 보고 고르지 않도록 주당 가치는 계산한 뒤에 보여 줍니다. ${esc(hm(d.expires_at))}까지 고를 수 있습니다.</p>
      ${d.menu.topics.map((t, i) => `<fieldset style="border:0;padding:0;margin:18px 0 0"><legend style="padding:0"><b>${i+1}. ${esc(t.title)}</b> <span class="small">${esc(t.question)}</span></legend><div class="opts">
        ${CHOICE.map(([k, n]) => { const o = t[k], moves = [o.growth_pp ? `성장률 해마다 ${pp(o.growth_pp)}` : "", o.margin_pp ? `${lastYear(d)+5}년 이익률 ${pp(o.margin_pp)}` : ""].filter(Boolean).join(", ");
          return `<div><label><input type="radio" name="t${i}" value="${k}" ${draft.choices[i] === k ? "checked" : ""}> <span class="small">${n}</span><b class="utext">${esc(o.label)}</b><span class="small">${moves || "기본 경로 그대로"}</span><div class="small utext" style="margin-top:6px">${book.text(o.reason.text, `o${i}${k}`)}</div></label>${book.cites(o.reason.evidence_ids, `o${i}${k}`)}</div>`; }).join("")}</div></fieldset>`).join("")}</section>
    <section class="card"><h2>가정 확인</h2><div id="rp-assume"><p class="small">시나리오를 모두 고르면 해마다의 성장률과 이익률이 나옵니다.</p></div>
      <details><summary>기본 가정의 출처</summary><ul style="margin:6px 0 0;padding-left:18px"><li class="small utext">기본 경로: ${book.text(d.menu.base_reason.text, "b")} ${book.cites(d.menu.base_reason.evidence_ids, "b")}</li>
        <li class="small">무위험이자율 3.7%: 2026년 12월 국고채 10년물 보도 수준</li><li class="small">시장위험프리미엄 8%: 한국공인회계사회 2026년 전문가 설문 8.167%. Damodaran의 2026년 1월 한국 값은 4.87%로 더 낮아, 5%일 때의 결과도 함께 보여 줍니다.</li><li class="small">베타 1.0, 영구성장률 1.5%: 회사별로 추정하지 않은 기본값</li><li class="small">세율, 매출/투하자본, 차입 이자율: 과거 재무제표에서 계산</li></ul></details></section>
    ${drawPast(d)}<section class="card">${book.list("ch")}</section></div>`;
  const box = $("#rp-assume"); let turn = 0;
  /* 시나리오를 바꾸면 성장률과 이익률은 새로 채우고, 나머지 칸에 직접 넣은 값은 남긴다 */
  async function refresh(){
    if (draft.choices.some(c => !c)) return;
    const mine = ++turn, kept = draft.base ? readChanges(draft.base) : (d.changes || {});
    if (draft.base){ delete kept.growth; delete kept.margin; }
    try{
      const plain = await jpost(`/api/reports/${d.id}/preview`, {choices: draft.choices}), p = Object.keys(kept).length ? await jpost(`/api/reports/${d.id}/preview`, {choices: draft.choices, changes: kept}) : plain;
      if (mine !== turn || !$("#rp-assume")) return;
      draft.base = plain.assumptions;
      box.innerHTML = `<p class="small">숫자는 고칠 수 있습니다. 고친 값은 검토자가 바꾸지 않습니다.</p>${assumptionForm(p.assumptions, lastYear(d))}<div id="rp-warn"></div>
        <div class="rrow"><button class="btn" id="rp-go">이 전제로 계산하고 보고서 쓰기</button><p class="small">남은 상한 $${Math.max(0, d.cap_usd - d.cost_usd).toFixed(2)} 안에서 검토와 글쓰기를 합니다.</p></div><div id="rp-msg" role="status"></div>`;
      const warn = w => { $("#rp-warn").innerHTML = w.length ? `<div class="rbox warn">${w.map(esc).join("<br>")}</div>` : ""; };
      warn(p.warnings);
      box.onchange = async () => { const n = ++turn; try{ const x = await jpost(`/api/reports/${d.id}/preview`, {choices: draft.choices, changes: readChanges(draft.base)}); if (n === turn) warn(x.warnings); }catch(e){ if (n === turn) warn([e.message]); } };
      $("#rp-go").onclick = async () => { const go = $("#rp-go"); go.disabled = true;
        try{ await jpost(`/api/reports/${d.id}/choose`, {choices: draft.choices, changes: readChanges(draft.base)}); delete rstate.draft[d.id]; route(); }
        catch(e){ go.disabled = false; $("#rp-msg").innerHTML = `<div class="rbox bad">${esc(e.message)}</div>`; } };
    }catch(e){ if (mine === turn) box.innerHTML = `<div class="rbox bad">${esc(e.message)}</div>`; }
  }
  draft.base = null;
  document.querySelectorAll('#report input[type=radio]').forEach(r => r.onchange = () => { draft.choices[+r.name.slice(1)] = r.value; refresh(); });
  refresh();
}

function drawValuation(d){
  const c = d.calc, v = c.value, a = d.assumptions;
  const t = drawText(d, [["business","사업"],["performance","과거 실적이 움직인 이유"],["premises","고른 전제"],["valuation","가치"],["risks","전제가 틀릴 수 있는 이유"],["unknowns","확인하지 못한 점"]]);
  const r = d.review || {changed:[], left:[]};
  const notice = `${d.text_stale ? `<div class="rbox warn"><b>가정만 바꿔 다시 계산한 판입니다</b><p>숫자는 새로 계산했지만 글은 <a href="#report/${esc(d.parent)}">앞 판</a>의 것이고 새로 쓰지 않았습니다.${d.previous_per_share != null && v ? ` 주당 가치는 ${perShare(d.previous_per_share)}에서 ${perShare(v.per_share)}으로 바뀌었습니다.` : ""}</p></div>` : ""}
    ${r.changed.length ? `<div class="rbox info"><b>${d.text_stale ? "앞 판의 " : ""}검토 뒤 바뀐 값</b><ul>${r.changed.map(x => `<li>${esc(x.name)} ${x.before} → ${x.after}: ${esc(x.reason)}</li>`).join("")}</ul></div>` : ""}
    ${r.left.length ? `<div class="rbox warn"><b>${d.text_stale ? "앞 판의 " : ""}검토에서 남은 문제</b><ul>${r.left.map(x => `<li>${esc(x)}</li>`).join("")}</ul></div>` : ""}
    ${d.missing ? `<div class="rbox warn">조사가 중간에 멈춘 영역이 있습니다: ${esc(d.missing)}</div>` : ""}`;
  let calc = `<div class="rbox warn"><b>주당 가치를 내지 않았습니다</b><p>${esc(c.reason || "")}</p></div>`;
  if (v){
    const s = c.sensitivity, rows = [["매출 성장률", x => p1(x.growth)], ["매출", x => money(x.revenue)], ["영업이익률", x => p1(x.margin)], ["영업이익", x => money(x.operating_profit)], ["재투자", x => money(x.reinvestment)], ["잉여현금흐름", x => money(x.fcf)]];
    const b = d.baseline.years[d.baseline.years.length-1];
    calc = `<div class="vrange"><div><span>모두 비관</span><b>${perShare(c.low.per_share)}</b></div><div class="mid"><span>고른 시나리오</span><b>${perShare(v.per_share)}</b></div><div><span>모두 낙관</span><b>${perShare(c.high.per_share)}</b></div></div>
      <p class="small" style="margin-top:8px">고른 전제가 맞을 때의 주당 가치입니다. 주가 전망이나 투자 의견이 아닙니다.</p>
      ${c.range_note ? `<div class="rbox warn">${esc(c.range_note)}.</div>` : ""}
      ${a.price ? `<div class="rbox">${c.implied?.growth != null ? `현재 주가 ${perShare(a.price)}이 맞으려면 나머지 가정이 그대로일 때 매출이 5년 동안 해마다 ${p1(c.implied.growth)}씩 늘어야 합니다.` : `나머지 가정이 그대로라면 해마다 -30~60%의 어떤 성장률로도 현재 주가 ${perShare(a.price)}이 나오지 않습니다.`}</div>` : ""}
      <div class="xscroll"><table><thead><tr><th>예측</th>${v.rows.map((_, i) => `<th class="num">${b.year+1+i}</th>`).join("")}</tr></thead><tbody>${rows.map(([n, f]) => `<tr><td>${n}</td>${v.rows.map(x => `<td class="num">${f(x)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>
      <h3 style="margin-top:18px">주주가치까지</h3><div class="xscroll"><table><tbody>${[["5년 동안의 현금흐름 현재가치", v.explicit_value],["그 뒤의 가치", v.terminal_value],["영업가치", v.operating_value],["+ 영업 밖 자산", b.non_operating],["- 부채", b.debt],["- 비지배지분", b.minority],[`주주가치 (${b.year}년 말)`, v.equity_at_year_end],[`주주가치 (${d.as_of})`, v.equity_value]].map(([n, x]) => `<tr><td>${esc(n)}</td><td class="num">${money(x)}</td></tr>`).join("")}</tbody></table></div>
      <p class="small" style="margin-top:8px">영업 밖 자산과 부채는 ${b.year}년 말 값입니다. 그 뒤에 바뀐 현금과 차입금은 계산에 넣지 않았습니다.</p>
      <p class="small" style="margin-top:8px">${v.terminal_share != null ? `영업가치의 ${p1(v.terminal_share)}가 5년 뒤의 가치에서 나옵니다. ` : ""}WACC는 ${p1(v.wacc)}입니다(자기자본비용 ${p1(v.cost_of_equity)}, 부채 비중 ${p1(c.debt_weight)}(${a.price ? "입력한 주가의 시가총액" : "장부 자본"} 기준)). 시장위험프리미엄이 ${c.alt_mrp.mrp}%라면 주당 ${perShare(c.alt_mrp.per_share)}입니다.</p>
      <h3 style="margin-top:18px">민감도 (주당 가치)</h3><div class="xscroll"><table><thead><tr><th>WACC \\ 영구성장률</th>${s.terminal_growth.map(g => `<th class="num">${p1(g)}</th>`).join("")}</tr></thead><tbody>${s.wacc.map((w, i) => `<tr><td>${p1(w)}</td>${s.per_share[i].map((x, j) => `<td class="num">${i === 1 && j === 1 ? `<b>${perShare(x)}</b>` : x == null ? "-" : perShare(x)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  }
  const picked = d.menu && d.choices ? `<section class="card"><h2>사용자가 고른 전제</h2><ul style="margin:0;padding-left:18px">${d.menu.topics.map((x, i) => `<li class="utext">${esc(x.title)}: <b>${esc(x[d.choices[i]].label)}</b> <span class="small">(${CHOICE.find(([k]) => k === d.choices[i])[1]})</span></li>`).join("")}</ul>
    <p class="small" style="margin-top:8px">${Object.entries(FIELD).map(([k, n]) => `${n.replace(/ \(.*/, "")} ${a[k]}${/%/.test(n) ? "%" : /배/.test(n) ? "배" : ""}`).join(" · ")}. 모두 가정입니다.</p></section>` : "";
  $("#view").innerHTML = `<div id="report">${docHead(d)}<section class="card">${d.text_stale ? "" : t.head}${notice}${calc}<div class="rrow noprint"><button class="btn ghost" onclick="window.print()">인쇄 · PDF 저장</button></div></section>${picked}
    ${d.text_stale ? `<section class="card"><details><summary>앞 판의 글 (숫자가 바뀌기 전)</summary>${t.head}${t.body}</details></section>` : `<section class="card">${t.body}</section>`}
    ${drawPast(d)}${d.menu ? `<section class="card noprint"><h2>가정을 바꿔 다시 계산</h2><p class="small">무료입니다. 새 판으로 저장되고 이 보고서는 그대로 남습니다.</p>${assumptionForm(a, lastYear(d))}<div class="rrow"><button class="btn" id="rp-recalc">다시 계산</button></div><div id="rp-msg" role="status"></div></section>` : ""}
    <section class="card">${t.sources || `<p class="small">붙은 출처가 없습니다.</p>`}<p class="small" style="margin-top:12px">문장의 수치가 붙은 출처나 계산 결과에 있는지는 코드로 맞춰 봤습니다. 문장의 뜻이 맞는지는 링크를 열어 확인하세요. 검토자도 같은 회사의 AI 모델이라 독립된 평가가 아닙니다.</p></section></div>`;
  if ($("#rp-recalc")) $("#rp-recalc").onclick = async () => {
    const changes = readChanges(a); if (!Object.keys(changes).length){ $("#rp-msg").innerHTML = `<div class="rbox warn">바꾼 가정이 없습니다.</div>`; return; }
    $("#rp-recalc").disabled = true;
    try{ const n = await jpost(`/api/reports/${d.id}/recalculate`, changes); location.hash = `report/${n.id}`; }
    catch(e){ $("#rp-recalc").disabled = false; $("#rp-msg").innerHTML = `<div class="rbox bad">${esc(e.message)}</div>`; } };
}

/* 인쇄본에는 접어 둔 출처와 계정도 나오게 한다 */
window.addEventListener("beforeprint", () => document.querySelectorAll("#report details:not([open])").forEach(x => { x.open = true; x.dataset.printed = "1"; }));
window.addEventListener("afterprint", () => document.querySelectorAll("#report details[data-printed]").forEach(x => { x.open = false; delete x.dataset.printed; }));


/* ---------------- 종합 분석 하나 ---------------- */
function swap(el, html){
  /* 진행 중에 다시 그려도 펼친 곳과 초점, 읽던 자리를 지킨다 */
  const open = [...el.querySelectorAll("details[open]")].map(d => d.dataset.k), top = el.scrollTop, was = el.contains(document.activeElement) ? document.activeElement : null;
  const key = was && (was.tagName === "SUMMARY" ? "s:" + was.parentElement.dataset.k : was.dataset.k);
  el.innerHTML = html;
  el.querySelectorAll("details").forEach(d => { if (d.dataset.k && open.includes(d.dataset.k)) d.open = true; if (key === "s:" + d.dataset.k) $("summary", d).focus({preventScroll:true}); });
  if (key) [...el.querySelectorAll("a[data-k]")].find(a => a.dataset.k === key)?.focus({preventScroll:true});
  el.scrollTop = top;
}
async function showResearchDoc(id, gen){
  for (let misses = 0, said = "";;){
    let j;
    try{ j = await api(`/api/research/${encodeURIComponent(id)}`); misses = 0; }
    catch(e){ if (e.status || ++misses > 5) throw e; await new Promise(r => setTimeout(r, 4000)); if (gen !== rstate.gen) return; continue; }
    if (gen !== rstate.gen) return;
    const html = drawResearchDoc(j); if (html !== said){ said = html; swap($("#view"), html); }
    if (j.status !== "running") return;
    await new Promise(r => setTimeout(r, 2500)); if (gen !== rstate.gen) return;
  }
}
function drawResearchDoc(j){
  const res = j.result || {}, live = j.status === "running";
  const gaps = (res.missing||[]).length ? `<ul>${res.missing.map(m => `<li class="utext">${esc(m.area)}: ${esc(m.reason)}</li>`).join("")}</ul>` : "";
  const meta = [`기준일 ${j.as_of}`, res.seconds != null && `${dur(res.seconds)} 걸림`, res.cost_usd != null && !live && `비용 ${usd(res.cost_usd)}`].filter(Boolean).join(" · ");
  const usage = live ? "" : drawUsage(res);
  return `<div id="research"><h1>${esc(j.company.corp_name)} 종합 분석</h1><p class="lead utext">${esc(j.question)}<br><span class="small">${esc(meta)}</span></p>
    ${live ? `<div class="card">${drawBoard(j, true)}${drawMemos(res, false)}</div>` : ""}
    ${j.status === "error" ? rbox("bad", `보고서를 만들지 못했습니다 (${j.error?.stage||"알 수 없는"} 단계)`, j.error?.message, gaps) : res.partial ? rbox("warn", "부분 보고서입니다", "아래 영역은 빠졌거나 덜 조사했습니다.", gaps) : ""}
    ${live ? "" : `<div class="card" style="margin-top:14px">${res.report ? drawReport(res) : drawMemos(res, true)}${usage ? `<details><summary>에이전트별 비용</summary>${usage}</details>` : ""}</div>`}</div>`;
}

/* ---------------- 보관함 ---------------- */
async function renderLibrary(gen){
  const [docs, home] = await Promise.all([api("/api/reports"), api("/api/home")]); if (gen !== rstate.gen) return;
  const KIND = {research:"종합 분석", valuation:"가치평가", news:"뉴스 영향"};
  const rows = docs.map(d => `<li data-id="${esc(d.id)}"><a href="#${d.kind === "research" ? "research" : "report"}/${esc(d.id)}">${esc(d.company.corp_name)} ${KIND[d.kind]}${d.parent ? " (가정 변경)" : ""}</a>
    <span class="small utext">${d.title ? esc(d.title.slice(0, 70)) + " · " : ""}${esc(hm(d.created_at))}${d.status === "done" ? "" : ` · ${RSTATUS[d.status]}`}${d.per_share != null ? ` · 주당 ${perShare(d.per_share)}` : ""}</span>
    ${d.status === "running" ? "" : `<button class="btn ghost" type="button" data-del>삭제</button>`}</li>`).join("");
  $("#view").innerHTML = `<div id="report"><h1>보관함</h1><p class="lead">만들어 둔 결과입니다. 여는 데는 비용이 들지 않습니다.</p>
    <section class="card"><h2>분석과 보고서</h2>${rows ? `<ul class="rlist">${rows}</ul>` : `<p class="small">아직 없습니다. 대화에서 종합 분석이나 가치평가를 시작해 보세요.</p>`}</section>
    <section class="card"><h2>공시·기사 대조</h2>${home.analyses.length ? `<ul class="rlist">${home.analyses.map(a => `<li><a href="#analysis/${esc(a.company.stock_code)}">${esc(a.company.corp_name)}</a><span class="small">기준일 ${esc(a.as_of)} · 계약 ${num(a.cards)}개</span></li>`).join("")}</ul>` : `<p class="small">아직 대조한 기업이 없습니다.</p>`}</section></div>`;
  /* 한 번 더 눌러야 지운다. 되돌릴 수 없다 */
  document.querySelectorAll("#view [data-del]").forEach(b => b.onclick = async () => {
    if (!b.dataset.sure){ b.dataset.sure = "1"; b.textContent = "정말 삭제"; return; }
    b.disabled = true; try{ await api(`/api/reports/${b.closest("li").dataset.id}`, {method:"DELETE"}); route(); }catch(e){ b.textContent = e.message; } });
}

/* ---------------- 패널 주소 ---------------- */
const PANEL_TITLE = {news:"뉴스", disclosures:"공시", library:"보관함", compare:"단일·멀티 비교", analysis:"공시·기사 대조", check:"공시·기사 대조", research:"종합 분석", report:"보고서"};
const OLD_HASH = {analyze:"", chat:"", report:"library"};  // 탭이 있던 때의 주소
const where = () => { const [page, id = ""] = location.hash.slice(1).split("/"); return {page, id}; };
async function route(){
  const gen = ++rstate.gen;  // 앞 화면을 따라 그리던 조회를 멈춘다
  let {page, id} = where();
  if (!id && page in OLD_HASH){ history.replaceState(null, "", OLD_HASH[page] ? "#" + OLD_HASH[page] : location.pathname); page = OLD_HASH[page]; }
  const open = page in PANEL_TITLE;
  document.body.classList.toggle("panel-open", open); if (!open) document.body.classList.remove("panel-wide");
  document.querySelectorAll(".nav [data-page]").forEach(a => a.toggleAttribute("aria-current", a.dataset.page === page));
  panelChanged();
  if (!open) return;
  $("#panel-title").textContent = PANEL_TITLE[page];
  const view = $("#view"); view.innerHTML = `<div class="empty dots">불러오는 중</div>`; view.scrollTop = 0;
  try{
    if (page === "report") await showReportDoc(id, gen);
    else if (page === "research") await showResearchDoc(id, gen);
    else if (page === "analysis"){ const a = await api(`/api/analyses/${encodeURIComponent(id)}`); if (gen === rstate.gen) view.innerHTML = `<h1>${esc(a.company.corp_name)} 공시·기사 대조</h1><p class="lead">최근 90일 공급계약 공시와 그 공시를 다룬 기사를 맞춰 봤습니다.</p>${drawAnalysis(a, false)}`; }
    else if (page === "check"){ const j = await api(`/api/analyze/${encodeURIComponent(id)}`); if (gen === rstate.gen) view.innerHTML = `<h1>${esc(j.result?.company?.corp_name || "")} 공시·기사 대조</h1>${j.error ? rbox("bad", "중간에 멈췄습니다", `${j.error.message} 아래는 그때까지의 결과입니다.`) : ""}<div style="margin-top:14px">${j.result ? drawAnalysis(j.result, false) : ""}</div>`; }
    else if (page === "library") await renderLibrary(gen);
    else if (page === "compare") await renderCompare();
    else{ state.stats ??= await api("/api/stats"); if (gen !== rstate.gen) return; page === "news" ? await renderNews() : await renderDisc(); }
  }catch(err){ if (gen === rstate.gen) view.innerHTML = `<div class="empty">${err.status === 404 ? "지워졌거나 없는 결과입니다." : `불러오지 못했습니다: ${esc(err.message)}`}</div>`; }
}
