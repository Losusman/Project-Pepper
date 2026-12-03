/* Pepper - dialogs, toasts, popovers, and the app-wide click and key handlers.
   Part of the app shell (index.html); the files load in order and share one scope. */
/* ── loading real books files ──────────────────────── */
function ingest(name, text){
  let data;
  try { data = JSON.parse(text); }
  catch(e){ toast('Could not read ' + name + ' — not valid JSON'); return 0; }
  const n = String(name).toLowerCase();
  let added = 0;
  if(n.indexOf('halt') > -1){
    state.halts = Object.keys(data).map(function(k){
      return Object.assign({id:k}, data[k]);
    });
    added = state.halts.length;
  } else {
    const items = Object.keys(data).map(function(k){ return Object.assign({id:k}, data[k]); })
      .filter(function(i){ return (i.state || 'open') === 'open'; });
    items.sort(function(a,b){ return String(a.date||'').localeCompare(String(b.date||'')); });
    state.questions = items;
    added = items.length;
  }
  return added;
}
function afterLoad(names){
  state.source = names.join(' + ');
  state.tab = openQs().length ? 'open' : (state.halts.length ? 'blocked' : 'open');
  render();
  toast(state.questions.length + ' open question' + (state.questions.length===1?'':'s') +
        ' · ' + state.halts.length + ' halt' + (state.halts.length===1?'':'s'));
}

/* ── dialog / toast ────────────────────────────────── */
const mask = document.getElementById('mask');
function closeDlg(){ mask.hidden = true; }
function openDlg(title, body, foot){
  document.getElementById('dlgTitle').textContent = title;
  document.getElementById('dlgBody').innerHTML = body;
  document.getElementById('dlgFoot').innerHTML = foot;
  mask.hidden = false;
}
let tt;
/* ── popover for the toolbar controls ─────────────────────────────────── */
const pop = document.getElementById('pop');
function closePop(){ if(pop){ pop.hidden = true; pop.innerHTML = ''; } }
function openPop(anchor, html){
  if(!pop || !anchor) return;
  pop.innerHTML = html; pop.hidden = false;
  const r = anchor.getBoundingClientRect();
  const w = pop.offsetWidth, h = pop.offsetHeight;
  let x = Math.min(r.left, window.innerWidth - w - 12);
  let y = r.bottom + 6;
  if(y + h > window.innerHeight - 12) y = Math.max(12, r.top - h - 6);
  pop.style.left = Math.max(12, x) + 'px';
  pop.style.top = y + 'px';
}

function toast(msg){
  const t = document.getElementById('toast');
  t.textContent = msg; t.classList.add('on');
  clearTimeout(tt); tt = setTimeout(function(){ t.classList.remove('on'); }, 2600);
}

/* ── applying answers ──────────────────────────────── */

/* ── events ────────────────────────────────────────── */
document.addEventListener('click', function(e){
  /* the Settings folder: opening it lands on its first page; clicking it again while
     open folds it away and leaves you where you are */
  const par = e.target.closest('[data-navpar]');
  if(par){
    const id = par.dataset.navpar;
    const folder = SCREENS.filter(function(x){ return x.id === id; })[0];
    state.navFolded = state.navFolded || {};
    if(folder.kids.indexOf(state.route) === -1){
      state.route = folder.kids[0]; state.navFolded[id] = false;   // arriving: open on its first page
      document.body.classList.remove('navopen');
    } else {
      state.navFolded[id] = !state.navFolded[id];                  // already inside: fold / unfold
    }
    render();
    return;
  }
  const go = e.target.closest('[data-go]');
  if(go){
    state.navFolded = {};          // a folder folded by hand opens again next time it is entered
    state.route = go.dataset.go; document.body.classList.remove('navopen'); render();
    // A screen fetches on ARRIVAL, not on a timer. The register is 26,000 rows over a
    // whole run; polling it every five seconds would rebuild it 720 times an hour to
    // show a page nobody is looking at.
    if(state.route === 'transactions') loadTransactions();
    if(state.route === 'master') loadMaster();
    if(state.route === 'gl' && !state.gl) loadGL();
    if(state.route === 'close') loadClose();      // fresh on every arrival; the old view stays up meanwhile
    return;
  }
  if(e.target.closest('#burger')){ document.body.classList.add('navopen'); return; }
  const iam = e.target.closest('[data-iam]');
  if(iam){ becomeWho(iam.dataset.iam); return; }
  if(e.target.closest('#whoBtn')){
    const pp = state.people || {};
    openPop(document.getElementById('whoBtn'),
      '<div style="padding:6px;min-width:230px"><div style="font-size:11px;color:var(--ink-faint);padding:4px 8px">' +
      (pp.configured ? 'Act as' : 'Nobody is set up yet, so you are acting as the owner.') + '</div>' +
      (pp.people || []).map(function(p){
        return '<button class="tbtn" style="display:block;width:100%;text-align:left" data-iam="' + esc(p.id) + '">' +
          (p.id === whoami() ? '✓ ' : '') + esc(p.name) + ' <span style="color:var(--ink-faint)">· ' + esc(p.role) + '</span></button>';
      }).join('') +
      '<button class="tbtn" style="display:block;width:100%;text-align:left;border-top:1px solid var(--line-soft)" data-go="people">' +
      (pp.configured ? 'Manage people & roles' : 'Set up people & roles') + '</button></div>');
    return;
  }
  if(e.target.closest('#scrim')){ document.body.classList.remove('navopen'); return; }
  if(e.target.closest('#dlgX') || e.target.closest('[data-close]') || e.target === mask){ closeDlg(); return; }

  const dens = e.target.closest('[data-density]');
  if(dens){ state.stmtView = dens.dataset.density; render(); return; }

  const m2 = e.target.closest('[data-menu2]');
  if(m2){ ctlMenu(m2.dataset.menu2, m2); return; }

  const coy = e.target.closest('[data-entity]');
  if(coy){
    state.entityId = coy.dataset.entity || '';
    clearCompanyData();          // before the render, or it paints the last company
    closePop(); renderWorkspace(); render(); loadPeople();
    syncLive(true); loadBooksRange().then(function(){ loadDashboard(); });
    toast('Showing ' + companyName(currentCompany()));
    return;
  }
  const setb = e.target.closest('[data-set]');
  if(setb){
    const parts = setb.dataset.set.split(':');
    state[parts[0]] = parts[1];
    closePop(); render();
    // basis and period are engine parameters — refetch, never recompute here
    loadDashboard();      // grouping changes the columns the engine returns
    return;
  }
  if(e.target.closest('#applyRange')){
    state.customStart = document.getElementById('cStart').value;
    state.customEnd = document.getElementById('cEnd').value;
    state.preset = 'custom';
    closePop(); render(); loadDashboard();
    return;
  }

  /* top-level dashboard tabs (ongoing / year-end) - distinct from data-dtab,
     which picks which STATEMENT the year-end view shows. */
  /* general ledger: an account name opens that account's own history */
  const glAcct = e.target.closest('[data-glacct]');
  if(glAcct){
    state.glAccount = glAcct.dataset.glacct;
    state.route = 'gl';
    closeDrawer();
    if(!state.gl) loadGL();
    render();
    return;
  }
  if(e.target.closest('[data-glback]')){ state.glAccount = null; render(); return; }

  const txsec = e.target.closest('[data-txsec]');
  if(txsec){
    const k = txsec.dataset.txsec;
    state.txOpen[k] = state.txOpen[k] === false;
    render();
    return;
  }

  const mtab = e.target.closest('[data-mtab]');
  if(mtab){ state.mtab = mtab.dataset.mtab; render(); return; }

  /* The ask bar hands off to Ask Pepper; it never answers here. A chip carries
     its question, the button takes whatever was typed. */
  const askb = e.target.closest('[data-ask]');
  if(askb){
    const box = document.getElementById('askBox');
    const q = askb.dataset.ask || (box ? box.value.trim() : '');
    if(!q){ if(box) box.focus(); return; }
    try { sessionStorage.setItem('pepper.ask', q); } catch(err){}
    state.route = 'ask'; render();
    return;
  }

  const dtab = e.target.closest('[data-dtab]');
  if(dtab){ state.dtab = dtab.dataset.dtab; render(); return; }
  const tab = e.target.closest('[data-tab]');
  if(tab){ state.tab = tab.dataset.tab; render(); return; }

  const act = e.target.closest('[data-act]');
  if(act){
    const a = act.dataset.act;
    if(a === 'whoami'){ askWho(); }
    else if(a === 'load'){ document.getElementById('fileIn').click(); }
    /* Open or shut one P&L caption. Purely a view toggle — the accounts were already in
       the payload, so nothing is fetched and nothing is recomputed. */
    else if(a === 'cxsolve'){
      const id = act.dataset.cxid || '', post = act.dataset.cxpost || '';
      if(!post){ toast('This item declares no endpoint to answer it'); return; }
      const body = {entity: state.entityId, bank_id: id};
      let missing = '';
      (act.dataset.cxfields || '').split(',').filter(Boolean).forEach(function(spec){
        const parts = spec.split(':'), name = parts[0], type = parts[1];
        const el = document.getElementById('cx_' + id + '_' + name);
        if(!el) return;
        if(type === 'bool'){ body[name] = !!el.checked; return; }
        const v = (el.value || '').trim();
        if(v) body[name] = v;
      });
      /* The ENGINE decides what is missing — it refuses with a reason and this shows it,
         rather than the page re-implementing the requirement and drifting from it. */
      API.post(post, body)
        .then(function(r){
          if(r && r.reason === 'needs_lease_rate'){
            toast('Rate required: ' + String((r.ask && r.ask.ask) || r.why || ''));
            return;
          }
          toast(r && r.recognised ? 'Recognised — asset and liability posted'
                                  : 'Recorded: ' + String((r && r.lease && r.lease.why) || 'exempt'));
          loadDashboard();
        })
        .catch(function(e){ toast(String((e && e.detail) || e || 'refused')); });
      return;
    }
    else if(a === 'crtab'){ state.crtab = act.dataset.crtab || 'mapping'; render(); return; }
    else if(a === 'crsolve'){
      const key = act.dataset.crkey || '';
      const sel = document.querySelector('[data-crkey="' + key.replace(/"/g, '') + '"]');
      const typed = String((sel && sel.value) || '').trim();
      if(!typed){ toast('Say what this was for first'); if(sel) sel.focus(); return; }
      /* The box shows people-words; the engine wants its own key. Map a recognised
         label back to it, and send anything else through as typed - the engine is
         what decides whether an answer is usable, and it says so when it refuses. */
      /* Resolve against the ENGINE's own list first. FN_LABEL carries legacy
         aliases that share a label - "Running the business" is both
         `administrative` and the retired `g_and_a` - and a plain scan of the map
         settled on whichever came last, which would have sent a key this engine
         does not accept. */
      const offered = (state.creviews && state.creviews.functions) || [];
      const want = typed.toLowerCase();
      let fn = typed;
      const hit = offered.filter(function(k){
        return k.toLowerCase() === want || (FN_LABEL[k] || '').toLowerCase() === want;
      })[0];
      if(hit) fn = hit;
      API.post('/api/cost-review', {entity: state.entityId, key: key, function: fn})
        .then(function(r){
          toast('Allocated ' + String(r.items_settled) + ' payment(s) to ' + fn);
          loadDashboard();
        })
        /* The engine refuses for reasons worth reading — an unresolved treatment, a
           sealed period. Show what it said rather than a generic failure. */
        .catch(function(e){ toast(String((e && e.detail) || e || 'refused')); });
      return;
    }
    else if(a === 'pnlcap'){
      const capName = act.dataset.cap || '';
      state.pnlOpen = state.pnlOpen || {};
      state.pnlOpen[capName] = !state.pnlOpen[capName];
      render();
    }
    else if(a === 'spottoggle'){ state.spotOn = !state.spotOn; render();
      toast(state.spotOn ? 'Spotlight on' : 'Spotlight off'); }
    else if(a === 'export'){ exportWorkbook(); }
    else if(a === 'clear'){ state.questions=[]; state.halts=[]; state.answers={}; state.source=null; render(); }
    else if(a === 'paste'){
      openDlg('Paste suspense.json',
        '<p>Paste the contents of <code>books/suspense.json</code> (or <code>halts.json</code>) below.</p>' +
        '<textarea id="pasteIn" placeholder="{ &quot;bank_id&quot;: { &quot;ask&quot;: … } }"></textarea>',
        '<button class="tbtn" data-close="1">Cancel</button>' +
        '<button class="tbtn pri" id="doPaste">Load</button>');
    }
    return;
  }
  if(e.target.closest('#doPaste')){
    const txt = document.getElementById('pasteIn').value.trim();
    if(!txt){ toast('Nothing pasted yet'); return; }
    const looksHalt = txt.indexOf('"counterparty"') > -1 && txt.indexOf('"amount"') === -1;
    ingest(looksHalt ? 'halts.json' : 'suspense.json', txt);
    closeDlg(); afterLoad(['pasted JSON']);
    return;
  }
  if(e.target.closest('#copyOut')){
    const ta = document.getElementById('outText'); ta.select();
    try { document.execCommand('copy'); toast('Copied'); }
    catch(err){ toast('Press Ctrl+C to copy'); }
    return;
  }

  const exp = e.target.closest('[data-expand]');
  if(exp){
    const k = exp.dataset.expand;
    state.expanded[k] = !state.expanded[k];
    render(); return;
  }
  const ansg = e.target.closest('[data-ansgroup]');
  if(ansg){
    const k = ansg.dataset.ansgroup;
    const picked = ansg.dataset.target || '';
    if(picked === 'NOT_SURE'){ toast('Kept as it is - Pepper will ask again'); return; }
    const inp = document.querySelector('[data-freegroup="' + k.replace(/"/g, '\\"') + '"]');
    const v = picked || (inp && inp.value || '').trim();
    if(!v){ toast('Type what this was first'); return; }
    if(!picked) delete state.drafts['data-freegroup=' + k];
    const label = picked ? labelFor(picked) : v;
    // One answer, applied to every row the counterparty owns. The engine still
    // decides each posting; this only stops the same question being asked N times.
    const rows = groupQuestions(openQs()).filter(function(g){ return g.key === k; })[0];
    if(!rows) return;
    if(state.live && state.writes){
      (async function(){
        let ok = 0;
        for(const q of rows.items){ if(await sendAnswer(q.id, v)) ok++; }
        toast(ok + ' of ' + rows.items.length + ' posted for ' + k);
      })();
      return;
    }
    rows.items.forEach(function(q){
      state.answers[q.id] = {target:v, label:label, at:new Date().toISOString(), free:!picked};
    });
    render();
    toast('Answered ' + rows.items.length + ' × ' + k + ': ' + label);
    return;
  }
  const undog = e.target.closest('[data-undogroup]');
  if(undog){
    const k = undog.dataset.undogroup;
    state.questions.forEach(function(q){
      if(counterpartyKey(q.desc || q.description) === k) delete state.answers[q.id];
    });
    render(); return;
  }
  const ans = e.target.closest('[data-ans]');
  if(ans){
    const id = ans.dataset.ans, target = ans.dataset.target;
    if(target === 'NOT_SURE'){                 // stays parked; nothing to post
      delete state.answers[id];
      render(); toast('Kept parked — Pepper will ask again');
      return;
    }
    const card = document.getElementById('q-' + id);
    if(card) card.classList.add('gone');
    if(state.live && state.writes){            // straight through to resolve_suspense
      sendAnswer(id, target);
      return;
    }
    state.answers[id] = {target:target, label:labelFor(target), at:new Date().toISOString()};
    setTimeout(function(){ render(); toast('Answered: ' + labelFor(target)); }, 190);
    return;
  }
  const free = e.target.closest('[data-ansfree]');
  if(free){
    const id = free.dataset.ansfree;
    const inp = document.querySelector('[data-free="' + id + '"]');
    const v = (inp && inp.value || '').trim();
    if(!v){ toast('Type an event name or account first'); return; }
    delete state.drafts['data-free=' + id];   // or Recall brings the old text back
    if(state.live && state.writes){ sendAnswer(id, v); return; }
    state.answers[id] = {target:v, label:v, at:new Date().toISOString(), free:true};
    render(); toast('Answered: ' + v);
    return;
  }
  const undo = e.target.closest('[data-undo]');
  if(undo){ delete state.answers[undo.dataset.undo]; render(); return; }
  const more = e.target.closest('[data-more]');
  if(more){
    state.freeOpen = state.freeOpen || {};
    const key = more.dataset.more;
    state.freeOpen[key] = true;
    render();
    const inp = key.indexOf('g:') === 0
      ? document.querySelector('[data-freegroup="' + key.slice(2).replace(/"/g, '\\"') + '"]')
      : document.querySelector('[data-free="' + key + '"]');
    if(inp) inp.focus();
    return;
  }
});

document.getElementById('fileIn').addEventListener('change', async function(e){
  const files = Array.prototype.slice.call(e.target.files || []);
  e.target.value = '';
  if(!files.length) return;
  const names = [];
  for(let i=0;i<files.length;i++){
    const f = files[i];
    ingest(f.name, await f.text());
    names.push(f.name);
  }
  afterLoad(names);
});

document.addEventListener('keydown', function(e){
  const box = e.target.closest && e.target.closest('[data-free]');
  if(box && e.key === 'Enter'){
    e.preventDefault();
    const btn = document.querySelector('[data-ansfree="' + box.dataset.free + '"]');
    if(btn) btn.click();
    return;
  }
  if(e.key === 'Escape'){ document.body.classList.remove('navopen'); if(!mask.hidden) closeDlg(); }
});
['dragover','drop'].forEach(function(ev){
  document.addEventListener(ev, async function(e){
    if(state.route !== 'inbox') return;
    e.preventDefault();
    if(ev !== 'drop') return;
    const files = Array.prototype.slice.call((e.dataTransfer && e.dataTransfer.files) || []);
    if(!files.length) return;
    const names = [];
    for(let i=0;i<files.length;i++){ ingest(files[i].name, await files[i].text()); names.push(files[i].name); }
    afterLoad(names);
  });
});
