(function(){
'use strict';
const $ = (s)=>document.querySelector(s);
const state = { files:[], ctl:null, busy:false, nextId:1, lastRes:null };
const reduceMotion = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;

const ERR_COPY = {
  unauthorized:'접속 코드가 맞지 않습니다. 위의 접속 코드 칸에 다시 입력해 주세요.',
  rate_limited:'요청이 너무 잦거나 오늘 사용 한도에 도달했습니다. 잠시 뒤 다시 눌러 주세요.',
  network:'서버에 연결하지 못했습니다. 인터넷 연결을 확인하고, 1분 뒤 「변환 시작」을 다시 눌러 주세요.',
  upstream_error:'일시적인 오류입니다. 잠시 뒤 「변환 시작」을 다시 눌러 주세요.'
};
const FATAL = new Set(['unauthorized','rate_limited','network']);
const copyFor = (c)=> ERR_COPY[c] || ERR_COPY.upstream_error;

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

// ---------- 숫자 처리 ----------
const NUMK = new Set(['qty','price','amount','tax','txn','paid','balance']);
function toNum(v){
  if (v===null || v===undefined || v==='') return null;
  if (typeof v==='number') return Number.isFinite(v)?v:null;
  const n = Number(String(v).replace(/[,\s원]/g,''));
  return Number.isFinite(n)?n:null;
}
function toStr(v){ return (v===null||v===undefined||v==='')?null:String(v).trim(); }
function normalizeRows(data){
  const arr = Array.isArray(data) ? data : (data && Array.isArray(data.rows) ? data.rows : []);
  return arr.filter(r=>r && typeof r==='object').map(r=>({
    date:toStr(r.date), gubun:toStr(r.gubun), account:toStr(r.account), desc:toStr(r.desc),
    qty:toNum(r.qty), price:toNum(r.price), amount:toNum(r.amount), tax:toNum(r.tax),
    txn:toNum(r.txn), paid:toNum(r.paid), balance:toNum(r.balance)
  }));
}
function fmt(k,v){
  if (v===null||v===undefined) return '';
  if (!NUMK.has(k)) return String(v);
  if (k==='qty') return v.toLocaleString('ko-KR',{minimumFractionDigits:2,maximumFractionDigits:2});
  if (k==='price') return v.toLocaleString('ko-KR',{minimumFractionDigits:1,maximumFractionDigits:1});
  return v.toLocaleString('ko-KR',{maximumFractionDigits:0});
}

// ---------- 파일 목록 ----------
const sortByName = (a,b)=> a.name.localeCompare(b.name,'ko',{numeric:true});
function dropDemo(){ state.files = state.files.filter(f=>!f.demo); }
function addFiles(list){
  dropDemo();
  for (const f of Array.from(list)){
    if (!/^image\//.test(f.type)) continue;
    let url=''; try{ url = URL.createObjectURL(f); }catch(e){}
    state.files.push({id:state.nextId++, file:f, name:f.name, url, status:'idle', rows:[], err:'', chars:0});
  }
  state.files.sort(sortByName);
  setStatus('');
  renderFiles(); renderTable(); updateButtons();
}
function removeFile(i){
  const f = state.files[i]; if (f && f.url){ try{ URL.revokeObjectURL(f.url); }catch(e){} }
  state.files.splice(i,1); renderFiles(); renderTable(); updateButtons();
}
function renderFiles(){
  const ul = $('#files'); ul.textContent='';
  $('#listempty').hidden = state.files.length>0;
  $('#filecount').textContent = state.files.length ? ('모두 '+state.files.length+'장') : '';
  state.files.forEach((f,i)=>{
    const li = document.createElement('li');
    if (f.url){
      const a=document.createElement('a'); a.className='thumb'; a.href=f.url; a.target='_blank'; a.rel='noopener';
      a.title='눌러서 원본 크게 보기'; a.setAttribute('aria-label',f.name+' 원본 크게 보기');
      const im=document.createElement('img'); im.src=f.url; im.alt=''; a.append(im); li.append(a);
    }
    const name = document.createElement('span'); name.className='name'; name.textContent = (i+1)+'. '+f.name;
    const chip = document.createElement('span'); chip.className='chip';
    const label = {idle:'대기',working:'읽는 중…',done:'완료 ('+f.rows.length+'줄)',error:'오류'}[f.status];
    chip.textContent = f.status==='working' && f.chars ? '읽는 중… ('+f.chars+'초)' : label;
    if (f.status==='error') chip.classList.add('err');
    if (f.status==='done') chip.classList.add('done');
    if (f.status==='working') chip.classList.add('work');
    li.append(name, chip);
    if (!f.demo && !state.busy){
      const up=document.createElement('button'); up.textContent='↑'; up.title='위로'; up.setAttribute('aria-label','위로'); up.disabled=i===0;
      up.onclick=()=>{ [state.files[i-1],state.files[i]]=[state.files[i],state.files[i-1]]; renderFiles(); renderTable(); };
      const dn=document.createElement('button'); dn.textContent='↓'; dn.title='아래로'; dn.setAttribute('aria-label','아래로'); dn.disabled=i===state.files.length-1;
      dn.onclick=()=>{ [state.files[i+1],state.files[i]]=[state.files[i],state.files[i+1]]; renderFiles(); renderTable(); };
      const rm=document.createElement('button'); rm.textContent='빼기'; rm.onclick=()=>removeFile(i);
      li.append(up,dn,rm);
    }
    if (f.err){ const e=document.createElement('span'); e.className='msg err'; e.style.margin='0'; e.textContent=f.err; li.append(e); }
    ul.append(li);
  });
}

// ---------- 변환 ----------
function setProgress(pct, working){
  const bar=$('#progress'); bar.hidden = pct===null;
  if (pct===null) return;
  const fill=$('#barfill'); fill.style.width=pct+'%'; fill.classList.toggle('working', !!working);
}
async function convertAll(){
  if (state.busy) return;
  if (!getCode()){ showCodeField(true,true); setStatus('접속 코드를 먼저 입력해 주세요.'); return; }
  const todo = state.files.filter(f=>!f.demo && f.status!=='done');
  if (!todo.length) return;
  state.busy=true; state.ctl=new AbortController();
  $('#stop').hidden=false; updateButtons(); renderFiles();
  let fatal=false, doneNow=0, serverFails=0, stoppedEarly=false;
  for (let n=0; n<todo.length; n++){
    const f = todo[n];
    f.status='working'; f.err=''; f.chars=0; renderFiles();
    setProgress(n/todo.length*100, true);
    setStatus((n+1)+'/'+todo.length+'번째 사진을 읽는 중입니다. 화면을 닫지 말고 기다려 주세요.');
    const t0 = Date.now();
    const timer = setInterval(()=>{ f.chars = Math.round((Date.now()-t0)/1000); renderFiles(); }, 1000);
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
      if (!f.rows.length){ f.status='error'; f.err='표에서 읽은 줄이 없습니다. 표가 잘 보이는 사진인지 확인해 주세요.'; }
      else { f.status='done'; doneNow++; }
      serverFails=0;
    }catch(e){
      const code = (e && e.name==='AbortError') ? 'cancelled' : (e && e.code) ? e.code : (e && e.name==='TypeError') ? 'network' : 'upstream_error';
      if (code==='cancelled'){ f.status='idle'; f.err=''; fatal=true; }
      else {
        f.status='error'; f.err=(e && e.detail) || copyFor(code); if (FATAL.has(code)) fatal=true;
        // 서버 쪽 오류가 연달아 나면 같은 원인일 가능성이 커서 나머지 사진은 보내지 않는다
        if (e && e.status>=500){ serverFails++; if (serverFails>=2){ fatal=true; stoppedEarly=true; } } else serverFails=0;
        if (code==='unauthorized') forgetCode();
      }
    }finally{ clearInterval(timer); }
    renderFiles(); renderTable();
    if (fatal) break;
  }
  state.busy=false; state.ctl=null; $('#stop').hidden=true;
  setProgress(null);
  const done = state.files.filter(f=>f.status==='done').length;
  const failed = state.files.some(f=>f.status==='error');
  if (stoppedEarly) setStatus('같은 오류가 연달아 나서 나머지 사진은 보내지 않고 멈췄습니다. 사진 옆의 오류 번호를 관리자에게 알려 주세요.');
  else setStatus(done ? ('변환이 끝났습니다. 아래에서 결과를 확인하세요.'+(failed?' 오류가 난 사진은 「변환 시작」을 다시 누르면 다시 읽습니다.':'')) : '');
  renderFiles(); updateButtons();
  if (doneNow && !$('#result').hidden) $('#result').scrollIntoView({behavior:reduceMotion?'auto':'smooth', block:'start'});
}

// ---------- 표 ----------
const COLDEFS = [
  {k:'date',l:'날짜',w:'6.8rem'},{k:'gubun',l:'구분',w:'3.2rem'},{k:'account',l:'계정과목',w:'5rem'},
  {k:'desc',l:'적요',w:'13.5rem'},{k:'qty',l:'수량',w:'4.5rem',n:1},{k:'price',l:'단가',w:'6rem',n:1},
  {k:'amount',l:'금액',w:'6.5rem',n:1},{k:'tax',l:'세액',w:'5.5rem',n:1},{k:'txn',l:'거래금액',w:'6.5rem',n:1},
  {k:'paid',l:'결제액',w:'6.5rem',n:1},{k:'balance',l:'잔액',w:'6.8rem',n:1}
];
function flat(){
  const out=[];
  for (const f of state.files) for (const r of f.rows) out.push({row:r,file:f});
  return out;
}
let cellRefs=[]; // [{tr, inputs:{k:input}, note:td}]
function visibleCols(rows){
  return COLDEFS.filter(c=> !['qty','price','amount','tax'].includes(c.k) || rows.some(r=>r[c.k]!==null && r[c.k]!==undefined));
}
function renderTable(){
  const items = flat(), rows = items.map(x=>x.row);
  const tbl = $('#tbl'); tbl.textContent=''; cellRefs=[];
  const has = rows.length>0;
  $('#result').hidden = !has; $('#savebar').hidden = !has;
  $('#tools').hidden = !(has && state.files.some(f=>f.demo));
  if (!has){ refreshChecks(); return; }
  const cols = visibleCols(rows);
  const thead = tbl.createTHead().insertRow();
  const th0=document.createElement('th'); th0.textContent='번호'; thead.append(th0);
  cols.forEach(c=>{ const th=document.createElement('th'); th.textContent=c.l; th.style.minWidth=c.w; thead.append(th); });
  const thn=document.createElement('th'); thn.textContent='검산'; thead.append(thn);
  thead.append(document.createElement('th'));
  const tb = tbl.createTBody();
  items.forEach(({row,file},i)=>{
    const tr = tb.insertRow(); const inputs={};
    const no=tr.insertCell(); no.className='no'; no.textContent=String(i+1);
    cols.forEach(c=>{
      const td = tr.insertCell(); const inp=document.createElement('input');
      inp.type='text'; inp.value=fmt(c.k,row[c.k]); inp.setAttribute('aria-label',c.l+' '+(i+1)+'번째 줄');
      if (c.n) inp.className='num';
      inp.dataset.r=String(i); inp.dataset.k=c.k;
      inp.addEventListener('focus',()=>showSource(i));
      inp.addEventListener('keydown',e=>{
        if (e.key!=='Enter' || e.isComposing) return;
        e.preventDefault(); inp.dispatchEvent(new Event('change'));
        moveVert(i, c.k, e.shiftKey ? -1 : 1);
      });
      inp.addEventListener('change',()=>{
        if (NUMK.has(c.k)){ const v=toNum(inp.value); row[c.k]=v; inp.value=fmt(c.k,v); }
        else { row[c.k]=toStr(inp.value); inp.value=row[c.k]||''; }
        refreshChecks();
      });
      td.append(inp); inputs[c.k]=inp;
    });
    const note=tr.insertCell(); note.className='note';
    const del=tr.insertCell(); del.className='del';
    const b=document.createElement('button'); b.textContent='✕'; b.title='이 줄 지우기'; b.setAttribute('aria-label',(i+1)+'번째 줄 지우기');
    b.onclick=()=>{ file.rows.splice(file.rows.indexOf(row),1); renderFiles(); renderTable(); updateButtons(); };
    del.append(b);
    cellRefs.push({tr,inputs,note,file,row});
  });
  $('#workarea').classList.toggle('has-viewer', state.files.some(f=>f.url));
  curRow=-1; showSource(-1);
  refreshChecks();
}
let curRow=-1;
function moveVert(i,k,d){
  for (let j=i+d; j>=0 && j<cellRefs.length; j+=d){
    const r=cellRefs[j]; if (r.tr.hidden) continue;
    const t=r.inputs[k]; if (t){ t.focus(); t.select(); } return;
  }
}
function showSource(i){
  if (curRow>=0 && cellRefs[curRow]) cellRefs[curRow].tr.classList.remove('cur');
  curRow=i;
  const ref=cellRefs[i], img=$('#vimg');
  if (ref) ref.tr.classList.add('cur');
  const f = ref && ref.file;
  if (f && f.url){
    const pos = f.rows.indexOf(ref.row), n = f.rows.length;
    const jump = ()=>{
      // 표 머리(사진 위쪽 약 10%)를 빼고 줄들이 고르게 놓였다고 보고 대략적인 위치로 옮긴다
      const body=$('#vbody'), H=img.clientHeight;
      if (!H || $('#viewer').classList.contains('fit')) return;
      const y = H*(0.10 + 0.86*(pos+0.5)/Math.max(n,1));
      body.scrollTop = Math.max(0, y - body.clientHeight/2);
    };
    if (img.getAttribute('src')!==f.url){ img.onload=jump; img.src=f.url; }
    img.hidden=false; $('#vempty').hidden=true;
    $('#vname').textContent=(state.files.indexOf(f)+1)+'번째 사진: '+f.name;
    jump();
  } else {
    img.hidden=true; img.removeAttribute('src'); $('#vempty').hidden=false;
    $('#vempty').textContent = f && f.demo ? '예시 데이터에는 원본 사진이 없습니다.' : '표의 줄을 누르면 그 줄이 있는 원본 사진이 여기에 나옵니다.';
    $('#vname').textContent='원본 사진';
  }
}
function toggleZoom(){
  const v=$('#viewer'); v.classList.toggle('fit');
  $('#vzoom').textContent = v.classList.contains('fit') ? '크게 보기' : '전체 보기';
  if (!v.classList.contains('fit')) showSource(curRow);
}
function setStep(rows, flagged){
  const n = !rows ? 1 : (flagged ? 2 : 3);
  document.querySelectorAll('#steps li').forEach(li=>{
    const s=+li.dataset.s; li.classList.toggle('on', s===n); li.classList.toggle('done', s<n);
  });
}
function refreshChecks(){
  const items = flat(), rows = items.map(x=>x.row);
  let res = {issues:rows.map(()=>[]), flagged:0, total:rows.length};
  try{ if (rows.length) res = verifyRows(rows); }catch(e){ console.error(e); }
  if (!res.flagged) $('#onlybad').checked = false;
  const onlyBad = $('#onlybad').checked;
  rows.forEach((_,i)=>{
    const ref=cellRefs[i]; if (!ref) return;
    const iss=res.issues[i]||[]; const bad=new Set(); iss.forEach(x=>(x.fields||[]).forEach(k=>bad.add(k)));
    ref.tr.classList.toggle('bad', iss.length>0);
    ref.tr.hidden = onlyBad && iss.length===0;
    for (const k in ref.inputs) ref.inputs[k].classList.toggle('cell-bad', bad.has(k));
    ref.note.textContent = iss.map(x=>x.msg).join(' / ');
  });
  state.lastRes = res;

  const v=$('#verdict');
  if (rows.length){
    v.className='verdict '+(res.flagged?'bad':'ok');
    $('#vtext').textContent = res.flagged
      ? ('검산이 맞지 않는 줄이 '+res.flagged.toLocaleString('ko-KR')+'개 있습니다. 빨간 줄의 숫자를 원본 사진과 비교해 고쳐 주세요.')
      : '모든 줄이 검산을 통과했습니다. 다만 품목 이름은 검산되지 않으니 원본과 한 번 훑어보세요.';
    $('#nextbad').hidden = !res.flagged; $('#onlybadwrap').hidden = !res.flagged;
  }
  const t=$('#tiles'); t.textContent='';
  const mk=(n,l,cls)=>{ const d=document.createElement('div'); d.className='tile '+(cls||''); const b=document.createElement('b'); b.textContent=n; const s=document.createElement('span'); s.textContent=l; d.append(b,s); t.append(d); };
  if (rows.length){
    mk(rows.length.toLocaleString('ko-KR'),'옮긴 줄 수');
    mk(res.flagged.toLocaleString('ko-KR'), res.flagged? '확인이 필요한 줄':'확인이 필요한 줄 (모두 통과)', res.flagged?'bad':'good');
    mk(state.files.filter(f=>f.rows.length).length.toLocaleString('ko-KR'),'사진 수');
  }
  setStep(rows.length, res.flagged);
  updateButtons();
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

// ---------- 저장·복사 ----------
function exportRows(){
  const items=flat(); const res=state.lastRes||{issues:[]};
  return items.map((x,i)=>Object.assign({}, x.row, {note:(res.issues[i]||[]).map(m=>m.msg).join(' / ')||null}));
}
async function saveXlsx(){
  const m=$('#savemsg'); m.className='msg'; m.textContent='';
  try{
    const bytes = buildXlsx(exportRows(), {sheetName:'거래원장', title:$('#title').value.trim()||null, period:null});
    const blob = new Blob([bytes], {type:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'});
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a'); a.href = url; a.download = '장부_변환결과.xlsx';
    document.body.append(a); a.click(); a.remove(); setTimeout(()=>URL.revokeObjectURL(url), 3000);
    const fl = state.lastRes ? state.lastRes.flagged : 0;
    m.className='msg ok';
    m.textContent = '저장했습니다. 다운로드 폴더를 확인하세요.' + (fl ? ' 아직 확인이 필요한 줄 '+fl+'개가 있어, 엑셀의 「검산」 칸에 표시해 두었습니다.' : '');
  }catch(e){
    m.className='msg err';
    m.textContent = '저장하지 못했습니다. 「표 복사」를 눌러 엑셀에 붙여넣어 주세요.';
  }
}
async function copyTable(){
  const m=$('#savemsg'); const rows=exportRows(); const cols=visibleCols(rows);
  const head=cols.map(c=>c.l).concat(['검산']).join('\t');
  const body=rows.map(r=>cols.map(c=>r[c.k]===null||r[c.k]===undefined?'':String(r[c.k]).replace(/[\t\r\n]+/g,' ')).concat([r.note||'']).join('\t')).join('\n');
  try{ await navigator.clipboard.writeText(head+'\n'+body); m.className='msg ok'; m.textContent='복사했습니다. 엑셀에서 붙여넣기(Ctrl+V) 하세요.'; }
  catch(e){ m.className='msg err'; m.textContent='복사하지 못했습니다. 이 화면에서는 클립보드를 쓸 수 없습니다.'; }
}

// ---------- 예시 ----------
async function loadDemo(url,label){
  try{
    const r = await fetch(url); const data = normalizeRows(await r.json());
    state.files=[{id:state.nextId++, name:label, status:'done', rows:data, err:'', demo:true}];
    renderFiles(); renderTable(); updateButtons();
    setStatus('예시 데이터입니다. 칸을 고치거나 「오류 하나 넣어 보기」를 눌러 검산을 확인해 보세요.');
  }catch(e){ setStatus('예시를 불러오지 못했습니다. 잠시 뒤 다시 눌러 주세요.'); }
}
function breakOne(){
  const items=flat(); if (!items.length) return;
  const cand = items.find((x,i)=> i>2 && x.row.amount!==null) || items.find((x,i)=> i>2 && x.row.txn!==null) || items[0];
  const k = cand.row.amount!==null ? 'amount' : 'txn';
  cand.row[k] = cand.row[k] + 1000; renderTable();
  setStatus('한 칸의 숫자를 일부러 1,000 올렸습니다. 빨간 줄과 안내 문구를 확인해 보세요.');
}

// ---------- 공통 ----------
function setStatus(t){ $('#status').textContent=t; }
function updateButtons(){
  const hasRows = flat().length>0;
  const pending = state.files.filter(f=>!f.demo && f.status!=='done').length;
  $('#go').disabled = state.busy || !pending;
  $('#go').textContent = pending ? ('변환 시작 ('+pending+'장)') : '변환 시작';
  $('#save').disabled = !hasRows; $('#copy').disabled = !hasRows;
}

$('#file').addEventListener('change',e=>{ addFiles(e.target.files); e.target.value=''; });
const drop=$('#drop');
['dragenter','dragover'].forEach(ev=>drop.addEventListener(ev,e=>{ e.preventDefault(); drop.classList.add('over'); }));
['dragleave','drop'].forEach(ev=>drop.addEventListener(ev,e=>{ e.preventDefault(); drop.classList.remove('over'); }));
drop.addEventListener('drop',e=>{ if (e.dataTransfer && e.dataTransfer.files) addFiles(e.dataTransfer.files); });
document.addEventListener('paste',e=>{
  const fs = e.clipboardData && e.clipboardData.files;
  if (fs && fs.length && !state.busy) addFiles(fs);
});
$('#go').onclick=convertAll;
$('#stop').onclick=()=>{ if (state.ctl) state.ctl.abort(); };
$('#save').onclick=saveXlsx; $('#copy').onclick=copyTable;
$('#demo1').onclick=()=>loadDemo('demo_detail.json','예시: 품목 상세형 장부');
$('#demo2').onclick=()=>loadDemo('demo_summary.json','예시: 거래 요약형 장부');
$('#breakit').onclick=breakOne;
$('#nextbad').onclick=gotoNextBad;
$('#onlybad').onchange=refreshChecks;
$('#codechange').onclick=()=>showCodeField(true,true);
$('#vzoom').onclick=toggleZoom; $('#vimg').onclick=toggleZoom;

(function init(){
  const saved = savedCode();
  if (saved){ $('#code').value = saved; showCodeField(false); } else { showCodeField(true,false); }
  renderFiles(); renderTable(); updateButtons();
})();
})();
