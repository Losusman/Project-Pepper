/* Pepper - AI Close: the month-end checklist.
   Part of the app shell (index.html); the files load in order and share one scope. */
/* ══ AI close ════════════════════════════════════════════════════════════
   One screen that answers "can this month be closed, and if not, what is
   holding it up?" Four stages, in the order a close actually runs:

     Scheduled entries   what Pepper posts by itself each month - depreciation,
                         prepaid costs used, income earned from money received
                         in advance. Read from the schedule register.
     Month-end steps     balances that should be empty by month end (money in
                         transit) and the two Inbox queues that hold up a close.
     Checks              nothing left unexplained, the records balance, and each
                         register agrees with the ledger behind it.
     Lock the month      the final step, available only when everything is clear.

   Built entirely from endpoints the API already serves. Nothing here computes
   a figure the engine did not give it; it only compares what it was given. The
   lock button stays off: there is no lock endpoint yet, and a button that looks
   like it seals a month while doing nothing is worse than no button. */
state.close = null; state.closeError = null; state.closeFor = null; state.closeLoading = false;

/* The month being closed is the LAST month the records reach. Balance-based
   checks (money in transit, the registers) read the ledger as it stands, so
   they only describe the month the ledger ends in - picking any other month
   would print today's balances under last quarter's name. */
function closeYm(){
  const b = state.booksRange;
  return b && b.last ? b.last.slice(0, 7) : '';
}

async function loadClose(){
  if(!state.live || state.closeLoading) return;
  const forEntity = state.entityId;
  state.closeLoading = true;
  try {
    if(!state.booksRange) await loadBooksRange();
    const end = state.booksRange ? state.booksRange.last : '';
    const asOf = end ? '&as_of=' + end : '';
    const res = await Promise.all([
      API.get('/api/registers?x=1' + asOf + ent()),
      API.get('/api/accounts?x=1' + ent()),
      API.get('/api/statements?x=1' + asOf + ent()).catch(function(){ return null; })
    ]);
    if(!state.controls) await loadControls();
    if(forEntity !== state.entityId) return;      // company changed while this was in flight
    state.close = {reg: res[0] || {}, accounts: (res[1] && res[1].accounts) || [], fs: res[2]};
    state.closeFor = forEntity;
    state.closeError = null;
  } catch(e){
    if(forEntity !== state.entityId) return;
    state.close = null;
    state.closeError = e.message || 'unreachable';
  } finally {
    state.closeLoading = false;
  }
  if(state.route === 'close') render();
}

/* ── stage 1: what the schedule register posts this month ────────────────
   Every leg carries the id of the schedule it belongs to; the prefix says what
   kind of schedule it is. One leg per schedule per month, so the legs dated in
   a month count the schedules running in it ("3 assets"). Prepayments are
   recognised by the account they release from, since their ids are opaque. */
const CLOSE_KINDS = [
  {id:'dep',   name:'Depreciation',                       one:'asset',   many:'assets',
   test:function(s){ return /^(dep|leasedep):/.test(s); }},
  {id:'amort', name:'Software and other intangibles written down', one:'item', many:'items',
   test:function(s){ return /^amort:/.test(s); }},
  {id:'def',   name:'Income earned from payments received in advance', one:'payment', many:'payments',
   test:function(s){ return /^defrev:/.test(s); }},
  {id:'rev',   name:'Contract income earned',             one:'contract', many:'contracts',
   test:function(s){ return /^rev:/.test(s); }},
  {id:'int',   name:'Interest on leases',                 one:'lease',   many:'leases',
   test:function(s){ return /^leaseint:/.test(s); }},
  {id:'pre',   name:'Prepaid costs used',                 one:'cost',    many:'costs',
   test:function(s, lg){ return /prepay/i.test(String(lg.cr || '')); }},
  {id:'oth',   name:'Other scheduled entries',            one:'entry',   many:'entries',
   test:function(){ return true; }}
];
const CLOSE_KIND_ORDER = ['dep', 'amort', 'pre', 'def', 'rev', 'int', 'oth'];

function closeScheduleRows(ym){
  const groups = (((state.close || {}).reg || {}).schedules || {}).groups || [];
  const by = {};
  groups.forEach(function(g){
    (g.legs || []).forEach(function(lg){
      if(lg.cancelled || String(lg.date || '').slice(0, 7) !== ym) return;
      const src = String(lg.source || '');
      const kind = CLOSE_KINDS.filter(function(k){ return k.test(src, lg); })[0];
      const b = by[kind.id] = by[kind.id] || {kind: kind, n: 0, posted: 0, total: 0};
      b.n++; b.total += money(lg.amount);
      if(lg.posted) b.posted++;
    });
  });
  const rows = CLOSE_KIND_ORDER.filter(function(id){ return by[id]; }).map(function(id){
    const b = by[id], all = b.posted === b.n;
    return {state: all ? 'ok' : 'open',
            lb: b.kind.name,
            sb: b.n + ' ' + (b.n === 1 ? b.kind.one : b.kind.many) + ', ' + fmtMoney(b.total) +
                (all ? '' : ' · ' + b.posted + ' of ' + b.n + ' posted so far'),
            st: all ? 'Posted' : 'Due'};
  });
  if(!rows.length)
    rows.push({state:'ok', lb:'Nothing scheduled for ' + monthLabel(ym),
               sb:'No depreciation, prepaid costs or advance income fall in this month.', st:'Done'});
  return rows;
}

/* ── stage 2: month-end steps ─────────────────────────────────────────── */
function closeStepRows(){
  const rows = [];
  /* Money in transit: a clearing account holds money between two places - the
     card processor and the bank, one bank and another. At month end it should be
     empty; anything left in it is money nobody has finished tracing. */
  const transit = ((state.close || {}).accounts || []).filter(function(a){
    return /clearing|transit|undeposited/i.test(a.account || '');
  });
  const held = transit.filter(function(a){ return money(a.balance) !== 0; })
    .sort(function(a, b){ return Math.abs(money(b.balance)) - Math.abs(money(a.balance)); });
  if(!held.length){
    rows.push({state:'ok', lb:'Money in transit cleared',
               sb: transit.length ? 'Every clearing account is back to zero.'
                                  : 'Nothing passed through a clearing account this month.',
               st:'Done'});
  } else {
    rows.push({state:'open', lb:'Money in transit not yet cleared',
               sb: held.slice(0, 2).map(function(a){
                     return a.account + ' ' + fmtMoney(Math.abs(money(a.balance)));
                   }).join(' · ') + (held.length > 2 ? ' · and ' + (held.length - 2) + ' more' : ''),
               act: {label:'Open account', attr:'data-glacct="' + esc(held[0].account) + '"'}});
  }
  /* The two Inbox queues that hold up a close without being unexplained money:
     a category Pepper needs confirmed, and an agreement it cannot record without
     its term. Each opens straight on its own Inbox tab. */
  const cats = ((state.creviews || {}).groups || []).filter(function(g){ return g.posted; }).length;
  rows.push(cats
    ? {state:'open', lb:'Categories to confirm',
       sb: cats + (cats === 1 ? ' cost needs' : ' costs need') + ' a category before the month is final.',
       act: {label:'Review', attr:'data-closetab="mapping"'}}
    : {state:'ok', lb:'Categories confirmed', sb:'Every cost has its category.', st:'Done'});
  const agr = ((state.conns || {}).connections || []).length;
  rows.push(agr
    ? {state:'open', lb:'Agreements waiting on their terms',
       sb: agr + (agr === 1 ? ' lease or agreement' : ' leases or agreements') +
           ' cannot be recorded until the term is known.',
       act: {label:'Add terms', attr:'data-closetab="connections"'}}
    : {state:'ok', lb:'Agreements recorded', sb:'No lease or agreement is waiting on its term.', st:'Done'});
  return rows;
}

/* ── stage 3: checks ───────────────────────────────────────────────────── */
function closeCheckRows(){
  const rows = [], c = state.controls || {}, cl = state.close || {};
  const open = openQs();
  if(!state.queueLoaded){
    rows.push({state:'open', lb:'Unexplained payments and receipts', sb:'Loading…', st:'—'});
  } else if(open.length){
    /* the biggest name first - the reader can act on "Barratt Commercial,
       £14,000"; they cannot act on "27 items" */
    const top = groupQuestions(open).slice().sort(function(a, b){
      return Math.abs(money(b.net)) - Math.abs(money(a.net)); })[0];
    const big = c.material || 0;
    rows.push({state: big ? 'stop' : 'open',
               lb: open.length + ' unexplained ' + (open.length === 1 ? 'payment' : 'payments'),
               sb: (top ? 'Largest: ' + top.key + ' ' + bracketed(top.net) : '') +
                   (big ? ' · ' + big + (big === 1 ? ' is' : ' are') + ' large enough to hold up the close' : ''),
               act: {label:'Answer in Inbox', attr:'data-closetab="open"', pri:true}});
  } else {
    rows.push({state:'ok', lb:'Every payment explained', sb:'Nothing is waiting on you in the Inbox.', st:'Passed'});
  }
  const halts = c.halts || 0;
  rows.push(halts
    ? {state:'stop', lb: halts + (halts === 1 ? ' item' : ' items') + ' waiting on paperwork',
       sb:'Each needs a receipt or invoice before it can be recorded.',
       act: {label:'Open Inbox', attr:'data-closetab="open"'}}
    : {state:'ok', lb:'No paperwork missing', sb:'Nothing is waiting on a receipt or invoice.', st:'Passed'});

  /* the records balance: assets against liabilities and equity, as the
     statements already compute it */
  const sofp = ((cl.fs || {}).sofp || {}).sofp;
  if(!sofp){
    rows.push({state:'open', lb:'Records balance', sb:'Could not check this yet.', st:'—'});
  } else {
    const diff = Math.abs(money(sofp.difference));
    rows.push(sofp.balances
      ? {state:'ok', lb:'Your records balance',
         sb:'Assets equal liabilities plus equity, ' + fmtMoney(0) + ' difference.', st:'Passed'}
      : {state:'stop', lb:'Your records do not balance',
         sb:'Assets and liabilities plus equity are ' + fmtMoney(diff) + ' apart.', st:'Out'});
  }

  /* Each register against the ledger account it supports. Compared by size, not
     sign: the register reports what is owed, the ledger reports it as a credit,
     and both are right. A register with nothing in it on either side is not a
     check worth a row. */
  const reg = cl.reg || {};
  function tie(ok, bad, a, b){
    const x = Math.abs(money(a)), y = Math.abs(money(b));
    if(!x && !y) return;
    const gap = Math.abs(x - y);
    rows.push(gap < 0.005
      ? {state:'ok', lb: ok, sb:'Both read ' + fmtMoney(x) + '.', st:'Passed'}
      : {state:'stop', lb: bad, sb:'Out by ' + fmtMoney(gap) + ' (register ' + fmtMoney(x) +
                                 ', ledger ' + fmtMoney(y) + ').', st:'Out'});
  }
  const ac = (reg.assets || {}).control || {};
  tie('Fixed assets agree with the ledger', 'Fixed assets do not agree with the ledger',
      ac.cost, ac.gl_ppe);
  const cc = (reg.counterparties || {}).control || {};
  tie('What you owe suppliers agrees with the ledger',
      'What you owe suppliers does not agree with the ledger', cc.payables, cc.gl_trade_payables);
  tie('What customers owe you agrees with the ledger',
      'What customers owe you does not agree with the ledger', cc.receivables, cc.gl_trade_receivables);
  return rows;
}

/* ── drawing ───────────────────────────────────────────────────────────── */
function closeRow(r){
  const mk = r.state === 'stop' ? '!' : r.state === 'ok' ? '&check;' : '&middot;';
  const right = r.act
    ? '<button class="tbtn cact' + (r.act.pri ? ' pri' : '') + '" ' + r.act.attr + '>' +
        esc(r.act.label) + '</button>'
    : '<span class="cst">' + esc(r.st || '') + '</span>';
  return '<div class="prow' + (r.state === 'stop' ? ' stop' : r.state === 'ok' ? '' : ' open') + '">' +
    '<span class="pmk">' + mk + '</span>' +
    '<span class="plb"><b>' + esc(r.lb) + '</b><span>' + esc(r.sb) + '</span></span>' +
    right + '</div>';
}
function closeStage(n, name, rows, tally){
  return '<div class="cstage">Step ' + n + ' &middot; ' + esc(name) +
      (tally ? '<span>' + esc(tally) + '</span>' : '') + '</div>' +
    '<div class="mcard ccard">' + rows.map(closeRow).join('') + '</div>';
}

/* With no records loaded the screen still shows its whole shape - every step,
   nothing ticked, the lock off - so the owner sees what a close will ask of
   them before there is a month to close. */
function closeSkeleton(){
  /* the lede already says there is no data; nine rows repeating it is noise */
  const dash = function(lb){ return {state:'open', lb: lb, sb:'', st:'—'}; };
  return {
    sched:  [dash('Depreciation'), dash('Prepaid costs used'),
             dash('Income earned from payments received in advance')],
    steps:  [dash('Money in transit cleared'), dash('Categories confirmed'),
             dash('Agreements recorded')],
    checks: [dash('Every payment explained'), dash('No paperwork missing'),
             dash('Your records balance')]
  };
}

function closeHTML(){
  const live = state.live;
  if(live && state.close && state.closeFor !== state.entityId){ state.close = null; }
  if(live && !state.close && !state.closeError && !state.closeLoading) loadClose();

  const ym = closeYm();
  const month = ym ? monthLabel(ym) : '';
  const head = function(lede){
    return '<div class="phead"><div class="grow"><h1>AI Close' +
      (month && live ? ' &mdash; ' + esc(month) : '') + '</h1>' +
      '<p class="lede">' + lede + '</p></div></div>';
  };

  if(live && !state.close){
    return head('Pepper handles the routine month-end steps itself and shows you only what needs you.') +
      '<div class="card blank"><h2>' + (state.closeError ? 'Could not load the data.' : 'Loading…') +
      '</h2><p>' + esc(state.closeError || 'One moment.') + '</p></div>';
  }

  const parts = live
    ? {sched: closeScheduleRows(ym), steps: closeStepRows(), checks: closeCheckRows()}
    : closeSkeleton();
  const all = parts.sched.concat(parts.steps, parts.checks);
  const done = all.filter(function(r){ return r.state === 'ok'; }).length;
  const left = live ? all.length - done : 0;
  const pct = live && all.length ? Math.round(done / all.length * 100) : 0;
  const tally = function(rows, word){
    if(!live) return '';
    const ok = rows.filter(function(r){ return r.state === 'ok'; }).length;
    return ok + ' of ' + rows.length + ' ' + word;
  };

  const lede = !live ? 'No month to close yet. ' + esc(NO_DATA_NOTE)
    : esc(month) + ' &middot; ' +
      (left ? left + (left === 1 ? ' step' : ' steps') + ' still open'
            : 'ready to lock') +
      ' &middot; Pepper handles the routine steps itself and shows you only what needs you.';

  const summary = '<div class="mcard"><div class="pgtop"><div>' +
      '<h3>' + (live ? done + ' of ' + all.length + ' steps done' : 'Month-end progress') + '</h3>' +
      '<p class="csub" style="margin:0">' +
        (live ? (left ? 'Clear the open steps below and the month can be locked.'
                      : 'Everything is clear for ' + esc(month) + '.')
              : 'Each step fills in once there is a month to close.') +
      '</p></div><div class="pgbig">' + pct + '%</div></div>' +
    '<div class="pgbar"><i style="width:' + pct + '%"></i></div></div>';

  const lockRow = {
    state: live && !left ? 'ok' : 'open',
    lb: month ? 'Lock ' + month : 'Lock the month',
    sb: !live ? 'Available once there is a month to close.'
        : left ? 'Held up by ' + left + (left === 1 ? ' open step' : ' open steps') + ' above.'
               : 'Everything above is clear.'
  };
  const lockBtn = '<button class="tbtn pri cact" disabled title="' +
    (live && !left ? 'Locking a month from the app is not switched on yet.'
                   : 'Clear the open steps first.') + '">' +
    'Lock month</button>';
  const lock = '<div class="cstage">Step 4 &middot; Lock the month</div>' +
    '<div class="mcard ccard"><div class="prow' + (lockRow.state === 'ok' ? '' : ' open') + '">' +
      '<span class="pmk">' + (lockRow.state === 'ok' ? '&check;' : '&middot;') + '</span>' +
      '<span class="plb"><b>' + esc(lockRow.lb) + '</b><span>' + esc(lockRow.sb) + '</span></span>' +
      lockBtn + '</div></div>' +
    '<p class="cnote">A locked month is final. Pepper keeps a tamper-evident record of it, so anyone ' +
      'can check later that nothing was changed.' +
      (live && !left ? ' Locking from the app is not switched on yet; the month is ready for it.' : '') +
    '</p>';

  return head(lede) + summary +
    closeStage(1, 'Scheduled entries', parts.sched, tally(parts.sched, 'posted')) +
    closeStage(2, 'Month-end steps', parts.steps, tally(parts.steps, 'done')) +
    closeStage(3, 'Checks', parts.checks, tally(parts.checks, 'passed')) +
    lock;
}

/* An action on this screen that lands on a particular Inbox tab. data-go alone
   would open the Inbox on whichever tab was last used. */
document.addEventListener('click', function(e){
  const t = e.target.closest('[data-closetab]');
  if(!t) return;
  state.tab = t.dataset.closetab;
  state.route = 'inbox';
  render();
});
