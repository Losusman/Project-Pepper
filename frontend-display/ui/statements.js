/* Pepper - statements, the period toolbar, the company switcher, Excel export.
   Part of the app shell (index.html); the files load in order and share one scope. */
/* ── statement toolbar ─────────────────────────────────────────────────
   Every control here changes a REAL parameter the engine already takes:
   basis is Dashboard's own selector, the range is start/end, and density
   only changes how much of the same statement is shown. Nothing is
   cosmetic and nothing is recomputed in the browser. */
state.stmtView = 'summary';      // compact | summary | detailed
state.basis    = 'accrual';      // the selector that runs through all five calculators
state.preset   = '3m';
state.customStart = null; state.customEnd = null;
state.grouping = 'total';        // total | monthly
state.spotOn   = true;

/* Presets are measured from the END OF THE BOOKS, not from today's clock.
   Anchoring on today asked a March-2025 corpus for "the last 3 months" of
   2026 - a window the data cannot reach, which clampRange then had to rescue
   into an odd 24 Jan - 31 Mar. Anchored here, "last 3 months" is simply
   January to March and the label and the figures agree. Today is still the
   anchor for live books that run up to the present. */
function anchorDate(){
  const now = new Date();
  const b = state.booksRange;
  if(!b || !b.last) return now;
  const last = new Date(b.last + 'T00:00:00');
  return (!isNaN(last) && last < now) ? last : now;
}
function rangeFor(){
  if(state.preset === 'custom' && state.customStart && state.customEnd)
    return {start: state.customStart, end: state.customEnd};
  const now = anchorDate();
  if(state.preset === 'ytd')
    return {start: iso(new Date(now.getFullYear(), 0, 1)), end: iso(now)};
  if(state.preset === 'ly')
    return {start: iso(new Date(now.getFullYear() - 1, 0, 1)),
            end:   iso(new Date(now.getFullYear() - 1, 11, 31))};
  const months = {'3m':3, '6m':6, '12m':12}[state.preset] || 3;
  return {start: iso(new Date(now.getFullYear(), now.getMonth() - (months - 1), 1)),
          end: iso(now)};
}
function rangeLabel(){
  const r = clampRange(rangeFor());
  const f = function(s){
    const d = new Date(s + 'T00:00:00');
    return isNaN(d) ? s : d.toLocaleString(undefined, {month:'short', year:'numeric'});
  };
  return f(r.start) + ' – ' + f(r.end);
}
function ent(){ return state.entityId ? '&entity=' + encodeURIComponent(state.entityId) : ''; }

/* EVERYTHING THAT BELONGS TO ONE COMPANY, dropped the instant the company changes.

   Switching set `state.entityId` and re-rendered immediately, and the render drew from
   `state.dash`, `state.questions` and the rest — which still held the PREVIOUS company.
   The new figures arrived a second later and replaced them, so the wrong company's numbers
   were on screen in between; and if a panel came back empty, or the fetch failed, they
   stayed there. A page that shows the last company it managed to load, rather than the one
   the picker says, is the same shape of wrong as a book that shows the last balance it
   managed to tie.

   `lastSig` is in here for a reason that is easy to miss. It suppresses the quiet
   re-render when nothing has changed, and it is computed from question ids and halt count
   — so two companies that are both quiet produce the SAME signature, the refresh is
   suppressed as "no change", and the inbox keeps the previous company's rows. Early in a
   run every company is quiet, which is exactly when someone is clicking between them. */
function clearCompanyData(){
  state.dash = null; state.series = null; state.spot = null; state.fs = null;
  state.dashError = null; state.controls = null; state.booksRange = null;
  state.settings = null; state.settingsTried = false;   // another company's settings
  state.questions = []; state.halts = []; state.answers = {}; state.drafts = {};
  state.source = null; state.lastSig = null; state.expanded = {};
  state.tx = null; state.txError = null;
  state.master = null; state.masterError = null;
  state.ledger = null; state.ledgerError = null; state.ledgerKey = '';
  closeDrawer();
  state.gl = null; state.glError = null; state.glAccount = null;
  state.queueLoaded = false;
}
function qs(){
  const r = clampRange(rangeFor());
  return '?start=' + r.start + '&end=' + r.end + '&basis=' + state.basis + ent();
}

/* Presets, plus the two calendar-year windows a year-on-year read needs.
   Anything the presets do not describe is honestly labelled Custom. */
const PRESETS = [
  {id:'3m',    label:'Last 3 months'},
  {id:'6m',    label:'Last 6 months'},
  {id:'12m',   label:'Last 12 months'},
  {id:'ytd',   label:'This year to date'},
  {id:'ly',    label:'Last calendar year'},
  {id:'custom',label:'Custom'}
];
function iso(d){
  return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') +
         '-' + String(d.getDate()).padStart(2, '0');
}
/* The date inputs already refuse a day the books do not cover. A preset is the
   same promise in words, so it is held to the same rule: "Last 6 months" over a
   corpus that starts in December 2024 cannot deliver six months, and offering it
   produced two different labels over one identical set of figures. A preset whose
   window begins before the books do is shown, but disabled, with the reason. */
function presetReach(id){
  const now = anchorDate();
  if(id === 'ytd') return iso(new Date(now.getFullYear(), 0, 1));
  if(id === 'ly')  return iso(new Date(now.getFullYear() - 1, 0, 1));
  const months = {'3m':3, '6m':6, '12m':12}[id] || 3;
  return iso(new Date(now.getFullYear(), now.getMonth() - (months - 1), 1));
}
function presetAvailable(id){
  const b = state.booksRange;
  if(!b || !b.first) return true;
  return presetReach(id) >= b.first;
}

function presetLabel(){
  const p = PRESETS.filter(function(x){ return x.id === state.preset; })[0];
  return p ? p.label : 'Custom';
}

function seg(options, current, attr){
  return '<div class="seg">' + options.map(function(o){
    return '<button class="' + (current === o.id ? 'on' : '') + '" ' + attr + '="' + o.id +
      '">' + esc(o.label) + '</button>';
  }).join('') + '</div>';
}

function statementToolbar(){
  const tabs = [{id:'cash', label:'Cash & Activity'}, {id:'pl', label:'Profit & Loss'},
                {id:'bs', label:'Balance Sheet'}];
  const density = [{id:'compact', label:'Compact'}, {id:'summary', label:'Summary'},
                   {id:'detailed', label:'Detailed'}];
  return '<div class="stbar">' +
      '<div class="dtabs">' + tabs.map(function(t){
        return '<button class="tab' + (state.dtab === t.id ? ' on' : '') +
          '" data-dtab="' + t.id + '">' + t.label + '</button>';
      }).join('') + '</div>' +
      '<span class="grow"></span>' +
      seg(density, state.stmtView, 'data-density') +
      '<button class="tbtn" data-act="export">Export</button>' +
    '</div>' +
    '<div class="stfilters">' +
      '<button class="ctl" data-menu2="grouping">' +
        (state.grouping === 'total' ? 'Total' : 'By month') + ' <span class="cv">▾</span></button>' +
      '<div class="daterange">' +
        '<button class="ctl flat" data-menu2="preset">' +
          esc(presetLabel()) +
        '</button>' +
        '<button class="ctl flat solid" data-menu2="preset">' + esc(rangeLabel()) +
        ' <span class="cal">🗓</span></button>' +
      '</div>' +
      '<button class="ctl" data-menu2="basis">' +
        (state.basis === 'cash' ? 'Cash' : 'Accrual') + ' <span class="cv">▾</span></button>' +
      '<button class="ctl spot' + (state.spotOn ? ' on' : '') + '" data-act="spottoggle">' +
        'Spotlight</button>' +
    '</div>';
}

/* control menus — plain popovers, positioned off the button that opened them */
function ctlMenu(kind, anchor){
  if(kind === 'company'){ companyMenu(anchor); return; }
  let html = '';
  if(kind === 'grouping'){
    html = '<div class="sec">Show</div>' +
      '<button class="' + (state.grouping === 'total' ? 'on' : '') + '" data-set="grouping:total">Total</button>' +
      '<button class="' + (state.grouping === 'monthly' ? 'on' : '') + '" data-set="grouping:monthly">By month</button>';
  } else if(kind === 'basis'){
    html = '<div class="sec">Basis</div>' +
      '<button class="' + (state.basis === 'accrual' ? 'on' : '') + '" data-set="basis:accrual">' +
        'Accrual</button>' +
      '<button class="' + (state.basis === 'cash' ? 'on' : '') + '" data-set="basis:cash">' +
        'Cash</button>';
  } else {
    const r = clampRange(rangeFor());
    const b = state.booksRange;
    const bounds = b ? ' min="' + b.first + '" max="' + b.last + '"' : '';
    html = '<div class="sec">Period</div>' +
      PRESETS.filter(function(p){ return p.id !== 'custom'; }).map(function(p){
        const ok = presetAvailable(p.id);
        return '<button class="' + (state.preset === p.id ? 'on' : '') +
          (ok ? '' : ' nodata') + '" data-set="preset:' + p.id + '"' +
          (ok ? '' : ' disabled') +
          '>' + esc(p.label) +
          '</button>';
      }).join('') +
      '<div class="sec">Custom range</div>' +
      '<div style="display:flex;gap:6px;align-items:center;padding:2px 8px 4px">' +
        '<input type="date" id="cStart" value="' + (state.customStart || r.start) + '"' + bounds + '>' +
        '<span style="color:var(--ink-ghost);font-size:12px">to</span>' +
        '<input type="date" id="cEnd" value="' + (state.customEnd || r.end) + '"' + bounds + '>' +
      '</div>' +
      '<div style="padding:2px 8px 6px"><button class="tbtn pri" id="applyRange" ' +
        'style="width:100%;justify-content:center">Apply range</button></div>';
  }
  openPop(anchor, html);
}
/* CSV of whatever statement is on screen — the same figures, nothing re-derived */
function statementCSV(){
  const rows = [];
  document.querySelectorAll('.stpanel table.fs tr').forEach(function(tr){
    rows.push(Array.prototype.map.call(tr.querySelectorAll('th,td'), function(c){
      const t = c.textContent.trim();
      return /[",\n]/.test(t) ? '"' + t.replace(/"/g, '""') + '"' : t;
    }).join(','));
  });
  return rows.join('\r\n');
}


/* ── company switcher ──────────────────────────────────────────────────
   The engine already knows about tenants (backend/pepper/entities.py:
   Registry.resolve, and _Engine.get(entity_id)). What the API does not yet
   expose is a list of them, or an `entity` parameter on the read endpoints.
   So this asks for /api/entities, uses it when it is there, and falls back
   to the single configured root when it is not — nothing is invented, and
   the switcher lights up the moment those two pieces land. */
state.entities = [];
state.entityId = '';

function companyName(e){
  if(e && e.name) return e.name;
  const path = String((e && e.root) || state.apiRoot || '');
  // no backslash literal here: a Windows root must split the same either way
  const parts = path.split(String.fromCharCode(92)).join('/')
    .split('/').filter(Boolean);
  const i = parts.lastIndexOf('books');
  const leaf = i > 0 ? parts[i - 1] : parts[parts.length - 1];
  return leaf || 'This entity';
}
function initials(name){
  return String(name || '?').trim().charAt(0).toUpperCase() || '?';
}
function currentCompany(){
  const hit = (state.entities || []).filter(function(e){ return e.entity_id === state.entityId; })[0];
  return hit || {entity_id: state.entityId, name: companyName(null), root: state.apiRoot};
}

async function loadEntities(){
  try {
    const r = await API.get('/api/entities');
    state.entities = (r && r.entities) || [];
    state.entityProblems = (r && r.problems) || [];
    if(!state.entityId && r && r.default) state.entityId = r.default;
    if(!state.entityId && state.entities.length) state.entityId = state.entities[0].entity_id || '';
  } catch(e){
    state.entities = [];             // no endpoint yet — single tenant, as configured
  }
  renderWorkspace();
}

function renderWorkspace(){
  const el = document.getElementById('workspace');
  if(!el) return;
  const c = currentCompany();
  const name = companyName(c);
  const n = (state.entities || []).length;
  el.innerHTML = '<span class="wsq">' + esc(initials(name)) + '</span>' +
    '<span class="wsname">' + esc(name) +
      '<span class="wssub"><br>' + (n > 1 ? n + ' companies' : 'Live data') + '</span></span>' +
    '<span class="cv">▾</span>';
}

function companyMenu(anchor){
  const list = (state.entities || []).length ? state.entities : [currentCompany()];
  const rows = list.map(function(e){
    const name = companyName(e);
    const on = (e.entity_id || '') === state.entityId;
    // No root here on purpose: entities.public() withholds it — where the books
    // live is deployment detail, not something a browser needs.
    const sub = e.entity_id
      ? esc(e.entity_id) + (e.status && e.status !== 'active' ? ' · ' + esc(e.status) : '')
      : esc(state.apiRoot || '');
    return '<button class="coy' + (on ? ' on' : '') + '" data-entity="' + esc(e.entity_id || '') + '">' +
      '<span class="wsq">' + esc(initials(name)) + '</span>' +
      '<span class="coyname">' + esc(name) +
        '<span class="coyroot">' + sub + '</span></span>' +
      (on ? '<span class="tick">✓</span>' : '') + '</button>';
  }).join('');
  const note = (state.entities || []).length > 1 ? '' :
    '<div class="hint2">One company in this deployment. More appear here as they are ' +
    'added to <code>entities.json</code>.</div>';
  const probs = (state.entityProblems || []).length
    ? '<div class="hint2" style="color:var(--amber)">' +
      (state.entityProblems || []).map(esc).join('<br>') + '</div>' : '';
  openPop(anchor, '<div class="sec">Company</div>' +
    '<div class="coylist">' + rows + '</div>' + probs + note);
}


/* ══ Excel export ═══════════════════════════════════════════════════════
   A real .xlsx (a ZIP of OOXML parts, built here, no library) with one
   sheet per thing you asked for. Money stays the exact string the ledger
   produced — written as text, never re-parsed into a float on the way out. */
const CRCT = (function(){
  const t = new Uint32Array(256);
  for(let n=0;n<256;n++){ let c=n; for(let k=0;k<8;k++) c = c&1 ? 0xEDB88320 ^ (c>>>1) : c>>>1; t[n]=c>>>0; }
  return t;
})();
function crc32(u8){
  let c = 0xFFFFFFFF;
  for(let i=0;i<u8.length;i++) c = CRCT[(c ^ u8[i]) & 0xFF] ^ (c >>> 8);
  return (c ^ 0xFFFFFFFF) >>> 0;
}
const enc8 = function(s){ return new TextEncoder().encode(s); };

function zipStore(entries){
  const local = [], central = [];
  let offset = 0;
  entries.forEach(function(e){
    const nb = enc8(e.name), crc = crc32(e.bytes), size = e.bytes.length;
    const lh = new Uint8Array(30 + nb.length), dv = new DataView(lh.buffer);
    dv.setUint32(0,0x04034b50,true); dv.setUint16(4,20,true); dv.setUint16(6,0,true);
    dv.setUint16(8,0,true); dv.setUint16(10,0,true); dv.setUint16(12,0x21,true);
    dv.setUint32(14,crc,true); dv.setUint32(18,size,true); dv.setUint32(22,size,true);
    dv.setUint16(26,nb.length,true); dv.setUint16(28,0,true);
    lh.set(nb,30);
    local.push(lh, e.bytes);
    const cd = new Uint8Array(46 + nb.length), cv = new DataView(cd.buffer);
    cv.setUint32(0,0x02014b50,true); cv.setUint16(4,20,true); cv.setUint16(6,20,true);
    cv.setUint16(8,0,true); cv.setUint16(10,0,true); cv.setUint16(12,0,true); cv.setUint16(14,0x21,true);
    cv.setUint32(16,crc,true); cv.setUint32(20,size,true); cv.setUint32(24,size,true);
    cv.setUint16(28,nb.length,true); cv.setUint32(42,offset,true);
    cd.set(nb,46);
    central.push(cd);
    offset += lh.length + size;
  });
  const cdSize = central.reduce(function(a,b){ return a+b.length; },0);
  const end = new Uint8Array(22), ev = new DataView(end.buffer);
  ev.setUint32(0,0x06054b50,true); ev.setUint16(8,entries.length,true);
  ev.setUint16(10,entries.length,true); ev.setUint32(12,cdSize,true); ev.setUint32(16,offset,true);
  const all = local.concat(central,[end]);
  const out = new Uint8Array(all.reduce(function(a,b){ return a+b.length; },0));
  let p = 0; all.forEach(function(c){ out.set(c,p); p += c.length; });
  return out;
}

const XCOL = ['A','B','C','D','E','F','G','H','I','J','K','L','M','N','O','P'];
function xesc(s){
  return String(s == null ? '' : s).replace(/&/g,'&amp;').replace(/</g,'&lt;')
    .replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}
function sheetXML(rows){
  const body = rows.map(function(r, ri){
    const cells = r.map(function(v, ci){
      const ref = (XCOL[ci] || 'A') + (ri + 1);
      const raw = String(v == null ? '' : v);
      // A money string like -830.00 is written as a NUMBER so Excel can sum it;
      // everything else stays text so account codes and ids keep their shape.
      if(ri > 0 && /^-?\d+(\.\d+)?$/.test(raw) && raw !== '')
        return '<c r="' + ref + '"><v>' + raw + '</v></c>';
      return '<c r="' + ref + '" t="inlineStr"><is><t xml:space="preserve">' +
        xesc(raw) + '</t></is></c>';
    }).join('');
    return '<row r="' + (ri + 1) + '">' + cells + '</row>';
  }).join('');
  return '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
    '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">' +
    '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" ' +
    'activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>' +
    '<sheetData>' + body + '</sheetData></worksheet>';
}
const XP = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>';
const XNS = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships';
function buildWorkbook(sheets){
  sheets = sheets.filter(function(s){ return s && s.rows && s.rows.length; });
  const overrides = sheets.map(function(s, i){
    return '<Override PartName="/xl/worksheets/sheet' + (i + 1) + '.xml" ' +
      'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>';
  }).join('');
  const tags = sheets.map(function(s, i){
    return '<sheet name="' + xesc(s.name.slice(0, 31)) + '" sheetId="' + (i + 1) +
      '" r:id="rId' + (i + 1) + '"/>';
  }).join('');
  const rels = sheets.map(function(s, i){
    return '<Relationship Id="rId' + (i + 1) + '" Type="' + XNS +
      '/worksheet" Target="worksheets/sheet' + (i + 1) + '.xml"/>';
  }).join('');
  const parts = [
    {name:'[Content_Types].xml', text: XP +
      '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">' +
      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>' +
      '<Default Extension="xml" ContentType="application/xml"/>' +
      '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>' +
      overrides + '</Types>'},
    {name:'_rels/.rels', text: XP +
      '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
      '<Relationship Id="rId1" Type="' + XNS + '/officeDocument" Target="xl/workbook.xml"/></Relationships>'},
    {name:'xl/workbook.xml', text: XP +
      '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="' +
      XNS + '"><sheets>' + tags + '</sheets></workbook>'},
    {name:'xl/_rels/workbook.xml.rels', text: XP +
      '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
      rels + '</Relationships>'}
  ].concat(sheets.map(function(s, i){
    return {name:'xl/worksheets/sheet' + (i + 1) + '.xml', text: sheetXML(s.rows)};
  }));
  return zipStore(parts.map(function(p){ return {name:p.name, bytes:enc8(p.text)}; }));
}

/* ── the sheets, built from what the engine returns ─────────────────── */
function sheetsFromApi(fs, accounts, journal, taccounts, registers, inbox){
  const out = [];
  const num = function(v){ return String(v == null ? '' : v); };

  if(fs && fs.pnl){
    const rows = [['Caption', 'As at ' + (fs.as_of || '')]];
    rows.push(['Revenue', num(fs.pnl.revenue)]);
    rows.push(['Cost of sales', num(fs.pnl.cost_of_sales)]);
    rows.push(['Gross profit', num(fs.pnl.gross_profit)]);
    (fs.pnl.below_gross || []).forEach(function(r){ rows.push([r.caption, num(r.amount)]); });
    rows.push(['Operating profit', num(fs.pnl.operating_profit)]);
    rows.push(['Net', num(fs.pnl.net)]);
    out.push({name:'Profit and loss', rows:rows});
  }
  if(fs && (fs.months || []).length){
    const head = ['Caption'].concat(fs.months.map(function(m){ return m.month; }));
    const pick = function(label, f){ return [label].concat(fs.months.map(f)); };
    const caps = ((fs.pnl || {}).below_gross || []).map(function(r){ return r.caption; });
    const rows = [head,
      pick('Revenue', function(m){ return num(m.revenue); }),
      pick('Cost of sales', function(m){ return num(m.cost_of_sales); }),
      pick('Gross profit', function(m){ return num(m.gross_profit); })];
    caps.forEach(function(c){
      rows.push(pick(c, function(m){
        const h = (m.below_gross || []).filter(function(r){ return r.caption === c; })[0];
        return num(h && h.amount);
      }));
    });
    rows.push(pick('Operating profit', function(m){ return num(m.operating_profit); }));
    rows.push(pick('Net', function(m){ return num(m.net); }));
    out.push({name:'P and L by month', rows:rows});
  }
  const sofp = fs && fs.sofp && (fs.sofp.sections || (fs.sofp.sofp && fs.sofp.sofp.sections));
  if(sofp){
    const rows = [['Section', 'Account', 'Amount']];
    sofp.forEach(function(sec){
      (sec.lines || []).forEach(function(l){
        rows.push([sec.section || '', l.account || '', num(l.amount)]);
      });
    });
    out.push({name:'Balance sheet', rows:rows});
  }
  return out;
}

/* journal, t-accounts and the registers — the detail behind the face */
function detailSheets(journal, taccounts, registers, inbox){
  const out = [];
  const num = function(v){ return String(v == null ? '' : v); };
  if(journal && (journal.entries || []).length){
    const rows = [['Date', 'Narrative', 'Account', 'Debit', 'Credit',
                   'Decision', 'Standard', 'Paragraph', 'Entry hash']];
    journal.entries.forEach(function(e){
      const d = e.decision || {};
      (e.lines || []).forEach(function(l){
        rows.push([e.date || '', e.narrative || '', l.account || '',
                   l.side === 'dr' ? num(l.amount) : '',
                   l.side === 'cr' ? num(l.amount) : '',
                   e.decision_id || '', d.standard || '', d.paragraph || '', e.hash || '']);
      });
    });
    out.push({name:'Journal (double entry)', rows:rows});
  }
  if(taccounts && (taccounts.accounts || []).length){
    const rows = [['Account', 'Family', 'Opening', 'Movement', 'Amount', 'Closing', 'Ties']];
    taccounts.accounts.forEach(function(a){
      const keys = a.order && a.order.length ? a.order : Object.keys(a.movements || {});
      if(!keys.length){
        rows.push([a.account, a.family || '', num(a.opening), '', '', num(a.closing),
                   a.ties ? 'yes' : 'NO']);
        return;
      }
      keys.forEach(function(k, i){
        rows.push([a.account, a.family || '', i ? '' : num(a.opening), k,
                   num((a.movements || {})[k]), i === keys.length - 1 ? num(a.closing) : '',
                   i === keys.length - 1 ? (a.ties ? 'yes' : 'NO') : '']);
      });
    });
    out.push({name:'T-accounts', rows:rows});
  }
  if(registers){
    const flat = function(items){
      if(!items || !items.length) return null;
      const keys = Object.keys(items[0]);
      return [keys].concat(items.map(function(r){
        return keys.map(function(k){ return num(r[k]); }); }));
    };
    const a = flat(((registers.assets || {}).items) || []);
    if(a) out.push({name:'Fixed assets', rows:a});
    const l = flat(((registers.leases || {}).items) || []);
    if(l) out.push({name:'Leases', rows:l});
    const sc = flat(((registers.schedules || {}).items) || []);
    if(sc) out.push({name:'Schedules', rows:sc});
  }
  if(inbox && (inbox.items || []).length){
    const rows = [['Bank id', 'Date', 'Description', 'Amount', 'Material', 'Question', 'Missing']];
    inbox.items.forEach(function(i){
      rows.push([i.id, i.date || '', i.description || '', num(i.amount),
                 i.material ? 'yes' : 'no', i.question || '',
                 (i.missing || []).join(' | ')]);
    });
    out.push({name:'Pending items', rows:rows});
  }
  return out;
}

/* Export gathers every endpoint for the CURRENT company and period, then
   writes one workbook. Sheets with no rows are simply absent — an empty
   tab implies data that was looked for and found to be nil, which is a
   different claim from "this deployment has none". */
async function exportWorkbook(){
  const btn = document.querySelector('[data-act="export"]');
  if(btn){ btn.disabled = true; btn.textContent = 'Building…'; }
  const grab = async function(url){ try { return await API.get(url); } catch(e){ return null; } };
  /* the workbook must describe the period the screen is showing */
  const r = clampRange(rangeFor());
  const q = '?start=' + r.start + '&end=' + r.end + ent();
  const [fs, accounts, journal, taccounts, registers, inbox, subledger] = await Promise.all([
    grab('/api/statements?as_of=' + r.end + '&start=' + r.start + '&by=month' + ent()),
    grab('/api/accounts?x=1' + ent()),
    grab('/api/journal?limit=5000' + ent().replace('&', '&')),
    grab('/api/t-accounts?x=1' + ent()),
    grab('/api/registers?x=1' + ent()),
    grab('/api/inbox?x=1' + ent()),
    grab('/api/subledger?as_of=' + r.end + ent())
  ]);
  if(btn){ btn.disabled = false; btn.textContent = 'Export'; }

  const sheets = sheetsFromApi(fs, accounts)
    .concat(detailSheets(journal, taccounts, registers, inbox))
    .concat(subledgerSheets(subledger));
  if(!sheets.length){ toast('Nothing to export yet'); return; }

  const co = companyName(currentCompany()).replace(/[^A-Za-z0-9]+/g, '-').toLowerCase();
  const name = 'pepper-' + co + '-' + r.end + '.xlsx';
  if(!EMBEDDED){
    try {
      downloadBytes(buildWorkbook(sheets), name,
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet');
      toast('Exported ' + sheets.length + ' sheets to ' + name);
      return;
    } catch(err){ /* fall through to the copy view */ }
  }
  // Downloads are inert in an embedded preview, so hand over the same data as text.
  const csv = sheets.map(function(s){
    return '# ' + s.name + '\r\n' + s.rows.map(function(row){
      return row.map(function(c){
        const t = String(c == null ? '' : c);
        return /[",\n]/.test(t) ? '"' + t.replace(/"/g, '""') + '"' : t;
      }).join(',');
    }).join('\r\n');
  }).join('\r\n\r\n');
  openDlg('Export — ' + sheets.length + ' sheets',
    '<p>Downloads are blocked inside this embedded preview. Copy below, or open the app ' +
    'from the server where Export writes a real <code>.xlsx</code>.</p>' +
    '<textarea id="outText" readonly>' + esc(csv) + '</textarea>',
    '<button class="tbtn" id="copyOut">Copy</button>' +
    '<button class="tbtn pri" data-close="1">Done</button>');
  const ta = document.getElementById('outText'); ta.focus(); ta.select();
}

function downloadBytes(bytes, filename, mime){
  const blob = new Blob([bytes], {type: mime});
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = filename;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(function(){ URL.revokeObjectURL(url); }, 4000);
}


/* the counterparty ledger — one row per open item, plus the aged summary */
function subledgerSheets(sub){
  if(!sub) return [];
  const out = [];
  const num = function(v){ return String(v == null ? '' : v); };
  [['payables', 'Supplier open items'], ['receivables', 'Customer open items']]
    .forEach(function(pair){
      const side = sub[pair[0]];
      if(!side || !(side.items || []).length) return;
      const rows = [['Counterparty', 'Invoice', 'Invoice date', 'Due date', 'Days overdue',
                     'Original', 'Outstanding', 'Account', 'Status', 'Inception',
                     'Basis', 'IFRS class', 'Currency']];
      side.items.forEach(function(i){
        rows.push([i.counterparty, i.invoice_no, i.invoice_date, i.due_date,
                   num(i.days_overdue), num(i.original), num(i.outstanding), i.account,
                   i.status, i.inception, i.basis, i.ifrs_classification, i.currency]);
      });
      // the tie travels with the detail: control vs GL, on the same sheet
      const c = side.control || {};
      rows.push([]);
      rows.push(['Subledger control', '', '', '', '', '', num(c.subledger)]);
      rows.push([(c.gl_account || 'GL') + ' balance', '', '', '', '', '', num(c.gl)]);
      rows.push([c.ties ? 'Ties' : 'OUT OF SYNC', '', '', '', '', '',
                 num(Number(c.subledger || 0) - Number(c.gl || 0))]);
      out.push({name: pair[1], rows: rows});

      if((side.by_counterparty || []).length){
        const agg = [['Counterparty', 'Open items', 'Outstanding', 'Oldest overdue (days)']];
        side.by_counterparty.forEach(function(c2){
          agg.push([c2.counterparty, num(c2.items), num(c2.outstanding), num(c2.oldest_days)]);
        });
        out.push({name: pair[0] === 'payables' ? 'Suppliers by balance'
                                               : 'Customers by balance', rows: agg});
      }
      if(side.aging){
        const ag = [['Bucket', 'Outstanding']];
        Object.keys(side.aging).forEach(function(k){ ag.push([k, num(side.aging[k])]); });
        if(side.rollforward){
          ag.push([]);
          ag.push(['Roll-forward', '']);
          Object.keys(side.rollforward).forEach(function(k){
            ag.push([k.replace(/_/g, ' '), num(side.rollforward[k])]);
          });
        }
        out.push({name: 'Aging and roll-forward', rows: ag});
      }
    });
  return out;
}


/* ── what the books actually cover ─────────────────────────────────────
   A date picker that offers 1998, or next March, is offering a question the
   books cannot answer — you pick it, everything reads zero, and nothing says
   why. One wide series call gives the real span, and the picker is clamped
   to it. */
state.booksRange = null;

async function loadBooksRange(){
  const forEntity = state.entityId;   // the span belongs to ONE company's books
  try {
    const today = iso(new Date());
    const r = await API.get('/api/series?start=1990-01-01&end=' + today + ent());
    if(forEntity !== state.entityId) return;
    const months = [];
    Object.keys(r.series || {}).forEach(function(k){
      (r.series[k] || []).forEach(function(b){ if(b.month) months.push(b.month); });
    });
    if(!months.length){ state.booksRange = null; return; }
    months.sort();
    const first = months[0], last = months[months.length - 1];
    const ly = +last.slice(0, 4), lm = +last.slice(5, 7);
    const lastDay = new Date(ly, lm, 0).getDate();
    state.booksRange = {
      first: first + '-01',
      last: last + '-' + String(lastDay).padStart(2, '0'),
      months: months.length
    };
    /* A company with three months of books cannot answer "last 12 months". If the
       selected preset is one this company cannot reach, drop to the longest one
       it can, so the screen never opens on a period that is quietly empty. */
    if(state.preset !== 'custom' && !presetAvailable(state.preset)){
      const fits = ['12m', '6m', 'ytd', '3m'].filter(presetAvailable);
      state.preset = fits.length ? fits[0] : '3m';
    }
  } catch(e){ state.booksRange = null; }
}

/* Never past the end of the books, and never before they start. */
/* Clamping each end independently inverts the window whenever the preset asks
   for months the books do not reach: "last 3 months" off today's clock against
   a corpus that stops in March 2025 produced a period reading 2026-08-01 to
   2025-03-31 - a start after its own end, which is not a period at all. When
   the requested window misses the books entirely, keep the WIDTH the preset
   asked for and anchor it to where the books actually end. */
function clampRange(r){
  const b = state.booksRange;
  if(!b) return r;
  let start = r.start < b.first ? b.first : r.start;
  let end   = r.end   > b.last  ? b.last  : r.end;
  if(start > end){
    const span = Math.max(0, Math.round(
      (Date.parse(r.end) - Date.parse(r.start)) / 86400000));
    const back = iso(new Date(Date.parse(b.last) - span * 86400000));
    start = back < b.first ? b.first : back;
    end   = b.last;
  }
  return {start: start, end: end};
}
