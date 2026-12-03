/* Pepper - the shell: state, icons, nav, labels, narratives, render().
   Part of the app shell (index.html); the files load in order and share one scope. */
/* ══════════════════════════════════════════════════════════════
   Reads the engine's own files — books/suspense.json (parked bank
   lines, each with the verbatim `ask`) and books/halts.json (items
   the kernel refused to route). An answer maps to the SAME resolver
   the WhatsApp channel uses:  resolve <bank_id> <EVENT|Account>.
   Nothing is invented here; unanswered stays unanswered.
   ══════════════════════════════════════════════════════════════ */
const EMBEDDED = (function(){ try { return window.self !== window.top; } catch(e){ return true; } })();

/* ── icons: ONE family ───────────────────────────────────────────────────
   Every icon is drawn on a 24 grid with the same 1.7 rounded stroke, so none
   reads bolder or smaller than its neighbour and no per-icon size correction is
   needed. The spec is the founder's 7 Oct set (iHome, iRel, iDown, iMig, iAsk,
   iSetup); his earlier picks in Icon SVG.txt (checklist, card, document, the
   two arrows, person, report, chat) are redrawn to it rather than mixed in from
   four libraries at four weights. Unused icons were removed. */
function ico(paths){
  return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" ' +
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + paths + '</svg>';
}
const ICON_ARROWS = ico('<path d="M19 16.5H5.5M16 13l3.5 3.5L16 20M5 8h13.5M8 4.5 4.5 8 8 11.5"/>');
const ICON_FILE = ico('<path d="M6.5 21.5A1.5 1.5 0 0 1 5 20V4a1.5 1.5 0 0 1 1.5-1.5H14l5 5V20a1.5 1.5 0 0 1-1.5 1.5z"/>' +
                      '<path d="M14 2.5V7a.5.5 0 0 0 .5.5H19"/>');
const ICON = {
  /* the founder's 7 Oct set */
  iHome: ico('<path d="M4.2 10.8 12 4.3l7.8 6.5v8.2c0 1-.8 1.8-1.8 1.8H6c-1 0-1.8-.8-1.8-1.8z"/>' +
             '<path d="M9.1 20.8v-5.3h5.8v5.3"/>'),
  iRel:  ico('<circle cx="9" cy="7.2" r="3"/><path d="M3.8 20c.45-3.2 2.2-5.2 5.2-5.2s4.75 2 5.2 5.2"/>' +
             '<circle cx="17.7" cy="9.2" r="2.25"/><path d="M15.2 14.4c.8-.65 1.75-.95 2.7-.95 1.8 0 3.15 1.05 3.55 3.25"/>'),
  iDown: ico('<path d="M12 3.8v11"/><path d="m7.9 10.8 4.1 4.1 4.1-4.1"/>' +
             '<path d="M5 15.7v3.1c0 1 .8 1.8 1.8 1.8h10.4c1 0 1.8-.8 1.8-1.8v-3.1"/>'),
  iMig:  ico('<ellipse cx="8.2" cy="5.9" rx="4.8" ry="2.4"/>' +
             '<path d="M3.4 5.9v7.2c0 1.32 2.15 2.4 4.8 2.4 1.05 0 2-.17 2.75-.47"/>' +
             '<path d="M3.4 9.5c0 1.32 2.15 2.4 4.8 2.4 1.05 0 2-.17 2.75-.47"/>' +
             '<path d="M14.3 10.5h6"/><path d="m17.6 7.6 2.9 2.9-2.9 2.9"/>'),
  iAsk:  ico('<path d="M19.3 14.8c.65-1.1 1-2.35 1-3.68 0-4.03-3.45-7.3-7.7-7.3S4.9 7.09 4.9 11.12s3.45 7.3 7.7 7.3c.95 0 1.85-.16 2.68-.48l3.3 1.62-.62-4.76c.55-.57 1.02-1.24 1.34-2z"/>' +
             '<path d="m18.5 4.25.55 1.55 1.55.55-1.55.55-.55 1.55-.55-1.55-1.55-.55 1.55-.55.55-1.55Z"/>'),
  /* AI Close: the month (a calendar page) ticked off, with the sparkle Ask Pepper
     uses for "AI" in the corner the page leaves open for it */
  iClose: ico('<path d="M13.4 20.5H6.3c-1 0-1.8-.8-1.8-1.8V6.8c0-1 .8-1.8 1.8-1.8h11.4c1 0 1.8.8 1.8 1.8v6.2"/>' +
              '<path d="M8.5 3.3v3.4M15.5 3.3v3.4M4.5 9.6h15"/><path d="m8.4 14.5 2.1 2.1 3.9-3.9"/>' +
              '<path d="m18.4 15.9.62 1.6 1.6.62-1.6.62-.62 1.6-.62-1.6-1.6-.62 1.6-.62.62-1.6Z"/>'),
  /* Settings: a gear. Its teeth reach the edge of the grid, so it is drawn at 90%
     with the stroke widened to match - the same ink weight as its neighbours. */
  iGear: ico('<g transform="translate(12 12) scale(.9) translate(-12 -12)" stroke-width="1.89">' +
             '<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/>' +
             '<circle cx="12" cy="12" r="3"/></g>'),
  iSetup: ico('<rect x="4.3" y="3.4" width="15.4" height="17.2" rx="1.6"/>' +
              '<path d="M8 16.6v-3.3M11.5 16.6v-6M15 16.6v-8.7"/><path d="M7.6 18.1h8.8"/>'),

  /* the founder's earlier picks (Icon SVG.txt), redrawn to the same spec */
  mTodos:   ico('<path d="M4 6.6 5.6 8.2l3-3M4 12.6l1.6 1.6 3-3M4 18.6l1.6 1.6 3-3"/>' +
                '<path d="M12 7h8M12 13h8M12 19h8"/>'),
  mPay:     ico('<rect x="3" y="5.5" width="18" height="13" rx="2"/><path d="M3 10h18M7 14.5h2.5"/>'),
  mDoc:     ICON_FILE,
  mBank:    ICON_ARROWS,
  mPartner: ico('<circle cx="12" cy="8" r="3.8"/><path d="M4.5 20.5a7.5 7.5 0 0 1 15 0"/>'),
  mReport:  ico('<rect x="3.5" y="4.5" width="17" height="15" rx="1.8"/>' +
                '<path d="M8 15.5V12M12 15.5V8.5M16 15.5V10"/>'),
  mChat:    ico('<path d="M20 12.5a8 8 0 0 1-11.7 7.1L4 20.5l1.1-4.2A8 8 0 0 1 15.4 5.2"/>' +
                '<circle cx="19" cy="5.2" r="2.3"/>'),

  /* the rest of the app's icons, same spec */
  mLedger:  ico('<rect x="3.5" y="3.5" width="17" height="17" rx="2"/><path d="M9 3.5v17M3.5 9h17M3.5 14.8h17"/>'),
  ledger:   ico('<rect x="4.5" y="3" width="15" height="18" rx="1.8"/><path d="M8.5 7.5h7M8.5 12h7M8.5 16.5h4"/>'),
  swap:     ICON_ARROWS,
  paper:    ICON_FILE,
  glass:    ico('<circle cx="10.5" cy="10.5" r="6"/><path d="m15 15 5 5"/>'),
  book:     ico('<path d="M4 5.5A1.5 1.5 0 0 1 5.5 4H10a2 2 0 0 1 2 2v14a1.6 1.6 0 0 0-1.6-1.6H5.5A1.5 1.5 0 0 1 4 16.9z"/>' +
                '<path d="M20 5.5A1.5 1.5 0 0 0 18.5 4H14a2 2 0 0 0-2 2v14a1.6 1.6 0 0 1 1.6-1.6h4.9a1.5 1.5 0 0 0 1.5-1.5z"/>'),
  chev:     ico('<path d="m7.5 10 4.5 4.5 4.5-4.5"/>')
};

/* answer whitelist — mirrors backend/pepper/messaging/evidence.py */
const RESERVED = ['PERSONAL','SUPPLIER_PAYMENT','NOT_SURE','OTHER'];
const PREFERRED_OUT = ['INTERNAL_TRANSFER','SAVINGS_ROUNDUP','SALARY_PAYMENT','LOAN_REPAYMENT','CREDIT_CARD_PAYMENT'];
const PREFERRED_IN  = ['INTERNAL_TRANSFER','OWNER_CONTRIBUTION','REVENUE_PAYOUT','FEE_REVERSAL','CASH_DEPOSIT'];
/* Every answer the engine can offer, in the owner's words. The value sent back is
   still the engine's own name; only what is printed on the chip changes. */
const ANSWER_LABEL = {
  PERSONAL:'Personal, not the business', SUPPLIER_PAYMENT:'Paying a supplier',
  NOT_SURE:'Not sure yet', OTHER:'Something else',
  INTERNAL_TRANSFER:'Between our own accounts', SAVINGS_ROUNDUP:'Savings round-up',
  SALARY_PAYMENT:'Wages or salary', LOAN_REPAYMENT:'Paying back a loan',
  CREDIT_CARD_PAYMENT:'Paying off a credit card', OWNER_CONTRIBUTION:'Money the owner put in',
  REVENUE_PAYOUT:'A payout of our sales', FEE_REVERSAL:'A bank fee given back',
  CASH_DEPOSIT:'Cash paid in', DIRECTOR_LOAN:'A director’s loan',
  UNAPPLIED_RECEIPT:'A customer paying us', CUSTOMER_RECEIPT:'A customer paying us',
  SUPPLIER_SETTLEMENT:'Paying a supplier', MERCHANT_PURCHASE:'Something we bought',
  BANK_FEE:'Bank charges', INTEREST_EARNED:'Interest we earned',
  INTEREST_CHARGED:'Interest we were charged', TAX_PAYMENT:'Tax paid',
  REFUND_IN:'A refund to us', PERSON_PAYMENT:'Paying a person', PERSON_RECEIPT:'Money from a person',
  ATM_WITHDRAWAL:'Cash taken out', FX_CONVERSION:'Changing currency', FX_FEE:'Currency fee',
  OVERDRAFT_FEE:'Overdraft fee', OVERDRAFT_INTEREST:'Overdraft interest',
  OPERATING_LEASE:'Rent or a lease', INVESTMENT:'An investment',
  CONTRACT_COST:'Cost of winning a contract', PROCESSOR_FEE:'Card payment fees'
};
function labelFor(name){
  const m = ANSWER_LABEL;
  if(m[name]) return m[name];
  return name.replace(/_/g,' ').toLowerCase().replace(/\b\w/g, function(c){ return c.toUpperCase(); });
}
function optionsFor(item){
  const outflow = String(item.amount||'').trim().charAt(0) === '-';
  const opts = [], seen = {};
  function add(n){ if(n && !seen[n] && RESERVED.indexOf(n)===-1){ seen[n]=1; opts.push(n); } }
  if(item.event && item.event !== 'UNKNOWN') add(item.event);
  (outflow ? PREFERRED_OUT : PREFERRED_IN).forEach(add);
  const out = opts.slice(0,8);
  if(outflow){ out.push('PERSONAL'); out.push('SUPPLIER_PAYMENT'); }
  out.push('NOT_SURE');
  return out;
}

const state = { route:'dashboard', tab:'open', questions:[], halts:[], answers:{}, source:null,
  expanded:{},
  entities:[], entityId:'',
  live:false, polling:false, lastSync:null, apiError:null };
const esc = function(s){ return String(s==null?'':s)
  .replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;'); };
const openQs = function(){ return state.questions.filter(function(q){ return !state.answers[q.id]; }); };
const answeredQs = function(){ return state.questions.filter(function(q){ return state.answers[q.id]; }); };

const SCREENS = [
  {id:'dashboard', label:'Dashboard', icon:'iHome', title:'Dashboard',
   lede:'The first thing you see when you open Pepper.',
   blank:'Nothing on this screen yet.',
   blankBody:'This is where the state of the business will live. Tell me what belongs here and I will build it.'},
  {id:'inbox', label:'Inbox', icon:'mTodos', title:'Inbox',
   lede:'Where Pepper asks you the things it will not guess.'},
  {id:'transactions', label:'Transactions', icon:'mPay', title:'Transactions',
   lede:'Every entry Pepper recorded, and what it was recorded as.'},
  /* ONE COUNTERPARTY SCREEN. "Relationships" and "Master data" were two lists of
     the same names with a search box each; an owner could not tell which to open.
     The route keeps its old id so every link into it still works. */
  {id:'master', label:'Relationships', icon:'iRel', title:'Relationships',
   lede:'Who this company deals with: customers, suppliers, and names not yet confirmed.'},
  /* Reached by clicking a name in Relationships, never from the nav — a ledger is a
     drill-down into one counterparty, not a place you go without one in mind. */
  {id:'ledger', label:'Ledger', icon:'mBank', title:'Ledger', hidden:true,
   lede:'One counterparty, as a running account.'},
  /* Hidden until there is something to download: a placeholder in the nav reads as
     a broken screen. The Export on the dashboard is where downloads live today. */
  {id:'downloads', label:'Downloads', icon:'iDown', title:'Downloads', hidden:true,
   lede:'Statements, packs and extracts you can take away.',
   blank:'Nothing to download yet.',
   blankBody:'Exports will be listed here once there is a period to draw them from.'},
  {id:'invoices', label:'Invoices', icon:'mDoc', group:'Sales',
   title:'Invoices', frame:'/invoice',
   lede:'Raise, repeat and track the invoices you send.'},
  {id:'close', label:'AI Close', icon:'iClose', group:'Accounting', title:'AI Close',
   lede:'Month-end, with Pepper doing the routine steps and showing you only what needs you.'},
  {id:'gl', label:'General ledger', icon:'mLedger', group:'Accounting',
   title:'General ledger',
   lede:'Every account in your records.'},
  {id:'migration', label:'Data migration', icon:'iMig', group:'Accounting',
   title:'Data migration',
   lede:'Bringing an existing set of records into Pepper.'},
  {id:'setup', label:'Statement layout', icon:'iSetup', group:'Accounting',
   title:'Statement layout', frame:'/statement-setup',
   lede:'Choose where each account appears on your profit and loss and balance sheet.'},
  {id:'ask', label:'Ask Pepper', icon:'iAsk', group:'Reports',
   title:'Ask Pepper', frame:'/assistant',
   lede:'Questions about your numbers, answered from your own records - read only.'},
  {id:'people', label:'People & roles', icon:'mPartner', group:'Company',
   title:'People & roles', frame:'/people',
   lede:'Who can do what, and the record of what each person did.'},
  /* Settings is a FOLDER in the nav, not a screen: it opens to show its two pages
     and clicking it lands on the first. `kids` names them; each kid names its parent
     so the nav draws it under the folder instead of as an item of its own. */
  {id:'settings', label:'Settings', icon:'iGear', group:'Company', kids:['entity', 'policies']},
  {id:'entity', label:'Entity', parent:'settings', group:'Company', title:'Entity',
   lede:'Who the company is, and how its records are kept.'},
  {id:'policies', label:'Policy elections', parent:'settings', group:'Company', title:'Policy elections',
   lede:'The choices the accounting rules leave to you.'},
  {id:'payments', label:'Integration', icon:'mPay', group:'Company',
   title:'Integration', frame:'/payments',
   lede:'Let customers pay your invoices online through your own Stripe account.'}
];

/* ── nav ───────────────────────────────────────────── */
function navIcon(key){
  return '<span class="nic">' + ICON[key] + '</span>';
}

function renderNav(){
  const open = openQs().length, blocked = state.halts.length;
  let lastGroup = 'Home';
  const byId = {};
  SCREENS.forEach(function(s){ byId[s.id] = s; });
  document.getElementById('navlist').innerHTML = SCREENS.filter(function(s){
    return !s.hidden && !s.parent;
  }).map(function(s){
    if(s.kids){
      const grp0 = s.group || 'Home';
      const head0 = (grp0 !== lastGroup) ? '<div class="navsec">' + esc(grp0) + '</div>' : '';
      lastGroup = grp0;
      const inside = s.kids.indexOf(state.route) !== -1;
      /* open ONLY while one of its pages is showing: go anywhere else and it folds
         itself away. Inside, the reader can still fold it by hand. */
      const open = inside && !(state.navFolded || {})[s.id];
      return head0 + '<button class="navitem navpar' + (inside ? ' within' : '') + '" data-navpar="' + s.id +
          '" aria-expanded="' + open + '">' + navIcon(s.icon) + '<span>' + esc(s.label) + '</span>' +
          '<span class="grow"></span><span class="navchev' + (open ? ' up' : '') + '">&#9662;</span></button>' +
        (open ? s.kids.map(function(k){
          const kid = byId[k], on = state.route === k;
          return '<button class="navitem navsub' + (on ? ' on' : '') + '" data-go="' + k + '"' +
            (on ? ' aria-current="page"' : '') + '><span>' + esc(kid.label) + '</span></button>';
        }).join('') : '');
    }
    const on = state.route === s.id;
    const grp = s.group || 'Home';
    const header = (grp !== lastGroup) ? '<div class="navsec">' + esc(grp) + '</div>' : '';
    lastGroup = grp;
    let badge = '';
    if(s.id === 'inbox'){
      // ONE number. The halted items are already among the open ones, so two badges
      // printed "14 14". Red when any of them needs paperwork, amber otherwise.
      badge += '<span class="count' + (blocked ? ' blocked' : (open ? ' live' : '')) + '"' +
        (blocked ? ' title="' + open + ' waiting on you, ' + blocked + ' of them need paperwork"' : '') +
        '>' + open + '</span>';
    }
    return header + '<button class="navitem' + (on ? ' on' : '') + '" data-go="' + s.id + '"' +
      (on ? ' aria-current="page"' : '') + '>' + navIcon(s.icon) +
      '<span>' + s.label + '</span><span class="grow"></span>' + badge + '</button>';
  }).join('');
}

/* ── inbox rendering ───────────────────────────────── */
/* Money reads the way it reads on a statement: one ink colour, and money going
   OUT in brackets. Red-for-out / green-for-in turned every ordinary payment into
   an alarm, and "30,648 out" said in words what the brackets already say. */
function amountCell(raw){
  const s = String(raw == null ? '' : raw).trim();
  if(!s) return '';
  return '<span class="qamt">' + bracketed(raw) + '</span>';
}
function bracketed(raw, dp){
  const n = money(raw);
  const shown = fmtMoney(Math.abs(n), dp);
  return n < 0 ? '(' + shown + ')' : shown;
}
/* The engine writes a question for every parked line, but its fallback wording
   ("What economic event was this?" / "any earned evidence") says nothing a
   reader cannot already see. Those are suppressed; a question that carries real
   information is shown verbatim, exactly as the engine wrote it. */
const NO_DATA_NOTE = 'Connect a bank account or migrate your existing records, and this fills in.';
const GENERIC_ASK = /^what economic event was this/i;
const GENERIC_MISSING = /^any earned evidence$/i;

/* ── the engine speaks to its operators; this screen speaks to the owner ──
   The engine annotates its own reasoning - which IAS 1 function it could not
   pick, what evidence tier a name reached, what the mesh does or does not know,
   whether a classifier was unsure. That is the right vocabulary for the people
   who built it and the wrong one for somebody who just wants to know what the
   payment was for. Nothing below is dumbed down: the engine's own QUESTION is
   kept word for word. Only its commentary about itself is dropped.

   Filtered line by line, not blob by blob - one message often pairs a sentence
   about the model with a perfectly plain sentence about the purchase, and the
   second is the one worth keeping. */
const ENGINE_SPEAK = new RegExp([
  'model', 'classif', 'IAS ?1', 'IFRS( for SMEs)? ?[0-9]', 'evidence tier', 'the mesh',
  'guess', 'seen [0-9]+ time', 'rests on', 'material[)]', 'undiscounted', 'vocabulary',
  'recognition treatment', 'business_purpose', 'corroborat', 'inferred',
  'unclassified', 'witness', 'the narrative', 'registr(y|ies)', 'heuristic',
  'confidence', 'no owner answer', 'earned evidence', 'suspense', 'kernel',
  'parked', 'routed'
].join('|'), 'i');

/* The function enums are the engine's account names. An owner picks what the
   money was FOR, in their own words; the enum goes back to the engine unchanged. */
const FN_LABEL = {
  cost_of_sales:'Delivering the product or service',
  r_and_d:'Building the product',
  selling:'Winning customers (sales & marketing)',
  sales_marketing:'Winning customers (sales & marketing)',
  distribution:'Getting goods to customers',
  administrative:'Running the business',
  g_and_a:'Running the business'
};
function fnLabel(v){
  return FN_LABEL[v] || String(v || '').replace(/_/g, ' ')
    .replace(/^./, function(c){ return c.toUpperCase(); });
}

/* ── machine narratives, read back in English ─────────────────────────────
   The ledger stores a narrative built for machines to match on:

     [tick:rev:workbook:bt_l3dujb2gt1x3:PERIOD:2025-03-31] IFRS 15.31 workbook:...
     Accrued net_pay 2025-03
     WIRE ANTHROPIC INV-2025-770529 [22849.77 now rests on this guess (material)]

   The owner gets the sentence; the raw string stays in the ledger and in the
   exports untouched, so nothing an auditor relies on is rewritten. This is a
   deterministic read of patterns the engine itself writes - no model involved.
   Anything unrecognised is passed through exactly as stored. */
const MONTH_SHORT = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
function periodWords(ym){
  const p = String(ym || '').split('-');
  if(p.length < 2) return '';
  const m = MONTH_SHORT[Number(p[1]) - 1];
  return m ? m + ' ' + p[0] : '';
}
function plainDesc(raw, cp){
  let t = String(raw == null ? '' : raw).trim();
  if(!t) return '';

  /* The engine prefixes its own narratives with what it DID: "SUSPENSE ACME" (parked
     to ask you), "RECLASS ACME" (moved once you answered), "Cost review aws" and
     "Cash purchase gsuite" (recorded from the bank reference). The owner wants who it
     was, so the prefix goes and the counterparty is used where the row has one. */
  const parked = t.match(/^(?:SUSPENSE|RECLASS)[ ]+(.+)$/);
  if(parked) t = parked[1];
  const worked = t.match(/^(?:Cost review|Cash purchase)[ ]+(.+)$/i);
  if(worked){
    const who = String(cp || '').trim();
    t = who ? (who === who.toLowerCase()
                 ? who.split(' ').map(function(w){ return w.charAt(0).toUpperCase() + w.slice(1); }).join(' ')
                 : who)
            : worked[1];
  }

  /* revenue recognised for a period against a contract */
  const tick = t.match(/^[[]tick:rev:[^:]+:([^:]+):PERIOD:([0-9]{4}-[0-9]{2})/i);
  if(tick){
    /* The contract id (bt_l3dujb2gt1x3) is a database key. It meant nothing to a
       reader and made forty identical-looking rows look like forty different
       things. The row carries its own date and amount; the id lives on the
       posting itself for anyone who opens it. */
    const per = periodWords(tick[2]);
    return 'Revenue earned' + (per ? ' in ' + per : '');
  }
  /* month-end accruals: "Accrued net_pay 2025-03" */
  const acc = t.match(/^Accrued[ ]+([A-Za-z_]+)[ ]+([0-9]{4}-[0-9]{2})$/);
  if(acc){
    const what = acc[1].replace(/_/g, ' ');
    const per = periodWords(acc[2]);
    return 'Wages owed at the end of ' + (per || acc[2]) +
      (what.toLowerCase() === 'net pay' ? '' : ' (' + what + ')');
  }
  /* a real narrative with the engine's working bolted on in brackets */
  t = t.replace(/[[][^\]]*[\]]/g, ' ').replace(/[ ]{2,}/g, ' ').trim();
  /* a leading event enum - "INTERNAL_TRANSFER Wise -> Citi" - said in words */
  t = t.replace(/^([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)[ ]*/, function(_, ev){
    return labelFor(ev) + ' — ';
  });
  return t.replace(/[ ]*->[ ]*/g, ' to ');
}

function plainAsk(s){
  const CR = String.fromCharCode(13), LF = String.fromCharCode(10);
  return String(s == null ? '' : s)
    .split(CR).join('')
    .split(LF)
    .map(function(l){ return l.trim(); })
    .filter(function(l){
      return l && !GENERIC_ASK.test(l) && !ENGINE_SPEAK.test(l);
    })
    .join(' ');
}


function qCard(q){
  const a = state.answers[q.id];
  const ask = plainAsk(q.ask);
  /* q.missing lists the engine's own field names - "recognition treatment",
     "business_purpose". They tell an owner nothing and read as a fault report,
     so they are not shown. The box below already asks the only question. */

  // THE ENGINE'S OWN ANSWERS FIRST, as one-tap chips - the same list the WhatsApp
  // menu offers, so the phone and the screen ask the same question the same way.
  // The box stays behind "Something else": the engine still reads a sentence, it
  // just should not have to when it already knows the likely answers.
  // SUPPLIER_PAYMENT is left off: it needs a second question (which supplier) that
  // a single tap cannot answer, and tapping it only produced a refusal.
  const box = '<div class="answerbox">' +
      '<input type="text" data-free="' + q.id + '" placeholder="Tell us what this was for" ' +
        'autocomplete="off" value="' + esc(state.drafts['data-free=' + q.id] || '') + '">' +
      '<button class="chip pri" data-ansfree="' + q.id + '">Submit</button>' +
    '</div>';
  const opts = ((state.opts || {})[q.id] || []).filter(function(o){
    return o !== 'SUPPLIER_PAYMENT' && o !== 'OTHER';
  });
  const main = opts.filter(function(o){ return o !== 'NOT_SURE'; });
  const open = state.freeOpen && state.freeOpen[q.id];
  const picker = !main.length ? box :
    '<div class="chips answers">' +
      main.slice(0, 4).map(function(o){
        return '<button class="chip" data-ans="' + q.id + '" data-target="' + esc(o) + '">' +
          esc(labelFor(o)) + '</button>';
      }).join('') +
      (open ? main.slice(4).map(function(o){
        return '<button class="chip" data-ans="' + q.id + '" data-target="' + esc(o) + '">' +
          esc(labelFor(o)) + '</button>';
      }).join('') : '') +
      (open ? '' : '<button class="chip quiet" data-more="' + q.id + '">Something else…</button>') +
    '</div>' +
    (open ? box : '') +
    (opts.indexOf('NOT_SURE') !== -1
      ? '<button class="linkbtn" data-ans="' + q.id + '" data-target="NOT_SURE">Not sure yet</button>'
      : '');
  const body = a
    ? '<div class="chips"><span class="answered">' + esc(a.label || a.target) + '</span>' +
        '<button class="chip pri" data-undo="' + q.id + '">Recall</button></div>'
    : picker;

  return '<div class="q" id="q-' + q.id + '">' +
    '<div class="qhead"><span class="qdate">' + esc(q.date || '') + '</span>' +
      '<span class="qdesc">' + esc(plainDesc(q.desc || q.counterparty) ||
        '(no counterparty on the bank line)') + '</span>' +
      '<span class="qmoney">' + (String(q.amount || '').trim()
          ? amountCell(q.amount)
          : '<span class="qamt none">amount not on the bank line</span>') +
        '<span class="qid">1 payment</span></span></div>' +
    (ask ? '<p class="ask">' + esc(ask) + '</p>' : '') +
    '<div class="qfoot">' + body + '</div></div>';
}


function haltCard(h){
  return '<div class="q block">' +
    '<div class="qtop"><span class="qdesc">' + esc(h.desc || h.counterparty || h.id) + '</span>' +
      '<span class="qid">' + esc(h.id) + '</span>' +
      '<span class="qamt out" style="margin-left:auto">blocks the close</span></div>' +
    (plainAsk(h.ask) ? '<p class="ask">' + esc(plainAsk(h.ask)) + '</p>' : '') +
    '<p class="missing">This one needs the paperwork, not a category - ' +
    'send the invoice or receipt and it will go through on its own.</p></div>';
}
function inboxHTML(){
  const loaded = state.questions.length || state.halts.length;
  const head =
    '<div class="phead"><div class="grow"><h1>Inbox</h1>' +
      '<p class="lede">Everything here is waiting on you. The month cannot close automatically while any of it remains.</p></div>' +
      /* Every screen polls the engine on its own, so Refresh was a button for
         something that already happens, and the Live pill reported a connection
         on screens that cannot draw a figure without one. Both gone app-wide.
         A LOST connection still says so - see the reconnecting banner. */
      '<div style="display:flex;gap:8px">' +
      (state.live ? ''
        : (loaded ? '<button class="tbtn" data-act="load">Reload files</button>' +
                    '<button class="tbtn" data-act="clear">Clear</button>' : '')) +
      '</div></div>';

  if(!loaded){
    /* The file pickers are gone. They were from before the app read the books
       itself: the person was asked to go and find suspense.json and halts.json
       on disk and hand them over. Pepper opens the run; nobody should be
       loading raw engine files through a browser dialog. */
    return head + '<div class="card blank">' +
      '<div class="icon">' + ICON.mTodos + '</div>' +
      '<h2>Not enough data available.</h2>' +
      '<p>' + NO_DATA_NOTE + '</p>' +
      '</div>';
  }

  /* FOUR QUEUES, FOUR DIFFERENT QUESTIONS.

       Pending      "what was this payment?"          — the engine could not identify it
       Mapping      "which caption reports it?"       — identified, posted, caption open
       Connections  "how long is the agreement?"      — identified, needs a contract fact
       Answered     what you have already settled

     They were one list, and that is why a £391 vehicle lease read as "nobody could
     identify this" when the engine knew exactly what it was and needed only its term.
     A caption question and a contract question take different answers — one a choice
     from a list, the other a number off an agreement — so they get different tabs. */
  const crGroups = ((state.creviews || {}).groups || []).filter(function(g){ return g.posted; });
  const cxRows   = ((state.conns || {}).connections || []);
  const tabs = [
    {id:'open',        label:'Pending items', n:openQs().length},
    {id:'mapping',     label:'Categories',    n:crGroups.length},
    {id:'connections', label:'Agreements',    n:cxRows.length},
    {id:'answered',    label:'Answered',      n:answeredQs().length}
  ];
  let list = '';
  if(state.tab === 'mapping'){
    list = crGroups.length ? costReviewPanel(true)
      : '<div class="card blank"><h2>Nothing to map.</h2>' +
        '<p>Every posted cost has a business function. A cost whose treatment is still ' +
        'unresolved sits in Pending items, because a caption cannot settle it.</p></div>';
  } else if(state.tab === 'connections'){
    list = cxRows.length ? connectionsPanel(true)
      : '<div class="card blank"><h2>No agreements waiting.</h2>' +
        '<p>Leases and other agreements Pepper cannot read without their term appear here, with the fields it needs.</p></div>';
  } else if(state.tab === 'open'){
    const qs = openQs();
    const groups = groupQuestions(qs);
    list = qs.length ? '<div class="qlist">' + groups.map(gCard).join('') + '</div>'
      : '<div class="card blank"><h2>Nothing pending.</h2>' +
        '<p>Everything is as complete as the evidence allows, so the month can close.</p></div>';
  } else {
    const qs = answeredQs();
    list = qs.length ? '<div class="qlist">' + qs.map(qCard).join('') + '</div>'
      : '<div class="card blank"><h2>Nothing answered yet.</h2>' +
        '<p>Answers you give in this session appear here before you apply them.</p></div>';
  }


  const roBanner = (state.live && !state.writes)
    ? '<div class="banner">Connected read-only — answers stay in this browser and '
      + 'are not recorded. Restart with <code>--writes</code> to post them.</div>' : '';
  return head + roBanner +
    '<div class="tabs">' + tabs.map(function(t){
      return '<button class="tab' + (state.tab===t.id?' on':'') + '" data-tab="' + t.id + '">' +
        t.label + '<span class="count' + (t.id==='blocked'&&t.n?' blocked':(t.id==='open'&&t.n?' live':'')) +
        '">' + t.n + '</span></button>';
    }).join('') + '</div>' + list +
    '';
}

function render(){
  const focus = captureFocus();          // a poll must not steal the caret
  const s = SCREENS.filter(function(x){ return x.id === state.route; })[0] || SCREENS[0];
  renderNav();
  document.getElementById('crumb').textContent = s.label;
  document.getElementById('crumbCo').textContent = companyName(currentCompany());
  if(s.frame){
    // THE FRAME SURVIVES THE POLL. This redraw runs every few seconds; replacing the
    // iframe each time reloaded the screen inside it - an invoice being typed would be
    // wiped mid-sentence. It is only (re)built when the screen or the company changes.
    const src = s.frame + (state.entityId ? '?entity=' + encodeURIComponent(state.entityId) : '');
    const have = document.querySelector('#page iframe.framed');
    if(!have || have.getAttribute('src') !== src)
      document.getElementById('page').innerHTML =
        '<iframe class="framed" src="' + esc(src) + '" title="' + esc(s.title) + '"></iframe>';
    document.title = s.title + ' · Pepper';
    return;
  }
  patchPage((s.id === 'inbox') ? inboxHTML() :
    (s.id === 'dashboard') ? dashboardHTML() :
    (s.id === 'transactions') ? transactionsHTML() :
    (s.id === 'master') ? masterHTML() :
    (s.id === 'ledger') ? ledgerHTML() :
    (s.id === 'close') ? closeHTML() :
    (s.id === 'entity') ? entityHTML() :
    (s.id === 'policies') ? policiesHTML() :
    (s.id === 'gl') ? glHTML() :
    (s.id === 'migration') ? migrationHTML() :
    '<div class="phead"><div class="grow"><h1>' + s.title + '</h1><p class="lede">' + s.lede + '</p></div></div>' +
    '<div class="card blank"><div class="icon">' + ICON[s.icon] + '</div>' +
      '<h2>' + s.blank + '</h2><p>' + s.blankBody + '</p>' +
      '<div class="note">' + s.id + ' · placeholder</div></div>');
  document.title = s.title + ' · Pepper';
  restoreFocus(focus);
}

/* ── redraw by patching, not by replacing ─────────────────────────────────
   The page redraws on every poll. Assigning innerHTML threw the whole screen
   away each time and built it again: the caret, a half-scrolled panel, an open
   <details> and the hover state all went with it, and captureFocus/restoreFocus
   exist only to put the caret back. This walks the new HTML against the page and
   changes only what differs, so an element that did not change is the SAME
   element after the poll. Elements with an id are matched by it wherever they
   moved (the Inbox cards are q-<id> / g-<id>), so a card leaving the queue does
   not rebuild every card after it.

   Every handler in the app is delegated from document, so a surviving element
   needs no re-wiring. The field you are typing in is left alone; every other
   field takes the value the new HTML gives it, exactly as a rebuild did. */
function patchPage(html){
  const tpl = document.createElement('template');
  tpl.innerHTML = html;
  patchChildren(document.getElementById('page'), tpl.content);
}
function sameNode(a, b){
  if(a.nodeType !== b.nodeType) return false;
  if(a.nodeType !== 1) return true;
  return a.tagName === b.tagName && (a.id || '') === (b.getAttribute('id') || '');
}
function patchChildren(from, to){
  let cur = from.firstChild, next = to.firstChild;
  while(next){
    const after = next.nextSibling;
    if(!cur){ from.appendChild(next); next = after; continue; }
    const id = next.nodeType === 1 ? next.getAttribute('id') : '';
    if(id && !(cur.nodeType === 1 && cur.id === id)){
      const moved = [].filter.call(from.children, function(c){ return c.id === id; })[0];
      if(moved){ from.insertBefore(moved, cur); cur = moved; }
    }
    if(sameNode(cur, next)){ patchNode(cur, next); cur = cur.nextSibling; }
    else from.insertBefore(next, cur);
    next = after;
  }
  while(cur){ const gone = cur; cur = cur.nextSibling; from.removeChild(gone); }
}
function patchNode(a, b){
  if(a.nodeType !== 1){
    if(a.nodeValue !== b.nodeValue) a.nodeValue = b.nodeValue;
    return;
  }
  const wasOpen = a.tagName === 'DETAILS' && a.open;   // the reader opened it; keep it open
  [].slice.call(a.attributes).forEach(function(at){
    if(!b.hasAttribute(at.name)) a.removeAttribute(at.name);
  });
  [].slice.call(b.attributes).forEach(function(at){
    if(a.getAttribute(at.name) !== at.value) a.setAttribute(at.name, at.value);
  });
  if(wasOpen) a.open = true;
  const tag = a.tagName, typing = a === document.activeElement;
  if(tag === 'IFRAME') return;
  if(tag === 'INPUT'){
    if(!typing){
      if(a.type === 'checkbox' || a.type === 'radio') a.checked = b.hasAttribute('checked');
      else if(a.value !== (b.getAttribute('value') || '')) a.value = b.getAttribute('value') || '';
    }
    return;
  }
  if(tag === 'TEXTAREA'){
    if(!typing && a.value !== b.value) a.value = b.value;
    return;
  }
  patchChildren(a, b);
  if(tag === 'SELECT' && !typing){
    const pick = b.querySelector('option[selected]');
    a.value = pick ? pick.value : (a.options[0] ? a.options[0].value : '');
  }
}
