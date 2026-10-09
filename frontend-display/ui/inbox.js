/* Pepper - the Inbox's counterparty cards; typing survives the poll.
   Part of the app shell (index.html); the files load in order and share one scope. */
/* ── one card per counterparty ─────────────────────────────────────────
   635 rows became 635 cards, 33 of them the same counterparty. A person
   answers "who is Equinix?" once, not 33 times. The engine still decides
   per row — this only groups the QUESTION, which is where the repetition
   was. The key is derived from the narrative because the payload has no
   counterparty on it yet; when recognition moves per node, this reads the
   node id instead and the grouping stops being an approximation. */
const RAIL_PREFIX = /^(SO|DD|FPO|FPI|BP|BGC|CHQ|TFR|POS|ATM|CRD|DEB|CR|DR|BACS|FASTER PAYMENT)\b[ ]*/i;
const NARR_NOISE  = /\b(REF|INV|INVOICE|PAYMENT|PMT|LTD|LIMITED|PLC|LLP|CO|UK|\d{2,})\b/gi;

function counterpartyKey(desc){
  let s = String(desc || '').trim().toUpperCase();
  s = s.replace(RAIL_PREFIX, '').replace(NARR_NOISE, ' ').replace(/[^A-Z& ]+/g, ' ');
  const words = s.split(/\s+/).filter(Boolean).slice(0, 3);
  return words.join(' ') || '(no narrative)';
}

function groupQuestions(items){
  const by = {};
  items.forEach(function(q){
    const k = counterpartyKey(q.desc || q.description);
    const g = by[k] || (by[k] = {key:k, items:[], total:0, net:0, first:'', last:'', halts:0});
    g.items.push(q);
    g.total += Math.abs(money(q.amount));
    g.net += money(q.amount);              // signed, so the card knows which way
    const d = q.date || '';
    if(d && (!g.first || d < g.first)) g.first = d;
    if(d && (!g.last  || d > g.last))  g.last  = d;
    if(q.isHalt) g.halts++;
  });
  return Object.keys(by).map(function(k){ return by[k]; })
    .sort(function(a, b){ return b.total - a.total; });   // biggest question first
}

/* The counterparty card used to print what the engine had earned on the name -
   "OWNER_CONTRIBUTION · INFERRED · missing: 1 more independent witness(es)".
   That is the engine's working, not the owner's question, so it is gone. The
   card shows who, how much, when, and the box to answer it. */
function evidenceLine(g){ return ''; }
/* The answers every payment in the group will accept, in the engine's order. */
function groupOptions(g){
  const lists = g.items.map(function(q){ return ((state.opts || {})[q.id] || []); });
  if(!lists.length || lists.some(function(l){ return !l.length; })) return [];
  return lists[0].filter(function(o){
    return o !== 'SUPPLIER_PAYMENT' && o !== 'OTHER' &&
      lists.every(function(l){ return l.indexOf(o) !== -1; });
  });
}
function gCard(g){
  const n = g.items.length;
  const id = g.items[0].id;
  const answered = g.items.every(function(q){ return state.answers[q.id]; });
  const open = state.expanded[g.key];
  const span = g.first && g.last && g.first !== g.last
    ? esc(g.first) + ' → ' + esc(g.last) : esc(g.first || g.last || '');

  /* One shape for every card, so a row cannot come out ragged: date, name, then
     the amount and the payment count on one line. The old layout let all four
     wrap inside a single flex row, which is why the name landed on one line and
     the money drifted onto the next at a different place on every card.
     "One answer settles all 3." is gone as its own sentence - "3 payments" and
     "Show the 3" already say it, and it was the extra line that made the first
     row taller than the second. */
  /* Some rows reach the queue with no amount and no date on them at all. Summing
     those to zero printed a confident "£0", which claims the payment was for
     nothing; an empty date printed an empty line. Say which it is instead. */
  const hasAmount = g.items.some(function(q){ return String(q.amount || '').trim() !== ''; });
  const money_ = hasAmount
    ? '<span class="qamt">' + bracketed(g.net, 0) + '</span>'
    : '<span class="qamt none">amount not on the bank line</span>';
  const head = '<div class="qhead">' +
    '<span class="qdate">' + (span || '<i class="none">no date on the bank line</i>') + '</span>' +
    '<span class="qdesc">' + esc(g.key) + '</span>' +
    '<span class="qmoney">' + money_ +
      '<span class="qid">' + n + (n === 1 ? ' payment' : ' payments') + '</span></span>' +
    '</div>';

  const showN = n > 1 ? '<button class="chip quiet" data-expand="' + esc(g.key) + '">' +
    (open ? 'Hide the ' + n : 'Show the ' + n) + '</button>' : '';
  const box = '<div class="answerbox">' +
      '<input type="text" data-freegroup="' + esc(g.key) + '" ' +
        'placeholder="Tell us what this was for" autocomplete="off" value="' +
        esc(state.drafts['data-freegroup=' + g.key] || '') + '"></div>';
  /* THE ENGINE'S ANSWERS AS CHIPS - only those every payment in the group accepts,
     so one tap is valid for all of them. "Something else" opens the box. See qCard
     for why SUPPLIER_PAYMENT is not offered as a tap. */
  const gopts = groupOptions(g);
  const main = gopts.filter(function(o){ return o !== 'NOT_SURE'; });
  const more = state.freeOpen && state.freeOpen['g:' + g.key];
  const chip = function(o){
    return '<button class="chip" data-ansgroup="' + esc(g.key) + '" data-target="' + esc(o) + '">' +
      esc(labelFor(o)) + '</button>';
  };
  const first = state.answers[g.items[0].id];
  const acts = answered
    ? '<div class="qacts"><span class="answered">' + esc((first && first.label) || '') + '</span>' +
      '<button class="chip pri" data-undogroup="' + esc(g.key) + '">Recall</button></div>'
    : !main.length
      ? box + '<div class="qacts">' +
          '<button class="chip pri" data-ansgroup="' + esc(g.key) + '">Submit</button>' + showN +
        '</div>'
      : '<div class="chips answers">' + (more ? main : main.slice(0, 4)).map(chip).join('') +
          (more ? '' : '<button class="chip quiet" data-more="g:' + esc(g.key) + '">Something else…</button>') +
        '</div>' +
        (more ? box + '<div class="qacts"><button class="chip pri" data-ansgroup="' + esc(g.key) +
          '">Submit</button></div>' : '') +
        '<div class="qacts">' +
          (gopts.indexOf('NOT_SURE') !== -1
            ? '<button class="linkbtn" data-ansgroup="' + esc(g.key) + '" data-target="NOT_SURE">Not sure yet</button>'
            : '') + showN +
        '</div>';

  return '<div class="q" id="g-' + esc(id) + '">' + head +
    '<div class="qfoot">' + acts + '</div>' +
    (open ? '<div class="rowlist">' + g.items.map(function(q){
      return '<div class="rowline"><span>' + esc(q.date || '') + '</span><span>' +
        esc(plainDesc(q.desc || q.description)) + '</span><span class="num">' +
        fmtMoney(q.amount) + '</span></div>';
    }).join('') + '</div>' : '') +
    '</div>';
}
/* Restored: this was deleted by accident when the inbox card was rewritten - it
   sat between gCard and controlsFailing, and the splice took the whole range.
   Without it loadDashboard threw "loadControls is not defined" and the progress
   card silently rendered nothing. */
async function loadControls(){
  try {
    const sum = await API.get('/api/summary?x=1' + ent());
    const unresolved = money(sum.unresolved_value);
    let assets = 0;
    const secs = state.fs && state.fs.sofp &&
      (state.fs.sofp.sections || (state.fs.sofp.sofp || {}).sections);
    (secs || []).forEach(function(sec){
      if(!/equity|liabilit/i.test(sec.section || ''))
        (sec.lines || []).forEach(function(l){ assets += money(l.amount); });
    });
    state.controls = {
      questions: sum.questions || 0,
      material: sum.material_questions || 0,
      halts: sum.halts || 0,
      review: sum.review || 0,
      unresolved: unresolved,
      assets: assets,
      share: assets ? unresolved / assets : 0
    };
  } catch(e){ state.controls = null; }
}

function controlsFailing(){
  const c = state.controls;
  if(!c) return false;
  return c.questions > 0 || c.halts > 0 || c.share > 0.005;
}

function controlTile(label, value, sub, tone){
  return '<div class="ctile ' + tone + '"><div class="cl">' + esc(label) + '</div>' +
    '<div class="cv">' + value + '</div>' +
    '<div class="cs">' + sub + '</div></div>';
}

function controlsStrip(){
  const c = state.controls;
  if(!c) return '';
  const pct = (c.share * 100);
  const shareTone = c.share > 0.10 ? 'bad' : c.share > 0.005 ? 'warn' : 'ok';
  return '<div class="controls">' +
    controlTile('Unexplained', pct.toFixed(1) + '%',
      fmtMoney(c.unresolved, 0) + ' of ' + fmtMoney(c.assets, 0) + ' assets', shareTone) +
    controlTile('Pending items', String(openQs().length),
      c.material + ' large enough to hold up the close', openQs().length ? 'warn' : 'ok') +
    controlTile('Waiting on paperwork', String(c.halts),
      c.halts ? 'these need a receipt or invoice before they can go through' : 'nothing is stuck',
      c.halts ? 'bad' : 'ok') +
    controlTile('Flagged for review', String(c.review),
      c.review ? 'nothing is held up — just worth a look' : 'nothing flagged',
      c.review ? 'warn' : 'ok') +
    '</div>' +
    '';   /* The "read them as provisional" banner said again, in a colour, what
             the Unexplained tile directly above it already states as a figure. */
}


/* ── typing must survive the poll ──────────────────────────────────────
   The inbox re-renders every five seconds so a run streams in. That
   rebuilt the DOM under the person's hands: the box they were typing in
   was destroyed and replaced with an empty one, which reads as flicker
   and loses the answer. Two fixes, both needed.

   1. The draft lives in state, not in the DOM, so any render restores it.
   2. Focus and caret are captured before the swap and put back after. */
state.drafts = {};

/* ── typing must survive the poll, on EVERY screen ───────────────────────
   The page redraws every five seconds so a run streams in. That rebuilds the
   DOM under the person's hands: whatever they were typing is destroyed and
   replaced with an empty box.

   This was fixed once for the inbox answer boxes by name - captureFocus only
   recognised data-free and data-freegroup - which left every other input in
   the app broken the moment it was added: the dashboard's Ask bar, the mapping
   pickers, the register search boxes. Fixing it per input is how the bug keeps
   coming back, so this is general: anything with a stable identity is carried
   across a redraw, focused or not.

   Not just the focused box. Type into one mapping card, click into the next,
   and the first one's text has to still be there when the poll lands. */
function inputKey(el){
  if(el.id) return '#' + el.id;
  const attrs = ['data-free', 'data-freegroup', 'data-crkey', 'data-q', 'name'];
  for(let i = 0; i < attrs.length; i++)
    if(el.hasAttribute(attrs[i])) return attrs[i] + '=' + el.getAttribute(attrs[i]);
  return null;                       // no stable identity, so nothing to restore to
}

function liveInputs(){
  const page = document.getElementById('page');
  if(!page) return [];
  return [].slice.call(page.querySelectorAll('input, textarea, select'))
    .filter(function(el){
      return el.type !== 'file' && el.type !== 'hidden' && !el.disabled;
    });
}

function captureFocus(){
  const active = document.activeElement;
  let focused = null;
  liveInputs().forEach(function(el){
    const k = inputKey(el);
    if(!k) return;
    state.drafts[k] = el.value;
    if(el === active){
      focused = {key: k};
      try { focused.start = el.selectionStart; focused.end = el.selectionEnd; }
      catch(e){}                     // selection is not readable on every input type
    }
  });
  return focused;
}

function restoreFocus(f){
  liveInputs().forEach(function(el){
    const k = inputKey(el);
    if(!k) return;
    const saved = state.drafts[k];
    if(saved != null && el.value !== saved) el.value = saved;
  });
  if(!f) return;
  const el = liveInputs().filter(function(x){ return inputKey(x) === f.key; })[0];
  if(!el) return;
  el.focus();
  if(f.start != null){
    try { el.setSelectionRange(f.start, f.end); } catch(e){}
  }
}


/* Every keystroke is kept, so a render mid-sentence cannot lose it. */
document.addEventListener('input', function(e){
  const el = e.target;
  if(!el || !el.tagName) return;
  if(!/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName)) return;
  const k = inputKey(el);
  if(k) state.drafts[k] = el.value;
});
