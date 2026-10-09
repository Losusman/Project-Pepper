/* Pepper - the read API: polling, answers, boot().
   Part of the app shell (index.html); the files load in order and share one scope. */
/* ── live mode: the read API, when this page is served by it ──────────────
   Same origin, so no CORS and no CSP problem. If the API is not there (the
   page opened from disk, or published as an artifact) the file picker stays
   exactly as it was — live is an upgrade, never a requirement. */
/* WHO IS ACTING. Kept per company in this browser and sent on every request; the
   engine checks that person's role and logs what they do. Declared, not proven - the
   sign-in that proves it comes when Pepper is hosted. */
function whoKey(){ return 'pepper.user:' + (state.entityId || ''); }
function whoami(){ try { return localStorage.getItem(whoKey()) || ''; } catch(e){ return ''; } }
function setWho(id){
  try { if(id) localStorage.setItem(whoKey(), id); else localStorage.removeItem(whoKey()); } catch(e){}
}
function withWho(h){ const me = whoami(); if(me) h['X-Pepper-User'] = me; return h; }
const API = {
  async get(path){
    const r = await fetch(path, {headers:withWho({'Accept':'application/json'})});
    /* 401 is the engine asking who is acting, not a failure. askWho() is
       already putting that question on screen, so this marker lets the caller
       show the question instead of "Could not read the books. HTTP 401", which
       told the reader nothing and looked like a crash. */
    if(r.status === 401){ askWho(); throw new Error('WHO_ARE_YOU'); }
    /* 503 is "nothing is loaded", not a fault. It gets the same words as every
       other empty screen rather than a refusal the owner cannot act on. */
    if(r.status === 503) throw new Error('Not enough data available.');
    if(!r.ok) throw new Error('That request could not be completed.');
    return r.json();
  },
  async post(path, body){
    const r = await fetch(path, {method:'POST',
      headers:withWho({'Content-Type':'application/json'}), body:JSON.stringify(body)});
    const data = await r.json().catch(function(){ return {}; });
    if(r.status === 401) askWho();
    if(r.status === 403 && data && data.error === 'not_permitted') toast(data.detail || 'Not permitted for your role');
    return {ok:r.ok, status:r.status, data:data};
  }
};

state.people = {configured:false, people:[]};
async function loadPeople(){
  try {
    const h = await API.get('/api/health' + (state.entityId ? '?entity=' + encodeURIComponent(state.entityId) : ''));
    state.people = h.people || {configured:false, people:[]};
  } catch(e){ state.people = {configured:false, people:[]}; }
  const me = whoami();
  if(state.people.configured && me && !state.people.people.some(function(p){ return p.id === me; })) setWho('');
  renderWho();
  if(state.people.configured && !whoami()) askWho();
}
function renderWho(){
  const pp = state.people || {};
  const me = (pp.people || []).filter(function(p){ return p.id === whoami(); })[0];
  const name = me ? me.name : (pp.configured ? 'Pick who you are' : 'Founder');
  const role = me ? me.role : (pp.configured ? 'nobody selected' : 'no people set up yet');
  const av = document.getElementById('whoAv'), nm = document.getElementById('whoName');
  if(!av || !nm) return;
  av.textContent = me ? String(me.name).split(/\s+/).map(function(w){ return w.charAt(0); }).join('').slice(0,2).toUpperCase() : (pp.configured ? '?' : 'F');
  nm.innerHTML = esc(name) + '<span class="umail"><br>' + esc(role) + '</span>';
}
let askingWho = false;
function askWho(){
  if(askingWho) return;
  const pp = state.people || {};
  if(!pp.configured) return;
  askingWho = true;
  openDlg('Who is acting?',
    '<p style="margin:0 0 12px">This company has people set up. Pick yourself - everything you do from here ' +
    'is checked against your role and recorded against your name.</p>' +
    '<div style="display:flex;flex-direction:column;gap:6px">' + (pp.people || []).map(function(p){
      return '<button class="tbtn" style="text-align:left" data-iam="' + esc(p.id) + '"><b>' + esc(p.name) +
             '</b> · ' + esc(p.role) + '</button>'; }).join('') + '</div>', '');
}
function becomeWho(id){
  setWho(id); askingWho = false; closeDlg(); closePop(); renderWho();
  // framed screens carry their own requests: reload them so they act as the new person
  document.querySelectorAll('#page iframe.framed').forEach(function(f){
    try { f.contentWindow.location.reload(); } catch(e){}
  });
  const me = (state.people.people || []).filter(function(p){ return p.id === id; })[0];
  if(me) toast('Now acting as ' + me.name + ' · ' + me.role);
  syncLive(true);
}
window.addEventListener('message', function(e){
  if(e.origin !== location.origin || !e.data || !('pepperUser' in e.data)) return;
  if((e.data.entity || '') !== (state.entityId || '')) return;
  loadPeople();                         // the People screen added or switched a person
});

async function probeApi(){
  try {
    const h = await API.get('/api/health');
    state.live = true;
    state.writes = !!h.writes_enabled;
    state.apiRoot = h.books;
    return true;
  } catch(e){ state.live = false; return false; }
}

async function syncLive(quiet){
  if(!state.live) return;
  const forEntity = state.entityId;   // two awaits below; the picker can move between them
  try {
    const q = await API.get('/api/questions?x=1' + ent());
    const h = await API.get('/api/halts?x=1' + ent());
    /* THE OTHER TWO QUEUES BELONG HERE, not on the dashboard.
       This screen is "where Pepper asks you the things it will not guess", and a lease
       term and a missing caption are both exactly that. Tolerated missing so an older
       engine still renders the two original tabs. */
    const cr = await API.get('/api/cost-reviews?x=1' + ent()).catch(function(){ return null; });
    const cx = await API.get('/api/connections?x=1' + ent()).catch(function(){ return null; });
    /* THE ANSWERS THE ENGINE WILL ACCEPT, per question - the same list WhatsApp sends
       as a menu. Tolerated missing: an older engine still gets the plain text box. */
    const ib = await API.get('/api/inbox?x=1' + ent()).catch(function(){ return null; });
    if(forEntity !== state.entityId) return;
    state.creviews = cr;
    state.conns = cx;
    state.opts = {};
    ((ib && ib.items) || []).forEach(function(it){ state.opts[it.id] = it.options || []; });
    state.queueLoaded = true;
    const halts = (h.halts || []).map(function(x){
      return {id:x.id, date:x.date || '', desc:x.desc || x.counterparty || '',
              amount:x.amount || '', ask:x.ask, missing:x.missing || [], isHalt:true};
    });
    // Halts are pending too — they just need facts rather than a category. Giving
    // them their own tab only hid them; here they sit with everything else.
    //
    // THE SAME BANK LINE CAN BE IN BOTH FILES: the kernel halts it AND it sits in
    // suspense. Concatenating showed that item twice, once with its amount and once
    // without. The suspense row is the richer one, so it wins and the halt only
    // marks it.
    const rows = (q.questions || []).slice();
    const seen = {};
    rows.forEach(function(r){ seen[r.id] = r; });
    halts.forEach(function(x){
      if(seen[x.id]) seen[x.id].isHalt = true;   // same line, already listed
      else rows.push(x);
    });
    state.questions = rows;
    state.halts = halts;
    state.lastSync = new Date();
    state.apiError = null;
    Object.keys(state.answers).forEach(function(id){          // engine settled it elsewhere
      if(!state.questions.some(function(x){ return x.id === id; })) delete state.answers[id];
    });
  } catch(e){
    state.apiError = e.message || 'unreachable';
  }
  // A POLL THAT CHANGES NOTHING MUST NOT REDRAW ANYTHING.
  //
  // Re-rendering every five seconds regardless is what made the inbox flicker and
  // eat what was being typed. The signature is cheap and it is exact: if the same
  // items are open at the same amounts, there is nothing to show.
  const sig = state.questions.map(function(q){ return q.id + ':' + q.amount; }).join('|') +
    '#' + state.halts.length;
  const changed = sig !== state.lastSig;
  state.lastSig = sig;
  if(!quiet) render();
  else if(changed && state.route === 'inbox') render();
}

function startPolling(){
  if(state.polling) return;
  state.polling = true;
  setInterval(function(){
    if(document.hidden) return;
    syncLive(true);
    if(state.route === 'dashboard') loadDashboard();   // a run in progress streams in
  }, 5000);

  // A background tab is not polled — but the moment it is looked at again it must
  // show the run's current state, not whatever it held when it was hidden.
  document.addEventListener('visibilitychange', function(){
    if(document.hidden || !state.live) return;
    syncLive(true);
    if(state.route === 'dashboard') loadDashboard();
  });
}

/* the real whitelist, straight from the engine's own builder */
async function liveOptions(id){
  try {
    const r = await API.get('/api/options?id=' + encodeURIComponent(id));
    return (r.options || []).map(function(o){ return o.value; });
  } catch(e){ return null; }
}

function restoreCard(id){                       // a failed send must not hide the item
  const card = document.getElementById('q-' + id);
  if(card) card.classList.remove('gone');
}

async function sendAnswer(id, target){
  let res;
  try {
    res = await API.post('/api/answer', {bank_id:id, target:target});
  } catch(e){
    restoreCard(id); render();
    openDlg('Could not reach Pepper',
      '<div class="warn">' + esc(e.message || 'the API did not respond') + '</div>' +
      '<p>Nothing was sent. The item is still parked, exactly as it was.</p>',
      '<button class="tbtn pri" data-close="1">Close</button>');
    return false;
  }
  if(res.ok && res.data.resolved){
    toast('Posted: ' + (res.data.desc || id) + ' → ' + (res.data.resolved_as || target));
    delete state.answers[id];
    await syncLive(true);
    return true;
  }
  if(res.ok && res.data.resolved === false){    // the engine declined on purpose
    restoreCard(id); await syncLive(true);
    toast(res.data.reason === 'kept_parked'
      ? 'Kept parked — Pepper will ask again'
      : 'Not posted: ' + (res.data.reason || 'declined'));
    return false;
  }
  restoreCard(id); render();
  if(res.status === 403){
    openDlg('The API is read-only',
      '<div class="warn">Answers cannot post while writes are disabled — that is the default.</div>' +
      '<p>Restart it with writes enabled to answer straight from here:</p>' +
      '<textarea readonly style="height:46px">py backend/pepper/main.py api --writes</textarea>' +
      '<p>Until then you can still answer here and take the resolve commands away; ' +
      'the item stays parked either way.</p>',
      '<button class="tbtn pri" data-close="1">Got it</button>');
    return false;
  }
  openDlg('That answer was refused',
    '<div class="warn">' + esc(res.data.detail || res.data.error || 'unknown') + '</div>' +
    '<p>Nothing was posted and the item is still parked. Pick a different answer, ' +
    'or name the account directly in the box.</p>',
    '<button class="tbtn pri" data-close="1">Close</button>');
  return false;
}

async function boot(){
  if(await probeApi()){
    /* THE COMPANY FIRST. whoami() reads localStorage under a key that includes
       the entity ('pepper.user:nairobi'), so asking the engine anything before
       loadEntities() has set it looks up an empty key, sends no identity, and
       the engine answers 401 - which left the queue unread and the dashboard
       reporting nothing waiting over 27 open items. */
    await loadEntities();
    await loadPeople();
    await syncLive(true);
    state.source = state.apiRoot;
    /* Boot used to force the Inbox regardless. state.route already says
       'dashboard', so this line was overriding the app's own landing screen and
       a plain refresh dropped you into the queue. */
    startPolling();
    await loadBooksRange();
    render();
    loadDashboard();
  }
}
