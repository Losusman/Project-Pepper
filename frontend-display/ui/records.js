/* Pepper - Relationships, the general ledger, data migration, a counterparty's ledger.
   Part of the app shell (index.html); the files load in order and share one scope. */
/* ══ master data, and the ledger behind a name ═══════════════════════════════
   Relationships answers "who do we deal with". THIS answers the two questions a
   bookkeeper actually opens a master file for:

     which side are they on   — supplier, customer, both, or nobody has said
     what does their account look like — as a running balance, over a period

   ROLE IS EVIDENCE. The engine calls a name a customer because a contract names it and
   a supplier because a purchase does; a name that appears only on parked rows is
   `unknown`, and the page says so rather than inferring from the direction of the money.
   Direction is shown BESIDE the role — "unconfirmed · pays out" is a useful thing to
   read and a different claim from "supplier".

   The period control is the dashboard's own: same presets, same custom range, same
   clamp to the span of the books. A second date picker with its own idea of "last 3
   months" is two answers to one question. */

state.master = null; state.masterError = null;
state.masterRole = 'all'; state.masterQuery = ''; state.masterPage = 0;
state.ledger = null; state.ledgerError = null; state.ledgerKey = '';
const MASTER_PAGE = 60;

const ROLE_TABS = [
  {id:'all',      label:'All'},
  {id:'customer', label:'Customers'},
  {id:'supplier', label:'Suppliers'},
  {id:'both',     label:'Both'},
  {id:'unknown',  label:'Unconfirmed'}
];
const ROLE_PILL = {customer:'map', supplier:'rec', both:'map', unknown:'rev'};
const DIRECTION = {out:'pays out', in:'pays in', both:'both ways', '':'no movement yet'};

async function loadMaster(){
  if(!state.live) return;
  const forEntity = state.entityId;
  try {
    const r = await API.get('/api/master?limit=' + MASTER_PAGE +
      '&offset=' + (state.masterPage * MASTER_PAGE) +
      '&role=' + encodeURIComponent(state.masterRole) +
      '&q=' + encodeURIComponent(state.masterQuery) + ent());
    if(forEntity !== state.entityId) return;
    state.master = r; state.masterError = null;
  } catch(e){
    if(forEntity !== state.entityId) return;
    state.master = null; state.masterError = e.message || 'unreachable';
  }
  if(state.route === 'master') render();
}

/* ══ general ledger ══════════════════════════════════════════════════════
   There was no way to reach an account from anywhere in the app: a posting
   named "Payment processing fees" and that was the end of the trail. Every
   posting line is now a link into the account it hit, and the account shows
   its own running history. Built entirely from endpoints the API already
   serves - /api/t-accounts for the balances, /api/journal for the entries. */
state.gl = null; state.glError = null; state.glAccount = null;

function loadGL(){
  const e = ent();
  Promise.all([
    fetch('/api/t-accounts?' + e.replace(/^&/, ''), {headers: withWho({})}).then(function(r){ return r.json(); }),
    fetch('/api/journal?limit=4000' + e, {headers: withWho({})}).then(function(r){ return r.json(); })
  ]).then(function(res){
    state.gl = {accounts: res[0].accounts || [], entries: res[1].entries || []};
    state.glError = null;
    if(state.route === 'gl') render();
  }).catch(function(err){
    state.glError = err.message; state.gl = null;
    if(state.route === 'gl') render();
  });
}

/* Every journal line that touched this account, oldest first, with the balance
   carried down - the shape an accountant expects an account to have. */
function glLines(account){
  const out = [];
  let bal = 0;
  (state.gl.entries || []).forEach(function(en){
    (en.lines || []).forEach(function(l){
      if(l.account !== account) return;
      const amt = money(l.amount);
      const dr = String(l.side).toLowerCase() === 'dr';
      bal += dr ? amt : -amt;
      out.push({date: en.date, narrative: en.narrative, dr: dr ? amt : null,
                cr: dr ? null : amt, bal: bal});
    });
  });
  return out;
}

function glHTML(){
  const head = '<div class="phead"><div class="grow"><h1>General ledger</h1>' +
    '<p class="lede">Every account in your records, and what made each balance what it is.</p></div></div>';
  if(!state.live)
    return head + '<div class="card blank"><div class="icon">' + ICON.ledger + '</div>' +
      '<h2>Not enough data available.</h2><p>' + NO_DATA_NOTE + '</p></div>';
  if(!state.gl)
    return head + '<div class="card blank"><h2>' +
      (state.glError ? 'Could not read the ledger.' : 'Reading the ledger…') +
      '</h2><p>' + esc(state.glError || 'One moment.') + '</p></div>';

  if(state.glAccount){
    const acct = state.glAccount;
    const lines = glLines(acct);
    const rows = lines.map(function(l){
      return '<tr><td class="mono">' + esc(l.date) + '</td>' +
        '<td>' + esc(plainDesc(l.narrative)) + '</td>' +
        '<td class="num">' + (l.dr == null ? '' : fmtMoney(l.dr)) + '</td>' +
        '<td class="num">' + (l.cr == null ? '' : fmtMoney(l.cr)) + '</td>' +
        '<td class="num"><b>' + fmtMoney(l.bal) + '</b></td></tr>';
    }).join('');
    return head +
      '<div style="margin-bottom:14px"><button class="tbtn" data-glback>&lsaquo; All accounts</button></div>' +
      '<div class="panel"><h3>' + esc(acct) + '</h3>' +
      '<div class="sub" style="margin-bottom:12px">' + lines.length +
        (lines.length === 1 ? ' entry' : ' entries') + '</div>' +
      (lines.length
        ? '<div class="reg"><table class="reg2"><thead><tr><th>Date</th><th>Description</th>' +
          '<th class="num">Debit</th><th class="num">Credit</th><th class="num">Balance</th>' +
          '</tr></thead><tbody>' + rows + '</tbody></table></div>'
        : '<div class="sub">Nothing has been posted to this account yet.</div>') +
      '</div>';
  }

  /* The chart of accounts is a template - 53 captions seeded whether or not this
     company uses them. An account that has never been posted to is not news, so
     the same rule the statements follow applies here: no balance, no row. */
  const fams = {};
  (state.gl.accounts || []).forEach(function(a){
    if(money(a.closing) === 0 && money(a.opening) === 0) return;
    (fams[a.family || 'other'] = fams[a.family || 'other'] || []).push(a);
  });
  const ORDER = ['asset','liability','equity','income','expense','other'];
  const NAME = {asset:'Assets', liability:'Liabilities', equity:'Equity',
                income:'Income', expense:'Expenses', other:'Other'};
  const body = ORDER.filter(function(f){ return fams[f]; }).map(function(f){
    const rows = fams[f].map(function(a){
      return '<tr><td><button class="lnk" data-glacct="' + esc(a.account) + '">' +
        esc(a.account) + '</button></td>' +
        '<td class="num mono">' + fmtMoney(a.closing) + '</td></tr>';
    }).join('');
    return '<div class="panel"><h3>' + esc(NAME[f] || f) + '</h3>' +
      '<div class="reg"><table class="reg2"><tbody>' + rows + '</tbody></table></div></div>';
  }).join('');
  return head + body;
}

/* ══ data migration ══════════════════════════════════════════════════════
   Bringing a company's existing books in. This screen is the FRONT of that
   job only - it states what Pepper needs and in what order. Nothing here
   uploads or posts anything yet: the import endpoints do not exist, and a
   button that looks like it works but quietly does nothing is worse than no
   button. Each step says plainly whether it can be done today. */
const MIGRATION_STEPS = [
  {n:'Opening balances',
   d:'The trial balance on the day you switch to Pepper. Everything that follows ' +
     'is measured from it, so it comes first.',
   ready:false},
  {n:'Chart of accounts',
   d:'Your existing account names, placed where they belong on your statements.',
   ready:true, go:'setup', cta:'Open statement layout'},
  {n:'Bank history',
   d:'Past statements, so Pepper can learn who you deal with before it starts asking you about them.',
   ready:false},
  {n:'Customers and suppliers',
   d:'Who owes you and who you owe on the switch-over date, invoice by invoice.',
   ready:false},
  {n:'Fixed assets',
   d:'What you own, what you paid, and what has been written off so far.',
   ready:false}
];

function migrationHTML(){
  const head = '<div class="phead"><div class="grow"><h1>Data migration</h1>' +
    '<p class="lede">Moving an existing set of records into Pepper, in the order they are needed.</p></div></div>';
  const rows = MIGRATION_STEPS.map(function(s, i){
    return '<div class="prow' + (s.ready ? '' : ' open') + '">' +
      '<span class="pmk">' + (i + 1) + '</span>' +
      '<span class="plb"><b>' + esc(s.n) + '</b><span>' + esc(s.d) + '</span></span>' +
      (s.ready
        ? '<button class="tbtn" data-go="' + esc(s.go) + '">' + esc(s.cta) + '</button>'
        : '<span class="pvl" style="font-weight:500;color:var(--ink-faint);' +
          'font-family:inherit;font-size:12px">Not yet available</span>') +
      '</div>';
  }).join('');
  return head +
    '<div class="mcard" style="max-width:860px">' +
    '<h3>What Pepper needs from your old system</h3>' +
    '<p class="csub">One of these can be done today. The rest need an import ' +
    'route that has not been built yet — they are listed so you know what to have ' +
    'ready, not to suggest they are working.</p>' + rows + '</div>';
}

function masterHTML(){
  const head = '<div class="phead"><div class="grow"><h1>Relationships</h1>' +
    '<p class="lede">Who this company deals with. Open a name for its running account, or Details for what is known about them.</p></div>' +
    '</div>';

  if(!state.live){
    return head + '<div class="card blank"><div class="icon">' + ICON.book + '</div>' +
      '<h2>Not enough data available.</h2>' +
      '<p>' + NO_DATA_NOTE + '</p></div>';
  }
  if(state.masterError){
    return head + '<div class="card blank"><h2>Could not load the data.</h2>' +
      '<p>' + esc(state.masterError) + '</p><div class="acts">' +
      '<button class="tbtn pri" data-act="mastersync">Try again</button></div></div>';
  }
  if(!state.master) return head + '<div class="card blank"><h2>Loading…</h2></div>';

  const d = state.master, rows = d.master || [], counts = d.counts || {};
  const tabs = '<div class="tabs">' + ROLE_TABS.map(function(t){
    const n = counts[t.id];
    return '<button class="tab' + (state.masterRole === t.id ? ' on' : '') +
      '" data-mrole="' + t.id + '">' + esc(t.label) +
      (n == null ? '' : '<span class="count' +
        (t.id === 'unknown' && n ? ' live' : '') + '">' + n + '</span>') + '</button>';
  }).join('') + '</div>';

  const bar = '<div class="regbar"><div class="search">' + ICON.glass +
    '<input type="text" id="masterq" placeholder="Find a counterparty…" ' +
    'autocomplete="off" value="' + esc(state.masterQuery) + '"></div></div>';

  const body = rows.length ? rows.map(function(r){
    const what = (r.mesh && r.mesh.business_type && r.mesh.business_type !== 'unknown')
      ? esc(r.mesh.business_type) : '<span class="txcat none">not yet identified</span>';
    const activity = (r.role === 'customer' || r.role === 'both')
      ? String(r.contracts) + ' contract(s)' +
        (r.purchases ? ' · ' + r.purchases + ' purchase(s)' : '')
      : String(r.purchases) + ' payment(s)';
    return '<tr data-mkey="' + esc(r.key) + '">' +
      '<td><span class="txdesc">' + esc(r.display) + ' <span class="chev">›</span></span></td>' +
      '<td><span class="pill ' + (ROLE_PILL[r.role] || 'map') + '">' +
        esc(r.role === 'unknown' ? 'Unconfirmed'
            : r.role.charAt(0).toUpperCase() + r.role.slice(1)) + '</span>' +
        '<span class="txcat" style="margin-left:8px;font-size:12px">' +
        esc(DIRECTION[r.direction] || '') + '</span></td>' +
      '<td class="txcat">' + what + '</td>' +
      '<td class="txdate">' + esc(activity) +
        (r.first ? '<br>' + esc(String(r.first).slice(0, 7)) + ' → ' +
                   esc(String(r.last).slice(0, 7)) : '') + '</td>' +
      '<td>' + (money(r.open)
        ? '<span class="txamt out">' + fmtMoney(r.open) + '</span>'
        : '<span class="txcat none">—</span>') + '</td>' +
      '<td><span class="txamt">' + fmtMoney(r.total) + '</span></td>' +
      '<td><button class="link" data-rel="' + esc(r.key) + '">Details</button></td></tr>';
  }).join('')
  : '<tr><td colspan="7" style="padding:34px;text-align:center;color:var(--ink-faint)">' +
    'Nothing matches that.</td></tr>';

  const from = d.offset + (rows.length ? 1 : 0), to = d.offset + rows.length;
  const foot = '<div class="regft"><span>Showing ' + from + '–' + to + ' of ' + d.total +
    '</span><span class="grow"></span>' +
    '<button class="tbtn" data-act="mprev"' + (state.masterPage ? '' : ' disabled') +
    '>Previous</button><button class="tbtn" data-act="mnext"' +
    (to < d.total ? '' : ' disabled') + '>Next</button></div>';

  return head + tabs + bar +
    '<div class="reg"><table class="reg2"><thead><tr><th>Counterparty</th>' +
    '<th>Relationship</th><th>What they do</th><th>Activity</th>' +
    '<th>Open items</th><th>Total</th><th></th></tr></thead>' +
    '<tbody>' + body + '</tbody></table>' + foot + '</div>' +
    '<div class="caveat" style="margin-top:10px">A contract names a customer; a purchase ' +
    'names a supplier. <b>Unconfirmed</b> means neither has happened yet — the name only ' +
    'appears on rows still waiting in the Inbox, and the direction of the money is not ' +
    'the same claim as a role.</div>';
}


/* ── one counterparty, as a running account ────────────────────────────────── */
async function loadLedger(again){
  if(!state.live || !state.ledgerKey) return;
  const forEntity = state.entityId, forKey = state.ledgerKey;
  const r0 = clampRange(rangeFor());
  try {
    const r = await API.get('/api/ledger?key=' + encodeURIComponent(forKey) +
      '&start=' + r0.start + '&end=' + r0.end + ent());
    /* A DIFFERENT LEDGER IS NOW OPEN — drop this reply, the newer request owns the
       screen. Guarding on the KEY is the whole test: switching company clears
       ledgerKey, so that case is covered here too. */
    if(forKey !== state.ledgerKey) return;
    /* THE ENTITY MOVED WHILE THIS WAS IN FLIGHT, and abandoning is what left the
       screen sitting on "Reading the account…" with no way out. It happens at boot:
       the first request goes out with an empty entity and `loadEntities` fills it in
       a moment later. The reply is for the wrong company so it cannot be shown — but
       the answer is to ASK AGAIN, not to stop. Once, so a flapping picker cannot
       spin. */
    if(forEntity !== state.entityId){
      if(!again) loadLedger(true);
      return;
    }
    state.ledger = r; state.ledgerError = null;
  } catch(e){
    if(forKey !== state.ledgerKey) return;
    if(forEntity !== state.entityId){
      if(!again) loadLedger(true);
      return;
    }
    state.ledger = null; state.ledgerError = e.message || 'unreachable';
  }
  if(state.route === 'ledger') render();
}

function openLedger(key){
  state.ledgerKey = key; state.ledger = null; state.ledgerError = null;
  state.route = 'ledger';
  render(); loadLedger();
}

function ledgerHTML(){
  const back = '<button class="tbtn" data-act="backmaster">‹ Relationships</button>';
  if(state.ledgerError){
    return '<div class="phead"><div class="grow"><h1>Ledger</h1></div>' + back + '</div>' +
      '<div class="card blank"><h2>Could not load that account.</h2><p>' +
      esc(state.ledgerError) + '</p></div>';
  }
  const L = state.ledger;
  if(!L){
    return '<div class="phead"><div class="grow"><h1>Ledger</h1></div>' + back + '</div>' +
      '<div class="card blank"><h2>Loading…</h2></div>';
  }

  const isCust = L.side === 'customer';
  const head = '<div class="phead"><div class="grow"><h1>' + esc(L.display) + '</h1>' +
    '<p class="lede">' + esc(isCust ? 'Customer account' : 'Supplier account') +
    ((L.mesh && L.mesh.business_type && L.mesh.business_type !== 'unknown')
      ? ' · ' + esc(L.mesh.business_type) : '') +
    (L.role === 'unknown'
      ? ' · <b>role unconfirmed</b> — read as a supplier account because the money ' +
        'runs outward, but nothing has confirmed what these payments were'
      : '') + '</p></div>' + back + '</div>';

  /* THE DASHBOARD'S OWN PERIOD CONTROL. Same presets, same custom range, same clamp
     to the span of the books — a ledger with its own private idea of "last 3 months"
     would disagree with the statements on the next screen. */
  const filters = '<div class="stfilters" style="border-bottom:1px solid var(--line);' +
    'margin-bottom:14px">' +
      '<div class="daterange">' +
        '<button class="ctl flat" data-menu2="preset">' + esc(presetLabel()) + '</button>' +
        '<button class="ctl flat solid" data-menu2="preset">' + esc(rangeLabel()) +
        ' <span class="cal">🗓</span></button>' +
      '</div>' +
      '<span class="grow"></span>' +
      '<span class="sub">' + String(L.line_count) + ' of ' + String(L.all_time_lines) +
      ' movement(s) in this period</span>' +
    '</div>';

  const tiles = '<div class="controls" style="grid-template-columns:repeat(4,minmax(0,1fr))">' +
    controlTile('Opening', fmtStmt(L.opening), 'brought forward at ' +
      esc(clampRange(rangeFor()).start), 'ok') +
    controlTile(isCust ? 'Billed' : 'Supplied', fmtMoney(isCust ? L.totals.debit : L.totals.credit),
      'in this period', 'ok') +
    controlTile(isCust ? 'Received' : 'Paid', fmtMoney(isCust ? L.totals.credit : L.totals.debit),
      'in this period', 'ok') +
    controlTile('Closing', fmtStmt(L.closing),
      money(L.closing) ? (isCust ? 'they owe us' : 'we owe them') : 'account square',
      money(L.closing) ? 'warn' : 'ok') +
    '</div>';

  const rows = (L.lines || []).length ? L.lines.map(function(l){
    return '<tr data-tx="' + esc(l.id) + '">' +
      '<td class="txdate">' + esc(txDate(l.date)) + '</td>' +
      '<td><span class="txdesc">' + esc(String(l.description || '')) +
        ' <span class="chev">›</span></span></td>' +
      '<td class="txcat">' + esc(l.category || '') + '</td>' +
      '<td><span class="txamt">' + (money(l.debit) ? fmtMoney(l.debit) : '') + '</span></td>' +
      '<td><span class="txamt">' + (money(l.credit) ? fmtMoney(l.credit) : '') + '</span></td>' +
      '<td><span class="txamt' + (money(l.balance) ? '' : ' memo') + '">' +
        fmtStmt(l.balance) + '</span></td></tr>';
  }).join('')
  : '<tr><td colspan="6" style="padding:34px;text-align:center;color:var(--ink-faint)">' +
    'No movement on this account in the selected period.</td></tr>';

  const openItems = (L.open_items || []).filter(function(i){ return money(i.outstanding_amount); });
  const items = openItems.length
    ? '<div class="panel" style="margin-top:14px"><h3>Open items</h3>' +
      '<table class="fs"><thead><tr><th>Invoice</th><th>Raised</th><th>Due</th>' +
      '<th>Original</th><th>Outstanding</th></tr></thead><tbody>' +
      openItems.slice(0, 40).map(function(i){
        return '<tr><td>' + esc(i.invoice_no || i.inception_type || '—') + '</td>' +
          '<td>' + esc(i.invoice_date || '') + '</td><td>' + esc(i.due_date || '') + '</td>' +
          '<td>' + fmtStmt(i.original_amount) + '</td>' +
          '<td>' + fmtStmt(i.outstanding_amount) + '</td></tr>';
      }).join('') + '</tbody></table></div>' : '';

  const contracts = (L.contracts || []).length
    ? '<div class="panel" style="margin-top:14px"><h3>Contracts in this period ' +
      '<span class="tag">' + String(L.contracts.length) + ' of ' +
      String(L.contract_count) + '</span></h3>' +
      '<table class="fs"><thead><tr><th>Contract</th><th>Date</th><th>Settlement</th>' +
      '<th>Value</th></tr></thead><tbody>' +
      L.contracts.slice(0, 40).map(function(c){
        return '<tr><td>' + esc(c.contract_id) + '</td><td>' + esc(c.date) + '</td>' +
          '<td>' + esc(c.settlement || '') + '</td><td>' + fmtStmt(c.value) + '</td></tr>';
      }).join('') + '</tbody></table>' +
      (L.contracts.length > 40
        ? '<div class="caveat">First 40 shown.</div>' : '') + '</div>' : '';

  return head + filters + tiles +
    '<div class="reg"><table class="reg2"><thead><tr><th>Date</th><th>Movement</th>' +
    '<th>Account</th><th>Debit</th><th>Credit</th><th>Balance</th></tr></thead>' +
    '<tbody>' + rows + '</tbody></table>' +
    '<div class="regft"><span>' + esc(L.note) + '</span><span class="grow"></span>' +
    '<span>opening ' + fmtStmt(L.opening) + ' → closing ' + fmtStmt(L.closing) +
    '</span></div></div>' +
    items + contracts +
    '<div class="caveat" style="margin-top:10px">Everything before ' +
    esc(clampRange(rangeFor()).start) + ' is rolled into the opening balance rather than ' +
    'hidden, so the closing figure follows from the lines above it.</div>';
}


/* ── clicks for these two screens ──────────────────────────────────────────── */
document.addEventListener('click', function(e){
  if(e.target.closest('[data-rel]')) return;          // Details: the drawer, not the ledger
  const mk = e.target.closest('[data-mkey]');
  if(mk){ openLedger(mk.dataset.mkey); return; }

  const mr = e.target.closest('[data-mrole]');
  if(mr){ state.masterRole = mr.dataset.mrole; state.masterPage = 0;
          render(); loadMaster(); return; }

  const a3 = e.target.closest('[data-act]');
  if(a3){
    const a = a3.dataset.act;
    if(a === 'mastersync'){ loadMaster(); return; }
    if(a === 'mnext'){ state.masterPage++; loadMaster(); return; }
    if(a === 'mprev'){ state.masterPage = Math.max(0, state.masterPage - 1); loadMaster(); return; }
    if(a === 'backmaster'){
      state.route = 'master'; state.ledger = null; state.ledgerKey = '';
      render(); loadMaster(); return;
    }
  }

  /* The period control is shared with the dashboard, so a change made while a ledger
     is open has to refetch THIS screen too — otherwise the tiles keep the old window
     and the picker above them says something else. */
  if(e.target.closest('[data-set]') || e.target.closest('#applyRange')){
    if(state.route === 'ledger') loadLedger();
    return;
  }

  /* SWITCHING COMPANY MUST REFETCH THE SCREEN IN FRONT OF YOU.
     `clearCompanyData` correctly drops the previous company's register, master and
     ledger — that is the fix that stopped one company's figures showing under
     another's name. But the entity handler only refetches the dashboard and the
     inbox, so anyone standing on Transactions, Relationships or Master data when
     they switched was left looking at "Reading the books…" forever: the data was
     cleared and nothing was sent to replace it. A cleared screen with no request
     behind it is a hang, not a load. */
  const coy2 = e.target.closest('[data-entity]');
  if(coy2){
    if(state.route === 'transactions') loadTransactions();
    else if(state.route === 'master') loadMaster();
    else if(state.route === 'ledger'){
      // the counterparty key belonged to the company just left
      state.route = 'master'; render(); loadMaster();
    }
    return;
  }
});

document.addEventListener('input', function(e){
  if(e.target.id !== 'masterq') return;
  state.masterQuery = e.target.value; state.masterPage = 0;
  clearTimeout(txTimer);
  txTimer = setTimeout(function(){ loadMaster(); }, 280);
});


/* THE FIRST PAINT GOES LAST. This used to sit a thousand lines higher, ahead of
   31 top-level consts - money, fmtMoney, the greeting tables - so any render
   path that touched one hit its temporal dead zone and threw, killing the rest
   of the script on the way. The symptoms were odd and far away: clicking
   Dashboard left the Inbox on screen, Data migration showed the general ledger,
   because the crumb updated but the page HTML never got assigned. Painting
   after every declaration removes the whole class. */
render();

/* THEN START. boot() talks to the API; it starts only once every file has
   loaded, so a fast reply can never run ahead of code it needs. */
boot();
