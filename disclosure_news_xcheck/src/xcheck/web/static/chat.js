/* 대화: 모든 일의 입구. 대화는 이 브라우저(localStorage)에만 남는다.
   메시지 {role, content, tools, cards, local}. local 은 화면이 만든 말이라 모델에게 보내지 않는다.
   카드 {type: ask(입력 칸) / proposal(승인) / choices(기업 고르기) / job(작업) / news / filings / open}.
   돈이 드는 요청은 begin() 하나에서만 보내고, 승인 버튼이나 "응"으로만 부른다. 모델과 외부 자료의 글은 모두 esc 를 거친다. */
const TASKS = {
  research: {name:"종합 분석", icon:"find", cap:"$1.20", what:"뉴스, 공시, 사업 세 방향으로 나눠 조사하고 출처가 달린 짧은 보고서를 씁니다."},
  valuation: {name:"가치평가 보고서", icon:"chart", cap:"$1.20", what:"쟁점마다 시나리오를 고르면 주당 가치 범위를 계산합니다. 중간에 한 번 골라야 합니다."},
  news_report: {name:"뉴스 영향 보고서", icon:"news", cap:"$0.60", what:"뉴스를 공시와 맞춰 보고 실적과 가정에 주는 영향을 정리합니다."},
  contract_check: {name:"공시·기사 대조", icon:"check", cap:"$0.30", what:"최근 90일 공급계약 공시와 관련 기사의 숫자가 맞는지 확인합니다."}};
const EXAMPLES = ["삼성중공업 최근 상황 어때?", "한화오션 적정 가치가 궁금해", "공시와 다른 기사 보여 줘", "이번 달 가장 큰 공급계약은?"];
const STEP = {search_disclosures:"공시를 찾는 중", search_news:"기사를 찾는 중", get_article:"기사를 읽는 중", list_companies:"기업 목록을 보는 중", live_stats:"데이터를 요약하는 중",
  get_company_analysis:"대조 결과를 읽는 중", list_analyzed_companies:"대조한 기업을 보는 중", list_library:"보관함을 보는 중", read_result:"저장된 결과를 읽는 중",
  propose_task:"할 일을 정리하는 중", recalculate_report:"다시 계산하는 중", start_refresh:"새 공시를 받는 중", refresh_status:"갱신 상태를 보는 중"};
const YES = /^(네|넵|예|응+|ㅇㅇ|ㅇㅋ|ok|okay|좋아|그래|해줘|해 줘|시작|시작해|시작해줘|시작해 줘|진행|진행해|진행해줘)[\s.!~]*$/i, NO = /^(아니|아니요|아니오|ㄴㄴ|취소|취소해|안 할래|나중에)[\s.!~]*$/;
const ico = n => `<svg class="ico" aria-hidden="true"><use href="#i-${n}"/></svg>`;

/* ---------- 저장 ---------- */
const KEY = "xcheck.chats.v1", MAX_CHATS = 20;
const stored = () => { try{ return JSON.parse(localStorage.getItem(KEY)) || []; }catch{ return null; } };  // null: 저장이 막힌 브라우저
let chats = stored() || [];
const gone = new Set();  // 이 탭에서 지운 대화. 늦게 온 답이 되살리지 않게 한다
let conv = null, busy = null, home = null;  // busy: 답을 기다리는 대화 {conv, step}
function merge(){
  /* 다른 탭이 저장한 대화를 합친다. 같은 대화는 나중에 쓴 쪽, 지금 열린 대화는 이 탭의 것 */
  const mine = new Map(chats.map(c => [c.id, c]));
  for (const s of stored() || []){ const m = mine.get(s.id); if (!gone.has(s.id) && (!m || m !== conv && s.at > m.at)) mine.set(s.id, s); }
  chats = [...mine.values()].sort((a, b) => b.at - a.at).slice(0, MAX_CHATS);
}
function save(){
  merge();
  for (let keep = MAX_CHATS; keep > 0; keep = Math.floor(keep/2)){  // 자리가 모자라면 오래된 대화는 저장하지 않는다(이 탭에는 남는다)
    try{ localStorage.setItem(KEY, JSON.stringify(chats.slice(0, keep))); return; }catch{ /* 줄여서 다시 */ }
  }
}
addEventListener("storage", ev => { if (ev.key !== KEY) return; const ids = new Set((stored() || []).map(c => c.id)); chats = chats.filter(c => c === conv || ids.has(c.id)); merge(); drawRecent(); });
function fresh(){ conv = {id:crypto.randomUUID?.() || String(Date.now()), title:"", messages:[]}; }
function add(m, c = conv){
  if (gone.has(c.id)) return m;
  c.messages.push(m);
  if (!c.title) c.title = (m.role === "user" ? m.content : TASKS[m.cards?.[0]?.kind]?.name || "새 대화").replace(/\s+/g," ").slice(0, 40);
  c.at = Date.now(); chats = [c, ...chats.filter(x => x !== c)]; save(); drawRecent(); draw(true);
  return m;
}

/* ---------- 그리기 ---------- */
function draw(toEnd){
  const list = $("#list"), ms = conv.messages, box = $("#msgs");
  toEnd ||= ms.length && box.scrollHeight - box.scrollTop - box.clientHeight < 60;  // 끝을 보고 있었으면 카드가 길어져도 끝을 보인다
  if (!ms.length){ list.innerHTML = hello(); list._turns = null; }
  else{
    if (list._turns !== conv){ list.innerHTML = ""; list._turns = conv; }
    const parts = ms.map((m, i) => m.role === "user" ? userTurn(m) : `${m.content ? `<div class="say">${m.error ? `<span class="err" style="color:var(--bad)">${esc(m.content)}</span>` : md(m.content)}</div>` : ""}${(m.cards||[]).map((c, k) => drawCard(c, `${i}.${k}`)).join("")}`);
    if (busy?.conv === conv) parts.push(`<p class="steps dots" style="margin:0">${esc(busy.step)}</p>`);
    parts.forEach((html, i) => {  // 바뀐 차례만 다시 그린다(입력하던 칸과 초점을 지킨다)
      let el = list.children[i]; if (!el){ el = document.createElement("div"); list.append(el); }
      el.className = `turn ${ms[i]?.role === "user" ? "user" : "bot"}`;
      if (el._html !== html) el.innerHTML = el._html = html; });
    while (list.children.length > parts.length) list.lastChild.remove();
  }
  $("#chips").innerHTML = ms.length ? "" : EXAMPLES.map(x => `<button class="chip" type="button">${esc(x)}</button>`).join("");
  $("#send").disabled = !!busy;
  if (toEnd){ box.scrollTop = ms.length ? box.scrollHeight : 0; }
}
const userTurn = m => `<div>${m.content.length > 400 ? `<div class="clip">${esc(m.content.slice(0, 600))}</div><span class="small" style="color:var(--sub);font-size:12.5px">붙여 넣은 글 ${num(m.content.length)}자</span>` : esc(m.content)}</div>`;
function hello(){
  const tips = home?.suggestions || [];
  return `<section class="hello"><h1>어떤 기업이 궁금하세요?</h1><p>공시와 뉴스를 찾아 답하고, 더 깊은 조사가 필요하면 종합 분석이나 가치평가를 제안합니다. 뉴스 본문을 붙여 넣어도 됩니다.</p>
    ${tips.length ? `<div class="tips">${tips.map((t, i) => `<button type="button" data-tip="${i}"><small>${esc(t.tag)}</small><b>${esc(t.title)}</b><span>${esc(t.detail)}</span></button>`).join("")}</div>` : ""}</section>`;
}
function drawRecent(){
  $("#recent").innerHTML = chats.length ? chats.map(c => `<li><button type="button" data-chat="${esc(c.id)}" ${c === conv ? "aria-current" : ""}><span>${esc(c.title)}</span></button><button type="button" class="x" data-forget="${esc(c.id)}" aria-label="대화 지우기: ${esc(c.title)}">${ico("x")}</button></li>`).join("") : `<li class="snap" style="margin-top:4px">아직 대화가 없습니다.</li>`;
}
function drawSnap(){ const s = state.stats; if (s) $("#snap").textContent = snapText(s); }

/* ---------- 카드 ---------- */
const btn = (act, at, label, ghost) => `<button class="btn ${ghost ? "ghost" : ""}" type="button" data-act="${act}" data-at="${at}">${label}</button>`;
function drawCard(c, at){
  const t = TASKS[c.kind], name = c.company ? `${c.company.corp_name} ` : "";
  if (c.type === "ask"){
    if (c.done) return "";
    const company = `<label>기업<input name="company" required maxlength="60" autocomplete="off" placeholder="기업명이나 종목코드"></label>`;
    return `<form class="kard ask" data-at="${at}"><h3>${t.name}</h3><p>${t.what}</p>${c.kind === "news_report" ? `<label>뉴스 본문<textarea name="text" required minlength="40" maxlength="20000" placeholder="기사 본문을 붙여 넣으세요"></textarea></label>` : company}
      ${c.kind === "research" ? `<label>질문 (비우면 최근 상황과 사업 영향)<input name="question" maxlength="500" autocomplete="off"></label>` : ""}
      ${c.error ? `<p class="err" role="alert">${esc(c.error)}</p>` : ""}<div class="go"><button class="btn">다음</button>${btn("drop", at, "닫기", true)}</div></form>`;
  }
  if (c.type === "choices") return c.done ? "" : `<div class="kard ask"><h3>${c.exact === false ? "혹시 이 기업인가요?" : "어느 기업인가요?"}</h3><div class="go">${c.companies.map((x, i) => `<button class="chip" type="button" data-act="pick" data-at="${at}" data-i="${i}">${esc(x.corp_name)} ${esc(x.stock_code)}</button>`).join("")}</div></div>`;
  if (c.type === "proposal"){
    if (c.state === "dropped") return `<div class="kard off"><h3>${esc(name + t.name)} 취소함</h3></div>`;
    if (c.state === "started") return "";
    return `<div class="kard ask"><h3>${esc(name + t.name)}</h3><p>${t.what}</p>${c.question ? `<p class="utext" style="color:var(--ink)">질문: ${esc(c.question)}</p>` : ""}${c.text ? `<p class="utext">읽을 글 (${num(c.text.length)}자): ${esc(c.text.slice(0, 110))}${c.text.length > 110 ? "…" : ""}</p>` : ""}${c.error ? `<p class="err" role="alert">${esc(c.error)}</p>` : ""}
      <div class="go">${c.state === "starting" ? `<button class="btn" disabled>시작하는 중</button>` : `${btn("start", at, `시작 (최대 ${t.cap})`)}${btn("drop", at, "취소", true)}`}</div></div>`;
  }
  if (c.type === "job"){
    const open = c.target ? `<button class="btn ${c.state === "waiting" ? "" : "ghost"}" type="button" data-act="open" data-at="${at}">${c.state === "waiting" ? "시나리오 고르기" : c.state === "running" ? "진행 보기" : "열기"}</button>` : "";
    return `<div class="kard"><div class="head">${c.state === "running" ? `<span class="pulse" aria-hidden="true"></span>` : c.state === "done" ? `<span style="color:var(--ok);display:flex">${ico("check")}</span>` : ""}<h3>${esc(c.title)}</h3>${open}</div>${c.note ? `<p class="utext ${c.state === "error" ? "err" : ""}">${esc(c.note)}</p>` : ""}</div>`;
  }
  if (c.type === "open") return `<div class="kard"><div class="head"><h3>${esc(c.title)}</h3>${btn("open", at, "열기", true)}</div>${c.note ? `<p>${esc(c.note)}</p>` : ""}</div>`;
  const news = c.type === "news", rows = c.rows.map(r => news
    ? `<li><b>${esc(r.title)}</b><span>${esc(r.company)} · ${esc((r.published_at||"").slice(0,10))}</span><span class="amt">${badge(r.label)}</span></li>`
    : `<li><b><a href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.contract_name || "계약명 없음")}</a></b><span>${esc(r.company)} · ${esc(r.date)} ${esc(r.status)}${r.sales_ratio != null ? ` · 매출의 ${r.sales_ratio}%` : ""}</span><span class="amt">${r.amount_krw ? won(r.amount_krw) + "원" : "-"}</span></li>`).join("");
  return `<div class="kard rows"><ul>${rows}</ul><a class="more" href="#${news ? "news" : "disclosures"}" data-act="list" data-at="${at}">${news ? "기사" : "공시"} 더 보기</a></div>`;
}
const cardAt = at => { const [i, k] = at.split("."); return conv.messages[i]?.cards?.[k]; };
const lastProposal = () => { const m = conv.messages.at(-1); return m?.role === "assistant" ? (m.cards||[]).find(c => c.type === "proposal" && !c.state) : null; };

/* ---------- 일 시작하기 ---------- */
async function begin(card){
  /* 승인한 일을 시작한다. 성공하면 작업 카드를 더하고, 못 하면 이유를 카드에 적는다 */
  const c = conv, t = TASKS[card.kind];
  if (card.state) return;
  card.state = "starting"; card.error = ""; draw();
  const fail = m => { card.state = ""; card.error = m; save(); draw(); };
  const ok = job => { card.state = "started"; noteJob(job, c); };
  try{
    const code = card.company?.stock_code;
    if (card.kind === "contract_check"){
      const a = await jpost("/api/analyze", {query:code}); if (a.kind !== "job") return fail("기업을 찾지 못했습니다.");
      ok({kind:"analyze", id:a.job_id, code, title:`${a.company.corp_name} ${t.name}`});
    } else if (card.kind === "research"){
      const a = await jpost("/api/research", {stock_code:code, question:card.question || ""});
      if (a.kind === "refused") return fail(a.message);
      const title = `${a.company.corp_name} ${t.name}`;
      ok(a.kind === "saved" ? {kind:"research", id:a.result.job_id, title, state:"done", note:`오늘 만든 결과입니다. ${a.result.report.conclusion.text}`} : {kind:"research", id:a.job_id, title});
    } else {
      const body = card.kind === "valuation" ? {kind:"valuation", stock_code:code} : {kind:"news", ...(card.article_id ? {article_id:card.article_id} : {text:card.text}), ...(code ? {stock_code:code} : {})};
      const a = await jpost("/api/reports", body);
      if (!a.report){
        const list = a.candidates || a.similar || [];
        if (!list.length) return fail(a.message || "맞는 상장사를 찾지 못했습니다.");
        card.state = "started"; add({role:"assistant", local:true, content:"", cards:[{...card, type:"choices", state:"", companies:list.slice(0, 8), exact:!!a.candidates}]}, c); return;
      }
      ok({kind:"report", id:a.report.id, title:`${a.report.company.corp_name} ${t.name}`});
    }
  }catch(e){ fail(typeof e.message === "string" && e.status !== 422 || card.kind === "valuation" ? String(e.message) : "입력한 내용을 확인해 주세요."); }
}
const TARGET = {analyze: c => `analysis/${c.code}`, research: c => `research/${c.id}`, report: c => `report/${c.id}`};
function noteJob(job, c = conv){
  /* 대화에 작업 카드를 더하고 끝날 때까지 따라간다. 같은 작업은 카드 하나다 */
  const same = c.messages.flatMap(m => m.cards||[]).find(x => x.type === "job" && x.id === job.id);
  if (same){  // 이미 이 대화에 있는 결과다. 다시 만들지 않았다고 알리고 여는 카드를 놓는다
    add({role:"assistant", local:true, content:"", cards:[{type:"open", target:same.target || TARGET[same.kind](same), title:same.title, note:"이미 있는 결과라 새로 만들지 않았습니다."}]}, c); return same; }
  const card = {type:"job", state:"running", note:"시작했습니다. 창을 닫아도 계속됩니다.", ...job}; if (card.kind !== "analyze" || card.state === "done") card.target = TARGET[card.kind](card);
  add({role:"assistant", local:true, content:"", cards:[card]}, c); follow(card); return card;
}
const following = new Set();
async function follow(card){
  if (!["running","waiting"].includes(card.state) || following.has(card.id)) return;
  following.add(card.id);
  const twins = () => [...new Set([conv, ...chats])].flatMap(c => c.messages).flatMap(m => m.cards||[]).filter(x => x.type === "job" && x.id === card.id);  // 다른 대화의 같은 작업
  const path = {analyze:"/api/analyze/", research:"/api/research/", report:"/api/reports/"}[card.kind] + encodeURIComponent(card.id);
  for (let miss = 0; ["running","waiting"].includes(card.state);){
    try{ const was = card.state; const now = jobView(card, await api(path)); Object.assign(card, now); twins().forEach(x => Object.assign(x, now)); miss = 0;
      if (card.state !== was){ save(); refreshCost(); if (["done","waiting"].includes(card.state) && !where().page && conv.messages.some(m => m.cards?.some(x => twins().includes(x)))) location.hash = card.target; }
    }catch(e){ if (e.status === 404) [card, ...twins()].forEach(x => Object.assign(x, {state:"error", target:"", note:"작업을 찾을 수 없습니다. 지웠거나 서버가 다시 시작됐을 수 있습니다."})); else if (++miss > 10){ card.note = "진행 상태를 확인하지 못하고 있습니다. 새로 고침해 주세요."; draw(); break; } }
    draw(); if (!["running","waiting"].includes(card.state)) break;
    await new Promise(r => setTimeout(r, (card.state === "waiting" ? 6000 : 2500) * Math.min(1 + miss, 5)));
  }
  following.delete(card.id); save(); draw();
}
function jobView(card, j){
  if (j.status === "error" || j.status === "expired") return {state:"error", target: card.kind === "analyze" ? (j.result ? `check/${card.id}` : "") : card.target, note: j.status === "expired" ? "시나리오를 고를 수 있는 7일이 지났습니다." : `멈췄습니다: ${j.error?.message || "알 수 없는 오류"}`};
  if (card.kind === "analyze"){
    if (j.status === "running") return {note:(j.steps||[]).map(stepText).join(", ") || "공시를 받는 중"};
    const bad = j.result.filings.flatMap(f => f.articles||[]).filter(a => (a.judgments||[]).some(x => (x.verdicts||[]).some(v => v.label === "불일치"))).length;
    return {state:"done", target:TARGET.analyze(card), note: j.result.no_contract_filings ? "최근 90일에 공급계약 공시가 없습니다." : `계약 ${num(j.result.filings.length)}개를 기사와 맞춰 봤습니다. ${bad ? `공시와 다른 기사 ${num(bad)}건이 있습니다.` : "공시와 다른 기사는 찾지 못했습니다."}`};
  }
  const agents = (Array.isArray(j.agents) ? j.agents : []).filter(a => a.status === "running" && a.activity).map(a => `${a.name}: ${a.activity}`);
  if (j.status === "running") return {state:"running", note: agents.slice(0, 3).join(" · ") || `${j.stage || "준비"} 단계입니다.`};
  if (card.kind === "research") return {state:"done", note:j.result.report.conclusion.text};
  if (j.status === "waiting") return {state:"waiting", note: j.error ? `${j.error.stage} 단계에서 멈췄습니다. 고른 값으로 다시 시도할 수 있습니다.` : `쟁점 ${j.menu.topics.length}개의 시나리오를 고르면 계산합니다.`};
  const v = j.calc?.value;
  return {state:"done", note: v ? `고른 전제가 맞다면 주당 ${perShare(v.per_share)}입니다. 모두 비관이면 ${perShare(j.calc.low.per_share)}, 모두 낙관이면 ${perShare(j.calc.high.per_share)}입니다.` : j.text.conclusion.text};
}

/* ---------- 말하기 ---------- */
function happened(cards){
  /* 화면에서 일어난 일을 모델에게 알리는 짧은 글. id 가 있으면 모델이 그 결과를 읽을 수 있다 */
  return cards.filter(c => c.type === "job" || c.state === "dropped").map(c => c.type === "job"
    ? `${c.title} ${{running:"진행 중", waiting:"시나리오 선택을 기다림", done:"완료", error:"실패"}[c.state]}${c.kind === "analyze" ? "" : ` (id ${c.id})`}` : `${TASKS[c.kind].name} 제안을 취소함`).map(s => s.slice(0, 200));
}
function transcript(c){
  const out = []; let events = [];
  for (const m of c.messages){
    if (m.role === "user"){ out.push({role:"user", content:m.content, ...(events.length ? {events:events.slice(-5)} : {})}); events = []; }
    else{ if (!m.local && !m.error && m.content) out.push({role:"assistant", content:m.content.slice(0, 20000), tools:m.tools||[]}); events.push(...happened(m.cards||[])); }
  }
  const last = out.slice(-24); while (last.length && last[0].role !== "user") last.shift();
  return last;
}
async function send(text){
  text = text.trim(); if (!text || busy) return;
  const c = conv, p = lastProposal();
  if (p && (YES.test(text) || NO.test(text))){  // 승인과 취소는 모델을 부르지 않는다
    add({role:"user", content:text});
    if (YES.test(text)) begin(p); else{ p.state = "dropped"; save(); draw(true); }
    return;
  }
  add({role:"user", content:text}); busy = {conv:c, step:"생각하는 중"}; draw(true);
  const {page, id} = where(), body = {messages:transcript(c)};
  if (["report","research"].includes(page)) body.document = id; else if (page === "analysis") body.company = {stock_code:id};
  let m;
  try{
    const r = await stream(body, names => { busy.step = STEP[names.at(-1)] || "자료를 보는 중"; draw(); });
    for (const card of r.cards || []) if (card.kind === "news_report" && !card.article_id){
      // 붙여 넣은 기사는 최근 말 가운데 가장 긴 글이다. 없으면 승인 카드 대신 본문을 받는 칸을 띄운다
      card.text = c.messages.filter(x => x.role === "user").slice(-6).map(x => x.content).reduce((a, b) => b.length > a.length ? b : a, "");
      if (card.text.length < 100) Object.assign(card, {type:"ask", text:""});
    }
    if (r.tools.includes("start_refresh")) followRefresh();
    m = {role:"assistant", content:r.text, tools:[...new Set(r.tools)].slice(0, 20), cards:r.cards || []};
  }catch(e){ m = {role:"assistant", error:true, content: typeof e.message === "string" ? e.message : "답을 받지 못했습니다. 다시 보내 주세요."}; }
  busy = null; add(m, c); refreshCost();
}
async function stream(body, onStep){
  const r = await fetch("/api/chat/stream", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)});
  if (!r.ok) throw new Error(r.status === 422 ? "보낼 수 없는 글입니다. 20,000자를 넘지 않는지 확인해 주세요." : "서버가 응답하지 않습니다. 잠시 뒤 다시 시도해 주세요.");
  const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
  for (let rest = "";;){
    const {value, done} = await reader.read(); rest += value || "";
    const lines = rest.split("\n"); rest = lines.pop();
    for (const l of lines.filter(Boolean)){ const x = JSON.parse(l); if (x.done) return x.done; if (x.error) throw new Error(x.error); if (x.step) onStep(x.step); }
    if (done) throw new Error("연결이 끊겼습니다. 다시 보내 주세요.");
  }
}
async function refreshCost(){ try{ state.stats = {...(state.stats || await api("/api/stats")), refresh: await api("/api/refresh")}; drawSnap(); }catch{ /* 다음에 다시 읽는다 */ } }

/* ---------- 이벤트 ---------- */
$("#tasks").innerHTML = Object.entries(TASKS).map(([k, t]) => `<li><button type="button" data-task="${k}">${ico(t.icon)}${t.name}</button></li>`).join("");
const closeNav = () => document.body.classList.remove("nav-open");
const leavePanel = () => { if (matchMedia("(max-width:860px)").matches && where().page) location.hash = ""; };  // 좁은 화면에서는 패널이 대화를 가린다
function openChat(c){ conv = c; drawRecent(); draw(true); c.messages.flatMap(m => m.cards||[]).forEach(x => { if (x.state === "starting") x.state = ""; if (x.type === "job") follow(x); }); closeNav(); leavePanel(); }
function startFresh(){ fresh(); drawRecent(); draw(true); closeNav(); leavePanel(); $("#q").focus(); loadHome(); }
$("#new").onclick = startFresh;
$("#menu").onclick = () => document.body.classList.add("nav-open");
$("#scrim").onclick = closeNav;
$("#close").onclick = () => { history.pushState(null, "", location.pathname); route(); };
$("#wide").onclick = ev => { const on = document.body.classList.toggle("panel-wide"); ev.currentTarget.setAttribute("aria-pressed", on); };
addEventListener("keydown", ev => { if (ev.key === "Escape") closeNav(); });
document.querySelector(".nav").addEventListener("click", ev => {
  const b = ev.target.closest("button,a"); if (!b) return;
  if (b.dataset.page) closeNav(); else if (!b.dataset.forget){ document.body.classList.remove("panel-wide"); $("#wide").setAttribute("aria-pressed", "false"); }  // 넓게 보던 패널이 대화를 가리지 않게
  if (b.dataset.task){ closeNav(); leavePanel(); conv.messages.flatMap(m => m.cards||[]).forEach(c => { if (c.type === "ask") c.done = true; }); add({role:"assistant", local:true, content:"", cards:[{type:"ask", kind:b.dataset.task}]}); $("#list form.ask :is(input,textarea)")?.focus(); }
  if (b.dataset.chat) openChat(chats.find(c => c.id === b.dataset.chat));
  if (b.dataset.forget){ const c = chats.find(x => x.id === b.dataset.forget); gone.add(c.id); chats = chats.filter(x => x !== c); const open = c === conv; if (open) fresh(); save(); if (open) startFresh(); else drawRecent(); }
});
$("#list").addEventListener("click", ev => {
  const b = ev.target.closest("[data-act],[data-tip]"); if (!b) return;
  if (b.dataset.tip){ const t = home.suggestions[b.dataset.tip]; t.open ? location.hash = t.open : send(t.ask); return; }
  const c = cardAt(b.dataset.at); if (!c) return;
  if (b.dataset.act === "start") begin(c);
  else if (b.dataset.act === "open") location.hash === "#" + c.target ? route() : location.hash = c.target;
  else if (b.dataset.act === "drop"){ c.type === "ask" ? c.done = true : c.state = "dropped"; save(); draw(); }
  else if (b.dataset.act === "pick"){ c.done = true; add({role:"assistant", local:true, content:"", cards:[{...c, type:"proposal", done:false, state:"", company:c.companies[b.dataset.i], companies:undefined}]}); }
  else if (b.dataset.act === "list"){ if (c.type === "news") Object.assign(state.newsFilter, {company:"", part:c.company, label:c.label, q:c.keyword}); else Object.assign(state.discFilter, {company:"", part:c.company, status:c.status, q:"", from:c.date_from, to:c.date_to}); if (where().page === (c.type === "news" ? "news" : "disclosures")) route(); }
});
$("#list").addEventListener("submit", async ev => {
  ev.preventDefault(); const f = ev.target, c = cardAt(f.dataset.at), val = n => f.elements[n]?.value.trim() || "", go = f.querySelector(".btn");
  if (c.kind === "news_report"){ c.done = true; add({role:"assistant", local:true, content:"", cards:[{type:"proposal", kind:c.kind, company:null, question:"", article_id:"", text:val("text")}]}); return; }
  go.disabled = true;
  try{
    const r = await api(`/api/find-company?q=${encodeURIComponent(val("company"))}`), list = r.candidates || r.similar || [], base = {kind:c.kind, question:val("question"), article_id:""};
    if (r.kind !== "found" && !list.length) throw new Error("맞는 상장사를 찾지 못했습니다. 이름이나 종목코드를 확인해 주세요.");
    c.done = true; add({role:"assistant", local:true, content:"", cards:[r.kind === "found" ? {type:"proposal", company:r.company, ...base} : {type:"choices", companies:list.slice(0, 8), exact:!!r.candidates, ...base}]});
  }catch(e){ go.disabled = false; let p = f.querySelector(".err"); if (!p){ p = document.createElement("p"); p.className = "err"; p.setAttribute("role", "alert"); f.querySelector(".go").before(p); } p.textContent = e.message; }
});
const q = $("#q"), grow = () => { q.style.height = "auto"; q.style.height = Math.min(q.scrollHeight, 200) + "px"; };
q.oninput = grow;
q.onkeydown = ev => { if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing){ ev.preventDefault(); $("#composer").requestSubmit(); } };
$("#composer").onsubmit = ev => { ev.preventDefault(); if (busy) return; const t = q.value; q.value = ""; grow(); send(t); };
$("#chips").onclick = ev => { const b = ev.target.closest(".chip"); if (b) send(b.textContent); };
function panelChanged(){
  /* 챗봇이 함께 보는 문서를 입력창 위에 밝힌다 */
  const {page} = where(), name = {report:"보고서", research:"종합 분석", analysis:"공시·기사 대조"}[page];
  $("#eyes").textContent = name ? `옆에 열린 ${name}를 함께 보고 답합니다.`.replace("분석를", "분석을") : "";
  draw();
}
async function loadHome(){ try{ home = await api("/api/home"); if (!conv.messages.length) draw(true); }catch{ /* 제안 없이도 쓸 수 있다 */ } }

fresh(); drawRecent(); draw(true); loadHome(); refreshCost();
window.addEventListener("hashchange", route); route();
