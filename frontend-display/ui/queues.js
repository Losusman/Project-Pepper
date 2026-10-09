/* Pepper - the Inbox's Agreements and Categories queues.
   Part of the app shell (index.html); the files load in order and share one scope. */
/* ── connections: contracts the engine cannot recognise without their terms ──
   A THIRD QUESTION, and it needs a form rather than a text box.

     Suspense    "what was this payment?"
     Allocation  "which caption reports it?"
     Connections "how long is the agreement, and at what rate?"

   Only the third is answerable by typing a number nobody can infer. A £391 vehicle
   lease and a £34 water cooler rental look identical on a statement and land on
   opposite sides of the IFRS 16.5 exemption — the term decides, and no bank feed
   carries it. Until it is answered the right-of-use asset and the lease liability are
   off the balance sheet completely, which is why this sits above the allocation queue:
   a missing caption misreports a cost, a missing term hides an asset. */
function connectionsPanel(bare){
  const c = state.conns;
  if(!c || !(c.connections || []).length) return '';
  const rows = c.connections;
  const open_ = bare ? '<div class="qlist">' : '<div class="panel"><h3>Connections — contracts awaiting their terms</h3>';
  return open_ +
    '<div class="sub" style="margin-bottom:12px">' + esc(String(rows.length)) +
    ' item(s), ' + fmtMoney(c.total) + '. ' + esc(c.note || '') + '</div>' +
    rows.map(function(r){
      /* THE FORM MOVED INTO THE DRAWER, and the card became a card.

         The term fields were typed inline, four of them squeezed into a grid cell, with
         the paragraph that explains why they are needed set beneath them in 11px grey.
         A person answering "how long is this lease" was reading the reason for the
         question after the boxes that ask it. The row now says what the item is; the
         panel that opens on it carries the reason, the fields and the posting — the same
         panel a transaction and a counterparty open into, so there is one place where
         Pepper is answered rather than three that drift.

         The fields still come from the ENGINE (TERM_NEEDS); the drawer reads them off
         this row, so a new contract type appears without either file being edited. */
      return '<div class="q" data-cxopen="' + esc(r.id) + '" style="cursor:pointer">' +
        '<div class="qtop"><span class="qdate">' + esc(r.date || '') + '</span>' +
        '<span class="qdesc">' + esc(plainDesc(r.description)) + '</span>' +
        '<span class="qid">' + esc(r.standard || '') + '</span>' +
        '<span class="qamt out">' + fmtMoney(Math.abs(money(r.amount))) + '</span></div>' +
        '<p class="missing"><b>' + esc(r.title || 'Terms needed') + '</b>' +
        (r.identified_as && r.identified_as.length
          ? ' · read as ' + esc(r.identified_as.join(', ')) : '') + '</p>' +
        '<div class="chips"><button class="chip pri" data-cxopen="' + esc(r.id) +
        '">Review and recognise</button></div></div>';
    }).join('') + '</div>';
}


/* ── expenses awaiting a business function ───────────────────────────────
   A DIFFERENT QUESTION FROM SUSPENSE, and the difference is the whole point.
   Suspense means the engine does not know what a payment WAS. These it knows: an
   ordinary current-period expense, already posted, already in the profit figure. What
   is open is only which caption reports it — and one answer settles every payment under
   the same agreement, which is why they are grouped rather than asked one row at a time.
   `_cost_review_checks` blocks the close until this queue is empty, so it has to be
   answerable from the page or the books cannot close at all. */
function costReviewPanel(bare){
  const cr = state.creviews;
  if(!cr) return '';
  const fns = cr.functions || [];
  const all = cr.groups || [];
  /* THREE QUEUES, THREE DIFFERENT QUESTIONS — and lumping them together is what made
     this invisible in the first place.

       Inbox     the treatment is unresolved. The engine does not yet know whether this
                 bought stock, an asset, future service or settled a debt, so it sits in
                 Suspense and no caption can settle it. Answer it in the questions queue.
       Mapping   the cost is POSTED and in the profit figure; only its reporting caption
                 is open. One answer settles every payment under the agreement.
       Answered  resolved, kept visible so a wrong answer can be found and reversed.

     A reader who cannot tell the first from the second cannot tell "I don't know what
     this is" from "I don't know where to file it", which is a much smaller claim. */
  const inbox = all.filter(function(g){ return !g.posted; });
  const mapping = all.filter(function(g){ return g.posted; });
  const answered = (cr.resolved || []);
  const tab = bare ? 'mapping' : (state.crtab || (mapping.length ? 'mapping' : 'inbox'));
  const pick = tab === 'inbox' ? inbox : (tab === 'answered' ? answered : mapping);
  if(!all.length && !answered.length) return '';

  const chip = function(id, label, n){
    return '<button class="tbtn' + (tab === id ? ' on' : '') + '" data-act="crtab" ' +
      'data-crtab="' + id + '" style="margin-right:6px">' + esc(label) +
      ' <b>' + String(n) + '</b></button>';
  };
  const blurb = tab === 'inbox'
    ? 'Recognition treatment unresolved — these are parked in Suspense and a caption ' +
      'cannot settle them. Answer them in the questions queue first.'
    : (tab === 'answered'
       ? 'Already allocated. Kept here so a wrong answer can be found and reversed.'
       : 'These are already in your costs. Tell us what each one was for.');

  /* The explanation sits ABOVE the collection, not inside it. As a grid child it
     took a card's slot and left the first real item starting in column two. */
  const intro = '<p class="qintro">' + esc(blurb) + '</p>';

  const card = function(g){
    const n = g.count || (g.items || []).length || 1;
    const dates = (g.items || []).map(function(r){ return r.date || ''; })
      .filter(Boolean).sort();
    const span = dates.length
      ? (dates[0] === dates[dates.length - 1] ? esc(dates[0])
         : esc(dates[0]) + ' → ' + esc(dates[dates.length - 1]))
      : '';
    const open = state.expanded['cr:' + g.key];

    const head = '<div class="qhead">' +
      '<span class="qdate">' + (span || '<i class="none">no date on the bank line</i>') + '</span>' +
      '<span class="qdesc">' + esc(g.counterparty || 'unknown') + '</span>' +
      '<span class="qmoney"><span class="qamt">' +
        bracketed(-Math.abs(money(g.total)), 0) + '</span>' +
        '<span class="qid">' + n + (n === 1 ? ' payment' : ' payments') + '</span></span>' +
      '</div>';

    const foot = g.posted
      ? '<div class="qfoot">' +
          /* A list you can also type into. The engine still decides whether an
             answer is usable and says so when it refuses; the picker should not
             be the thing that narrows what a person is allowed to say. */
          '<input class="sel" list="fns-' + esc(g.key) + '" data-crkey="' + esc(g.key) +
            '" placeholder="What was this for?" autocomplete="off">' +
          '<datalist id="fns-' + esc(g.key) + '">' +
            fns.map(function(f){
              return '<option value="' + esc(fnLabel(f)) + '"></option>';
            }).join('') +
          '</datalist>' +
          '<div class="qacts">' +
            '<button class="chip pri" data-act="crsolve" data-crkey="' + esc(g.key) + '">' +
              (n > 1 ? 'Apply to all ' + n : 'Apply') + '</button>' +
            (n > 1 ? '<button class="chip quiet" data-expand="cr:' + esc(g.key) + '">' +
              (open ? 'Hide the ' + n : 'Show the ' + n) + '</button>' : '') +
          '</div>' +
        '</div>'
      /* Treatment unresolved - a caption cannot settle it, and offering the
         dropdown would invite an answer the engine is right to refuse. */
      : '<div class="qfoot"><p class="applies">Tell us what this payment was ' +
        'first &mdash; see it under Pending items.</p></div>';

    return '<div class="q">' + head + foot +
      (open ? '<div class="rowlist">' + (g.items || []).map(function(r){
        return '<div class="rowline"><span>' + esc(r.date || '') + '</span><span>' +
          esc(plainDesc(r.description)) + '</span><span class="num">' +
          fmtMoney(r.amount) + '</span></div>';
      }).join('') + '</div>' : '') +
      '</div>';
  };

  if(bare)
    return intro + (pick.length
      ? '<div class="qlist">' + pick.map(card).join('') + '</div>'
      : '<p class="qintro">Nothing in this queue.</p>');

  return '<div class="panel"><h3>Cost allocation</h3>' +
    '<div style="margin-bottom:10px">' +
      chip('inbox', 'Inbox', inbox.length) +
      chip('mapping', 'Mapping', mapping.length) +
      chip('answered', 'Answered', answered.length) +
    '</div>' + intro +
    (pick.length ? '<div class="qlist">' + pick.map(card).join('') + '</div>'
                 : '<p class="qintro">Nothing in this queue.</p>') +
    '</div>';
}

function statementPanel(){
  const months = monthlyTotals(state.series || {}).slice(-3).map(function(m){ return m.month; });
  if(state.dtab === 'cash'){
    return '<div class="panel stpanel">' +
      '<h3>Cash &amp; activity by month</h3>' +
      monthBarsSVG(monthlyTotals(state.series || {})) +
      '<div class="caveat">Net movement per month across every classified flow.</div></div>';
  }
  if(state.dtab === 'bs'){
    return '<div class="panel stpanel">' +
      bsPanel() + '</div>';
  }
  return '<div class="panel stpanel">' +
    plPanel() + '</div>';
}

function spotlightPanel(){
  const spot = state.spot;
  if(!spot || !state.spotOn) return '';
  const items = spot.items || [];
  return '<div class="panel" style="margin-top:14px"><h3>Spotlight — needs review ' +
    '<span class="tag ' + (items.length ? 'warn' : 'good') + '">' + items.length +
    ' item(s)</span></h3>' +
    (items.length ? items.slice(0, 8).map(function(it){
      return '<div class="spot"><span class="dot"></span><div><div class="who">' +
        esc(it.key) + ' · ' + esc(it.month) + '</div><div class="why">runs at ' +
        fmtMoney(it.median, 0) + ' a month; this month ' + fmtMoney(it.amount, 0) +
        '</div></div><span class="amt">' + fmtMoney(it.amount) + '</span></div>';
    }).join('')
    : '<div class="sub">Nothing unusual — every flow sits inside its own baseline.</div>') +
    '<div class="caveat">Level 2 of the detector: per series, per period. The same statistic ' +
    'the immune system uses on a single transaction, asked of a flow over time.</div></div>';
}


function fsRow(label, value, total, cls){
  const c = total ? 'tot' : (cls || '');
  return '<tr' + (c ? ' class="' + c + '"' : '') + '><td>' + esc(label) + '</td><td>' +
    fmtStmt(value) + '</td></tr>';
}

function plPanel(){
  const fs = state.fs;
  if(!fs || !fs.pnl){
    return '<h3>Profit &amp; loss</h3><div class="sub">Waiting for the figures. They appear as soon as the first entry is posted.</div>';
  }
  const byMonth = state.grouping === 'monthly' && (fs.months || []).length;
  const cols = byMonth ? fs.months : [];
  const head = byMonth
    ? cols.map(function(c){ return '<th>' + esc(shortMonth(c.month)) + '</th>'; }).join('')
    /* A P&L is "for the period", not "as at" - that is the balance sheet's
       wording, and this table is the income statement. */
    : '<th>' + esc(rangeLabel() || ('to ' + (fs.as_of || ''))) + '</th>';

  // one row, read across whichever columns are showing
  const row = function(label, pick, total, cls){
    // Hide a caption that is nil everywhere on screen. Totals stay: zero is a real
    // answer for a subtotal, but an empty expense caption is just an unused account.
    if(!total){
      const any = byMonth ? cols.some(function(m){ return money(pick(m)) !== 0; })
                          : money(pick(fs.pnl)) !== 0;
      if(!any) return '';
    }
    const c = total ? 'tot' : (cls || '');
    const cells = byMonth
      ? cols.map(function(m){ return '<td>' + fmtStmt(pick(m)) + '</td>'; }).join('')
      : '<td>' + fmtStmt(pick(fs.pnl)) + '</td>';
    return '<tr' + (c ? ' class="' + c + '"' : '') + '><td>' + esc(label) + '</td>' +
      cells + '</tr>';
  };
  const cap = function(name){
    return function(src){
      const hit = (src.below_gross || []).filter(function(r){ return r.caption === name; })[0];
      return -Math.abs(money(hit && hit.amount));
    };
  };
  const captions = (fs.pnl.below_gross || []).map(function(r){ return r.caption; });

  /* WHAT A CAPTION IS MADE OF, one click down.
     A by-function face is required to be coarse (IAS 1.103) and that makes every line on
     it un-actionable on its own: "Administrative expenses 260,837.25" provokes exactly one
     question and answered none of it. The engine sends the accounts under each caption,
     rolled up from the SAME grouping that produced the caption total, so the parts always
     sum to the line above them.
     Cumulative view only — the by-month columns would need a breakdown per month, which
     the engine does not send and this page must never compute. */
  state.pnlOpen = state.pnlOpen || {};
  const detail = function(name, rows){
    if(byMonth || !(rows || []).length || !state.pnlOpen[name]) return '';
    return rows.map(function(r){
      return '<tr class="sub-acct"><td style="padding-left:26px;opacity:.75">' +
        esc(r.account) + '</td><td style="opacity:.75">' +
        fmtStmt(-Math.abs(money(r.amount))) + '</td></tr>';
    }).join('');
  };
  const openable = function(name, rows, pick){
    /* Cost of sales sits ABOVE the gross line, so it is not in below_gross and needs its
       own picker; every caption beneath the line reads through cap(). */
    const p = pick || cap(name);
    if(byMonth || !(rows || []).length) return row(name, p);
    const drawn = row(name, p);
    if(!drawn) return '';
    const mark = state.pnlOpen[name] ? '▾ ' : '▸ ';
    return drawn.replace('<td>' + esc(name) + '</td>',
      '<td><button class="linkish" data-act="pnlcap" data-cap="' + esc(name) +
      '" style="background:none;border:0;padding:0;font:inherit;color:inherit;' +
      'cursor:pointer">' + mark + esc(name) + '</button></td>') + detail(name, rows);
  };
  const accountsFor = function(name){
    const hit = (fs.pnl.below_gross || []).filter(function(r){ return r.caption === name; })[0];
    return (hit && hit.accounts) || [];
  };

  return '<h3>Profit &amp; loss' + (byMonth ? ' — by month' : '') + '</h3>' +
    '<div style="overflow-x:auto"><table class="fs"><thead><tr><th>Caption</th>' +
    head + '</tr></thead><tbody>' +
    row('Revenue', function(s){ return money(s.revenue); }) +
    openable('Cost of sales', fs.pnl.cost_of_sales_accounts || [],
             function(s){ return -Math.abs(money(s.cost_of_sales)); }) +
    row('Gross profit', function(s){ return money(s.gross_profit); }, true) +
    captions.map(function(name){
      return openable(name, accountsFor(name)); }).join('') +
    row('Operating profit', function(s){ return money(s.operating_profit); }, true) +
    row('Net', function(s){ return money(s.net); }, true) +
    '</tbody></table></div>' +
    /* The cash basis is real and drives the Spend and Revenue figures above
       (385,477 accrual against 351,723 cash on this corpus). What it does NOT
       reach is this table: the engine serves the statutory face from the accrual
       ledger only. Said once, here, so a reader who switches to Cash and sees
       these numbers hold still knows why. */
    (state.basis === 'cash'
      ? '<div class="caveat">You are on the <b>cash</b> basis. The cards above follow ' +
        'it; this statement is the statutory face and is prepared on the accrual ' +
        'basis.</div>' : '') +
    (byMonth ? '' : '<div class="caveat">Cumulative to the reporting date. ' +
      'Switch <b>Total</b> to <b>By month</b> for the period-by-period comparison.</div>');
}


/* The statement's captions, and beneath each the CLASSES a reader expects to see
   broken out — land and buildings apart from plant, raw materials apart from
   finished goods. Summary shows the captions; Detailed shows the classes. A class
   with no ledger account behind it shows blank: the breakdown is the structure,
   the figures are the engine's. */
const BS_SHAPE = [
  {section:'Non-current assets', side:'asset', lines:[
    {caption:'Property, plant and equipment', match:['ppe','property, plant'], classes:[
      {name:'Land', match:['land']},
      {name:'Buildings', match:['building','premises']},
      {name:'Plant and machinery', match:['plant','machin']},
      {name:'Fixtures and fittings', match:['fixture','fitting','furniture']},
      {name:'Motor vehicles', match:['motor','vehicle']},
      {name:'Office and computer equipment', match:['office equip','computer','it equip','hardware']},
      {name:'Under construction', match:['under construction','cwip','capital work']},
      {name:'Accumulated depreciation', match:['accumulated depreciation']}]},
    {caption:'Right-of-use assets', match:['right-of-use','right of use'], classes:[
      {name:'Property leases', match:['rou property','lease property']},
      {name:'Vehicle and equipment leases', match:['rou vehicle','rou equip']},
      {name:'Accumulated depreciation', match:['rou accum']}]},
    {caption:'Intangible assets', match:['intangible'], classes:[
      {name:'Software', match:['software']},
      {name:'Licences and trademarks', match:['licence','license','trademark','brand']},
      {name:'Goodwill', match:['goodwill']},
      {name:'Development costs', match:['development cost','capitalised development']},
      {name:'Accumulated amortisation', match:['accumulated amortisation','accumulated amortization']}]}]},
  {section:'Current assets', side:'asset', lines:[
    {caption:'Inventories', match:['inventor','stock'], classes:[
      {name:'Raw materials', match:['raw material']},
      {name:'Work in progress', match:['work in progress','wip']},
      {name:'Finished goods', match:['finished goods']},
      {name:'Goods for resale', match:['goods for resale','merchandise']},
      {name:'Consumables and spares', match:['consumable','spare']}]},
    {caption:'Trade and other receivables', match:['receivable','debtor','contract asset'], classes:[
      {name:'Trade receivables', match:['trade receivable','debtor']},
      {name:'Other receivables', match:['other receivable','contract asset']},
      {name:'Accrued income', match:['accrued income']},
      {name:'Loss allowance', match:['loss allowance','doubtful','ecl']}]},
    {caption:'Prepayments', match:['prepay'], classes:[
      {name:'Prepaid expenses', match:['prepay']}]},
    {caption:'Cash and cash equivalents', match:['bank','cash','petty','transit'], classes:[
      {name:'Bank accounts', match:['bank']},
      {name:'Cash on hand', match:['petty','cash on hand']},
      {name:'Cash in transit', match:['transit']}]}]},
  {section:'Equity', side:'credit', lines:[
    {caption:'Share capital', match:['share capital','owner','funding','capital'], classes:[
      {name:'Called-up share capital', match:['share capital']},
      {name:"Owner's funding", match:['owner','funding']},
      {name:'Share premium', match:['premium']}]},
    {caption:'Other reserves', match:['reserve'], classes:[
      {name:'Revaluation reserve', match:['revaluation']},
      {name:'Statutory reserves', match:['statutory']}]},
    {caption:'Retained earnings', match:['retained','drawings'], classes:[
      {name:'Retained earnings', match:['retained']},
      {name:"Owner's drawings", match:['drawings']}]}]},
  {section:'Liabilities', side:'credit', lines:[
    {caption:'Trade and other payables', match:['payable','creditor','accrued','accrual'], classes:[
      {name:'Trade payables', match:['trade payable','creditor']},
      {name:'Accruals', match:['accrued','accrual']},
      {name:'Taxes payable', match:['tax payable','vat','paye']},
      {name:'Other payables', match:['other payable','mortgage payable']}]},
    {caption:'Employee benefits liabilities', match:['wages','salaries payable','employee','pension'], classes:[
      {name:'Wages and salaries payable', match:['wages','salaries payable']},
      {name:'Pension contributions', match:['pension']}]},
    {caption:'Lease liabilities', match:['lease liabilit'], classes:[
      {name:'Current', match:['lease liabilit']},
      {name:'Non-current', match:['lease liabilities non']}]},
    {caption:'Provisions and deferred income', match:['provision','deferred revenue'], classes:[
      {name:'Provisions', match:['provision']},
      {name:'Deferred revenue', match:['deferred revenue']},
      ]}]}
];


function bsPanel(){
  const fs = state.fs;
  const pack = fs && fs.sofp;
  const engineSections = (pack && (pack.sections || (pack.sofp && pack.sofp.sections))) || [];

  const detailed = state.stmtView === 'detailed';
  const compact  = state.stmtView === 'compact';
  const flags = [];
  let body = '', assets = 0, credits = 0;

  // THE ENGINE DECIDES WHICH SIDE A LINE IS ON. NOT THIS PAGE.
  //
  // An earlier version grouped lines into its own captions by matching the account
  // NAME, which quietly moved Suspense out of the engine's Current assets and into
  // Liabilities — the statement then reported itself £3,000 out while ias1's own
  // numbers balanced perfectly. Captions are presentation; sectioning is accounting,
  // and only one of those belongs here.
  const isCredit = function(name){ return /equity|liabilit/i.test(name || ''); };

  engineSections.forEach(function(sec){
    const lines = (sec.lines || []).map(function(l){
      return {account: l.account, amount: money(l.amount), used: false};
    });
    const secTotal = lines.reduce(function(a, l){ return a + l.amount; }, 0);
    const credit = isCredit(sec.section);
    if(credit) credits += secTotal; else assets += secTotal;

    let rows = '';
    if(!compact){
      // Captions only GROUP what is already in this section; nothing crosses sides.
      const groups = [];
      BS_SHAPE.forEach(function(shape){
        shape.lines.forEach(function(cap){
          const hits = lines.filter(function(l){
            if(l.used) return false;
            const a = String(l.account || '').toLowerCase();
            return (cap.match || []).some(function(t){ return a.indexOf(t) > -1; });
          });
          if(!hits.length) return;
          hits.forEach(function(h){ h.used = true; });
          groups.push({caption: cap.caption, hits: hits,
                       total: hits.reduce(function(a, h){ return a + h.amount; }, 0)});
        });
      });
      lines.filter(function(l){ return !l.used; }).forEach(function(l){
        groups.push({caption: l.account, hits: [l], total: l.amount});   // never dropped
      });

      groups.forEach(function(g){
        const wrongWay = credit && g.total < 0 && !/retained|reserve|earnings/i.test(g.caption);
        if(wrongWay) flags.push(g.caption);
        rows += '<tr><td style="padding-left:22px"><b>' + esc(g.caption) + '</b>' +
          (wrongWay ? ' <span class="flag" title="debit balance on a credit account">debit balance</span>' : '') +
          '</td><td>' + fmtStmt(g.total) + '</td></tr>';
        if(detailed && (g.hits.length > 1 || g.hits[0].account !== g.caption)){
          g.hits.forEach(function(h){
            rows += '<tr><td style="padding-left:38px">' + esc(h.account) + '</td><td>' +
              fmtStmt(h.amount) + '</td></tr>';
          });
        }
      });
    }
    body += '<tr class="tot"><td>' + esc(sec.section || '') + '</td><td>' +
      fmtStmt(secTotal) + '</td></tr>' + rows;
  });

  const diff = Math.round((assets - credits) * 100) / 100;
  const ties = Math.abs(diff) < 0.005;
  const foot = engineSections.length
    ? '<tr class="tot"><td>Total assets</td><td>' + fmtStmt(assets) + '</td></tr>' +
      '<tr class="tot"><td>Total equity and liabilities</td><td>' + fmtStmt(credits) + '</td></tr>' +
      '<tr class="tot"><td style="color:' + (ties ? 'var(--green)' : 'var(--red)') + '">' +
        (ties ? 'Balanced ✓' : 'OUT OF BALANCE') + '</td><td style="color:' +
        (ties ? 'var(--green)' : 'var(--red)') + '">' + fmtStmt(ties ? 0 : diff) +
        '</td></tr>'
    : '';

  return '<h3>Balance sheet</h3>' +
    '<div style="overflow-x:auto"><table class="fs"><thead><tr><th>Caption</th>' +
    '<th>As at ' + esc((fs && fs.as_of) || clampRange(rangeFor()).end) + '</th></tr></thead><tbody>' +
    body + foot + '</tbody></table></div>' +
    (flags.length
      ? '<div class="warnline"><b>' + flags.map(esc).join(', ') + '</b> ' +
        (flags.length > 1 ? 'carry debit balances' : 'carries a debit balance') +
        ' — paid against an obligation that was never raised. The statement still ties; ' +
        'the line sits on the wrong side of its own account.</div>' : '') +
    (engineSections.length ? '' :
      '<div class="caveat">The structure is set. Figures appear as the run posts — ' +
      'blank means nothing is recorded for that line yet, not zero.</div>');
}
