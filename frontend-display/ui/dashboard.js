/* Pepper - the dashboard.
   Part of the app shell (index.html); the files load in order and share one scope. */
/* ══ dashboard: charts drawn from the engine's own series ══════════════════
   One measure per chart, one hue. Money arrives as exact strings from
   serial.jsonable and is parsed only to POSITION a mark, never to display a
   figure — every number you read is the string the ledger produced. */
const money = function(v){
  const n = Number(String(v == null ? 0 : v).replace(/[^0-9.\-]/g, ''));
  return isNaN(n) ? 0 : n;
};
const fmtMoney = function(v, dp){
  const n = money(v);
  return (n < 0 ? '−' : '') + '£' +
    Math.abs(n).toLocaleString(undefined, {minimumFractionDigits: dp == null ? 2 : dp,
                                           maximumFractionDigits: dp == null ? 2 : dp});
};
/* Statement convention: a negative reads as (12.00), never -12.00. */
function fmtStmt(v, blank){
  const n = money(v);
  if(!n && blank) return '<span style="color:var(--ink-ghost)">—</span>';
  const a = Math.abs(n).toLocaleString(undefined,
    {minimumFractionDigits:2, maximumFractionDigits:2});
  return n < 0 ? '(£' + a + ')' : '£' + a;
}

const shortMonth = function(m){
  if(!m) return '';
  const d = new Date(m + '-01T00:00:00');
  return isNaN(d) ? m : d.toLocaleString(undefined, {month:'short'});
};

/* monthly totals across every key in a series map */
function monthlyTotals(series){
  const by = {};
  Object.keys(series || {}).forEach(function(k){
    (series[k] || []).forEach(function(b){
      by[b.month] = (by[b.month] || 0) + money(b.amount);
    });
  });
  return Object.keys(by).sort().map(function(m){ return {month:m, amount:by[m]}; });
}

/* bar chart — magnitude over time. 4px rounded ends, 2px gap, baseline at zero. */
/* The KPI-tile sparkline. It stays a sparkline - that is the right form for a
   264px card - but it follows the same baseline rule as the panel chart: square
   where the bar meets zero, rounded only at the data end, and one colour per
   direction rather than an opacity ramp that implied the older months mattered
   less than the newest. */
function barsSVG(points, opts){
  opts = opts || {};
  const w = 260, h = 62, n = points.length;
  if(!n) return '';
  const vals = points.map(function(p){ return p.amount; });
  const max = Math.max.apply(null, vals.concat([0]));
  const min = Math.min.apply(null, vals.concat([0]));
  const span = (max - min) || 1;
  const zeroY = h * (max / span);
  const bw = Math.min(24, Math.max(6, (w / n) - 6));
  const bars = points.map(function(p, i){
    const v = p.amount;
    const x = i * (w / n) + ((w / n) - bw) / 2;
    const bh = Math.max(2, Math.abs(v) / span * h);
    const up = v >= 0;
    const y = up ? zeroY - bh : zeroY;
    const r = Math.min(3, bh, bw / 2);
    const d = up
      ? 'M' + x.toFixed(1) + ' ' + (y + bh).toFixed(1) + 'V' + (y + r).toFixed(1) +
        'q0 -' + r + ' ' + r + ' -' + r + 'h' + (bw - 2 * r).toFixed(1) +
        'q' + r + ' 0 ' + r + ' ' + r + 'V' + (y + bh).toFixed(1) + 'Z'
      : 'M' + x.toFixed(1) + ' ' + y.toFixed(1) + 'V' + (y + bh - r).toFixed(1) +
        'q0 ' + r + ' ' + r + ' ' + r + 'h' + (bw - 2 * r).toFixed(1) +
        'q' + r + ' 0 ' + r + ' -' + r + 'V' + y.toFixed(1) + 'Z';
    return '<path d="' + d + '" fill="' + (up ? 'var(--blue)' : 'var(--red)') +
      '"><title>' + esc(shortMonth(p.month)) + ' · ' + esc(fmtMoney(v, 0)) +
      '</title></path>';
  }).join('');
  return '<svg viewBox="0 0 ' + w + ' ' + h + '" role="img" aria-label="' +
    esc(opts.label || 'monthly totals') + '">' +
    '<line x1="0" y1="' + zeroY.toFixed(1) + '" x2="' + w + '" y2="' + zeroY.toFixed(1) +
    '" stroke="var(--line)" stroke-width="1"/>' + bars + '</svg>';
}


/* line — a projection, which is a different claim from a measurement */
/* ── the monthly cash chart ───────────────────────────────────────────────
   This panel used to draw barsSVG(), which is a 260x62 SPARKLINE built for a
   KPI tile. Stretched across a full-width panel the browser scaled it about
   five times, so a 3px corner radius became a 15px one and every bar turned
   into a rounded blob with no labels and no scale.

   A sparkline and a panel chart are two different jobs. This is the panel one:
   it is drawn at its true size, so 4px means 4px.

     - bars capped at 24px, square where they meet the baseline and rounded at
       the data end, which is the direction the value actually grew
     - the month under every bar and the amount beside it, so the chart can be
       read without a tooltip
     - one hairline zero rule; no gridlines competing with the bars
     - blue above the line, red below - money in and money out are opposite
       things, and the position says so even if the colour cannot be seen */
function monthBarsSVG(points){
  const n = points.length;
  if(!n) return '';      // no data, no chart - an axis alone says nothing

  /* Drawn on a 1000-unit canvas that scales to whatever the panel is, rather
     than at a fixed 336px that left most of a full-width panel empty. The slot
     is the panel divided by the months, so three months spread across it
     instead of huddling on the left; the bar is a share of its own slot and
     capped, so twelve months stay thin and three do not become slabs. */
  const PAD = 18, TOP = 26, PLOT = 170, FOOT = 40;
  const w = 1000, h = TOP + PLOT + FOOT;
  const SLOT = (w - PAD * 2) / n;
  const BAR = Math.max(10, Math.min(64, SLOT * 0.38));
  const vals = points.map(function(p){ return p.amount; });
  const max = Math.max.apply(null, vals.concat([0]));
  const min = Math.min.apply(null, vals.concat([0]));
  const span = (max - min) || 1;
  const zeroY = TOP + PLOT * (max / span);

  const bars = points.map(function(p, i){
    const v = p.amount;
    const x = PAD + i * SLOT + (SLOT - BAR) / 2;
    const cx = PAD + i * SLOT + SLOT / 2;
    const bh = Math.max(2, Math.abs(v) / span * PLOT);
    const up = v >= 0;
    const y = up ? zeroY - bh : zeroY;
    const fill = up ? 'var(--blue)' : 'var(--red)';
    /* rounded at the data end only: a bar that is square where it leaves the
       baseline reads as growing FROM it rather than floating */
    const r = Math.min(4, bh);
    const d = up
      ? 'M' + x + ' ' + (y + bh) + 'V' + (y + r) + 'q0 -' + r + ' ' + r + ' -' + r +
        'h' + (BAR - 2 * r) + 'q' + r + ' 0 ' + r + ' ' + r + 'V' + (y + bh) + 'Z'
      : 'M' + x + ' ' + y + 'V' + (y + bh - r) + 'q0 ' + r + ' ' + r + ' ' + r +
        'h' + (BAR - 2 * r) + 'q' + r + ' 0 ' + r + ' -' + r + 'V' + y + 'Z';
    /* the deepest bar reaches the foot of the plot, so its value label has to be
       clamped or it lands on top of the month row underneath */
    const lblY = up ? y - 8 : Math.min(y + bh + 15, TOP + PLOT + 14);
    return '<path d="' + d + '" fill="' + fill + '"><title>' +
        esc(shortMonth(p.month)) + ' · ' + esc(fmtMoney(v, 0)) + '</title></path>' +
      '<text class="bval" x="' + cx.toFixed(1) + '" y="' + lblY.toFixed(1) + '">' +
        esc(bracketed(v, 0)) + '</text>' +
      '<text class="bmon" x="' + cx.toFixed(1) + '" y="' + (h - 9) + '">' +
        esc(shortMonth(p.month)) + '</text>';
  }).join('');

  return '<div class="chartwrap"><svg class="mbar" viewBox="0 0 ' + w + ' ' + h +
    '" preserveAspectRatio="xMidYMid meet" role="img" ' +
    'aria-label="net cash movement by month">' +
    '<line x1="' + PAD + '" y1="' + zeroY.toFixed(1) + '" x2="' + (w - PAD) +
      '" y2="' + zeroY.toFixed(1) + '" stroke="var(--line)" stroke-width="1"/>' +
    bars + '</svg></div>';
}

function lineSVG(points, opts){
  opts = opts || {};
  const w = 260, h = 62, n = points.length;
  if(n < 2) return '';
  const vals = points.map(function(p){ return p.v; });
  const max = Math.max.apply(null, vals), min = Math.min.apply(null, vals);
  const span = (max - min) || 1;
  const pts = points.map(function(p, i){
    return [(i / (n - 1)) * w, h - ((p.v - min) / span) * h];
  });
  const d = pts.map(function(pt, i){ return (i ? 'L' : 'M') + pt[0].toFixed(1) + ' ' + pt[1].toFixed(1); }).join(' ');
  const area = d + ' L' + w + ' ' + h + ' L0 ' + h + ' Z';
  const last = pts[pts.length - 1];
  return '<svg viewBox="0 0 ' + w + ' ' + h + '" role="img" aria-label="' +
    (opts.label || 'projection') + '">' +
    '<path d="' + area + '" fill="var(--blue)" opacity=".10"/>' +
    '<path d="' + d + '" fill="none" stroke="var(--blue)" stroke-width="2" ' +
    'stroke-linejoin="round" stroke-linecap="round" stroke-dasharray="' +
    (opts.dashed ? '4 3' : 'none') + '"/>' +
    '<circle cx="' + last[0].toFixed(1) + '" cy="' + last[1].toFixed(1) +
    '" r="3.5" fill="var(--blue)" stroke="var(--white)" stroke-width="2"/></svg>';
}

/* horizontal bars — magnitude across categories, one hue */
function catBars(obj, limit){
  const rows = Object.keys(obj || {})
    .map(function(k){ return {k:k, v:Math.abs(money(obj[k]))}; })
    .filter(function(r){ return r.v > 0; })
    .sort(function(a, b){ return b.v - a.v; })
    .slice(0, limit || 6);
  if(!rows.length) return '';
  const max = rows[0].v || 1;
  return '<div class="bars">' + rows.map(function(r){
    /* the true proportion. Math.max(3, ...) used to floor every bar at 3% of the
       largest, which drew a 200 pound line and a 12,000 pound line at almost the
       same length. A 2px minimum in CSS keeps a tiny bar visible without lying
       about its size. */
    return '<div class="barrow"><div class="lbl"><b>' + esc(r.k) + '</b><span>' +
      fmtMoney(r.v) + '</span></div><div class="track"><div class="fill" style="width:' +
      ((r.v / max) * 100).toFixed(1) + '%"></div></div></div>';
  }).join('') + '</div>';
}


/* ── the dashboard screen ────────────────────────────────────────────── */
state.dash = null; state.series = null; state.spot = null; state.dtab = 'cash';

async function loadDashboard(){
  if(!state.live) return;
  /* WHOSE FIGURES THESE ARE, remembered before the request goes out.
     Four requests take about a second between them. Click through three companies in that
     second and the replies land in whatever order the network gives them, each overwriting
     the last — so the page settles on whichever finished last rather than whichever was
     asked for. Stamping the request and dropping a reply that no longer matches costs one
     comparison and removes the whole class. */
  const forEntity = state.entityId;
  /* resolved once, so every request in this batch describes the same period */
  const fsRange = clampRange(rangeFor());
  try {
    const [snap, ser, spot, fs, creviews, conns] = await Promise.all([
      API.get('/api/snapshot' + qs()), API.get('/api/series' + qs()),
      API.get('/api/spotlight' + qs()),
      /* clampRange, NOT rangeFor. Every other caller clamps; this one did not, so
         the statements were fetched for the preset's raw window off today's clock.
         Against books that stop in March 2025 that asked for 2026-08-01 to
         2026-10-06 - hence "As at 2026-10-06" under a selector reading Jan-Mar
         2025, and an Aug/Sep/Oct monthly P&L of zeros. */
      API.get('/api/statements?as_of=' + fsRange.end + '&start=' + fsRange.start + ent() +
        (state.grouping === 'monthly' ? '&by=month' : '')).catch(function(){ return null; }),
      /* The allocation queue. Tolerated missing so an older engine still renders — but
         it BLOCKS THE CLOSE, so a page that cannot show it leaves the operator staring
         at a refusal with no way to answer it. */
      API.get('/api/cost-reviews?x=1' + ent()).catch(function(){ return null; }),
      /* Contract terms the engine is waiting on. Tolerated missing so an older engine
         still renders, but these BLOCK RECOGNITION — a lease with no term stays off the
         balance sheet entirely, so a page that cannot show them hides real assets. */
      API.get('/api/connections?x=1' + ent()).catch(function(){ return null; })
    ]);
    if(forEntity !== state.entityId) return;      // company changed while this was in flight
    state.dash = snap; state.series = ser.series || {}; state.spot = spot; state.fs = fs;
    state.creviews = creviews;
    state.conns = conns;
    await loadControls();
    if(forEntity !== state.entityId) return;
    state.dashError = null;
  } catch(e){
    if(forEntity !== state.entityId) return;
    state.dashError = e.message || 'unreachable';
  }
  if(state.route === 'dashboard') render();
}

function kpiCard(label, value, sub, plot, tag, neg){
  return '<div class="kpi"><div class="k">' + esc(label) +
    (tag ? ' <span class="tag ' + tag.cls + '">' + esc(tag.text) + '</span>' : '') + '</div>' +
    '<div class="v' + (neg ? ' neg' : '') + '">' + value + '</div>' +
    (sub ? '<div class="sub">' + sub + '</div>' : '') +
    '<div class="plot">' + (plot || '') + '</div></div>';
}

/* The screen as it was before the reference landed: the statements view.
   Reached from the 'Year-end closing' tab. */
function yearEndHTML(){
  const d = state.dash;
  const flows = monthlyTotals(state.series || {});
  const cash = d.cash || {}, cf = d.cash_flow || {}, fc = d.forecast || {},
        opex = d.opex || {}, rev = d.revenue || {};
  const runway = fc.runway_months;
  const proj = (fc.projection || []).map(function(p){ return {v: money(p.cash)}; });

  const cards =
    kpiCard('Cash', fmtMoney(cash.total),
      Object.keys(cash.accounts || {}).length + ' account(s)',
      catBars(cash.accounts, 3)) +
    kpiCard('Cash flow', fmtMoney(cf.net),
      'gross out ' + fmtMoney(cf.gross_burn, 0) + ' · net burn ' + fmtMoney(cf.net_burn, 0),
      barsSVG(flows, {label:'net cash flow by month'}), null, money(cf.net) < 0) +
    kpiCard('Projected cash',
      runway == null ? (controlsFailing() ? '—' : 'Not burning') : String(runway) + ' mo',
      runway == null ? (controlsFailing()
                        ? 'not computable while items are unexplained'
                        : 'cash-generative over the measured period')
                     : 'runway at ' + fmtMoney(fc.monthly_net_burn, 0) + '/mo measured burn',
      lineSVG(proj, {label:'projected cash', dashed:true}),
      controlsFailing() ? {cls:'warn', text:'unverified'}
        : runway == null ? {cls:'good', text:'healthy'}
        : (Number(runway) < 6 ? {cls:'warn', text:'watch'} : null)) +
    kpiCard('Spend', fmtMoney(opex.total),
      (opex.basis || '') + ' basis · ' + Object.keys(opex.by_caption || {}).length + ' captions',
      catBars(opex.by_caption, 3)) +
    kpiCard('Revenue', fmtMoney(rev.total),
      rev.deferred_balance != null
        ? 'deferred balance ' + fmtMoney(rev.deferred_balance)
        : (rev.basis || '') + ' basis', '') +
    // Deliberately NOT the Inbox count. Spotlight asks whether a flow is running
    // unusually for itself; the Inbox asks what is still unanswered. Two different
    // questions about the same books, so they carry two different numbers.
    (function(){
      // "clear · 0 items" from a detector with no baseline is absence read as success.
      const spot = state.spot, n = (spot && spot.count) || 0;
      const running = !!(spot && Object.keys(state.series || {}).length);
      return kpiCard('Spotlight', running ? String(n) + ' item(s)' : 'Not yet running',
        running ? 'flows outside their own baseline'
                : 'needs several months of a flow before it can judge one',
        '',
        !running ? {cls:'warn', text:'no baseline'}
          : n ? {cls:'warn', text:'anomaly'} : {cls:'good', text:'clear'});
    })();

  const tabBar = statementToolbar();

  return controlsStrip() +
    '<div class="kpis">' + cards + '</div>' +
    tabBar + statementPanel() +
    '<div class="grid2">' +
      '<div class="panel"><h3>Operating expense — spend by category</h3>' +
        /* BY NATURE (IAS 1.104), falling back to the account roll-up only where the
           engine has not sent one. "Cost of sales 367,933.06" restated the caption above
           it and answered nothing; "Hosting and infrastructure" is what the money bought.
           The engine computes both — this draws whichever it was given. */
        catBars(opex.by_category
                  ? opex.by_category.reduce(function(m, c){ m[c.category] = c.amount; return m; }, {})
                  : opex.by_caption, 8) +
        '<div class="caveat">' + esc(opex.basis || '') + ' basis. Accrual reads the P&amp;L; ' +
        'cash reads what actually left the bank — different questions, both correct.</div></div>' +
      '<div class="panel"><h3>Revenue</h3>' +
        '<div style="font-family:var(--mono);font-size:22px;font-weight:600">' +
        fmtMoney(rev.total) + '</div>' +
        '<div class="sub" style="margin-bottom:12px">' + esc(rev.basis || '') + ' basis</div>' +
        (rev.deferred_balance != null
          ? '<div class="barrow"><div class="lbl"><b>Deferred balance</b><span>' +
            fmtMoney(rev.deferred_balance) + '</span></div></div>' : '') +
        '<div class="caveat">Earned and collected are different numbers; the gap is ' +
        'deferred revenue, not an error.</div></div>' +
    '</div>' + spotlightPanel();
}



/* ══ dashboard, built to the Mika reference ═══════════════════════════════
   The reference's slots, in Pepper's own theme, filled from the engine.

   One slot could not be filled as drawn. Mika's "Due next" pairs a date with
   an *estimated payment*; Pepper has no source for that figure - it does not
   move money and the VAT module is a skeleton - so inventing one would be the
   absence-reads-as-success bug this project keeps catching. The card keeps the
   reference's shape (big date, secondary line) and carries what Pepper does
   know: the close it is working toward, and how many items block it. */
state.mtab = 'ongoing';

/* ── the greeting ─────────────────────────────────────────────────────────
   Rotates on time of day, the weekday, and the date itself - a named occasion
   takes the day over from the plain weekday.

   The one hard requirement is that it must NOT reshuffle on every render. This
   screen redraws every few seconds while a run streams in, so a random pick
   would make the greeting flicker through four variants a minute. The choice is
   therefore DERIVED from the day and the hour band rather than drawn at random:
   stable for as long as you sit on the page, different when you come back. */

const GREET_OCCASIONS = {
  '01-01':'New Year', '02-14':"Valentine's Day", '03-17':"St Patrick's Day",
  '10-31':'Halloween', '11-05':'Bonfire Night',
  '12-24':'Christmas Eve', '12-25':'Christmas', '12-26':'Boxing Day',
  '12-31':"New Year's Eve"
};
const WEEKDAYS = ['Sunday','Monday','Tuesday','Wednesday','Thursday','Friday','Saturday'];

/* {n} becomes ", Name" when somebody is acting, and nothing when nobody is -
   so every line reads properly either way. */
const GREET_LINES = {
  earlyMorning: ['Good morning{n}', 'Morning{n}', 'Up early{n}?', 'Coffee first{n}?'],
  morning:      ['Good morning{n}', 'Morning{n}', 'Hey there{n}', 'Back at it{n}'],
  afternoon:    ['Good afternoon{n}', 'Afternoon{n}', 'Hey there{n}', "What's new{n}?"],
  evening:      ['Good evening{n}', 'Evening{n}', 'How was your day{n}?', 'Back at it{n}'],
  lateNight:    ['Hello, night owl', 'Burning the midnight oil{n}?', 'Still up{n}?',
                 'Good evening{n}']
};

function greetBand(h){
  if(h < 5)  return 'lateNight';
  if(h < 9)  return 'earlyMorning';
  if(h < 12) return 'morning';
  // Evening from 4pm - "good evening" is what people say from late afternoon in
  // the Gulf, and "Afternoon" at half past four read as wrong (founder, 2026-10-09).
  if(h < 16) return 'afternoon';
  if(h < 22) return 'evening';
  return 'lateNight';
}

/* A stable hash: same day + same hour band always gives the same greeting.
   FNV-1a rather than the obvious h*31 - consecutive dates differ by one or two
   characters, and h*31 maps near-identical strings to near-identical numbers,
   so taking that modulo a five-line pool landed four weekdays in a row on the
   same greeting. FNV's multiply-and-xor mixes the low bits properly. */
function greetSeed(s){
  let h = 2166136261;
  for(let i = 0; i < s.length; i++){
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return (h >>> 0);
}

function greetLine(){
  const now = new Date();
  const name = greetName();
  const band = greetBand(now.getHours());
  const md = String(now.getMonth() + 1).padStart(2, '0') + '-' +
             String(now.getDate()).padStart(2, '0');
  const occasion = GREET_OCCASIONS[md];

  /* A named day WINS outright rather than taking a ticket in the rotation.
     Weighting it inside the pool meant Christmas Day had a roughly two-in-seven
     chance of saying Christmas, which is not a greeting, it is a lottery. */
  if(occasion){
    const wish = /Christmas/.test(occasion) ? 'Merry ' : 'Happy ';
    return (wish + occasion + '{n}').replace('{n}', name ? ', ' + name : '');
  }

  /* "Happy Friday" is one voice among the band's own, so it comes round some
     days and not others - but only during the day. It was in every pool,
     including the small hours, so 23:45 on a Thursday could greet you with
     "Happy Thursday" instead of noticing you were up late. */
  const pool = GREET_LINES[band].slice();
  if(band === 'morning' || band === 'afternoon' || band === 'evening')
    pool.push('Happy ' + WEEKDAYS[now.getDay()] + '{n}');

  const key = now.toDateString() + '|' + band;
  const line = pool[greetSeed(key) % pool.length];
  return line.replace('{n}', name ? ', ' + name : '');
}



/* Whoever is acting - same source as the nav footer, so the two never disagree. */
function actingUser(){
  const pp = state.people || {};
  return (pp.people || []).filter(function(p){ return p.id === whoami(); })[0] || null;
}
/* Until onboarding asks who you are, the greeting falls back to this. A real
   acting user from People & roles always wins, so the moment the books have
   people configured this stops being used - and when onboarding lands, this
   constant is the one line to delete. */
const GREET_FALLBACK_NAME = 'Muhammad';

function greetName(){
  const me = actingUser();
  if(me && me.name) return String(me.name).split(/\s+/)[0];
  return GREET_FALLBACK_NAME;
}

/* ── the progress card ────────────────────────────────────────────────
   Mika shows an onboarding percentage. The honest equivalent here is the
   one proportion the engine actually computes: how much of the balance
   sheet it can explain. It is NOT a composite "readiness" score - a made-up
   blend would read as reassurance over books that are still failing. */
function readinessCard(){
  const c = state.controls;
  if(!c) return '';
  const share = Number(c.share || 0);
  const pct = Math.max(0, Math.min(100, (1 - share) * 100));
  const tone = '';
  const rows = [
    {ok: share <= 0.005, stop: false, lb:'Explained',
     sb: fmtMoney(c.unresolved, 0) + ' of ' + fmtMoney(c.assets, 0) + ' assets still unexplained',
     vl: (100 - pct).toFixed(1) + '% open'},
    {ok: state.queueLoaded && !openQs().length, stop: false, lb:'Pending items',
     sb: !state.queueLoaded ? 'reading the queue…'
         : openQs().length ? c.material + ' are large enough to hold up the monthly close'
                           : 'nothing waiting on you',
     vl: state.queueLoaded ? String(openQs().length) : '—'},
    {ok: !c.halts, stop: !!c.halts, lb:'Waiting on paperwork',
     sb: c.halts ? 'these need a receipt or invoice before they can go through' : 'nothing is stuck',
     vl: String(c.halts)},
    {ok: !c.review, stop: false, lb:'Flagged for review',
     sb: c.review ? 'nothing is held up — just worth a look' : 'nothing flagged',
     vl: String(c.review)}
  ];
  return '<div class="mcard"><div class="pgtop"><div>' +
      '<h3>Explained balance sheet</h3>' +
      '<p class="csub" style="margin:0">What Pepper can account for, this period.</p></div>' +
      '<div class="pgbig">' + pct.toFixed(1) + '%</div></div>' +
    '<div class="pgbar ' + tone + '"><i style="width:' + pct.toFixed(1) + '%"></i></div>' +
    rows.map(function(r){
      return '<div class="prow' + (r.stop ? ' stop' : r.ok ? '' : ' open') + '">' +
        '<span class="pmk">' + (r.stop ? '!' : r.ok ? '&check;' : '&middot;') + '</span>' +
        '<span class="plb"><b>' + esc(r.lb) + '</b><span>' + esc(r.sb) + '</span></span>' +
        '<span class="pvl">' + esc(r.vl) + '</span></div>';
    }).join('') + '</div>';
}

/* ── open pending items ───────────────────────────────────────────────
   Mika groups todos by deadline. A parked line has no deadline of its own,
   but it does belong to a month, and the month is what cannot close while it
   sits there - so the month IS the deadline. Oldest first: the September
   close is overdue before the October one is even due. */
const MONTHS = ['January','February','March','April','May','June','July',
                'August','September','October','November','December'];
function monthLabel(ym){
  if(!ym) return 'Undated';
  const p = ym.split('-');
  return (MONTHS[Number(p[1]) - 1] || ym) + ' ' + p[0];
}
function todosCard(){
  const open = openQs();
  /* "Nothing is waiting. Every line went through on its own." is a CLAIM, and
     before the first sync lands it is a claim made without looking - the screen
     said it over books holding 27 open items for the few seconds between boot
     and the queue arriving. An empty queue and an unread queue are not the same
     thing, so they no longer read the same. */
  if(!state.queueLoaded){
    return '<div class="mcard"><h3>Needs you</h3>' +
      '<p class="csub">' + (state.live ? 'Loading…'
                                       : 'Not enough data available.') + '</p></div>';
  }
  if(!open.length){
    return '<div class="mcard"><h3>Needs you</h3>' +
      '<p class="csub">Nothing is waiting. Every line went through on its own.</p></div>';
  }
  /* A SNAPSHOT, not the queue. Printing all 27 turned the dashboard into a second
     Inbox you had to scroll past to reach anything else. The biggest few are what
     a glance is for; the rest live one click away, where they can be answered. */
  const SHOW = 5;
  const groups = groupQuestions(open);
  const shown = groups.slice(0, SHOW);
  const rest = groups.length - shown.length;
  const oldest = open.map(function(q){ return q.date || ''; })
    .filter(Boolean).sort()[0] || '';

  const rows = shown.map(function(g){
    const n = g.items.length;
    return '<button class="tdrow" data-go="inbox" title="Open this in the Inbox">' +
      '<span class="tdn">' + esc(g.key) +
        '<span>' + n + (n === 1 ? ' payment' : ' payments') +
        (g.last ? ' &middot; ' + esc(g.last) : '') + '</span></span>' +
      '<span class="tda">' + bracketed(g.net) + '</span>' +
      '<span class="tdc">&rsaquo;</span></button>';
  }).join('');

  return '<div class="mcard"><div class="mic">' + ICON.mTodos +
    '<h3 style="margin:0">Needs you</h3></div>' +
    '<p class="csub">' + open.length + ' open across ' + groups.length +
    (groups.length === 1 ? ' name' : ' names') +
    (oldest ? ', oldest ' + esc(oldest) : '') +
    '. The month cannot close while they sit here.</p>' +
    rows +
    '<button class="tdrow" data-go="inbox" style="justify-content:center;' +
      'color:var(--blue);font-weight:600;font-size:13px">' +
      (rest > 0 ? 'See all ' + open.length + ' in the Inbox' : 'Open the Inbox') +
    '</button></div>';
}

/* ── right rail ───────────────────────────────────────────────────────── */
function railNextClose(){
  const d = state.dash || {}, c = state.controls || {};
  const end = (d.period || {}).end || '';
  /* openQs(), NOT controls.questions + controls.halts. A bank id can sit in both
     suspense.json and halts.json, so adding the two counts double-counts the
     overlap - it read 37 here while the card below listed the same items as 27.
     openQs() is the deduped set, and it is what the nav badge counts too. */
  const blocking = openQs().length;
  const halted = (c.halts || 0);
  return '<div class="mcard"><div class="mic">' + ICON.mReport +
    '<h3 style="margin:0">Next close</h3></div>' +
    '<p class="csub" style="margin:9px 0 0">Period end</p>' +
    '<div class="rdate">' + esc(end || '—') + '</div>' +
    '<div class="rrow"><span class="rn">' +
      (blocking ? 'Items blocking it' : 'Nothing blocking it') +
    '</span><span class="rv">' + blocking + '</span></div>' +
    (halted ? '<div class="rrow"><span class="rn">of those, waiting on paperwork</span>' +
      '<span class="rv">' + halted + '</span></div>' : '') +
    '<div class="rrow"><span class="rn">Records kept on</span><span class="rv">' +
      esc(({accrual:'Accruals', cash:'Cash', modified_cash:'Modified cash'})[d.basis] || d.basis || '—') +
      '</span></div></div>';
}
function railBalance(){
  const cash = (state.dash || {}).cash || {};
  const accts = cash.accounts || {};
  /* A nil account is not news. The engine seeds the full set of own-account
     captions, so an untouched "Petty cash 0.00" would pad the card with rows
     that say nothing - same rule the statements follow. */
  const names = Object.keys(accts).filter(function(n){ return money(accts[n]) !== 0; })
    .sort(function(a, b){ return money(accts[b]) - money(accts[a]); });
  return '<div class="mcard"><div class="mic">' + ICON.mBank +
    '<h3 style="margin:0">Account balance</h3></div>' +
    '<div class="rbig" style="margin-top:9px">' + fmtMoney(cash.total) + '</div>' +
    '<p class="csub" style="margin:2px 0 0">' + names.length +
      (names.length === 1 ? ' account' : ' accounts') + '</p>' +
    names.map(function(n){
      return '<div class="rrow"><span class="rn">' + esc(n) +
        '</span><span class="rv">' + fmtMoney(accts[n]) + '</span></div>';
    }).join('') + '</div>';
}
function railAccountant(){
  const me = actingUser(), pp = state.people || {};
  const name = me ? me.name : (pp.configured ? 'Nobody selected' : 'Not set up yet');
  const role = me ? me.role : (pp.configured ? 'pick who you are' : 'add the people who work here');
  const init = me ? String(me.name).split(/\s+/).map(function(w){ return w.charAt(0); })
                      .join('').slice(0, 2).toUpperCase()
                  : '?';
  return '<div class="mcard"><div class="mic">' + ICON.mPartner +
    '<h3 style="margin:0">Who is acting</h3></div>' +
    '<div class="who2"><span class="av2">' + esc(init) + '</span>' +
      '<span><span class="wn">' + esc(name) + '</span>' +
      '<span class="wr">' + esc(role) + '</span></span></div>' +
    '<div class="rrow" style="margin-top:12px"><span class="rn">' +
      '<a href="#" data-go="people" style="color:var(--blue);text-decoration:none;' +
      'font-weight:600">People &amp; roles</a></span></div></div>';
}

/* ── ask bar ──────────────────────────────────────────────────────────
   The chips and the box both hand off to Ask Pepper, which is read-only.
   This bar does not answer anything itself. */
const ASK_CHIPS = ['What changed this month?', 'Why is cash down?',
                   'Show my biggest suppliers', 'What is still unexplained?'];
function askBar(){
  return '<div class="askbar"><div class="chips">' +
    ASK_CHIPS.map(function(q){
      return '<button class="chip" data-ask="' + esc(q) + '">' + esc(q) + '</button>';
    }).join('') + '</div>' +
    '<div class="askrow">' + ICON.mChat +
      '<input id="askBox" placeholder="Ask me anything about your numbers…" ' +
        'autocomplete="off">' +
      '<button class="go" data-ask="">Ask Pepper</button></div></div>';
}

/* The reference carries two tabs. Everything that was on this screen before -
   the KPI row, the statement tabs, the expense and revenue panels, spotlight -
   is the year-end view: it is where you go to read the statements. The ongoing
   view is the daily one the reference draws. */
/* The dashboard with nothing behind it. Every tile, both tabs and the whole
   layout are there, with nil in place of each figure and no charts at all - a
   chart of nothing is a shape that means something, and there is nothing to
   mean. Showing the empty frame beats a single "nothing here" card: it is how
   the screen will look, and the one line at the top says why it is blank. */
/* Functions, not consts. There is a top-level render() EARLIER in this file
   than these definitions, and a const sits in its temporal dead zone until the
   line declaring it runs - so the first paint threw "Cannot access EMPTY_DASH
   before initialization" and took the whole script down with it. Function
   declarations hoist, so the order stops mattering. */
/* ── first run ────────────────────────────────────────────────────────────
   A new company used to land on a dashboard of zeros with one sentence -
   "connect a bank account or migrate your existing records" - and neither was a
   button. This card is the order things are done in, each step a way in. It
   shows until the company has anything recorded, then the dashboard is the
   dashboard. Steps the app cannot do yet say so, the way Data migration does. */
function nothingRecorded(){
  const d = state.dash;
  if(!d) return false;
  const accts = (d.cash && d.cash.accounts) || {};
  const anyCash = Object.keys(accts).some(function(k){ return money(accts[k]) !== 0; });
  return !anyCash && money((d.revenue || {}).total) === 0 &&
         money((d.opex || {}).total) === 0 && !openQs().length;
}
function firstRunCard(noBooks){
  const pp = state.people || {};
  const steps = [
    {n:'Say who works on this company',
     d:'Add yourself and anyone who helps, so every answer is recorded against a name.',
     done: !!pp.configured, go:'people', cta:'Set up people'},
    {n:'Connect your bank account',
     d:'Pepper keeps your records from the bank statement, every day, without you typing them in.',
     ready:false},
    {n:'Bring in your existing records',
     d:'Opening balances and history from your old system, so the first month starts in the right place.',
     go:'migration', cta:'Open data migration'},
    {n:'Check how your statements are laid out',
     d:'Where each account appears on your profit and loss and balance sheet.',
     go:'setup', cta:'Open statement layout'},
    {n:'Take card payments on your invoices',
     d:'Optional. Customers pay online and Pepper matches the money to the invoice.',
     go:'payments', cta:'Open Integration'}
  ];
  const rows = steps.map(function(s, i){
    const action = s.done
      ? '<span class="pvl" style="font-family:inherit;font-size:12px;font-weight:600;color:var(--blue)">Done</span>'
      : (s.ready === false || noBooks)
        ? '<span class="pvl" style="font-weight:500;color:var(--ink-faint);font-family:inherit;font-size:12px">' +
            (s.ready === false ? 'Not yet available' : '') + '</span>'
        : '<button class="tbtn" data-go="' + esc(s.go) + '">' + esc(s.cta) + '</button>';
    return '<div class="prow' + (s.done ? '' : ' open') + '">' +
      '<span class="pmk">' + (s.done ? '✓' : (i + 1)) + '</span>' +
      '<span class="plb"><b>' + esc(s.n) + '</b><span>' + esc(s.d) + '</span></span>' +
      action + '</div>';
  }).join('');
  return '<div class="mcard" style="max-width:860px;margin-bottom:18px">' +
    '<h3>Getting started</h3>' +
    '<p class="csub">' + (noBooks
      ? 'What happens first, once this company is connected.'
      : 'Five steps, in the order they are needed. This goes away once the first records arrive.') +
    '</p>' + rows + '</div>';
}

function emptyDash(){
  return {
    period:{start:'', end:''}, basis:'accrual',
    cash:{total:'0.00', accounts:{}},
    cash_flow:{net:'0.00', gross_burn:'0.00', net_burn:'0.00'},
    forecast:{runway_months:null, monthly_net_burn:'0.00', projection:[]},
    opex:{total:'0.00', basis:'accrual', by_caption:{}, by_category:null},
    revenue:{total:'0.00', basis:'accrual', deferred_balance:null}
  };
}
function emptyControls(){
  return {questions:0, material:0, halts:0, review:0,
          unresolved:0, assets:0, share:0};
}

function dashboardHTML(){
  const noBooks = !state.live || (!state.dash && !state.dashError);
  if(!state.live){
    const keep = [state.dash, state.controls, state.series, state.spot];
    state.dash = emptyDash(); state.controls = emptyControls();
    state.series = {}; state.spot = null;
    const html = dashboardBody(true);
    state.dash = keep[0]; state.controls = keep[1];
    state.series = keep[2]; state.spot = keep[3];
    return html;
  }
  if(!state.dash){
    if(state.dashError === 'WHO_ARE_YOU'){
      return '<div class="phead"><div class="grow"><h1>Dashboard</h1></div></div>' +
        '<div class="card blank"><h2>Who is working on this company?</h2>' +
        '<p>Pepper records who did what, so it needs a name before it opens them.</p>' +
        '<div class="acts"><button class="tbtn pri" data-act="whoami">Choose</button>' +
        '</div></div>';
    }
    return '<div class="phead"><div class="grow"><h1>Dashboard</h1></div></div>' +
      '<div class="card blank"><h2>' +
      (state.dashError ? 'Could not load the data.' : 'Loading…') +
      '</h2><p>' + esc(state.dashError || 'One moment.') + '</p></div>';
  }
  return dashboardBody(false);
}

function dashboardBody(noBooks){
  const d = state.dash;
  const tabs = [{id:'ongoing', label:'Ongoing bookkeeping'},
                {id:'yearend', label:'Year-end closing'}];
  const tabBar = '<div class="mtabs">' + tabs.map(function(t){
      return '<button class="mtab' + (state.mtab === t.id ? ' on' : '') +
        '" data-mtab="' + t.id + '">' + esc(t.label) + '</button>';
    }).join('') + '</div>';

  /* The period and basis are already on the toolbar and on Next close, and
     "this page draws, it never computes" is a note about how the app is built. */
  /* The dashboard polls on its own, so Refresh was a button for something that
     already happens, and the Live pill said the page was connected on a page
     that cannot draw a figure unless it is. */
  const fresh = noBooks || nothingRecorded();
  const head = '<div class="greet"><h1>' + esc(greetLine()) + '</h1></div>' +
    (noBooks ? '<p class="lede" style="margin:-6px 0 16px">' +
       esc(NO_DATA_NOTE) + '</p>' : '') +
    (fresh && state.mtab !== 'yearend' ? firstRunCard(noBooks) : '');

  if(state.mtab === 'yearend') return head + tabBar + yearEndHTML();

  return head + tabBar +
    '<div class="mgrid"><div>' + readinessCard() + todosCard() + '</div>' +
    '<div class="rail">' + railNextClose() + railBalance() + railAccountant() + '</div></div>' +
    askBar();
}
