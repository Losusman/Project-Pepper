/* Pepper - Transactions and the drawer.
   Part of the app shell (index.html); the files load in order and share one scope. */
/* ══ the transaction register, the relationship list, and the drawer ══════════
   ONE PANEL, THREE THINGS IT OPENS ON, and that is deliberate. A transaction, a
   counterparty and a contract awaiting its terms are three different objects, but the
   question a person asks about each is the same shape: what is this, what did we record
   it as, and can I put the paperwork against it. Three panels would drift; one panel
   with three bodies cannot.

   Everything the panel offers comes from the ENGINE. `answer.kind` says which queue is
   holding the item and `answer.post_to` says where the reply goes, so this file never
   decides that a lease takes a term and a coffee takes a caption — the engine already
   knows, and a page that re-decided it would be a second rulebook to keep in step. */

state.tx = null; state.txError = null;
state.txStatus = 'all'; state.txQuery = ''; state.txPage = 0;
state.drawer = null;        // {kind, id, data, busy, error}
const TX_PAGE = 25;

const STATUS_TABS = [
  {id:'all',           label:'All activity'},
  {id:'needs_review',  label:'Needs your review'},
  {id:'needs_mapping', label:'Needs a category'},
  {id:'recorded',      label:'Recorded'}
];
const PILL = {recorded:'rec', needs_review:'rev', needs_mapping:'map'};
const PILLTEXT = {recorded:'Recorded', needs_review:'Needs review',
                  needs_mapping:'Needs a category'};

/* The register's category is an account name or the engine's own note on what it
   did. Two of those are engine-speak and are said in words here. */
function plainCategory(c){
  const settled = String(c || '').match(/^Settled as ([A-Z][A-Z0-9_]+)$/);
  if(settled) return 'Recorded as: ' + labelFor(settled[1]).toLowerCase();
  if(c === 'Expenses awaiting allocation') return 'Waiting for a category';
  return c;
}

function txDate(d){
  const dt = new Date(String(d || '') + 'T00:00:00');
  return isNaN(dt) ? String(d || '') : dt.toLocaleDateString(undefined,
    {day:'numeric', month:'short', year:'numeric'});
}
function monthOf(d){
  const dt = new Date(String(d || '') + 'T00:00:00');
  return isNaN(dt) ? '' : dt.toLocaleDateString(undefined,
    {month:'long', year:'numeric'}).toUpperCase();
}
function bytes(n){
  n = Number(n || 0);
  return n < 1024 ? n + ' B'
       : n < 1048576 ? (n / 1024).toFixed(0) + ' KB'
       : (n / 1048576).toFixed(1) + ' MB';
}

async function loadTransactions(){
  if(!state.live) return;
  const forEntity = state.entityId;
  try {
    const url = '/api/transactions?limit=' + TX_PAGE +
      '&offset=' + (state.txPage * TX_PAGE) +
      '&status=' + encodeURIComponent(state.txStatus) +
      '&q=' + encodeURIComponent(state.txQuery) + ent();
    const r = await API.get(url);
    if(forEntity !== state.entityId) return;
    state.tx = r; state.txError = null;
  } catch(e){
    if(forEntity !== state.entityId) return;
    /* SURFACED, NOT SWALLOWED. A caught fetch that renders as an empty table is a
       screen that says "this company has never traded" when the truth is "the
       request failed" — the exact shape of wrong this project keeps producing. */
    state.tx = null; state.txError = e.message || 'unreachable';
  }
  if(state.route === 'transactions') render();
}

/* ── the register, grouped the way a mail client groups a inbox ───────────
   One flat run of sixty rows told you nothing about shape. The page is 25 rows
   now, split into money in and money out, each section collapsible from its
   own header. A row with no bank leg is neither - it is the books moving
   without the bank - so it gets its own section and only appears when there
   is one. */
state.txOpen = {in:true, out:true, memo:true};
const TX_SECTIONS = [
  {id:'in',   label:'Money in'},
  {id:'out',  label:'Money out'},
  {id:'memo', label:'No bank movement'}
];
function txSectionOf(t){
  if(t.amount == null) return 'memo';
  return money(t.amount) < 0 ? 'out' : 'in';
}
function txSections(rows, rowHTML){
  const by = {in:[], out:[], memo:[]};
  rows.forEach(function(t){ by[txSectionOf(t)].push(t); });
  return TX_SECTIONS.filter(function(sec){ return by[sec.id].length; })
    .map(function(sec){
      const list = by[sec.id];
      const open = state.txOpen[sec.id] !== false;
      const total = list.reduce(function(a, t){
        return a + money(t.amount == null ? t.value : t.amount);
      }, 0);
      return '<tr class="txsec"><td colspan="5">' +
          '<button class="secbtn" data-txsec="' + sec.id + '" aria-expanded="' +
            (open ? 'true' : 'false') + '">' +
            '<span class="chevi' + (open ? ' open' : '') + '">' + ICON.chev + '</span>' +
            '<span class="secnm">' + esc(sec.label) + '</span>' +
            '<span class="seccount">' + list.length + '</span>' +
            '<span class="sectot">' + bracketed(total) + '</span>' +
          '</button></td></tr>' +
        (open ? list.map(rowHTML).join('') : '');
    }).join('');
}

function transactionsHTML(){
  const head =
    '<div class="phead"><div class="grow"><h1>Transactions</h1>' +
    '<p class="lede">Every entry Pepper recorded, and what it was recorded as. Open one to see why.</p></div>' +
    '</div>';

  if(!state.live){
    return head + '<div class="card blank"><div class="icon">' + ICON.swap + '</div>' +
      '<h2>Not enough data available.</h2>' +
      '<p>' + NO_DATA_NOTE + '</p></div>';
  }
  if(state.txError){
    return head + '<div class="card blank"><div class="icon">' + ICON.swap + '</div>' +
      '<h2>Could not read the register.</h2><p>' + esc(state.txError) + '</p>' +
      '<div class="acts"><button class="tbtn pri" data-act="txsync">Try again</button></div></div>';
  }
  if(!state.tx){
    return head + '<div class="card blank"><h2>Loading…</h2>' +
      '<p>One moment.</p></div>';
  }

  const d = state.tx, rows = d.transactions || [], counts = d.counts || {};
  const tabs = '<div class="tabs">' + STATUS_TABS.map(function(t){
    const n = counts[t.id];
    return '<button class="tab' + (state.txStatus === t.id ? ' on' : '') +
      '" data-txstatus="' + t.id + '">' + esc(t.label) +
      (n == null ? '' : '<span class="count' +
        (t.id === 'needs_review' && n ? ' live' : '') + '">' + n + '</span>') +
      '</button>';
  }).join('') + '</div>';

  const bar = '<div class="regbar"><div class="search">' + ICON.glass +
    '<input type="text" id="txq" placeholder="Find a transaction…" autocomplete="off" ' +
    'value="' + esc(state.txQuery) + '"></div></div>';

  const rowHTML = function(t){
    const cat = t.category
      ? '<span class="txcat">' + esc(plainCategory(t.category)) + '</span>'
      : '<span class="txcat none">' + (t.status === 'needs_review'
          ? 'Awaiting your review' : 'Not yet allocated') + '</span>';
    /* A row with no cash leg is a memo — an accrual, a release, a reclassification.
       Showing it as "+0.00" would claim money moved; showing the gross value greyed
       says what it is: the books moving without the bank. */
    const amt = (t.amount == null)
      ? '<span class="txamt memo">' + fmtMoney(t.value) + '</span>'
      : '<span class="txamt ' + (money(t.amount) < 0 ? 'out' : 'in') + '">' +
        (money(t.amount) > 0 ? '+' : '') + fmtMoney(t.amount) + '</span>';
    const clip = t.attachments
      ? '<span class="clip">' + ICON.paper + String(t.attachments) + '</span>' : '';
    return '<tr data-tx="' + esc(t.id) + '">' +
      '<td class="txdate">' + esc(txDate(t.date)) + '</td>' +
      '<td><span class="txdesc">' + esc(plainDesc(t.description, t.counterparty) || '(no description on the bank line)') +
        ' <span class="chev">›</span></span>' + clip + '</td>' +
      '<td>' + cat + '</td>' +
      '<td><span class="pill ' + (PILL[t.status] || 'rec') + '">' +
        esc(PILLTEXT[t.status] || t.status) + '</span></td>' +
      '<td>' + amt + '</td></tr>';
  };
  const body = rows.length ? txSections(rows, rowHTML)
    : '<tr><td colspan="5" style="padding:34px;text-align:center;color:var(--ink-faint)">' +
      'Nothing matches that filter.</td></tr>';

  const from = d.offset + (rows.length ? 1 : 0), to = d.offset + rows.length;
  const foot = '<div class="regft"><span>Showing ' + from + '–' + to + ' of ' +
    d.total + '</span><span class="grow"></span>' +
    '<button class="tbtn" data-act="txprev"' + (state.txPage ? '' : ' disabled') +
    '>Previous</button>' +
    '<button class="tbtn" data-act="txnext"' + (to < d.total ? '' : ' disabled') +
    '>Next</button></div>';

  return head + tabs + bar +
    '<div class="reg"><table class="reg2"><thead><tr>' +
      '<th>Date</th><th>Description</th><th>Category</th><th>Status</th>' +
      '<th>Amount</th></tr></thead><tbody>' + body + '</tbody></table>' +
      foot + '</div>' +
    '<div class="caveat" style="margin-top:10px">Rows under <b>No bank movement</b> are changes ' +
    'Pepper made in your records without money moving - spreading a cost over the months it ' +
    'covers, or moving an amount once you answered a question. They show the amount moved, ' +
    'not a payment.</div>';
}


/* ── the drawer ────────────────────────────────────────────────────────────── */
const drw = document.getElementById('drw');
const drwMask = document.getElementById('drwMask');

function closeDrawer(){
  state.drawer = null;
  if(drw){ drw.hidden = true; drw.innerHTML = ''; }
  if(drwMask) drwMask.hidden = true;
}

async function openDrawer(kind, id, seed){
  state.drawer = {kind:kind, id:id, data:seed || null, busy:true, error:null};
  paintDrawer();
  const url = kind === 'transaction'
      ? '/api/transaction?id=' + encodeURIComponent(id) + ent()
    : kind === 'relationship'
      ? '/api/relationship?key=' + encodeURIComponent(id) + ent()
      : '';                                  // a connection arrives complete already
  try {
    if(url){
      const data = await API.get(url);
      if(!state.drawer || state.drawer.id !== id) return;
      state.drawer.data = data;
    } else if(seed){
      // Connections carry their own fields from TERM_NEEDS; only the evidence store
      // has to be asked for.
      const at = await API.get('/api/attachments?id=' + encodeURIComponent(id) + ent())
        .catch(function(){ return {attachments:[]}; });
      if(!state.drawer || state.drawer.id !== id) return;
      state.drawer.data = Object.assign({}, seed, {attachments: at.attachments || [],
                                                   attach_key: id});
    }
  } catch(e){
    if(state.drawer) state.drawer.error = e.message || 'could not load';
  }
  if(state.drawer) state.drawer.busy = false;
  paintDrawer();
}

function tick(){
  return '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" ' +
    'stroke-linecap="round" stroke-linejoin="round"><path d="M10 2.6 3.8 5v4.4c0 3.5 ' +
    '2.5 6.7 6.2 7.9 3.7-1.2 6.2-4.4 6.2-7.9V5z"/><path d="m7.6 9.8 1.8 1.8 3.2-3.4"/></svg>';
}

function attachBox(key, list){
  if(!key) return '';
  const rows = (list || []).map(function(a){
    return '<div class="attrow">' + ICON.paper +
      '<span class="nm"><a href="/api/attachment?id=' + encodeURIComponent(key) +
      '&file=' + encodeURIComponent(a.file) + ent() + '" target="_blank" rel="noopener">' +
      esc(a.name) + '</a></span>' +
      '<span class="sz">' + bytes(a.size) + '</span>' +
      '<button class="rm" data-detach="' + esc(a.file) + '" title="Remove">&times;</button>' +
      '</div>';
  }).join('');
  return '<div class="att" id="attBox"><h4>Attachments</h4>' +
    '<p class="hint">Invoice, purchase order, receipt or contract. Drop a file here or ' +
    'choose one — PDF, image, CSV, xlsx or docx, up to 20 MB.</p>' +
    '<button class="tbtn" data-act="attachpick">Attach a document</button>' +
    rows + '</div>';
}

function drawerTransaction(d){
  const t = d.transaction || {}, a = d.answer || {}, ev = d.evidence || {};
  const inflow = t.amount != null && money(t.amount) > 0;
  const amount = t.amount == null ? fmtMoney(t.value) : fmtMoney(Math.abs(money(t.amount)));
  const evidencePill = (d.attachments || []).length
    ? '<span class="pill map">Evidence attached</span>'
    : (ev.event && ev.event !== 'UNKNOWN'
        ? '' : '');   /* was "Read as MERCHANT_PURCHASE" - a raw engine enum */

  const head = '<div class="drwhd"><button class="x2" data-drwx>&times;</button>' +
    /* t.route is an engine key (employee_benefit_accrual). A counterparty name is
       real and shown as-is; a route is said in words. */
    '<div class="eyebrow">' + esc(t.counterparty || (t.route ? labelFor(t.route) : '') ||
      'Transaction') + (t.date ? ' · ' + esc(monthOf(t.date)) : '') + '</div>' +
    '<h2>' + esc(plainDesc(t.description, t.counterparty) || '(no description on the bank line)') + '</h2>' +
    /* A settled row needs no subtitle: the register it was opened from already
       shows its status, and "Recorded in the books" only said it twice. The other
       states earn a line because they ask for something. */
    (a.kind === 'settled' ? ''
       : '<div class="sub2">' + (a.kind === 'terms' ? 'This agreement needs its terms'
       : a.kind === 'function' ? 'Tell us what this was for'
       : 'Review this payment') + '</div>') + '</div>';

  /* THREE SOURCES, ONE SENTENCE. The decision's `detail`, the queue's `ask` and the
     group's `reason` are written independently and often say the same thing — a cost
     review carried "model was unsure which IAS 1 function this serves" as both detail
     and reason, so the panel printed it twice and read like a stutter. Deduped on the
     text itself rather than by picking a favourite field, because which one carries the
     useful wording differs per queue. */
  const evLines = [], evSeen = {};
  [ev.detail, ev.ask, ev.reason].forEach(function(s){
    /* plainAsk strips the engine's commentary about itself LINE BY LINE, so a
       message that pairs "model was unsure which IAS 1 function this serves"
       with "Confirm what was bought and its service/delivery period." keeps the
       second sentence instead of losing both. */
    s = plainAsk(s);
    if(!s || evSeen[s]) return;
    evSeen[s] = 1;
    evLines.push(esc(s));
  });
  /* The old "What the engine has" box printed the engine's working: which tier a
     name reached, which internal fields were missing, what enum it was read as.
     None of that is the owner's business. What IS useful is the plain sentence
     about the transaction itself, so that is all that survives. */
  const evBox = evLines.length
    ? '<div class="evbox"><p>' + evLines.join('<br>') + '</p></div>' : '';

  let form = '', foot = '';
  if(a.kind === 'settled'){
    form = '<div class="fld"><label>' + esc(a.prompt) + '</label>' +
      '<input type="text" value="' + esc(a.recorded_as || '—') + '" readonly></div>' +
      '<p class="assure quiet">' + tick() + '<span>' + esc(a.why) + '</span></p>';
  } else if(a.kind === 'terms'){
    form = '<div class="fld"><label>' + esc(a.title || 'Contract terms') + '</label>' +
      '<div class="fldrow">' + (a.fields || []).map(function(f){
        const id = 'dx_' + f.name;
        if(f.type === 'bool')
          return '<div class="fld"><label style="font-weight:400">' +
            '<input type="checkbox" id="' + esc(id) + '"> ' + esc(f.label) + '</label></div>';
        return '<div class="fld"><label>' + esc(f.label) +
          (f.required ? ' *' : '') + '</label><input type="text" id="' + esc(id) +
          '" autocomplete="off"></div>';
      }).join('') + '</div></div>' +
      '<p class="assure warn2">' + tick() + '<span>' + esc(a.standard || 'IFRS 16') +
      ' turns on the term. Until it is given, the right-of-use asset and the lease ' +
      'liability are off the balance sheet entirely.</span></p>';
    foot = '<button class="tbtn pri wide" data-drwgo="terms">Recognise this agreement</button>';
  } else if(a.kind === 'function'){
    form = '<div class="fld"><label>' + esc(a.prompt) + '</label>' +
      '<select id="dxSelect"><option value="">What was this for?</option>' +
      (a.options || []).map(function(o){
        return '<option value="' + esc(o.value) + '">' +
          esc(FN_LABEL[o.value] || o.label) + '</option>';
      }).join('') + '</select></div>' +
      '<p class="assure">' + tick() + '<span>Already expensed and in the profit figure; ' +
      'only the reporting caption is open. One answer settles all ' +
      String(a.count || 1) + ' payment(s) under this agreement.</span></p>';
    foot = '<button class="tbtn pri wide" data-drwgo="function">' +
      ((a.count || 1) > 1 ? 'Apply to all ' + String(a.count) : 'Apply') + '</button>';
  } else {
    form = '<div class="fld"><label>' + esc(a.prompt || 'Record this payment as') +
      '</label><select id="dxSelect"><option value="">What was this?</option>' +
      (a.options || []).map(function(o){
        return '<option value="' + esc(o.value) + '">' +
          esc(FN_LABEL[o.value] || labelFor(o.label || o.value)) + '</option>';
      }).join('') +
      ((a.accounts || []).length
        ? '<optgroup label="or an account">' + a.accounts.map(function(n){
            return '<option value="' + esc(n) + '">' + esc(n) + '</option>';
          }).join('') + '</optgroup>' : '') +
      '</select></div>' +
      /* THE BOX STAYS. The engine reads free text against its own vocabulary, so a
         person who knows their business can say "it is a lease" and be understood —
         which is the whole reason the picker is not the only way in. */
      '<div class="fld"><label>…or say it in your own words</label>' +
      '<input type="text" id="dxFree" placeholder="e.g. this is the office lease" ' +
      'autocomplete="off"></div>' +
      '<p class="assure quiet">' + tick() + '<span>Pepper reads the answer against its ' +
      'own vocabulary and refuses anything it cannot post. Nothing is guessed.</span></p>';
    foot = '<button class="tbtn pri wide" data-drwgo="event">Record this payment</button>';
  }

  const legs = (d.lines || []).length
    ? '<div class="legs"><h4>The posting</h4>' + d.lines.map(function(l){
        /* The trail used to stop here: a posting named an account and there was
           no way to go and look at it. Each side is now a link into that
           account's own history in the general ledger. */
        return '<button class="leg leggo" data-glacct="' + esc(l.account) + '">' +
          '<span class="sd">' + esc(String(l.side).toUpperCase()) +
          '</span><span class="ac">' + esc(l.account) + '</span>' +
          '<span class="vv">' + fmtMoney(l.amount) + '</span>' +
          '<span class="tdc">&rsaquo;</span></button>';
      }).join('') +
      /* The paragraph citation ("IFRS for SMEs 28.3/28.5 - service rendered in
         2025-03, not yet paid: accrued at the undiscounted amount expected") is
         the engine showing its reasoning to an auditor. It belongs in the audit
         trail, which already holds it, not on an owner's screen. */
      '</div>' : '';

  return head + '<div class="drwbd">' +
    '<div class="drwamt"><span class="big' + (inflow ? ' in' : '') + '">' +
      (inflow ? '+' : '') + amount + '</span>' + evidencePill + '</div>' +
    '<div class="drwmeta">' + esc(txDate(t.date)) +
      (t.ref ? ' · ref ' + esc(t.ref) : '') + '</div>' +
    evBox + form + attachBox(d.attach_key, d.attachments) + legs +
    '</div>' + (foot ? '<div class="drwft">' + foot + '</div>' : '');
}

/* The mesh records evidence as a JUDGEMENT, not a sentence: a tier, how many times the
   name has been seen, whether it is locked, and which sources agreed. Concatenated into
   a string it rendered "[object Object]" — a screen quietly reporting that it does not
   know what it is showing. Each field says something different and is worth reading, so
   each is drawn. */
/* meshEvidence() removed - it printed tier/sightings/locked/sources. */


function drawerRelationship(d){
  const r = d.relationship || {}, m = r.mesh || {};
  const open_ = (r.parked || 0) + (r.open_reviews || 0) + (r.open_items || 0);
  const head = '<div class="drwhd"><button class="x2" data-drwx>&times;</button>' +
    '<div class="eyebrow">' + esc((r.kinds || []).join(' · ') || 'Counterparty') + '</div>' +
    '<h2>' + esc(r.display || r.name) + '</h2>' +
    '<div class="sub2">' + String(d.transaction_count || 0) + ' posting(s) recorded' +
    (r.relationship_id ? ' · ' + esc(r.relationship_id) : '') + '</div></div>';

  /* "What the mesh knows / Not yet identified / mesh evidence: tier, sightings"
     described Pepper's internal graph, not the counterparty. An owner opening a
     name wants what they bought and what they have paid - which is the postings
     list below. Only a known trade is worth a line. */
  const facts = (m.business_type && m.business_type !== 'unknown')
    ? '<div class="evbox"><p>' + esc(m.business_type) +
      (m.sells && m.sells.length ? ' - sells ' + esc(m.sells.join(', ')) : '') +
      '</p></div>'
    : '';

  const rows = (d.transactions || []).slice(0, 40).map(function(t){
    return '<div class="rowline" data-tx="' + esc(t.id) + '" style="cursor:pointer">' +
      '<span>' + esc(t.date) + '</span><span>' +
      esc(plainDesc(t.description)) + '</span><span class="num">' +
      fmtMoney(t.amount == null ? t.value : t.amount) + '</span></div>';
  }).join('');

  return head + '<div class="drwbd">' +
    '<div class="drwamt"><span class="big">' + fmtMoney(r.total) + '</span>' +
      (open_ ? '<span class="pill rev">' + open_ + ' open</span>'
             : '<span class="pill rec">Nothing open</span>') + '</div>' +
    '<div class="drwmeta">' + esc(r.first || '') + ' → ' + esc(r.last || '') + '</div>' +
    facts + attachBox(d.attach_key, d.attachments) +
    (rows ? '<div class="legs"><h4>Postings</h4><div class="rowlist" ' +
      'style="max-height:none">' + rows + '</div></div>' : '') +
    '</div>';
}

function drawerConnection(d){
  const head = '<div class="drwhd"><button class="x2" data-drwx>&times;</button>' +
    '<div class="eyebrow">' + esc(d.standard || 'Contract') +
      (d.date ? ' · ' + esc(monthOf(d.date)) : '') + '</div>' +
    '<h2>' + esc(plainDesc(d.description)) + '</h2>' +
    '<div class="sub2">' + esc(d.title || 'Terms needed') + '</div></div>';
  const fields = (d.fields || []).map(function(f){
    const id = 'dx_' + f.name;
    if(f.type === 'bool')
      return '<div class="fld"><label style="font-weight:400">' +
        '<input type="checkbox" id="' + esc(id) + '"> ' + esc(f.label) + '</label></div>';
    return '<div class="fld"><label>' + esc(f.label) + (f.required ? ' *' : '') +
      '</label><input type="text" id="' + esc(id) + '" autocomplete="off"></div>';
  }).join('');
  return head + '<div class="drwbd">' +
    '<div class="drwamt"><span class="big">' + fmtMoney(Math.abs(money(d.amount))) +
      '</span></div>' +
    '<div class="drwmeta">' + esc(txDate(d.date)) + ' · ref ' + esc(d.id) + '</div>' +
    (plainAsk(d.why) ? '<div class="evbox"><p>' + esc(plainAsk(d.why)) +
      '</p></div>' : '') +
    '<div class="fldrow">' + fields + '</div>' +
    attachBox(d.attach_key || d.id, d.attachments) +
    '</div><div class="drwft">' +
    '<button class="tbtn pri wide" data-drwgo="connection">Recognise this agreement' +
    '</button></div>';
}

function paintDrawer(){
  const s = state.drawer;
  if(!drw || !drwMask) return;
  if(!s){ closeDrawer(); return; }
  drwMask.hidden = false; drw.hidden = false;
  if(s.error){
    drw.innerHTML = '<div class="drwhd"><button class="x2" data-drwx>&times;</button>' +
      '<h2>Could not open it</h2></div><div class="drwbd"><div class="warn">' +
      esc(s.error) + '</div></div>';
    return;
  }
  if(!s.data){
    drw.innerHTML = '<div class="drwhd"><button class="x2" data-drwx>&times;</button>' +
      '<h2>Loading…</h2></div><div class="drwbd"><p class="lede">One moment.</p></div>';
    return;
  }
  drw.innerHTML = s.kind === 'transaction' ? drawerTransaction(s.data)
    : s.kind === 'relationship' ? drawerRelationship(s.data)
    : drawerConnection(s.data);
}

/* ── answering from the drawer ─────────────────────────────────────────────── */
async function drawerSubmit(what){
  const s = state.drawer;
  if(!s || !s.data) return;
  const btn = drw.querySelector('[data-drwgo]');
  if(btn){ btn.disabled = true; btn.textContent = 'Sending…'; }
  const done = function(msg, reload){
    toast(msg);
    if(reload !== false){
      closeDrawer();
      loadTransactions(); syncLive(true); loadDashboard();
    } else if(btn){ btn.disabled = false; }
  };
  const failed = function(r){
    if(btn){ btn.disabled = false; btn.textContent = 'Try again'; }
    const detail = (r && r.data && (r.data.detail || r.data.error || r.data.reason)) || 'refused';
    if(r && r.status === 403){
      toast('The API is read-only — restart it with --writes to post answers');
      return;
    }
    toast(String(detail));
  };

  try {
    if(what === 'event'){
      const sel = document.getElementById('dxSelect');
      const free = document.getElementById('dxFree');
      const target = ((free && free.value.trim()) || (sel && sel.value) || '').trim();
      if(!target){ done('Choose one, or say what it was', false); return; }
      const bid = (s.data.transaction || {}).ref || s.id;
      const r = await API.post('/api/answer',
        {entity: state.entityId, bank_id: bid, target: target});
      if(!r.ok) return failed(r);
      if(r.data.resolved) return done('Recorded: ' + (r.data.resolved_as || target));
      if(r.data.reason === 'needs_lease_terms'){
        // NOT A REFUSAL. The words were understood; the term is what is missing, and
        // the engine says so — so the panel turns into the term form instead of
        // reporting a failure the person did not cause.
        toast('Understood — this needs its term');
        state.drawer.data.answer = {kind:'terms', post_to:'/api/lease',
          title:'Lease terms', standard:'IFRS 16',
          fields:[{name:'months', label:'Term (months)', type:'text', required:true},
                  {name:'annual_rate', label:'Annual rate %', type:'text'},
                  {name:'low_value', label:'Low value', type:'bool'}]};
        paintDrawer();
        return;
      }
      return failed({data: r.data});
    }
    if(what === 'function'){
      const sel = document.getElementById('dxSelect');
      const fn = sel && sel.value;
      if(!fn){ done('Choose a function first', false); return; }
      const r = await API.post('/api/cost-review',
        {entity: state.entityId, key: (s.data.answer || {}).key, function: fn});
      if(!r.ok) return failed(r);
      return done('Allocated ' + String(r.data.items_settled) + ' payment(s) to ' + fn);
    }
    // terms — from a transaction panel or straight off a connection row
    const spec = what === 'connection' ? s.data : (s.data.answer || {});
    const post = spec.post_to || '/api/lease';
    const bid = what === 'connection' ? s.id : (s.data.transaction || {}).ref || s.id;
    const body = {entity: state.entityId, bank_id: bid};
    (spec.fields || []).forEach(function(f){
      const el = document.getElementById('dx_' + f.name);
      if(!el) return;
      if(f.type === 'bool'){ body[f.name] = !!el.checked; return; }
      const v = (el.value || '').trim();
      if(v) body[f.name] = v;
    });
    const r = await API.post(post, body);
    if(!r.ok) return failed(r);
    if(r.data.reason === 'needs_lease_rate'){
      if(btn){ btn.disabled = false; btn.textContent = 'Recognise this agreement'; }
      toast('Rate required: ' + String((r.data.ask && r.data.ask.ask) || r.data.why || ''));
      return;
    }
    return done(r.data.recognised
      ? 'Recognised — right-of-use asset and lease liability posted'
      : 'Recorded: ' + String((r.data.lease && r.data.lease.why) || 'exempt'));
  } catch(e){
    if(btn){ btn.disabled = false; btn.textContent = 'Try again'; }
    toast(String((e && e.message) || 'Pepper did not respond'));
  }
}

/* ── the evidence store, from the browser ──────────────────────────────────── */
const EXT_TYPE = {pdf:'application/pdf', png:'image/png', jpg:'image/jpeg',
  jpeg:'image/jpeg', webp:'image/webp', csv:'text/csv', txt:'text/plain',
  xlsx:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  docx:'application/vnd.openxmlformats-officedocument.wordprocessingml.document'};

function readAsBase64(file){
  return new Promise(function(res, rej){
    const fr = new FileReader();
    fr.onload = function(){
      const s = String(fr.result || '');
      res(s.slice(s.indexOf(',') + 1));
    };
    fr.onerror = function(){ rej(new Error('could not read that file')); };
    fr.readAsDataURL(file);
  });
}

function attachKeyNow(){
  const s = state.drawer;
  if(!s || !s.data) return '';
  return s.data.attach_key || s.id;
}

async function attachFiles(files){
  const key = attachKeyNow();
  if(!key){ toast('Nothing to attach this to'); return; }
  let ok = 0;
  for(let i = 0; i < files.length; i++){
    const f = files[i];
    // A browser leaves `type` empty for plenty of real files; the extension is the
    // fallback, and the ENGINE still refuses anything not on its own list.
    const ext = String(f.name || '').split('.').pop().toLowerCase();
    const ctype = f.type || EXT_TYPE[ext] || '';
    try {
      const data = await readAsBase64(f);
      const r = await API.post('/api/attachment', {entity: state.entityId, id: key,
        filename: f.name, content_type: ctype, data: data});
      if(!r.ok){ toast(String((r.data && r.data.detail) || 'refused: ' + f.name)); continue; }
      ok++;
      if(state.drawer && state.drawer.data)
        state.drawer.data.attachments = r.data.attachments || [];
    } catch(e){ toast(String((e && e.message) || 'could not attach ' + f.name)); }
  }
  if(ok){
    paintDrawer();
    toast(ok + ' document' + (ok === 1 ? '' : 's') + ' filed');
    if(state.route === 'transactions') loadTransactions();
  }
}

document.getElementById('attachIn').addEventListener('change', async function(e){
  const files = Array.prototype.slice.call(e.target.files || []);
  e.target.value = '';
  if(files.length) await attachFiles(files);
});

/* ── clicks that belong to these screens ───────────────────────────────────── */
document.addEventListener('click', function(e){
  if(e.target.closest('[data-drwx]') || e.target === drwMask){ closeDrawer(); return; }

  const go = e.target.closest('[data-drwgo]');
  if(go){ drawerSubmit(go.dataset.drwgo); return; }

  const det = e.target.closest('[data-detach]');
  if(det){
    const key = attachKeyNow();
    API.post('/api/attachment-delete', {entity: state.entityId, id: key,
                                        file: det.dataset.detach})
      .then(function(r){
        if(!r.ok){ toast('Could not remove it'); return; }
        if(state.drawer && state.drawer.data)
          state.drawer.data.attachments = r.data.attachments || [];
        paintDrawer(); toast('Removed');
        if(state.route === 'transactions') loadTransactions();
      });
    return;
  }

  const tx = e.target.closest('[data-tx]');
  if(tx){ openDrawer('transaction', tx.dataset.tx); return; }
  const rel = e.target.closest('[data-rel]');
  if(rel){ openDrawer('relationship', rel.dataset.rel); return; }
  const cx = e.target.closest('[data-cxopen]');
  if(cx){
    const rows = ((state.conns || {}).connections || [])
      .filter(function(r){ return r.id === cx.dataset.cxopen; });
    if(rows.length) openDrawer('connection', rows[0].id, rows[0]);
    return;
  }

  const st = e.target.closest('[data-txstatus]');
  if(st){ state.txStatus = st.dataset.txstatus; state.txPage = 0;
          render(); loadTransactions(); return; }

  const act2 = e.target.closest('[data-act]');
  if(act2){
    const a = act2.dataset.act;
    if(a === 'txsync'){ loadTransactions(); return; }
    if(a === 'txnext'){ state.txPage++; loadTransactions(); return; }
    if(a === 'txprev'){ state.txPage = Math.max(0, state.txPage - 1); loadTransactions(); return; }
    if(a === 'attachpick'){ document.getElementById('attachIn').click(); return; }
  }
});

/* Search boxes: debounced, because each keystroke is a full register read. */
let txTimer;
document.addEventListener('input', function(e){
  const box = e.target;
  if(box.id === 'txq'){
    state.txQuery = box.value; state.txPage = 0;
    clearTimeout(txTimer);
    txTimer = setTimeout(function(){ loadTransactions(); }, 280);
  }
});

/* Dropping a file anywhere on the open drawer files it. The register screen already
   owns drag-and-drop for books files; this claims the event only while the panel is up. */
['dragover', 'dragleave', 'drop'].forEach(function(ev){
  document.addEventListener(ev, function(e){
    if(!state.drawer || drw.hidden) return;
    if(!drw.contains(e.target)) return;
    e.preventDefault(); e.stopPropagation();
    const box = document.getElementById('attBox');
    if(box) box.classList.toggle('drop', ev === 'dragover');
    if(ev !== 'drop') return;
    const files = Array.prototype.slice.call((e.dataTransfer && e.dataTransfer.files) || []);
    if(files.length) attachFiles(files);
  }, true);
});

document.addEventListener('keydown', function(e){
  if(e.key === 'Escape' && state.drawer) closeDrawer();
});
