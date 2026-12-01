(function(){
'use strict';
/* 화면 구성
   입력 화면(가운데 크게): 접속 코드, 만들 엑셀 파일 수(− N +), 엑셀마다 상자(이름, 큰 사진 넣는 칸, 사진 목록), 변환 시작
   결과 화면(「변환 시작」을 누르면 넘어감): 진행 상황, 중지/처음부터 다시, 엑셀별 탭, 검산 결과, 고칠 수 있는 표, 저장
   두 화면은 주소 끝(#result)과 브라우저 뒤로 가기로도 오간다.
   엑셀 상자 하나 = 엑셀 파일 하나(시트 1개). 검산(verifyRows)은 엑셀마다 따로 해서 잔액이 다른 파일로 이어지지 않게 한다. */
const $ = (s)=>document.querySelector(s);
const state = { books:[], active:0, cur:0, res:[], ctl:null, busy:false, nextId:1 };
const newBook = (name)=>({id:state.nextId++, name:name||'', files:[]});
state.books.push(newBook());
// 모든 엑셀의 사진을 순서대로 이은 목록 (읽기 전용)
Object.defineProperty(state, 'files', {get(){ return state.books.flatMap(b=>b.files); }});
const MAX_BOOKS = 10;
const reduceMotion = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;

const ERR_COPY = {
  unauthorized:'접속 코드가 맞지 않습니다. 위의 접속 코드 칸에 다시 입력해 주세요.',
  rate_limited:'요청이 너무 잦거나 오늘 사용 한도에 도달했습니다. 잠시 뒤 다시 눌러 주세요.',
  network:'서버에 연결하지 못했습니다. 인터넷 연결을 확인하고, 1분 뒤 「변환 시작」을 다시 눌러 주세요.',
  upstream_error:'일시적인 오류입니다. 잠시 뒤 「변환 시작」을 다시 눌러 주세요.'
};
const FATAL = new Set(['unauthorized','rate_limited','network']);
const copyFor = (c)=> ERR_COPY[c] || ERR_COPY.upstream_error;
const el = (tag, cls, text)=>{ const e=document.createElement(tag); if (cls) e.className=cls; if (text!==undefined) e.textContent=text; return e; };
const btn = (text, label, onclick, cls)=>{ const b=el('button', cls||'', text); b.type='button'; if (label){ b.title=label; b.setAttribute('aria-label',label); } b.onclick=onclick; return b; };

// ---------- 접속 코드 ----------
function savedCode(){ try{ return localStorage.getItem('ledger_code')||''; }catch(e){ return ''; } }
function getCode(){
  const v = $('#code').value.trim();
  try{ if (v) localStorage.setItem('ledger_code', v); }catch(e){}
  return v;
}
function showCodeField(open, focus){
  $('#codefield').hidden = !open; $('#codebar').hidden = open;
  if (open && focus) $('#code').focus();
}
function forgetCode(){ try{ localStorage.removeItem('ledger_code'); }catch(e){} $('#code').value=''; showCodeField(true,true); }
function codeMsg(t, bad){ const m=$('#codemsg'); m.textContent=t; m.classList.toggle('err', !!bad); }
async function saveCode(){
  const v = $('#code').value.trim();
  if (!v){ codeMsg('접속 코드를 입력해 주세요.', true); $('#code').focus(); return; }
  const b = $('#codesave'); b.disabled = true; b.textContent = '확인 중…';
  try{
    const resp = await fetch('/api/check-code', {method:'POST', headers:{'X-Access-Code':v}});
    let body=null; try{ body = await resp.json(); }catch(_){}
    if (resp.ok){
      try{ localStorage.setItem('ledger_code', v); }catch(e){}
      $('#codestate').textContent = '✓ 접속 코드가 확인되어 저장되었습니다.';
      showCodeField(false);
      codeMsg('입력하고 「저장」을 누르면 맞는지 확인한 뒤 이 컴퓨터에 기억합니다.');
    } else if (resp.status===401){
      codeMsg('접속 코드가 맞지 않습니다. 받은 코드를 다시 확인해 주세요.', true); $('#code').select();
    } else {
      codeMsg((body && typeof body.detail==='string') ? body.detail : '지금은 확인할 수 없습니다. 잠시 뒤 다시 눌러 주세요.', true);
    }
  }catch(e){
    codeMsg('서버에 연결하지 못했습니다. 인터넷 연결을 확인하고 다시 눌러 주세요.', true);
  }finally{ b.disabled = false; b.textContent = '저장'; }
}

// ---------- 숫자 처리 ----------
const NUMK = new Set(['qty','price','amount','tax','txn','paid','balance']);
function toNum(v){
  if (v===null || v===undefined || v==='') return null;
  if (typeof v==='number') return Number.isFinite(v)?v:null;
  const n = Number(String(v).replace(/[,\s원]/g,''));
  return Number.isFinite(n)?n:null;
}
function toStr(v){ return (v===null||v===undefined||v==='')?null:String(v).trim(); }
function cleanCell(v){
  if (v===null || v===undefined) return null;
  if (typeof v==='number') return Number.isFinite(v)?v:null;
  if (typeof v==='string'){ const t=v.trim(); return t ? t.slice(0,500) : null; }
  return null;
}
function normalizeRows(data){
  const arr = Array.isArray(data) ? data : (data && Array.isArray(data.rows) ? data.rows : []);
  return arr.filter(r=>r && typeof r==='object').map(r=>{
    const row = {
      date:toStr(r.date), gubun:toStr(r.gubun), account:toStr(r.account), desc:toStr(r.desc),
      qty:toNum(r.qty), price:toNum(r.price), amount:toNum(r.amount), tax:toNum(r.tax),
      txn:toNum(r.txn), paid:toNum(r.paid), balance:toNum(r.balance)
    };
    // 정해진 칸에 맞지 않는, 사진에 인쇄된 다른 열의 값 (열 이름 → 값)
    if (r.extra && typeof r.extra==='object' && !Array.isArray(r.extra)){
      const ex={}; let n=0;
      for (const k of Object.keys(r.extra).slice(0,30)){ const v=cleanCell(r.extra[k]); if (v!==null){ ex[String(k).slice(0,80)]=v; n++; } }
      if (n) row.extra=ex;
    }
    return row;
  });
}
// 사진에서 읽은 장부 머리·열 이름·합계 줄. 없으면 null (예전 응답·예시 데이터)
const KEYS = new Set(['date','gubun','account','desc','qty','price','amount','tax','txn','paid','balance']);
function normalizeMeta(m){
  if (!m || typeof m!=='object') return null;
  const title = toStr(typeof m.title==='string' ? m.title : null);
  const header_lines = Array.isArray(m.header_lines) ? m.header_lines.filter(x=>typeof x==='string' && x.trim()).map(x=>x.trim().slice(0,300)).slice(0,20) : [];
  const columns = Array.isArray(m.columns) ? m.columns.filter(c=>c && typeof c==='object').map(c=>({
    label: (typeof c.label==='string' && c.label.trim()) ? c.label.trim().slice(0,60) : '',
    key: KEYS.has(c.key) ? c.key : null
  })).filter(c=>c.label || c.key).slice(0,30) : [];
  const footer_rows = Array.isArray(m.footer_rows) ? m.footer_rows.filter(Array.isArray).map(r=>r.slice(0,30).map(cleanCell)).filter(r=>r.some(v=>v!==null)).slice(0,20) : [];
  if (!title && !header_lines.length && !columns.length && !footer_rows.length) return null;
  return {title, header_lines, columns, footer_rows};
}
function fmt(k,v){
  if (v===null||v===undefined) return '';
  if (!NUMK.has(k)) return String(v);
  if (k==='qty') return v.toLocaleString('ko-KR',{minimumFractionDigits:2,maximumFractionDigits:2});
  if (k==='price') return v.toLocaleString('ko-KR',{minimumFractionDigits:1,maximumFractionDigits:1});
  return v.toLocaleString('ko-KR',{maximumFractionDigits:0});
}

// ---------- 엑셀 상자 ----------
function gname(i){ const b=state.books[i]; const n=(b && b.name||'').trim(); return n || ('장부'+(i+1)); }
function groups(){
  return state.books.map((b,i)=>({i, book:b, files:b.files, name:gname(i), rows:b.files.reduce((n,f)=>n+f.rows.length,0)}));
}
function isDemo(){ return state.files.some(f=>f.demo); }
function setBookCount(n){
  if (state.busy) return;
  n = Math.max(1, Math.min(MAX_BOOKS, n));
  if (isDemo()) clearAll();
  while (state.books.length<n) state.books.push(newBook());
  while (state.books.length>n){ if (!removeBook(state.books.length-1)) return; }
  renderAll();
}
function removeBook(i){
  const b=state.books[i]; if (!b || state.books.length<2) return false;
  if (b.files.length && !window.confirm('엑셀 '+(i+1)+'('+gname(i)+')에 넣은 사진 '+b.files.length+'장도 함께 빠집니다. 뺄까요?')) return false;
  b.files.forEach(revoke);
  state.books.splice(i,1);
  if (state.active>=state.books.length) state.active=state.books.length-1;
  if (state.cur>=state.books.length) state.cur=state.books.length-1;
  return true;
}

// ---------- 사진 목록 ----------
const sortByName = (a,b)=> a.name.localeCompare(b.name,'ko',{numeric:true});
function revoke(f){ if (f && f.url){ try{ URL.revokeObjectURL(f.url); }catch(e){} } }
function addFiles(list, bi){
  if (state.busy) return;
  if (isDemo()) clearAll();
  if (bi===undefined || !state.books[bi]) bi = Math.min(state.active, state.books.length-1);
  const batch=[];
  for (const f of Array.from(list)){
    if (!/^image\//.test(f.type)) continue;
    let url=''; try{ url = URL.createObjectURL(f); }catch(e){}
    batch.push({id:state.nextId++, file:f, name:f.name, url, status:'idle', rows:[], err:'', chars:0});
  }
  if (!batch.length){ setStatus('PNG, JPG 같은 사진 파일만 올릴 수 있습니다.'); return; }
  batch.sort(sortByName);
  state.books[bi].files.push(...batch);  // 새로 고른 사진은 그 엑셀 목록 맨 뒤에 붙인다
  state.active = bi;
  setStatus('엑셀 '+(bi+1)+'('+gname(bi)+')에 '+batch.length+'장을 넣었습니다.');
  renderAll();
}
function removeFile(bi,k){
  const b=state.books[bi], f=b && b.files[k]; if (!f) return;
  revoke(f); b.files.splice(k,1); renderAll();
}
function move(bi,k,d){
  const fs=state.books[bi].files, j=k+d;
  if (j>=0 && j<fs.length){ [fs[k],fs[j]]=[fs[j],fs[k]]; renderAll(); return; }
  // 맨 위/맨 아래에서 더 누르면 이웃 엑셀로 옮긴다
  const nb = bi+d; if (nb<0 || nb>=state.books.length) return;
  const [f]=fs.splice(k,1);
  if (d<0) state.books[nb].files.push(f); else state.books[nb].files.unshift(f);
  renderAll();
}
function clearAll(){
  state.files.forEach(revoke);
  state.books=[newBook()]; state.active=0; state.cur=0; state.res=[];
}
function resetAll(){
  const hasWork = state.files.some(f=>!f.demo) || state.files.some(f=>f.rows.length);
  if (hasWork && !window.confirm('올린 사진과 변환 결과를 모두 지우고 처음부터 다시 할까요?')) return;
  if (state.ctl) state.ctl.abort();
  clearAll();
  closeModal(); showView('input'); setStatus(''); $('#savemsg').textContent=''; $('#again').hidden=true; $('#again').textContent=''; $('#onlybad').checked=false;
  renderAll();
}

// ---------- 화면 전환 ----------
let view='input';
function showView(v, push){
  if (v===view) return;
  view=v;
  $('#inputView').hidden = v!=='input'; $('#resultView').hidden = v!=='result';
  if (push!==false){ try{ history.pushState({view:v}, '', v==='result' ? '#result' : location.pathname); }catch(e){} }
  window.scrollTo(0,0);
}
window.addEventListener('popstate',e=>{ showView((e.state && e.state.view) || (location.hash==='#result' && state.files.length ? 'result' : 'input'), false); });
function goBack(){
  if (history.state && history.state.view==='result') history.back(); else showView('input');
}

function renderProgress(){
  const ul=$('#plist'); ul.textContent='';
  const multi = state.books.length>1;
  state.books.forEach((b,bi)=>b.files.forEach((f,k)=>{
    const li=el('li', f.status==='error'?'err':'');
    if (multi) li.append(el('span','pbook','엑셀 '+(bi+1)));
    li.append(el('span','pname',(k+1)+'. '+f.name));
    const chip=el('span','chip');
    chip.textContent = f.status==='working' ? ('읽는 중…'+(f.chars?' ('+f.chars+'초)':''))
      : ({idle:'대기',done:'완료 ('+f.rows.length+'줄)',error:'오류'}[f.status]);
    chip.classList.toggle('err', f.status==='error'); chip.classList.toggle('done', f.status==='done'); chip.classList.toggle('work', f.status==='working');
    li.append(chip); f._chip=chip;
    if (f.err) li.append(el('p','msg err',f.err));
    ul.append(li);
  }));
  ul.hidden = !ul.children.length;
}
function renderLists(){ renderBooks(); renderProgress(); }

function renderBooks(){
  const wrap=$('#books'); wrap.textContent='';
  const editable = !state.busy && !isDemo(), n=state.books.length;
  wrap.classList.toggle('single', n===1); wrap.classList.toggle('multi', n>1);
  $('#bookcount').textContent=String(n);
  $('#bookminus').disabled = !editable || n<=1;
  $('#bookplus').disabled = !editable || n>=MAX_BOOKS;
  const total=state.files.length;
  $('#filecount').textContent = total ? ('사진 모두 '+total+'장') : '';
  state.books.forEach((b,bi)=>{
    const box=el('section','book'+(bi===state.active?' active':'')); box.dataset.book=String(bi);
    box.setAttribute('aria-label','엑셀 '+(bi+1));
    // 머리: 엑셀 번호, 파일 이름, 빼기
    const head=el('div','bhead');
    head.append(el('b',null,'엑셀 '+(bi+1)));
    const name=el('input'); name.type='text'; name.value=b.name; name.placeholder='장부'+(bi+1);
    name.setAttribute('aria-label','엑셀 '+(bi+1)+' 파일 이름');
    name.addEventListener('input',()=>{ b.name=name.value; b.asked=true; renderTabs(); renderSaveInfo(); });
    head.append(name, el('span','bsize', b.files.length+'장'));
    if (editable && n>1) head.append(btn('엑셀 빼기','엑셀 '+(bi+1)+' 빼기',()=>{ if (removeBook(bi)) renderAll(); },'bremove'));
    box.append(head);
    // 사진 넣는 칸: 사진이 없으면 크게, 사진을 넣은 뒤에는 목록 아래에 작게
    let drop=null;
    if (editable){
      const small = b.files.length>0;
      drop=el('label','bdrop'+(small?' small':''));
      const inp=el('input','bfile'); inp.type='file'; inp.accept='image/png,image/jpeg,image/webp'; inp.multiple=true;
      inp.setAttribute('aria-label','엑셀 '+(bi+1)+'에 사진 추가');
      inp.addEventListener('change',e=>{ addFiles(e.target.files, bi); e.target.value=''; });
      if (small) drop.append(inp, el('span','plus','＋'), el('strong',null,'사진 더 추가'));
      else drop.append(inp, el('span','plus','＋'), el('strong',null,'사진 추가'), el('small',null,'누르거나 사진을 여기로 끌어다 놓으세요'));
      // 상자 어디에 끌어다 놓아도 이 엑셀에 들어간다
      ['dragenter','dragover'].forEach(ev=>box.addEventListener(ev,e=>{ e.preventDefault(); e.stopPropagation(); box.classList.add('over'); }));
      box.addEventListener('dragleave',e=>{ if (!box.contains(e.relatedTarget)) box.classList.remove('over'); });
      box.addEventListener('drop',e=>{ e.preventDefault(); e.stopPropagation(); box.classList.remove('over');
        if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) addFiles(e.dataTransfer.files, bi); });
    }
    box.addEventListener('focusin',()=>{ if (state.active!==bi){ state.active=bi; document.querySelectorAll('.book').forEach(x=>x.classList.toggle('active', +x.dataset.book===bi)); } });
    // 목록
    const ul=el('ul','files');
    b.files.forEach((f,k)=>ul.append(renderItem(f,bi,k,editable)));
    if (!b.files.length && !editable) ul.append(el('li','hint','사진 없음'));
    if (drop && !b.files.length) box.append(drop, ul); else { box.append(ul); if (drop) box.append(drop); }
    wrap.append(box);
  });
}
function renderItem(f,bi,k,editable){
  const li = el('li','item'+(f.url?'':' nothumb'));
  if (f.url){
    const t = btn('', '원본 크게 보기: '+f.name, ()=>openModal(f,-1), 'thumb');
    const im = el('img'); im.src=f.url; im.alt=''; t.append(im); li.append(t);
  }
  const meta = el('div','meta');
  meta.append(el('span','name',(k+1)+'. '+f.name));
  const chip = el('span','chip');
  chip.textContent = f.status==='working' ? ('읽는 중…'+(f.chars?' ('+f.chars+'초)':''))
    : ({idle:'대기',done:'완료 ('+f.rows.length+'줄)',error:'오류'}[f.status]);
  chip.classList.toggle('err', f.status==='error'); chip.classList.toggle('done', f.status==='done'); chip.classList.toggle('work', f.status==='working');
  meta.append(chip); li.append(meta); f._chip = chip;
  if (editable){
    const nb=state.books.length, last=state.books[bi].files.length-1;
    const ctl = el('span','ctl');
    const up = btn('↑', k===0 && bi>0 ? '엑셀 '+bi+'로 옮기기' : '위로', ()=>move(bi,k,-1)); up.disabled = k===0 && bi===0;
    const dn = btn('↓', k===last && bi<nb-1 ? '엑셀 '+(bi+2)+'로 옮기기' : '아래로', ()=>move(bi,k,1)); dn.disabled = k===last && bi===nb-1;
    const rm = btn('−','빼기: '+f.name,()=>removeFile(bi,k),'minus');
    ctl.append(up,dn,rm); li.append(ctl);
  }
  if (f.err) li.append(el('p','msg err',f.err));
  return li;
}

// ---------- 변환 ----------
function setProgress(pct, working){
  const bar=$('#progress'); bar.hidden = pct===null;
  if (pct===null) return;
  const fill=$('#barfill'); fill.style.width=pct+'%'; fill.classList.toggle('working', !!working);
}
// 변환을 시작할 때 아직 이름을 묻지 않은 엑셀의 이름을 받는다
function askNames(books){
  return new Promise(resolve=>{
    const wrap=$('#namedlg'), box=$('#dlgfields'); box.textContent='';
    const inputs=[];
    books.forEach(b=>{
      const bi=state.books.indexOf(b);
      const f=el('label','field');
      const t=el('input'); t.type='text'; t.value=b.name; t.placeholder='장부'+(bi+1); t.maxLength=80;
      f.append(el('span',null, books.length>1 || state.books.length>1 ? '엑셀 '+(bi+1)+' 이름' : '엑셀 이름'), t,
               el('small',null,'사진 '+b.files.length+'장 · 예: 거래처 이름, 2026년 11월'));
      box.append(f); inputs.push([b,t]);
    });
    const prev=document.activeElement;
    const close=(ok)=>{
      wrap.hidden=true; $('#nameform').onsubmit=null; $('#dlgcancel').onclick=null; document.removeEventListener('keydown',onKey,true);
      if (ok) inputs.forEach(([b,t])=>{ b.name=t.value.trim(); b.asked=true; });
      if (prev && prev.focus) try{ prev.focus({preventScroll:true}); }catch(e){}
      resolve(ok);
    };
    const onKey=(e)=>{ if (e.key==='Escape'){ e.preventDefault(); e.stopPropagation(); close(false); } };
    $('#nameform').onsubmit=(e)=>{ e.preventDefault(); close(true); };
    $('#dlgcancel').onclick=()=>close(false);
    document.addEventListener('keydown',onKey,true);
    wrap.hidden=false; inputs[0][1].focus(); inputs[0][1].select();
  });
}
async function convertAll(){
  if (state.busy) return;
  if (!getCode()){ showCodeField(true,true); setStatus('접속 코드를 먼저 입력하고 「저장」을 눌러 주세요.'); return; }
  const todo = state.files.filter(f=>!f.demo && f.status!=='done');
  if (!todo.length) return;
  const unnamed = state.books.filter(b=>!b.asked && b.files.some(f=>!f.demo && f.status!=='done'));
  if (unnamed.length){
    if (!(await askNames(unnamed))){ setStatus('변환을 시작하지 않았습니다. 준비가 되면 「변환 시작」을 눌러 주세요.'); return; }
    renderBooks();
  }
  state.busy=true; state.ctl=new AbortController();
  showView('result'); $('#savemsg').textContent='';
  updateButtons(); renderLists(); renderResult();
  let fatal=false, doneNow=0, serverFails=0, stoppedEarly=false, cancelled=false, badCode=false;
  for (let n=0; n<todo.length; n++){
    const f = todo[n];
    f.status='working'; f.err=''; f.chars=0; renderLists();
    setProgress(n/todo.length*100, true);
    setStatus((n+1)+'/'+todo.length+'번째 사진을 읽는 중입니다. 화면을 닫지 말고 기다려 주세요.');
    const t0 = Date.now();
    // 1초마다 목록 전체를 다시 그리지 않고 상태 글자만 바꾼다 (이름 입력 중 커서가 튀지 않게)
    const timer = setInterval(()=>{ f.chars = Math.round((Date.now()-t0)/1000); if (f._chip) f._chip.textContent='읽는 중… ('+f.chars+'초)'; }, 1000);
    try{
      const fd = new FormData(); fd.append('file', f.file, f.name);
      const resp = await fetch('/api/transcribe', {method:'POST', body:fd, headers:{'X-Access-Code':getCode()}, signal:state.ctl.signal});
      let body = null; try{ body = await resp.json(); }catch(_){}
      if (!resp.ok){
        const err = new Error('http '+resp.status);
        err.code = resp.status===401 ? 'unauthorized' : resp.status===429 ? 'rate_limited' : 'upstream_error';
        err.detail = (body && typeof body.detail==='string') ? body.detail : '';
        err.status = resp.status;
        throw err;
      }
      f.rows = normalizeRows(body && body.rows);
      f.meta = normalizeMeta(body && body.meta);
      if (!f.rows.length){ f.status='error'; f.err='표에서 읽은 줄이 없습니다. 표가 잘 보이는 사진인지 확인해 주세요.'; }
      else { f.status='done'; doneNow++; }
      serverFails=0;
    }catch(e){
      const code = (e && e.name==='AbortError') ? 'cancelled' : (e && e.code) ? e.code : (e && e.name==='TypeError') ? 'network' : 'upstream_error';
      if (code==='cancelled'){ f.status='idle'; f.err=''; fatal=true; cancelled=true; }
      else {
        f.status='error'; f.err=(e && e.detail) || copyFor(code); if (FATAL.has(code)) fatal=true;
        // 서버 쪽 오류가 연달아 나면 같은 원인일 가능성이 커서 나머지 사진은 보내지 않는다
        if (e && e.status>=500){ serverFails++; if (serverFails>=2){ fatal=true; stoppedEarly=true; } } else serverFails=0;
        if (code==='unauthorized'){ forgetCode(); badCode=true; }
      }
    }finally{ clearInterval(timer); }
    if (!state.files.includes(f)) break;  // 처음부터 다시를 누른 경우
    renderLists(); renderResult();
    if (fatal) break;
  }
  state.busy=false; state.ctl=null;
  setProgress(null);
  const done = state.files.filter(f=>f.status==='done').length;
  const failed = state.files.some(f=>f.status==='error');
  const left = state.files.filter(f=>!f.demo && f.status==='idle').length;
  if (!state.files.length) setStatus('');
  else if (badCode){ showView('input'); setStatus('접속 코드가 맞지 않아 변환하지 못했습니다. 접속 코드를 다시 입력하고 「저장」을 누른 뒤 「변환 시작」을 눌러 주세요.'); }
  else if (stoppedEarly) setStatus('같은 오류가 연달아 나서 나머지 사진은 보내지 않고 멈췄습니다. 사진 옆의 오류 번호를 관리자에게 알려 주세요.');
  else if (cancelled) setStatus('중지했습니다. 남은 사진 '+left+'장은 「← 사진 다시 고르기」에서 「변환 시작」을 누르면 이어서 읽습니다.');
  else if (state.files.length) setStatus(done ? ('변환이 끝났습니다. 아래 표를 확인하세요.'+(failed?' 오류가 난 사진은 「← 사진 다시 고르기」에서 「변환 시작」을 다시 누르면 다시 읽습니다.':'')) : '');
  renderAll();
}

// ---------- 결과 표 ----------
const COLDEFS = [
  {k:'date',l:'날짜',w:'6rem'},{k:'gubun',l:'구분',w:'2.9rem'},{k:'account',l:'계정과목',w:'4.6rem'},
  {k:'desc',l:'적요',w:'11rem'},{k:'qty',l:'수량',w:'3.9rem',n:1},{k:'price',l:'단가',w:'5.6rem',n:1},
  {k:'amount',l:'금액',w:'5.6rem',n:1},{k:'tax',l:'세액',w:'5rem',n:1},{k:'txn',l:'거래금액',w:'5.8rem',n:1},
  {k:'paid',l:'결제액',w:'5.8rem',n:1},{k:'balance',l:'잔액',w:'6.2rem',n:1}
];
function groupItems(g){
  const out=[]; if (!g) return out;
  for (const f of g.files) f.rows.forEach((r,j)=>out.push({row:r,file:f,first:j===0,last:j===f.rows.length-1}));
  return out;
}
// 엑셀 하나의 장부 모양: 첫 사진에서 읽은 제목·머리 줄·열 이름을 쓴다 (사용자가 정한 이름은 파일 이름에만 쓴다)
function groupMeta(g){
  const f = g && g.files.find(x=>x.meta && x.rows.length);
  return f ? f.meta : null;
}
// 화면·엑셀에 쓸 열: 사진에 인쇄된 열 순서와 이름. 없으면 기본 열
function displayCols(g, rows){
  const m = groupMeta(g);
  if (m && m.columns.length){
    const used=new Set();
    return m.columns.map(c=>{
      if (c.key && !used.has(c.key)){
        used.add(c.key);
        const d=COLDEFS.find(x=>x.k===c.key);
        return Object.assign({}, d, {l: c.label || d.l, label: c.label || d.l});
      }
      return {k:'x:'+c.label, l:c.label, label:c.label, w:'6rem', extra:c.label};
    });
  }
  return visibleCols(rows).map(c=>Object.assign({}, c, {label:c.l}));
}
function cellValue(row,c){ return c.extra ? (row.extra ? row.extra[c.extra] : null) : row[c.k]; }
function cellText(row,c){
  const v=cellValue(row,c);
  if (v===null || v===undefined) return '';
  if (c.extra) return typeof v==='number' ? v.toLocaleString('ko-KR') : String(v);
  return fmt(c.k, v);
}
function curGroup(){ const gs=groups(); if (state.cur>=gs.length) state.cur=Math.max(0,gs.length-1); return gs[state.cur]; }
let cellRefs=[];
function visibleCols(rows){
  return COLDEFS.filter(c=> !['qty','price','amount','tax'].includes(c.k) || rows.some(r=>r[c.k]!==null && r[c.k]!==undefined));
}
function renderResult(){
  const has = state.files.some(f=>f.rows.length>0);
  $('#rempty').hidden = has; $('#result').hidden = !has;
  if (!has){
    $('#rempty').firstElementChild.textContent = state.busy ? '장부를 읽는 중입니다' : '아직 결과가 없습니다';
    $('#rempty').lastElementChild.textContent = state.busy ? '첫 사진의 결과가 나오면 여기에 표가 나옵니다. 화면을 닫지 말고 기다려 주세요.'
      : '「← 사진 다시 고르기」를 눌러 사진을 확인한 뒤 「변환 시작」을 눌러 주세요.';
  }
  $('#tools').hidden = !(has && state.files.some(f=>f.demo));
  renderTable();
}
function renderTable(){
  const g = curGroup(), items = groupItems(g), rows = items.map(x=>x.row);
  const tbl = $('#tbl'); tbl.textContent=''; cellRefs=[];
  $('#tablewrap').hidden = !rows.length;
  if (rows.length){
    const cols = displayCols(g, rows);
    const thead = tbl.createTHead().insertRow();
    const th0=el('th',null,'번호'); thead.append(th0);
    cols.forEach(c=>{ const th=el('th',null,c.l); th.style.minWidth=c.w; thead.append(th); });
    thead.append(el('th'));
    const tb = tbl.createTBody();
    items.forEach(({row,file,first,last},i)=>{
      const tr = tb.insertRow(); tr.className='data'; const inputs={};
      if (first && i>0) tr.classList.add('pagebreak');  // 사진이 바뀌는 곳
      const no=tr.insertCell(); no.className='no'; no.textContent=String(i+1);
      cols.forEach(c=>{
        const td = tr.insertCell(); const inp=document.createElement('input');
        inp.type='text'; inp.value=cellText(row,c); inp.setAttribute('aria-label',c.l+' '+(i+1)+'번째 줄');
        if (c.n || (c.extra && typeof cellValue(row,c)==='number')) inp.className='num';
        inp.addEventListener('focus',()=>markRow(i));
        inp.addEventListener('keydown',e=>{
          if (e.key!=='Enter' || e.isComposing) return;
          e.preventDefault(); inp.dispatchEvent(new Event('change'));
          moveVert(i, c.k, e.shiftKey ? -1 : 1);
        });
        inp.addEventListener('change',()=>{
          if (c.extra){ const v=toStr(inp.value); row.extra=row.extra||{}; if (v===null) delete row.extra[c.extra]; else row.extra[c.extra]=v; inp.value=v||''; }
          else if (NUMK.has(c.k)){ const v=toNum(inp.value); row[c.k]=v; inp.value=fmt(c.k,v); }
          else { row[c.k]=toStr(inp.value); inp.value=row[c.k]||''; }
          refreshChecks();
        });
        td.append(inp); inputs[c.k]=inp;
      });
      const act=tr.insertCell(); act.className='act';
      if (file.url) act.append(btn('원본',(i+1)+'번째 줄의 원본 사진 보기',()=>openModal(file,row)));
      act.append(btn('✕',(i+1)+'번째 줄 지우기',()=>{ file.rows.splice(file.rows.indexOf(row),1); renderAll(); }));
      // 검산 안내는 표 폭을 넓히지 않도록 빨간 줄 바로 아래 한 줄로 보여 준다
      const nr = tb.insertRow(); nr.className='noterow'; nr.hidden=true;
      const note = nr.insertCell(); note.colSpan = cols.length+2;
      cellRefs.push({tr,inputs,note,nr,file,row});
      // 사진 아래쪽에 인쇄된 합계 줄 등은 그 사진의 마지막 줄 뒤에 그대로 (고치지 않는 회색 줄)
      if (last && file.meta && file.meta.footer_rows.length && cols.some(c=>c.label!==undefined)){
        const m=groupMeta(g), same = m && file.meta.columns.length===cols.length;
        if (same) file.meta.footer_rows.forEach(fr=>{
          const t=tb.insertRow(); t.className='footrow'; t.insertCell().className='no';
          cols.forEach((c,ci)=>{ const v=fr[ci]; const td=t.insertCell(); td.textContent = v===null||v===undefined ? '' : (typeof v==='number' ? v.toLocaleString('ko-KR') : String(v)); if (typeof v==='number' || /^-?[\d,]+(\.\d+)?$/.test(String(v||''))) td.className='num'; });
          t.insertCell();
        });
      }
    });
  }
  renderLedgerHead(g);
  curRow=-1;
  refreshChecks();
}
function renderLedgerHead(g){
  const box=$('#ledgerhead'); box.textContent='';
  const m=groupMeta(g);
  box.hidden = !m || (!m.title && !m.header_lines.length);
  if (box.hidden) return;
  if (m.title) box.append(el('strong',null,m.title));
  m.header_lines.forEach(t=>box.append(el('span',null,t)));
}
let curRow=-1;
function markRow(i){
  if (curRow>=0 && cellRefs[curRow]) cellRefs[curRow].tr.classList.remove('cur');
  curRow=i; if (cellRefs[i]) cellRefs[i].tr.classList.add('cur');
}
function moveVert(i,k,d){
  for (let j=i+d; j>=0 && j<cellRefs.length; j+=d){
    const r=cellRefs[j]; if (r.tr.hidden) continue;
    const t=r.inputs[k]; if (t){ t.focus(); t.select(); } return;
  }
}
function setStep(hasRows, flagged){
  const n = !hasRows ? 1 : (flagged ? 2 : 3);
  document.querySelectorAll('#steps li').forEach(li=>{
    const s=+li.dataset.s; li.classList.toggle('on', s===n); li.classList.toggle('done', s<n);
  });
}
function checkAll(){
  // 엑셀(묶음)마다 따로 검산한다
  state.res = groups().map(g=>{
    const rows = groupItems(g).map(x=>x.row);
    let res = {issues:rows.map(()=>[]), flagged:0, total:rows.length};
    try{ if (rows.length) res = verifyRows(rows); }catch(e){ console.error(e); }
    return res;
  });
}
function refreshChecks(){
  checkAll();
  const g = curGroup(), res = state.res[state.cur] || {issues:[],flagged:0,total:0};
  const rows = groupItems(g).map(x=>x.row);
  if (!res.flagged) $('#onlybad').checked = false;
  const onlyBad = $('#onlybad').checked;
  $('#tbl').classList.toggle('onlybad', onlyBad);
  cellRefs.forEach((ref,i)=>{
    const iss=res.issues[i]||[]; const bad=new Set(); iss.forEach(x=>(x.fields||[]).forEach(k=>bad.add(k)));
    ref.tr.classList.toggle('bad', iss.length>0);
    ref.tr.hidden = onlyBad && iss.length===0;
    ref.nr.hidden = !iss.length;
    for (const k in ref.inputs) ref.inputs[k].classList.toggle('cell-bad', bad.has(k));
    ref.note.textContent = iss.map(x=>x.msg).join(' / ');
  });
  const v=$('#verdict');
  if (!rows.length){
    v.className='verdict none';
    $('#vtext').textContent='이 엑셀에 들어갈 사진이 아직 변환되지 않았습니다. 「← 사진 다시 고르기」에서 사진을 넣고 「변환 시작」을 눌러 주세요.';
  } else {
    v.className='verdict '+(res.flagged?'bad':'ok');
    $('#vtext').textContent = res.flagged
      ? ('검산이 맞지 않는 줄이 '+res.flagged.toLocaleString('ko-KR')+'개 있습니다. 빨간 줄의 숫자를 원본 사진과 비교해 고쳐 주세요.')
      : '모든 줄이 검산을 통과했습니다. 다만 품목 이름은 검산되지 않으니 원본과 한 번 훑어보세요.';
  }
  $('#nextbad').hidden = !res.flagged; $('#onlybadwrap').hidden = !res.flagged;
  const t=$('#tiles'); t.textContent='';
  const mk=(n,l,cls)=>{ const d=el('div','tile '+(cls||'')); d.append(el('b',null,n), el('span',null,l)); t.append(d); };
  t.hidden = !rows.length;
  if (rows.length){
    mk(rows.length.toLocaleString('ko-KR'),'옮긴 줄 수');
    mk(res.flagged.toLocaleString('ko-KR'), res.flagged? '확인이 필요한 줄':'확인이 필요한 줄 (모두 통과)', res.flagged?'bad':'good');
    mk(g.files.filter(f=>f.rows.length).length.toLocaleString('ko-KR'),'사진 수');
  }
  const total = state.res.reduce((n,r)=>n+r.flagged,0);
  setStep(state.files.some(f=>f.rows.length), total);
  renderTabs(); renderSaveInfo(); updateButtons();
}
function renderTabs(){
  const gs = groups(), tabs=$('#tabs'); tabs.textContent='';
  tabs.hidden = gs.length<2;
  if (gs.length<2) return;
  gs.forEach(g=>{
    const r = state.res[g.i] || {flagged:0};
    const b = btn('', null, ()=>{ state.cur=g.i; $('#onlybad').checked=false; renderTable(); });
    b.setAttribute('role','tab'); b.setAttribute('aria-selected', String(g.i===state.cur));
    b.append(document.createTextNode('엑셀 '+(g.i+1)+' · '+g.name+' ('+(g.rows? g.rows+'줄' : '변환 전')+')'));
    if (g.rows){ const s=el('span','badge'+(r.flagged?'':' ok'), r.flagged? '확인 '+r.flagged : '통과'); b.append(s); }
    tabs.append(b);
  });
}
let badPtr=-1;
function gotoNextBad(){
  const bad = cellRefs.filter(r=>r.tr.classList.contains('bad') && !r.tr.hidden);
  if (!bad.length) return;
  badPtr = (badPtr+1) % bad.length;
  const r = bad[badPtr];
  r.tr.scrollIntoView({block:'center', behavior:reduceMotion?'auto':'smooth'});
  const inp = Object.values(r.inputs).find(i=>i.classList.contains('cell-bad')) || Object.values(r.inputs)[0];
  if (inp) inp.focus({preventScroll:true});
}

// ---------- 원본 사진 크게 보기 ----------
let lastFocus=null;
function openModal(file,row){
  if (!file || !file.url) return;
  const m=$('#modal'), img=$('#mimg'), body=$('#mbody');
  lastFocus=document.activeElement;
  $('#mname').textContent=(state.files.indexOf(file)+1)+'번째 사진: '+file.name;
  const pos = row && row!==-1 ? file.rows.indexOf(row) : -1, n=file.rows.length;
  m.classList.toggle('fit', pos<0);
  $('#mzoom').textContent = pos<0 ? '크게 보기' : '전체 보기';
  $('#mnote').hidden = pos<0;
  const jump=()=>{
    if (pos<0 || m.classList.contains('fit')){ body.scrollTop=0; return; }
    // 표 머리(사진 위쪽 약 10%)를 빼고 줄들이 고르게 놓였다고 보고 대략적인 위치로 옮긴다
    const H=img.clientHeight; if (!H) return;
    body.scrollTop = Math.max(0, H*(0.10 + 0.86*(pos+0.5)/Math.max(n,1)) - body.clientHeight/2);
  };
  m.hidden=false;
  if (img.getAttribute('src')!==file.url){ img.onload=jump; img.src=file.url; } else jump();
  $('#mclose').focus();
}
function closeModal(){
  const m=$('#modal'); if (m.hidden) return;
  m.hidden=true;
  if (lastFocus && lastFocus.focus) try{ lastFocus.focus({preventScroll:true}); }catch(e){}
}
function toggleZoom(){
  const m=$('#modal'); m.classList.toggle('fit');
  $('#mzoom').textContent = m.classList.contains('fit') ? '크게 보기' : '전체 보기';
}

// ---------- 저장·복사 ----------
function safeFileName(name){
  const s = String(name||'').replace(/[\\/:*?"<>|\u0000-\u001f]/g,'_').replace(/^[.\s]+|[.\s]+$/g,'').slice(0,80);
  return s || '장부';
}
// 엑셀에 넣을 행: 사진마다 데이터 줄, 그 뒤에 그 사진의 합계 줄(_raw). 검산 안내는 넣지 않는다.
function exportRows(gi){
  const g = groups()[gi]; const out=[];
  const m = groupMeta(g), ncols = m ? m.columns.length : 0;
  if (!g) return out;
  for (const f of g.files){
    f.rows.forEach(r=>out.push(Object.assign({}, r)));
    if (f.rows.length && f.meta && ncols && f.meta.columns.length===ncols) f.meta.footer_rows.forEach(fr=>out.push({_raw:fr.slice()}));
  }
  return out;
}
function sheetNameFor(m){
  const t = m && m.title ? m.title.replace(/\s+/g,'') : '';
  return t || '거래원장';
}
function download(bytes, filename){
  const blob = new Blob([bytes], {type:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'});
  const url = URL.createObjectURL(blob);
  const a = el('a'); a.href=url; a.download=filename;
  document.body.append(a); a.click(); a.remove(); setTimeout(()=>URL.revokeObjectURL(url), 5000);
}
function buildFor(g){
  const m = groupMeta(g);
  return buildXlsx(exportRows(g.i), {
    sheetName: sheetNameFor(m),
    title: m ? m.title : null,                      // 사진에 인쇄된 장부 제목 (사용자가 정한 이름이 아님)
    headerLines: m ? m.header_lines : [],           // 사진의 거래처·기간 등 머리 줄
    columnSpec: m && m.columns.length ? m.columns : null
  });
}
function saveGroups(list){
  // 브라우저는 클릭과 함께 바로 시작한 다운로드만 막지 않으므로, 파일을 모두 먼저 만든 뒤 기다리지 않고 연달아 내려받는다
  const m=$('#savemsg'); m.className='msg'; m.textContent=''; $('#again').hidden=true; $('#again').textContent='';
  checkAll();
  const used=new Set(); let flagged=0; const made=[];
  try{
    for (const g of list){
      let fn = safeFileName(g.name), k=2;
      while (used.has(fn)) fn = safeFileName(g.name)+'('+(k++)+')';
      used.add(fn);
      made.push({g, fn:fn+'.xlsx', bytes:buildFor(g)});
      flagged += (state.res[g.i]||{flagged:0}).flagged;
    }
  }catch(e){
    console.error(e);
    m.className='msg err'; m.textContent='저장하지 못했습니다. 「표 복사」를 눌러 엑셀에 붙여넣어 주세요.';
    return;
  }
  made.forEach(x=>download(x.bytes, x.fn));
  m.className='msg ok';
  m.textContent = made.length+'개 파일을 저장했습니다: '+made.map(x=>x.fn).join(', ')+'. 다운로드 폴더를 확인하세요.'
    + (flagged ? ' 화면에 아직 확인이 필요한 빨간 줄 '+flagged+'개가 남아 있습니다.' : '');
  if (made.length>1){
    // 브라우저가 두 번째 파일부터 막았을 때를 위해 하나씩 받는 버튼도 둔다
    const box=$('#again'); box.append(el('span','hint','파일이 다 안 받아졌다면 하나씩 눌러 받으세요:'));
    made.forEach(x=>box.append(btn(x.fn+' 받기', null, ()=>download(buildFor(groups()[x.g.i]||x.g), x.fn))));
    box.hidden=false;
  }
}
function renderSaveInfo(){
  const gs=groups(), g=curGroup();
  const ready = gs.filter(x=>x.rows>0);
  const inp = $('#fnameinput');
  $('#fname').hidden = !g;
  if (g && document.activeElement!==inp){ inp.value = g.book.name; inp.placeholder = '장부'+(g.i+1); }
  $('#save').textContent = gs.length>1 ? '이 엑셀만 저장' : '엑셀 파일로 저장';
  $('#save').classList.toggle('primary', gs.length<2);
  $('#saveall').hidden = gs.length<2;
  $('#saveall').textContent = '엑셀 '+ready.length+'개 모두 저장';
  $('#saveall').disabled = !ready.length;
}
async function copyTable(){
  const m=$('#savemsg'); const g=curGroup(); const rows=exportRows(state.cur); const cols=displayCols(g, rows.filter(r=>!r._raw));
  const clean=v=>v===null||v===undefined?'':String(v).replace(/[\t\r\n]+/g,' ');
  const head=cols.map(c=>c.l).join('\t');
  const body=rows.map(r=> r._raw ? cols.map((c,ci)=>clean(r._raw[ci])).join('\t') : cols.map(c=>clean(cellValue(r,c))).join('\t')).join('\n');
  try{ await navigator.clipboard.writeText(head+'\n'+body); m.className='msg ok'; m.textContent='지금 보고 있는 표를 복사했습니다. 엑셀에서 붙여넣기(Ctrl+V) 하세요.'; }
  catch(e){ m.className='msg err'; m.textContent='복사하지 못했습니다. 이 화면에서는 클립보드를 쓸 수 없습니다.'; }
}

// ---------- 예시 ----------
async function loadDemo(url,label){
  if (state.busy) return;
  try{
    const r = await fetch(url); const data = normalizeRows(await r.json());
    clearAll();
    state.books[0].name='예시 장부';
    state.books[0].files=[{id:state.nextId++, name:label, status:'done', rows:data, err:'', demo:true}];
    renderAll(); showView('result');
    setStatus('예시 데이터입니다. 칸을 고치거나 「오류 하나 넣어 보기」를 눌러 검산을 확인해 보세요.');
  }catch(e){ setStatus('예시를 불러오지 못했습니다. 잠시 뒤 다시 눌러 주세요.'); }
}
function breakOne(){
  const items=groupItems(curGroup()); if (!items.length) return;
  const cand = items.find((x,i)=> i>2 && x.row.amount!==null) || items.find((x,i)=> i>2 && x.row.txn!==null) || items[0];
  const k = cand.row.amount!==null ? 'amount' : 'txn';
  cand.row[k] = (cand.row[k]||0) + 1000; renderTable();
  setStatus('한 칸의 숫자를 일부러 1,000 올렸습니다. 빨간 줄과 안내 문구를 확인해 보세요.');
}

// ---------- 공통 ----------
function setStatus(t){ $('#status').textContent=t; $('#istatus').textContent=t; }
function updateButtons(){
  const pending = state.files.filter(f=>!f.demo && f.status!=='done').length;
  $('#go').disabled = state.busy || !pending;
  $('#go').textContent = state.busy ? '변환 중…' : (pending ? ('변환 시작 ('+pending+'장)') : '변환 시작');
  $('#stop').disabled = !state.busy;
  $('#reset').disabled = !state.files.length;
  $('#toresult').hidden = state.busy || !state.files.some(f=>f.rows.length);
  const hasRows = groupItems(curGroup()).length>0;
  $('#save').disabled = !hasRows; $('#copy').disabled = !hasRows;
}
function renderAll(){
  if (state.cur>=state.books.length) state.cur=Math.max(0,state.books.length-1);
  if (state.active>=state.books.length) state.active=Math.max(0,state.books.length-1);
  renderLists(); renderResult(); updateButtons();
}

$('#back').onclick=goBack;
$('#fnameinput').addEventListener('input',e=>{ const g=curGroup(); if (!g) return; g.book.name=e.target.value; g.book.asked=true; renderTabs(); renderBooks(); });
$('#toresult').onclick=()=>showView('result');
$('#bookminus').onclick=()=>setBookCount(state.books.length-1);
$('#bookplus').onclick=()=>setBookCount(state.books.length+1);
const left=$('#left');
['dragenter','dragover'].forEach(ev=>left.addEventListener(ev,e=>{ e.preventDefault(); if (!state.busy) left.classList.add('over'); }));
['dragleave','drop'].forEach(ev=>left.addEventListener(ev,e=>{ if (ev==='dragleave' && left.contains(e.relatedTarget)) return; e.preventDefault(); left.classList.remove('over'); }));
left.addEventListener('drop',e=>{ if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) addFiles(e.dataTransfer.files); });
document.addEventListener('paste',e=>{
  const fs = e.clipboardData && e.clipboardData.files;
  if (fs && fs.length && !state.busy) addFiles(fs);
});
document.addEventListener('keydown',e=>{ if (e.key==='Escape') closeModal(); });
$('#go').onclick=convertAll;
$('#stop').onclick=()=>{ if (state.ctl) state.ctl.abort(); };
$('#reset').onclick=resetAll;
$('#save').onclick=()=>{ const g=curGroup(); if (g) saveGroups([g]); };
$('#saveall').onclick=()=>saveGroups(groups().filter(g=>g.rows>0));
$('#copy').onclick=copyTable;
$('#demo1').onclick=()=>loadDemo('demo_detail.json','예시: 품목 상세형 장부');
$('#demo2').onclick=()=>loadDemo('demo_summary.json','예시: 거래 요약형 장부');
$('#breakit').onclick=breakOne;
$('#nextbad').onclick=gotoNextBad;
$('#onlybad').onchange=refreshChecks;
$('#codechange').onclick=()=>{ $('#code').value=''; codeMsg('새 접속 코드를 입력하고 「저장」을 눌러 주세요.'); showCodeField(true,true); };
$('#codesave').onclick=saveCode;
$('#code').addEventListener('keydown',e=>{ if (e.key==='Enter' && !e.isComposing){ e.preventDefault(); saveCode(); } });
$('#mzoom').onclick=toggleZoom; $('#mimg').onclick=toggleZoom; $('#mclose').onclick=closeModal;
$('#modal').addEventListener('click',e=>{ if (e.target===e.currentTarget) closeModal(); });

(function init(){
  const saved = savedCode();
  if (saved){ $('#code').value = saved; showCodeField(false); } else { showCodeField(true,false); }
  try{ history.replaceState({view:'input'}, '', location.pathname); }catch(e){}
  renderAll();
})();
})();
