/* Pepper - Settings: the company's details and its accounting choices.
   Part of the app shell (index.html); the files load in order and share one scope. */
/* ══ settings ════════════════════════════════════════════════════════════
   Two screens under Company › Settings:

     Entity             who the company is and how its records are kept
     Policy elections   the choices the accounting rules leave to the company

   READ, NEVER GUESS. Every value comes from the API. Some of them it serves
   today - the company's name and asset threshold (/api/entities), how the
   records are kept (/api/snapshot), the months they cover, the size at which an
   unexplained payment holds up the close. The rest live in the company's
   settings file, which no endpoint serves yet; this screen asks for them at
   /api/settings (the same keys as pepper.config.json) and shows "Not shown
   yet" until that exists. Printing today's defaults instead would be right for
   one company and silently wrong for the next. Nothing here is editable: there
   is no endpoint to save a setting, and a field that looks saved but is not is
   worse than a plain value. */
state.settings = null; state.settingsTried = false;

async function loadSettings(){
  if(!state.live) return;
  const forEntity = state.entityId;
  const got = await API.get('/api/settings?x=1' + ent()).catch(function(){ return null; });
  if(forEntity !== state.entityId) return;
  state.settings = got; state.settingsTried = true;
  if(!state.dash) await loadDashboard();         // how the records are kept comes from the snapshot
  if(state.route === 'entity' || state.route === 'policies') render();
}

/* the size at which an unexplained payment holds up the close - fixed in the
   API's summary (material = 1,000 and over), so it is known without a setting */
const CLOSE_HOLD_AT = 1000;

const SET_FRAMEWORK = {ifrs_for_smes:'IFRS for SMEs', full_ifrs:'Full IFRS'};
const SET_CURRENCY = {GBP:'Pound sterling (GBP)', USD:'US dollar (USD)', EUR:'Euro (EUR)',
                      AED:'UAE dirham (AED)', KES:'Kenyan shilling (KES)', PKR:'Pakistani rupee (PKR)'};
const SET_INTERIM = {none:'None, year end only', half_yearly:'Half-yearly', quarterly:'Quarterly'};
const SET_BASIS = {accrual:'Accruals', cash:'Cash', modified_cash:'Modified cash'};

function setYearEnd(mmdd){
  const p = String(mmdd || '').split('-');
  if(p.length !== 2) return '';
  return Number(p[1]) + ' ' + (MONTHS[Number(p[0]) - 1] || '');
}
function setLife(months){
  const n = Number(months);
  if(!n) return '';
  if(n % 12 === 0) return (n / 12) + (n === 12 ? ' year' : ' years');
  return n + ' months';
}
function setMoney(v){
  return (v === null || v === undefined || v === '') ? '' : fmtMoney(v, 0);
}

/* One row: what the setting is, a line saying what it means, and its value.
   An unknown value says so in words rather than leaving a gap. */
function kvRow(label, sub, value){
  return '<div class="kvrow"><span class="kvl"><b>' + esc(label) + '</b>' +
      (sub ? '<span>' + esc(sub) + '</span>' : '') + '</span>' +
    (value ? '<span class="kvv">' + esc(value) + '</span>'
           : '<span class="kvv kvna">Not shown yet</span>') + '</div>';
}
function settingsHead(title, lede){
  return '<div class="phead"><div class="grow"><h1>' + esc(title) + '</h1>' +
    '<p class="lede">' + esc(lede) + '</p></div></div>';
}
function settingsNote(anyMissing){
  return anyMissing && state.live
    ? '<p class="cnote">Some settings cannot be shown here yet. They are kept with the ' +
      'company&rsquo;s records and still apply.</p>' : '';
}
function settingsGate(title, lede){
  if(!state.live)
    return settingsHead(title, lede) + '<div class="card blank"><div class="icon">' + ICON.iGear +
      '</div><h2>Not enough data available.</h2><p>' + esc(NO_DATA_NOTE) + '</p></div>';
  if(!state.settingsTried){
    loadSettings();
    return settingsHead(title, lede) + '<div class="card blank"><h2>Loading…</h2><p>One moment.</p></div>';
  }
  return '';
}

function entityHTML(){
  const lede = 'Who the company is, and how its records are kept.';
  const gate = settingsGate('Entity', lede);
  if(gate) return gate;
  const s = state.settings || {}, co = currentCompany(), b = state.booksRange;
  const trading = (s.trading_names || co.trading_names || []).join(', ');
  const rows = [
    ['Company name', 'As it appears on the bank statement.', s.legal_name || co.legal_name || companyName(co)],
    ['Trading as', 'Other names the business uses.', trading || (s.trading_names ? 'None' : '')],
    ['Accounting standard', 'The rules the accounts are prepared under.', SET_FRAMEWORK[s.framework] || s.framework || ''],
    ['Currency', 'The currency the accounts are kept in.', SET_CURRENCY[s.functional_currency] || s.functional_currency || ''],
    ['Financial year ends', '', setYearEnd(s.financial_year_end)],
    ['Interim reports', 'Reporting dates inside the year.', SET_INTERIM[s.interim_reporting] || ''],
    ['Records kept on', '', SET_BASIS[(state.dash || {}).basis] || ''],
    ['Records cover', '', b ? monthLabel(b.first.slice(0, 7)) + ' to ' + monthLabel(b.last.slice(0, 7)) : '']
  ];
  return settingsHead('Entity', lede) +
    '<div class="mcard kvcard">' + rows.map(function(r){ return kvRow(r[0], r[1], r[2]); }).join('') + '</div>' +
    settingsNote(rows.some(function(r){ return !r[2]; }));
}

function policiesHTML(){
  const lede = 'The choices the accounting rules leave to you. Pepper never picks one for you; ' +
               'anything not yet decided comes to you as a question.';
  const gate = settingsGate('Policy elections', lede);
  if(gate) return gate;
  const s = state.settings || {}, pol = s.policy || {}, co = currentCompany();
  const stock = s.holds_inventory === true
    ? 'Holds stock' + (pol.inventory === 'FIFO' ? ', costed first in, first out'
                     : pol.inventory ? ', costed by ' + String(pol.inventory).replace(/_/g, ' ') : '')
    : s.holds_inventory === false ? 'Does not hold stock' : '';
  const floor = s.capitalisation_floor != null ? s.capitalisation_floor : co.capitalisation_floor;
  const rows = [
    ['Fixed assets are valued at', 'Equipment, vehicles and property the business uses.',
     ({cost:'Cost, less depreciation', revaluation:'Revalued amount'})[pol.ias16_model] || ''],
    ['Property held to earn rent is valued at', 'Only applies if the business owns property it rents out.',
     ({fair_value:'Fair value', cost:'Cost, less depreciation'})[pol.ias40_model] || ''],
    ['Leases', 'Office, vehicle and equipment leases.',
     ({sme_expense:'An expense as each payment falls due',
       ifrs16:'Recorded as an asset and a liability'})[s.lease_model] || ''],
    ['An invoice counts as income', 'From the moment it is raised, or only once it is paid.',
     ({on_issue:'When it is issued', on_settlement:'When the customer pays'})[s.invoice_revenue] || ''],
    ['Stock', 'Goods bought to sell on.', stock],
    ['Smallest purchase recorded as an asset', 'Anything cheaper is an everyday expense.', setMoney(floor)],
    ['Equipment is written off over', '', setLife(s.ppe_life_months)],
    ['Software and other intangibles are written off over', '', setLife(s.intangible_life_months)],
    ['Payments flagged for your review from', 'Pepper still records them; it asks you to look.',
     setMoney(s.review_threshold)],
    ['Unexplained payments hold up the close from',
     'A payment this size or larger must be answered before the month can be locked.',
     fmtMoney(CLOSE_HOLD_AT, 0)]
  ];
  return settingsHead('Policy elections', lede) +
    '<div class="mcard kvcard">' + rows.map(function(r){ return kvRow(r[0], r[1], r[2]); }).join('') + '</div>' +
    settingsNote(rows.some(function(r){ return !r[2]; }));
}
