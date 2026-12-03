"""Vendor mind — the counterparty mesh with canonicalisation (live).

A vendor is learned ONCE regardless of the string variant on the statement
("IKEA LTD WEMBLEY", "IKEA.COM", "IKEA LTD CROYDON" -> one relationship). How:

  - raw_signature(): deterministic light normalisation of the raw merchant string
    (drop "*REF" tails, domains, legal suffixes, filler, codes).
  - the LLM's canonical_name is the authoritative key (canonical_key()).
  - resolve(): raw_signature -> alias map -> exact canonical -> first-token
    canonical, all deterministic and offline (NO LLM for a known brand/variant).
  - register(): if the canonical already exists, MERGE into it (reuse the
    relationship id) and just record the new raw_signature as an alias.

So cost still scales with distinct BRANDS, not string variants or transactions.
Persisted as JSONL (vendor + alias records); rebuildable and auditable.
"""
import json
import os
import re
from datetime import datetime, timezone

LEGAL = {"ltd", "limited", "inc", "llp", "plc", "llc", "gmbh", "sro", "sl", "pte",
         "bv", "ab", "co", "corp", "sa", "nv", "group", "holdings", "international", "intl"}
FILLER = {"the", "store", "online", "direct", "business", "payments", "technology",
          "tech", "europe", "emea", "uk", "usa", "us", "mktp", "marketplace"}
STOP = LEGAL | FILLER


# RAIL PREFIXES. How the money moved, never who was paid.
#
# A UK statement writes the same merchant a dozen ways — "WEWORK LONDON" one line and
# "STANDING ORDER TO WEWORK LONDON" the next — and the signature used to keep the prefix,
# so the two became different vendors and only the bare one matched the library:
#
#     WEWORK LONDON                    -> "wework london"            HIT
#     STANDING ORDER TO WEWORK LONDON  -> "standing order to wework" MISS
#
# Anchored at the START and only there, because these words are legitimate inside a
# trading name — CARD FACTORY, STANDING STONE BREWERY, PAYMENTSENSE — and dropping them
# as free-floating stopwords would erase real merchants to fix a prefix problem.
_RAIL_PREFIX = re.compile(
    r"^(?:"
    r"card\s+payment\s+to|card\s+payment|"
    r"faster\s+payment\s+to|faster\s+payment|fps|fp|"
    r"standing\s+order\s+to|standing\s+order|s\s*/\s*o|"
    r"direct\s+debit|"          # bare dd/ddr NOT stripped as a prefix: the tail
                                 # rule below handles "DDR 3555560253", and a
                                 # leading DD is a real name more often than a rail

    r"bank\s+giro\s+credit|bgc|"
    r"chaps\s+payment|chaps|bacs|"
    r"transfer\s+to|transfer\s+from|tfr|"
    r"payment\s+to|paid\s+to|"
    r"pos(?:\s+\d+)?|atm|"
    # A DIRECTION WORD left behind by "FASTER PAYMENT FROM X": the alternative
    # above consumes "faster payment" and leaves "from x", so the same counterparty
    # arrives as two identities depending which way the money moved. The trailing
    # word-boundary keeps TOTAL FITNESS and FROMAGERIE whole.
    r"from|to|"
    r"purchase\s+at|debit\s+card\s+payment"
    r")\b[\s:-]*", re.I)


# RAIL TAILS. The bank's own bookkeeping, appended after the merchant.
#
# Prefixes were only half of it. "BRITISH GAS DDR 3555560253" keeps "ddr" and
# "FASTER PAYMENT TO HARBOUR & VINE LLP REF 0V2FPL2N" keeps "ref 0v2fpl2n", so the same
# merchant splits into as many identities as the bank has reference numbers — 48 British
# Gas rows parked behind one trailing token.
#
# Matched as whole anchored TAILS rather than as stopwords: "ref" and "card" and "on" are
# ordinary words inside trading names (Card Factory, Refresco, Onfido), and deleting them
# wherever they appear would cost more merchants than it recovers.
_RAIL_TAIL = re.compile(
    r"(?:"
    r",?\s*\d[\d,]*\.\d{2}\s*(?:gbp|eur|usd)\b.*"          # ",67.13 GBP ON 20-01-2025"
    r"|\bref[\s:.-]*[a-z0-9]{4,}\s*$"                       # "REF 0V2FPL2N"
    r"|\bdd[rs]?[\s:.-]*\d{4,}\s*$"                         # "DDR 3555560253"
    r"|\bcard[\s:.-]*\d{3,}\s*$"                            # "CARD 5330"
    r"|\b\d{2}[-/]\d{2}[-/]\d{2,4}\s*$"                     # trailing date
    r")", re.I)


# Bare rail tokens, stripped only when they trail. "cr"/"dr" are the bank's own
# debit/credit markers ("CORDWELL JOINERY U8FU96 FP CR"), not part of any trading name
# once they sit at the end of the string.
_RAIL_TOKENS = {"dd", "ddr", "dds", "fp", "fps", "cr", "dr", "so", "bgc", "bacs",
                "chaps", "tfr", "ref", "gbp", "eur", "usd"}


def _strip(s):
    s = s.split("*")[0].lower()                                   # drop "*REF" tail
    prev = None
    while prev != s:                       # "CARD PAYMENT TO FPS ..." can stack
        prev = s
        s = _RAIL_PREFIX.sub("", s, count=1).strip()
    prev = None
    while prev != s:                       # a tail can carry a date AND an amount
        prev = s
        s = _RAIL_TAIL.sub("", s, count=1).strip(" ,-:")
    s = re.sub(r"\b([a-z0-9-]+)\.(com|co\.uk|co|io|net|org|us)\b.*", r"\1", s)  # domain -> base
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    toks = []
    for t in s.split():
        if t in STOP:
            continue
        if re.fullmatch(r"\d+", t) or re.fullmatch(r"[a-z]{1,3}\d{2,}[a-z0-9]*", t):
            continue                                              # ref codes: 4471, r042, t01ab
        # (note: a digit-LED brand like '1password' is kept — not a code)
        toks.append(t)
    # A BARE RAIL TOKEN LEFT AT THE END, with no reference number to anchor it.
    #
    # "COUNCIL BUSINESS RATES DD" and "BRITISH GAS DD GZ53MUDB" both end in a lone "dd"
    # once the ref code is dropped, and the tail regex above needs digits, so it misses
    # them. The cost is one vendor becoming two, every month, forever:
    #
    #     council rates x455   vs   council rates dd x63
    #     nest pension  x303   vs   nest pension dd  x33
    #     severn trent  x162   vs   severn trent dd  x21
    #
    # Only from the END, only whole tokens, and never the last one standing — a signature
    # that strips to nothing would match every other empty signature, which is a far worse
    # failure than a stray "dd".
    #
    # AND A REFERENCE CODE LEFT AT THE END. The code filter above catches `r042` and
    # `abc123` - letters THEN digits - and missed the shape card processors print:
    # `POSTMARK 8X9FMTW`, `MIXPANEL DQ8X5BB`, `CONTRIBUTOR BOUNTY 5TJVM89`. Every month
    # minted a new signature, so the mesh never recognised a supplier on its second
    # visit, and the reference rode into the enrichment prompt, where the model rightly
    # answered "a reference code" with null (Pro Test 5: Postmark and Mixpanel parked
    # every month). Same rules as the rail tokens: from the end, never the last one.
    while len(toks) > 1 and (toks[-1] in _RAIL_TOKENS or _is_reference(toks[-1])):
        toks.pop()
    return toks


def without_reference_tail(desc):
    """The bank string as a reader would say it: trailing reference codes removed, the
    words otherwise untouched. What the enrichment model is shown - it was shown
    `POSTMARK 8X9FMTW` and, told to return null for reference codes, did."""
    toks = str(desc or "").split()
    while len(toks) > 1 and _is_reference(re.sub(r"[^A-Za-z0-9]", "", toks[-1])):
        toks.pop()
    return " ".join(toks)


def raw_signature(desc):
    return " ".join(_strip(desc)).strip()


def canonical_key(name):
    return " ".join(t for t in _strip(name or "")).strip()


def _skeleton(tok):
    """Consonant skeleton: 'amzn' and 'amazon' both -> 'mzn', so a brand's own
    abbreviation is recognised as the brand, not as a facet."""
    return re.sub(r"[aeiou]", "", tok) or tok


_FACET_DROP = LEGAL | {"uk", "gb", "com", "eu", "us", "www", "co"}

#: A FACET IS A PRODUCT LINE, NOT A TRANSACTION.
#:
#: `IG MARKETS BUY AZN 2Y0UPC` and `IG MARKETS BUY DGE H1LHME` produced facets
#: `buy azn 2y0upc` and `buy dge h1lhme`, so ONE counterparty became two cost-review
#: groups and the second record nested the first facet inside its own profile. Every
#: further share purchase would have minted another "product line" of IG Markets. What
#: distinguishes those rows is which share was bought and under what reference — the
#: transaction, not the product — and neither belongs in a key meant to group.
_NOT_A_FACET = {"buy", "sell", "sale", "purchase", "payment", "pmt", "txn", "trade",
                "order", "ref", "reference", "inv", "invoice", "dd", "so", "fps", "bacs"}


def _is_reference(tok):
    """A bank reference wearing a word's clothes.

    The existing filter caught `abc123` and pure digits and missed `2y0upc` — six
    characters, letters and digits mixed, starting with a digit. `cost_assessment.clean`
    already had the right test for exactly this shape; the facet builder never got it."""
    t = str(tok or "")
    if len(t) < 6 or not t.isalnum():
        return False
    return any(c.isdigit() for c in t) and any(c.isalpha() for c in t)


def facet_of(raw_desc, ckey):
    """The FACET of a grouped vendor: one brand, many product lines. 'AMZN Mktp UK'
    and 'Amazon Prime' both group under ckey 'amazon', but their facets differ —
    'mktp' vs 'prime' — and each may carry a DIFFERENT cost function. Deliberately
    keeps filler words the signature would drop (mktp, prime, marketplace): they ARE
    the facet. Brand tokens are removed by consonant skeleton so abbreviations
    ('AMZN') don't leak into the facet. No distinguishing tokens -> 'core'."""
    s = (raw_desc or "").split("*")[0].lower()
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    brand = {_skeleton(t) for t in (ckey or "").split()}
    toks = []
    for t in s.split():
        if t in _FACET_DROP or re.fullmatch(r"\d+|[a-z]{1,3}\d{2,}[a-z0-9]*", t):
            continue
        if _is_reference(t) or t in _NOT_A_FACET:
            continue
        if _skeleton(t) in brand:
            continue
        toks.append(t)
    return " ".join(toks[:3]) or "core"


# Words that mark a string as a BUSINESS even when it is short and shouty.
_BIZ = {"media", "payments", "pymts", "bank", "travel", "events", "railway", "rail",
        "store", "stores", "cafe", "hotel", "energy", "water", "council", "insurance",
        "kitchen", "trading", "gov", "hmrc", "school", "university", "club", "taxi",
        "market", "mkts", "supermarket", "pharmacy", "clinic", "garage", "motors"} | STOP
_TITLE = re.compile(r"^(mr|mrs|miss|ms|dr|prof|master)\b[\s.]", re.I)

# Given names, for the FULL-NAME shape the initials rule could never see. Not a census
# — a working list for UK bank feeds, which carry British, Irish, Polish, South Asian,
# West African, Chinese and Southern European names in roughly that mix. It will need
# adding to; a name absent from it is a name that leaves the machine, so additions are
# a privacy fix rather than a tidy-up.
_GIVEN_NAMES = {
    # British / Irish
    "james", "john", "robert", "michael", "william", "david", "richard", "thomas",
    "charles", "daniel", "matthew", "andrew", "joshua", "peter", "paul", "mark",
    "george", "kenneth", "steven", "stephen", "edward", "brian", "ronald", "anthony",
    "kevin", "jason", "jeffrey", "gary", "timothy", "jose", "larry", "scott", "frank",
    "eric", "raymond", "gregory", "samuel", "patrick", "alexander", "jack", "dennis",
    "jerry", "tyler", "aaron", "henry", "douglas", "adam", "nathan", "zachary", "kyle",
    "walter", "harold", "jeremy", "ethan", "carl", "keith", "roger", "gerald", "harry",
    "terry", "sean", "austin", "arthur", "lawrence", "jesse", "dylan", "bryan", "joe",
    "jordan", "billy", "bruce", "gabriel", "logan", "albert", "willie", "alan", "juan",
    "wayne", "elijah", "randy", "roy", "vincent", "ralph", "eugene", "russell", "louis",
    "philip", "johnny", "bobby", "liam", "noah", "oliver", "leo", "archie", "theo",
    "oscar", "freddie", "alfie", "arlo", "finley", "callum", "connor", "declan",
    # Added 2026-08-16 from a real payroll run: 456 rows across 8 employees were being
    # reported as "not a person" purely because these three were absent. NEST also
    # appeared in that scan and is deliberately NOT here — NEST Pension is a provider,
    # and a false positive on it would halt a legitimate merchant every month.
    "ryan", "owen", "luke",
    "mary", "patricia", "jennifer", "linda", "elizabeth", "barbara", "susan", "jessica",
    "sarah", "karen", "nancy", "lisa", "betty", "margaret", "sandra", "ashley",
    "kimberly", "emily", "donna", "michelle", "carol", "amanda", "dorothy", "melissa",
    "deborah", "stephanie", "rebecca", "sharon", "laura", "cynthia", "kathleen", "amy",
    "angela", "shirley", "anna", "brenda", "pamela", "emma", "nicole", "helen",
    "samantha", "katherine", "christine", "debra", "rachel", "carolyn", "janet",
    "catherine", "maria", "heather", "diane", "olivia", "julie", "joyce", "victoria",
    "ruth", "virginia", "lauren", "kelly", "christina", "joan", "evelyn", "judith",
    "andrea", "hannah", "megan", "cheryl", "jacqueline", "martha", "madison", "teresa",
    "gloria", "sara", "janice", "julia", "marie", "grace", "judy", "theresa", "beverly",
    "denise", "amber", "danielle", "abigail", "sophia", "sophie", "isla", "ava", "mia",
    "freya", "lily", "chloe", "poppy", "willow", "ella", "rosie", "daisy", "eleanor",
    "niamh", "siobhan", "aoife", "sinead", "orla", "ciara",
    # Polish / Eastern European
    "alicja", "agnieszka", "katarzyna", "malgorzata", "magdalena", "anna", "barbara",
    "krystyna", "ewa", "elzbieta", "zofia", "janina", "teresa", "joanna", "monika",
    "piotr", "krzysztof", "andrzej", "tomasz", "pawel", "marcin", "marek", "michal",
    "grzegorz", "jan", "lukasz", "wojciech", "dariusz", "mateusz", "rafal", "jakub",
    "adrian", "kamil", "sebastian", "dominik", "damian", "milosz", "ivan", "dmitri",
    "vladimir", "sergei", "natalia", "olga", "irina", "elena", "svetlana", "tatiana",
    # South Asian
    "mohammed", "muhammad", "ahmed", "ali", "hassan", "hussain", "khan", "raj", "rahul",
    "amit", "sanjay", "vijay", "anil", "sunil", "ravi", "arjun", "rohan", "karan",
    "aditya", "vikram", "nikhil", "manoj", "deepak", "ashok", "priya", "pooja", "neha",
    "anjali", "kavita", "sunita", "meera", "divya", "shreya", "ananya", "aisha",
    "fatima", "zainab", "ayesha", "sana", "hina", "farah", "imran", "bilal", "usman",
    "tariq", "kamran", "faisal", "asif", "nadia", "sadia", "rabia",
    # West African
    "chinedu", "chidi", "emeka", "obinna", "ifeanyi", "kwame", "kofi", "kwaku", "yaw",
    "adebayo", "olumide", "babatunde", "oluwaseun", "chiamaka", "adaeze", "ngozi",
    "amara", "chioma", "folake", "yetunde", "abiodun", "temitope", "oluwatobi",
    # Chinese / East Asian
    "wei", "ming", "hui", "jing", "yan", "lei", "feng", "ying", "hong", "xiao", "chen",
    "liang", "yong", "jun", "ling", "mei", "fang", "juan", "ping", "hiroshi", "yuki",
    "takashi", "kenji", "minjun", "seoyeon", "jihoon",
    # Southern European / Latin
    "antonio", "francisco", "manuel", "carlos", "miguel", "rafael", "pedro", "luis",
    "javier", "sergio", "alberto", "diego", "pablo", "alejandro", "fernando", "ricardo",
    "eduardo", "roberto", "giuseppe", "giovanni", "marco", "luca", "matteo", "andrea",
    "francesca", "chiara", "giulia", "valentina", "elena", "sofia", "carmen", "isabel",
    "pilar", "lucia", "marta", "cristina", "beatriz", "antigoni", "dimitri", "nikos",
    "yiannis", "eleni", "maria", "katerina", "sofia", "georgios", "konstantinos",
}

# Person-named BRANDS the given-name rule will wrongly flag. Deliberately SHORT: this is
# the exception list, and an exception list that grows without evidence is how a guard
# stops guarding. Each entry should be a merchant actually met in a feed, not a
# precaution — the cost of a missing entry is one halt, the cost of a wrong entry is a
# person's name leaving the machine.
_PERSON_NAMED_BRANDS = {
    "ted baker", "laura ashley", "jack wills", "harvey nichols", "charles tyrwhitt",
    "john lewis", "marks spencer", "thomas cook", "george clarke", "james allen",
    "ann summers", "lily king", "oliver bonas", "paul smith", "jack daniels",
    "victoria beckham", "emma bridgewater", "sophie allport", "joe browns",
    "jamie oliver", "gordon ramsay", "mary berry", "david lloyd", "virgin active",
}


def person_tokens(desc):
    """The NAME WORDS in a payment to a person, with the rail plumbing and the bank's
    reference removed: "BACS ADAM HARGREAVES KKUWAV" -> ["ADAM", "HARGREAVES"].

    A stable handle for the same payee month after month. The reference changes every
    time, so anything keyed on the raw description sees twenty-five different people -
    which is exactly what stopped a proved payroll relationship being reused."""
    d = (desc or "").strip()
    prev = None
    while prev != d:
        prev = d
        d = _RAIL_PREFIX.sub("", d, count=1).strip()
        d = _RAIL_TAIL.sub("", d, count=1).strip(" ,-:")
    words = [w for w in re.findall(r"[A-Za-z']+", d) if len(w) > 1
             and w.lower() not in _RAIL_TOKENS]
    return [w.upper() for w in words[:2]]


def looks_personal(desc):
    """Person detector for P2P payments. A person is NOT a vendor: no enrichment, no
    profile, no library lookup, and above all their name never leaves the machine.

    THE ASYMMETRY IN THIS FUNCTION INVERTED, AND THE OLD DOCSTRING RECORDED THE OLD ONE.
    It read: "conservative on purpose — a false negative just means normal enrichment".
    That was true when a miss cost an enrichment call. It is not true now. A miss means a
    real person's name is put in a prompt and sent to a third party, while a false
    positive means one merchant halts for review. Those costs are not close, so the
    detector now errs toward flagging.

    IT ONLY EVER RECOGNISED THE INITIALS FORM. "MISS D WU" and "R LAWRENCE" matched;
    "ROBERT RECORD", "ALICJA ALEXANDER" and "SARAH MITCHELL" did not, because the rule
    required exactly one single-letter token. Found on the live feed: 15 distinct full
    names across 117 rows were being sent for enrichment and function classification.
    Three separate rung fixes had no effect on them — the rungs were asking correctly
    and the guard was answering "not a person".

    Two shapes are now recognised:
      INITIALS   a title prefix, or 2-3 caps words with exactly one single-letter
                 initial that is not last (a trailing letter is bank truncation:
                 "STARBUCKS COFFEE C"; two initials are brand-shaped: "T K MAXX")
      FULL NAME  2-3 caps alpha words, no business vocabulary, where the FIRST token is
                 a known given name

    The given-name list is the part that will need maintaining, and person-named brands
    are its known cost: TED BAKER and LAURA ASHLEY are merchants that will halt. That is
    the direction to fail in, and _PERSON_NAMED_BRANDS exists to buy them back one at a
    time as they are met — deliberately a short list of exceptions rather than a long
    list of names, because an over-broad exception list is how the guard quietly stops
    guarding again."""
    # RAIL PLUMBING IS STRIPPED FIRST, CASE PRESERVED.
    #
    # The checks below need 2-3 words and ALL CAPS, and a real feed hands this function
    # "BACS DANIEL NASSER" and "BACS OWEN OKONKWO D8975D". The first has three words but
    # its FIRST token is "BACS", so the given-name rule tested the rail and answered no;
    # the second has four tokens and failed the count outright. Both were reported as not
    # a person, which is the one answer this function must never get wrong — every path
    # that sends text to a third party asks it first.
    #
    # Case is preserved because the ALL-CAPS test is doing real work: bank feeds shout,
    # and prose does not. Lowercasing here would make every ordinary sentence name-shaped.
    d = (desc or "").strip()
    prev = None
    while prev != d:
        prev = d
        d = _RAIL_PREFIX.sub("", d, count=1).strip()
        d = _RAIL_TAIL.sub("", d, count=1).strip(" ,-:")
    if _TITLE.match(d):
        return True
    w = d.split()
    # a trailing reference code is bank plumbing, not a third name: "OWEN OKONKWO D8975D"
    while len(w) > 2 and not w[-1].isalpha():
        w.pop()
    if not (2 <= len(w) <= 3) or " ".join(w) != " ".join(w).upper():
        return False
    if any(not t.isalpha() for t in w):
        return False
    if any(t.lower() in _BIZ for t in w):
        return False
    if d.lower() in _PERSON_NAMED_BRANDS:
        return False

    initials = [i for i, t in enumerate(w) if len(t) == 1]
    if len(initials) == 1 and initials[0] != len(w) - 1:
        # a middle connector letter is BRAND grammar, not an initial: PRET A MANGER,
        # DOSA N CHUTNEY, FISH N CHIPS — but MISS D WU keeps its true initial
        if not (len(w) == 3 and initials[0] == 1 and w[1].lower() in ("a", "n", "o")):
            return True
    if initials:
        return False                     # any other initial pattern is brand-shaped
    return w[0].lower() in _GIVEN_NAMES


# Vendor-identity evidence ladder (same vocabulary as FER events): an LLM claim is
# INFERRED; repeat sightings and independent sources CORROBORATE it; sustained,
# enriched consistency PROVES it — and a proven identity is LOCKED (immutable, never
# re-enriched, exempt from the material-review gate).
V_TIERS = ("INFERRED", "CORROBORATED", "PROVEN")

# REPETITION IS NOT EVIDENCE OF IDENTITY (founder, 2026-09-30).
#
# The ladder used to promote on frequency: three sightings -> CORROBORATED, eight ->
# PROVEN and LOCKED, and every payment whose bank reference differed counted as a new
# "alias-variant" SOURCE. A contract manufacturer paid by 86 wires, each with its own
# reference, went from a one-off model guess ("a logistics company") to a locked, proven
# fact - exempt from review - by its eighth payment, and £2.62m of stock was booked to
# Distribution on it. Repetition proves the RELATIONSHIP recurs. It says nothing about
# whether the guess about WHO the counterparty is was right.
#
# So sightings are counted (recurrence) and never promote. A tier rises only on evidence
# independent of the guess: the curated library, a document, the company's own
# description, a registry, or a person.
INDEPENDENT = ("library", "document", "company-context", "registry")


def independent_sources(srcs):
    return [s for s in (srcs or []) if s in INDEPENDENT or str(s).startswith("human:")]


def _default_evidence(source):
    src = (source or "unknown").split("-")[0]
    if src == "library":                       # curated cross-tenant seed: born proven
        return {"tier": "PROVEN", "sightings": 1, "locked": True, "sources": ["library"]}
    if src == "person":
        return {"tier": "CORROBORATED", "sightings": 1, "locked": False,
                "sources": ["name-shape"]}
    if source == "company-context":            # the company's own words named it
        return {"tier": "CORROBORATED", "sightings": 1, "locked": False,
                "sources": ["company-context"]}
    # a LEARNER hit is the API's own earlier answer replayed locally: agreement between
    # the two is one guess seen twice, not two pieces of evidence
    return {"tier": "INFERRED", "sightings": 1, "locked": False, "sources": [src]}


class VendorMind:
    def __init__(self, path):
        self.path = path
        self.by_ckey = {}
        self.alias = {}
        self.quarantined = {}       # ckey -> reason (tombstoned: history kept, never served)
        self.corrupt = 0            # torn lines (interrupted append / cloud-sync collision):
        if os.path.exists(path):    # learned knowledge tolerates them — the BOOKS never do
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except Exception:
                        self.corrupt += 1
                        continue
                    if rec.get("type") == "alias":
                        self.alias[rec["raw_sig"]] = rec["ckey"]
                    elif rec.get("type") == "tombstone":
                        self.quarantined[rec["ckey"]] = rec.get("reason", "")
                        self.by_ckey.pop(rec["ckey"], None)
                    elif rec.get("ckey"):
                        if rec["ckey"] in self.quarantined:
                            continue                     # stays dead until explicitly revived
                        self.by_ckey[rec["ckey"]] = rec

    def resolve(self, raw_desc):
        """Deterministic, offline. Return the relationship for a known brand/variant
        with NO LLM, or None if the brand is genuinely new. Prefix matching is
        LONGEST-FIRST and the single-token fallback is ambiguity-guarded: once both
        'uber' and 'uber eats' exist, 'UBER EATS OSLO' merges into Uber Eats and a
        bare ambiguous 'uber …' string escalates instead of silently guessing."""
        sig = raw_signature(raw_desc)
        if not sig:
            return None
        if sig in self.alias:
            return self.by_ckey.get(self.alias[sig])
        if sig in self.by_ckey:
            return self.by_ckey[sig]
        toks = sig.split(" ")
        for n in (3, 2):                          # longest brand prefix first
            if len(toks) > n and " ".join(toks[:n]) in self.by_ckey:
                return self.by_ckey[" ".join(toks[:n])]
        first = toks[0]
        if first in self.by_ckey:                 # "ikea croydon" -> ckey "ikea", but only
            others = any(k.startswith(first + " ") for k in self.by_ckey)
            if not others:                        # if no longer brand shares the token
                return self.by_ckey[first]
        return None

    def _append(self, rec):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")

    def register(self, raw_desc, canonical_name, profile, source):
        sig = raw_signature(raw_desc)
        ckey = canonical_key(canonical_name) or sig
        existing = self.by_ckey.get(ckey)
        if existing:
            rec, merged = existing, True
            new_alias = sig and sig != ckey and sig not in self.alias
            # a fresh raw VARIANT resolving to the same identity is strong corroboration
            self.corroborate(ckey, "alias-variant" if new_alias else "sighting")
        else:
            rid = "REL-%06X" % (int.from_bytes(ckey.encode(), "big") % 0xFFFFFF)
            rec = {"type": "vendor", "ckey": ckey, "relationship_id": rid,
                   "canonical_name": canonical_name, "profile": profile,
                   "source": source, "evidence": _default_evidence(source),
                   "ts": datetime.now(timezone.utc).isoformat()}
            self.by_ckey[ckey] = rec
            self._append(rec)
            merged = False
        if sig and sig != ckey and sig not in self.alias:
            self.alias[sig] = ckey
            self._append({"type": "alias", "raw_sig": sig, "ckey": ckey,
                          "ts": datetime.now(timezone.utc).isoformat()})
        out = dict(rec)
        out["merged"] = merged
        return out

    # ---------------- the identity evidence ladder ----------------
    def evidence(self, ckey):
        rec = self.by_ckey.get(ckey)
        if rec is None:
            return None
        if "evidence" not in rec:                        # legacy record: infer from source
            rec["evidence"] = _default_evidence(rec.get("source"))
        ev = rec["evidence"]
        srcs = ev.get("sources") or []
        if ev.get("tier") != "INFERRED" and not independent_sources(srcs) \
                and "name-shape" not in srcs:
            # PROMOTED BY REPETITION UNDER THE OLD LADDER: provisional again. Nothing
            # independent ever confirmed it, so it is exactly as certain as the guess it
            # started from - and it is no longer locked against being corrected.
            ev = dict(ev, tier="INFERRED", locked=False,
                      demoted="was %s on repetition alone" % ev.get("tier"))
            rec["evidence"] = ev
        return ev

    def corroborate(self, ckey, source="sighting"):
        """One more observation of this identity. A sighting - however many, whatever
        the bank reference - counts RECURRENCE and never raises the tier. Only an
        INDEPENDENT source (library, document, company context, registry, a person)
        moves INFERRED to CORROBORATED; PROVEN is the library's or a person's word
        (`confirm`). The record is re-appended only when the tier changes."""
        ev = self.evidence(ckey)
        if ev is None or ev.get("locked"):
            return ev and ev["tier"]
        rec = self.by_ckey[ckey]
        ev["sightings"] = ev.get("sightings", 1) + 1
        srcs = ev.setdefault("sources", [])
        if (source in INDEPENDENT or str(source).startswith("human:")) \
                and source not in srcs and len(srcs) < 8:
            srcs.append(source)
        old = ev["tier"]
        if ev["tier"] == "INFERRED" and independent_sources(srcs):
            ev["tier"] = "CORROBORATED"
        if ev["tier"] != old:
            rec["ts"] = datetime.now(timezone.utc).isoformat()
            self._append(rec)
        return ev["tier"]

    def confirm(self, ckey, by="user"):
        """Human confirmation: instant PROVEN + LOCKED (the founder's word outranks
        any statistic). Chained into the mesh file like every other change."""
        ev = self.evidence(ckey)
        if ev is None:
            return None
        ev["tier"], ev["locked"] = "PROVEN", True
        if "human:" + by not in ev.setdefault("sources", []):
            ev["sources"].append("human:" + by)
        rec = self.by_ckey[ckey]
        rec["ts"] = datetime.now(timezone.utc).isoformat()
        self._append(rec)
        return ev["tier"]

    def alias_count(self, ckey):
        return sum(1 for v in self.alias.values() if v == ckey)

    def update_profile(self, ckey, profile, source, provenance=None):
        """The mesh HEALS: replace a vendor's profile with richer evidence (e.g. a
        record stuck at business_type=unknown finally enriched). Append-only — the new
        record supersedes on load (last wins), the old one stays as history.

        A PROVEN identity is LOCKED: canonical_name/business_type may not change —
        only ADDITIVE knowledge (new facets, sells) with the same identity passes."""
        rec = self.by_ckey.get(ckey)
        if rec is None:
            return None
        if (rec.get("evidence") or {}).get("locked"):
            old_p = rec.get("profile") or {}
            same = (profile.get("canonical_name") in (None, rec.get("canonical_name")) and
                    profile.get("business_type") in (None, old_p.get("business_type")))
            if not same:
                return None
        new = dict(rec)
        new["profile"] = dict(profile)
        new["canonical_name"] = profile.get("canonical_name") or rec.get("canonical_name")
        new["source"] = source
        if provenance:
            new["provenance"] = provenance
        new["ts"] = datetime.now(timezone.utc).isoformat()
        self.by_ckey[ckey] = new
        self._append(new)
        return new

    def quarantine(self, ckey, reason):
        """Tombstone a non-merchant record (a person, a bank fee, a transfer note that
        should never have become a vendor). Append-only — history is kept, the record
        just stops being served. FER prevents new pollution; this cleans the past."""
        if ckey not in self.by_ckey and ckey not in self.quarantined:
            return False
        self.by_ckey.pop(ckey, None)
        self.quarantined[ckey] = reason
        self._append({"type": "tombstone", "ckey": ckey, "reason": reason,
                      "ts": datetime.now(timezone.utc).isoformat()})
        return True

    def lint(self):
        """Mesh integrity report — the counterparty engine auditing itself.
        Returns findings only; never mutates."""
        orphan_aliases = [s for s, ck in self.alias.items() if ck not in self.by_ckey]
        person_vendors = [ck for ck, r in self.by_ckey.items()
                          if looks_personal(r.get("canonical_name") or "")]
        unenriched = [ck for ck, r in self.by_ckey.items()
                      if (r.get("profile") or {}).get("business_type") in (None, "", "unknown")]
        tokens = {}
        for ck in self.by_ckey:
            tokens.setdefault(ck.split(" ")[0], []).append(ck)
        collisions = {t: ks for t, ks in tokens.items() if len(ks) > 1}
        fan = sorted(((self.alias_count(ck), ck) for ck in self.by_ckey), reverse=True)
        tiers = {}
        for ck in self.by_ckey:
            t = (self.evidence(ck) or {}).get("tier", "INFERRED")
            tiers[t] = tiers.get(t, 0) + 1
        return {"vendors": len(self.by_ckey), "aliases": len(self.alias),
                "corrupt_lines": self.corrupt, "tiers": tiers,
                "locked": sum(1 for ck in self.by_ckey
                              if (self.evidence(ck) or {}).get("locked")),
                "orphan_aliases": orphan_aliases, "person_vendors": person_vendors,
                "unenriched": unenriched, "token_collisions": collisions,
                "top_alias_fanout": [(ck, n) for n, ck in fan[:10] if n]}
