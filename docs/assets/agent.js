/* UAE Real Estate agent — browser twin of app/agent/*.py. Same lexicon, same rules, no API key, no server.
   Usage: const agent = UAEAgent.create({corpus, listings, lexicon}); const s = agent.newSession(); agent.handle("...", s) */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.UAEAgent = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  // ============================================================ text helpers (text.py)
  const DIAC = /[ؗ-ًؚ-ْٰۖ-ۭ]/g;
  function normalizeArabic(s) {
    return s.replace(DIAC, "").replace(/[إأآا]/g, "ا").replace(/ى/g, "ي").replace(/ة/g, "ه");
  }
  function normalize(text) {
    let t = String(text).replace(/[٠-٩]/g, (c) => String(c.charCodeAt(0) - 0x660)).replace(/[۰-۹]/g, (c) => String(c.charCodeAt(0) - 0x6f0));
    t = normalizeArabic(t.toLowerCase());
    t = t.replace(/٫/g, ".").replace(/٬/g, "");
    let prev = null;
    while (prev !== t) { prev = t; t = t.replace(/(\d),(\d{3})(?!\d)/g, "$1$2"); }
    return t.replace(/\s+/g, " ").trim();
  }
  function detectLanguage(text) {
    const n = (text.match(/[؀-ۿ]/g) || []).length;
    return n > Math.max(2, text.length * 0.15) ? "ar" : "en";
  }
  function rhu(x, nd) {
    nd = nd || 0; const f = Math.pow(10, nd);
    return Math.floor(x * f + 0.5) / f;
  }
  function groupInt(n) {
    const s = String(Math.abs(Math.trunc(n))).replace(/(\d)(?=(\d{3})+$)/g, "$1,");
    return (n < 0 ? "-" : "") + s;
  }
  const A = (n) => groupInt(rhu(n));
  const aed = (n) => "AED " + A(n);
  function num(x, nd) {
    nd = nd === undefined ? 1 : nd;
    let s = rhu(x, nd).toFixed(nd);
    if (s.indexOf(".") >= 0) s = s.replace(/0+$/, "").replace(/\.$/, "");
    return s;
  }
  function fmt(tpl, kw) { return tpl.replace(/\{(\w+)\}/g, (m, k) => (kw && kw[k] !== undefined ? String(kw[k]) : m)); }
  function stem(tk) {
    if (tk.startsWith("ال") && tk.length > 4) tk = tk.slice(2);
    if (tk.length > 3 && tk.endsWith("s")) tk = tk.slice(0, -1);
    return tk;
  }
  function tokens(text) { return normalize(text).match(/[A-Za-z0-9_À-ɏ؀-ۿ]+/g) || []; }
  const has = (o, k) => o[k] !== undefined && o[k] !== null;
  const uniq = (a) => Array.from(new Set(a));
  const escRe = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

  // ============================================================ lexicon (lexicon.py)
  function makeLexicon(raw) {
    const n = (s) => normalizeArabic(s.toLowerCase());
    const comp = (ps) => ps.map((p) => new RegExp(n(p)));
    const lex = { raw, constants: raw.constants, i18n: raw.i18n, topicDocs: raw.topic_docs };
    lex.stopwords = new Set(raw.stopwords.map(n));
    lex.areas = {}; for (const k of Object.keys(raw.areas)) lex.areas[k] = raw.areas[k].map(n);
    lex.otherPlaces = raw.other_places.map(n);
    lex.types = {}; for (const k of Object.keys(raw.types)) lex.types[k] = raw.types[k].map(n);
    lex.statuses = {}; for (const k of Object.keys(raw.statuses)) lex.statuses[k] = raw.statuses[k].map(n);
    lex.goalRules = {};
    for (const name of Object.keys(raw.goals)) {
      const r = raw.goals[name];
      lex.goalRules[name] = { regex: comp(r.regex || []), all: (r.all || []).map(comp), requires: r.requires || null };
    }
    lex.searchStrong = comp(raw.search_strong); lex.searchWeak = comp(raw.search_weak);
    lex.propertyNouns = new RegExp(n(raw.property_nouns));
    const cues = raw.cues;
    lex.cueBefore = {};
    for (const k of ["income", "debt", "cash", "price", "budget", "rent", "rate", "tenor", "annual_before"])
      lex.cueBefore[k] = new RegExp("(?:^|[^a-z])(?:" + n(cues[k]) + ")(?![a-z])", "g");
    lex.cueAfter = {};
    for (const k of ["income_after", "debt_after", "cash_after", "budget_after", "price_after", "per_month_after", "per_year_after"])
      lex.cueAfter[k] = new RegExp(n(cues[k]));
    lex.t = function (lang, key, kw) {
      const table = lex.i18n[lang] || lex.i18n.en;
      const tpl = table[key] !== undefined ? table[key] : lex.i18n.en[key];
      return fmt(tpl, kw);
    };
    return lex;
  }
  function lastCueDistance(window, re) {
    re.lastIndex = 0; let last = null, m;
    while ((m = re.exec(window)) !== null) { last = m; if (m[0].length === 0) re.lastIndex++; }
    return last === null ? null : window.length - (last.index + last[0].length);
  }

  // ============================================================ NLU (nlu.py)
  const R_EMAIL = /[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}/;
  const R_PHONE = /(?:\+|00)\d[\d ()-]{8,16}\d|\b0\d{2}[ -]?\d{3}[ -]?\d{4}\b/;
  const R_NAME = /\b(?:my name is|my name's)\s+([a-z]+(?: [a-z]+)?)/;
  const R_FIRST = /\b(first (home|property|purchase|time buyer|time)|first-time)\b/;
  const R_SECOND = /\b(second (home|property)|another property|already own(ed)? (a |an )?(property|home|flat|apartment|villa)|own (a|another) (property|home|flat|apartment|villa))\b/;
  const R_NATIONAL = /\b(uae national|emirati|citizen)\b|مواطن|اماراتي/;
  const R_PID = /\bp(\d{3})\b/g;
  const ORD_WORDS = { first: 1, "1st": 1, second: 2, "2nd": 2, third: 3, "3rd": 3, fourth: 4, "4th": 4, fifth: 5, "5th": 5, last: -1 };
  const R_ORD = /\b(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|last)\b(?: (?:one|ones|listing|option|property|flat|apartment|villa|unit|home|house|result))?/g;
  const R_ORD_AR = /(الاول|الاولي|الثاني|الثانيه|الثالث|الثالثه)/g;
  const ORD_AR_MAP = { "الاول": 1, "الاولي": 1, "الثاني": 2, "الثانيه": 2, "الثالث": 3, "الثالثه": 3 };
  const R_NUMREF = /(?:#|\bnumber |\bno\.? |\boption |\blisting |\bitem |\bresult )(\d)\b/g;
  const R_MULTI_N = /\b(?:first|top) (two|2|three|3)\b/;
  const R_MULTI_ALL = /\b(both|all of them|all three|all 3|both of them|these two|those two|these three|these|those)\b/;
  const R_FOCUS = /\b(that one|this one|that property|this property|that listing|this listing|the same one|it)\b/;
  const R_BEDS = /\b(\d+|one|two|three|four|five|six)\s?(\+)?\s?-?\s?(?:bed|beds|bedroom|bedrooms|br|bhk|b\/r)\b/;
  const R_BEDS_AR = /(\d+)\s?غرف|غرفتين|غرفه واحده/;
  const WORDNUM = { one: 1, two: 2, three: 3, four: 4, five: 5, six: 6 };
  const R_PCT = /(\d+(?:\.\d+)?)\s?(?:%|percent|pct|بالمئه)/g;
  const R_YEARS = /(\d+)\s?(?:years?|yrs?|yr|سنه|سنوات|سنين)/g;
  const R_MONEY = /(\d+(?:\.\d+)?)\s?(million|mil|mn|m|k|thousand|مليون|الف)?(?![a-z0-9])/g;
  const R_DOWN_AFTER = /^\s*(down ?payment|deposit)/;
  const R_YEAR_CTX = /(?:in|by|since|year|during|until|till|of) $/;
  const R_MIN_WORDS = /(?:at least|minimum|min|more than) $/;
  const R_SHORT_SHOW = /\b(show|view|see|open|display|list|what('s| is| do i have))\b.*\b(shortlist|saved|favou?rites?)\b|\bmy (shortlist|favou?rites?|saved)\b/;
  const R_SHORT_CLEAR = /\b(clear|empty|delete|wipe|remove all)\b.*\b(shortlist|saved|favou?rites?)\b/;
  const R_SHORT_REMOVE = /\b(remove|unsave|drop|delete)\b/;
  const ROLES = ["income", "debt", "cash", "rent", "price", "budget"];
  const UNIT = { million: 1e6, mil: 1e6, mn: 1e6, m: 1e6, "مليون": 1e6, k: 1e3, thousand: 1e3, "الف": 1e3 };
  const GOAL_ORDER = ["reset", "greeting", "help", "afford", "mortgage", "fees", "visa", "yield", "legal", "compare", "whatif", "shortlist", "handoff", "area_info"];

  const cut = (s, a, b) => s.slice(0, a) + " ".repeat(b - a) + s.slice(b);
  const blank = (s, re) => s.replace(re, (m) => " ".repeat(m.length));
  function findAlias(text, alias) {
    if (/[a-z]/.test(alias)) {
      const m = new RegExp("(^|[^a-z])" + escRe(alias) + "(?![a-z])").exec(text);
      return m ? m.index + m[1].length : -1;
    }
    return text.indexOf(alias);
  }
  function roleForAmount(work, start, end, lex) {
    let before = work.slice(Math.max(0, start - 34), start);
    for (let i = before.length - 1; i >= 0; i--) if (/\d/.test(before[i])) { before = before.slice(i + 1); break; }
    const after = work.slice(end, end + 30);
    let best = null, bestD = null;
    for (const role of ROLES) {
      const d = lastCueDistance(before, lex.cueBefore[role]);
      if (d !== null && (bestD === null || d < bestD)) { best = role; bestD = d; }
    }
    const perMonth = lex.cueAfter.per_month_after.test(after);
    const perYear = lex.cueAfter.per_year_after.test(after);
    let afterRole = null;
    for (const [role, key] of [["income", "income_after"], ["debt", "debt_after"], ["cash", "cash_after"], ["budget", "budget_after"], ["price", "price_after"]])
      if (lex.cueAfter[key].test(after)) { afterRole = role; break; }
    if (afterRole !== null && (best === null || bestD > 8)) best = afterRole;
    if (best === null && perMonth) best = "income";
    const annual = perYear || lastCueDistance(before, lex.cueBefore.annual_before) !== null;
    return [best, perMonth, annual];
  }
  function regexGoals(t, lex) {
    const out = [];
    for (const name of GOAL_ORDER) {
      const rule = lex.goalRules[name];
      let hit = rule.regex.some((r) => r.test(t));
      if (!hit && rule.all.length) hit = rule.all.every((g) => g.some((r) => r.test(t)));
      if (hit) out.push(name);
    }
    return out.indexOf("reset") >= 0 ? ["reset"] : out;
  }
  function allMatches(re, s) { re.lastIndex = 0; const out = []; let m; while ((m = re.exec(s)) !== null) { out.push(m); if (m[0].length === 0) re.lastIndex++; } return out; }

  function parse(text, lex, requestedLanguage, expectedSlot) {
    const t = normalize(text);
    const language = (!requestedLanguage || requestedLanguage === "auto") ? detectLanguage(text) : requestedLanguage;
    const ent = {};
    let work = t.replace(/\b(rental|rent|gross|net)\s+yield\b/g, "yield");
    const rawGoals = regexGoals(t, lex);
    let m;
    if ((m = R_EMAIL.exec(work))) { ent.contact_email = m[0]; work = cut(work, m.index, m.index + m[0].length); }
    if ((m = R_PHONE.exec(work))) { ent.contact_phone = m[0].replace(/[ ()-]/g, ""); work = cut(work, m.index, m.index + m[0].length); }
    if ((m = R_NAME.exec(work))) { ent.contact_name = m[1].split(" ").map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(" "); work = cut(work, m.index, m.index + m[0].length); }
    if ((m = R_FIRST.exec(work))) { ent.first_property = true; work = cut(work, m.index, m.index + m[0].length); }
    if ((m = R_SECOND.exec(work))) { ent.first_property = false; work = cut(work, m.index, m.index + m[0].length); }
    if (R_NATIONAL.test(work)) ent.nationality = "uae_national";

    const refs = [];
    for (const mm of allMatches(R_PID, work)) refs.push({ id: "P" + mm[1] });
    work = blank(work, R_PID);
    if ((m = R_MULTI_N.exec(work))) { refs.push({ multi: (m[1] === "two" || m[1] === "2") ? 2 : 3 }); work = cut(work, m.index, m.index + m[0].length); }
    if ((m = R_MULTI_ALL.exec(work))) { refs.push({ multi: 0 }); work = cut(work, m.index, m.index + m[0].length); }
    for (const mm of allMatches(R_NUMREF, work)) refs.push({ ord: parseInt(mm[1], 10) });
    work = blank(work, R_NUMREF);
    for (const mm of allMatches(R_ORD, work)) refs.push({ ord: ORD_WORDS[mm[1]] });
    work = blank(work, R_ORD);
    for (const mm of allMatches(R_ORD_AR, work)) refs.push({ ord: ORD_AR_MAP[mm[1]] });
    if (R_FOCUS.test(work)) refs.push({ focus: true });

    if (/\bstudios?\b|استوديو/.test(work)) { ent.bedrooms = 0; ent.bedrooms_op = "exact"; }
    if ((m = R_BEDS.exec(work))) {
      ent.bedrooms = /^\d+$/.test(m[1]) ? parseInt(m[1], 10) : WORDNUM[m[1]];
      ent.bedrooms_op = (m[2] || R_MIN_WORDS.test(work.slice(Math.max(0, m.index - 12), m.index))) ? "min" : "exact";
      work = cut(work, m.index, m.index + m[0].length);
    } else if ((m = R_BEDS_AR.exec(work))) {
      ent.bedrooms = m[1] ? parseInt(m[1], 10) : (m[0].indexOf("غرفتين") >= 0 ? 2 : 1);
      ent.bedrooms_op = "exact";
      work = cut(work, m.index, m.index + m[0].length);
    }

    const seen = [];
    for (const canon of Object.keys(lex.areas)) {
      const hits = lex.areas[canon].map((a) => findAlias(t, a)).filter((i) => i >= 0);
      if (hits.length) seen.push([Math.min.apply(null, hits), canon]);
    }
    seen.sort((a, b) => a[0] - b[0] || (a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0));
    if (seen.length) { ent.area = seen[0][1]; ent.areas = seen.map((x) => x[1]); }
    for (const place of lex.otherPlaces) if (findAlias(t, place) >= 0) { ent.unknown_place = place; break; }
    for (const [table, key] of [[lex.types, "type"], [lex.statuses, "status"]]) {
      let first = null;
      for (const k of Object.keys(table)) for (const alias of table[k]) {
        const idx = findAlias(t, alias);
        if (idx >= 0 && (first === null || idx < first[0])) first = [idx, k];
      }
      if (first) ent[key] = first[1];
    }

    const calcGoals = rawGoals.some((g) => g === "mortgage" || g === "afford" || g === "whatif");
    for (const mm of allMatches(R_PCT, work)) {
      const before = work.slice(Math.max(0, mm.index - 30), mm.index);
      const end = mm.index + mm[0].length;
      const afterDp = R_DOWN_AFTER.exec(work.slice(end, end + 18));
      const v = parseFloat(mm[1]);
      if (afterDp || /(?:^|[^a-z])(down ?payment|deposit)|دفعه/.test(before)) {
        ent.down_pct = v;
        if (afterDp) work = cut(work, end, end + afterDp[0].length);
      } else if (calcGoals || (lex.cueBefore.rate.lastIndex = 0, lex.cueBefore.rate.test(before)) || /^\s*(rate|interest|apr)/.test(work.slice(end, end + 12))) {
        ent.rate = v;
      }
    }
    work = blank(work, R_PCT);
    for (const mm of allMatches(R_YEARS, work)) {
      const before = work.slice(Math.max(0, mm.index - 24), mm.index);
      const after = work.slice(mm.index + mm[0].length, mm.index + mm[0].length + 16);
      lex.cueBefore.tenor.lastIndex = 0;
      if (calcGoals || lex.cueBefore.tenor.test(before) || /^\s*(mortgage|loan|term|tenor)/.test(after)) ent.tenor = parseInt(mm[1], 10);
    }
    work = blank(work, R_YEARS);

    const unlabeled = [];
    for (const mm of allMatches(R_MONEY, work)) {
      const unit = mm[2];
      let value = parseFloat(mm[1]) * (unit ? UNIT[unit] : 1);
      if (value < 1000) continue;
      if (!unit && value >= 1990 && value <= 2100 && R_YEAR_CTX.test(work.slice(Math.max(0, mm.index - 8), mm.index))) continue;
      let [role, perMonth, annual] = roleForAmount(work, mm.index, mm.index + mm[0].length, lex);
      if (role === "income" && annual) value = value / 12;
      if (role === "rent") { value = (perMonth || (!annual && value < 20000)) ? value * 12 : value; role = "rent_annual"; }
      if (role === null) unlabeled.push(value); else ent[role] = value;
    }
    if (unlabeled.length) {
      let slot = ["income", "price", "cash", "budget", "debt"].indexOf(expectedSlot) >= 0 ? expectedSlot : null;
      if (slot === null) slot = (rawGoals.some((g) => ["mortgage", "afford", "fees", "visa", "yield", "whatif"].indexOf(g) >= 0) && rawGoals.indexOf("search") < 0) ? "price" : "budget";
      if (!has(ent, slot)) ent[slot] = unlabeled[0];
    }

    const filtersPresent = ["area", "budget", "bedrooms", "type", "status"].some((k) => has(ent, k));
    let goals = rawGoals.slice();
    const calcEnt = ["rate", "tenor", "cash", "income", "debt", "price", "down_pct"].some((k) => has(ent, k));
    if (goals.indexOf("whatif") >= 0 && !calcEnt) goals = goals.filter((g) => g !== "whatif");
    if (goals.indexOf("area_info") >= 0 && !has(ent, "area")) goals = goals.filter((g) => g !== "area_info");
    if (has(ent, "rent_annual") && goals.indexOf("yield") < 0 && !goals.some((g) => ["greeting", "help", "reset"].indexOf(g) < 0)) goals.push("yield");
    const others = goals.filter((g) => ["greeting", "help", "reset"].indexOf(g) < 0);
    const strong = lex.searchStrong.some((r) => r.test(t));
    const weak = lex.searchWeak.some((r) => r.test(t));
    let wantsSearch = false;
    if (goals.indexOf("reset") < 0) {
      if (strong && filtersPresent) { wantsSearch = true; goals = goals.filter((g) => g !== "area_info"); }
      else if (weak && filtersPresent && !others.length) wantsSearch = true;
      else if (!others.length && filtersPresent) wantsSearch = true;
      else if (!others.length && (strong || weak) && lex.propertyNouns.test(t)) wantsSearch = true;
    }
    if (wantsSearch) {
      goals.unshift("search");
      if (has(ent, "income") && !(goals.indexOf("afford") >= 0 || goals.indexOf("mortgage") >= 0)) goals.push("afford");
      if (has(ent, "price") && !has(ent, "budget")) ent.budget = ent.price;
    }
    if (!goals.some((g) => g !== "greeting" && g !== "help")) {
      if (has(ent, "income") && has(ent, "price")) goals.push("mortgage");
      else if (has(ent, "income")) goals.push("afford");
    }
    let shortlistOp = null;
    if (goals.indexOf("shortlist") >= 0) {
      if (R_SHORT_CLEAR.test(t)) shortlistOp = "clear";
      else if (R_SHORT_SHOW.test(t) && !/\bsave\b|احفظ/.test(t)) shortlistOp = "show";
      else if (R_SHORT_REMOVE.test(t) && refs.length) shortlistOp = "remove";
      else shortlistOp = "add";
    }
    if (refs.length) ent.refs_present = true;
    return { language, text: t, goals, entities: ent, refs, shortlistOp, filtersPresent };
  }

  // ============================================================ finance (finance.py)
  function pmt(loan, ratePct, years) {
    const r = ratePct / 100 / 12, n = years * 12;
    if (loan <= 0) return 0;
    if (r === 0) return loan / n;
    const g = Math.pow(1 + r, n);
    return loan * r * g / (g - 1);
  }
  function loanForPayment(payment, ratePct, years) {
    const r = ratePct / 100 / 12, n = years * 12;
    if (payment <= 0) return 0;
    if (r === 0) return payment * n;
    const g = Math.pow(1 + r, n);
    return payment * (g - 1) / (r * g);
  }
  function ltvFor(price, first, offplan, C) {
    if (offplan) return C.ltv_offplan;
    if (!first) return C.ltv_second_plus;
    return price <= C.ltv_price_tier_aed ? C.ltv_first_under_5m : C.ltv_first_over_5m;
  }
  const ltvKind = (first, offplan) => (offplan ? "offplan" : (!first ? "second" : "first"));
  function feesOf(price, loan, C) {
    const dld = price * C.dld_fee_rate, admin = C.dld_admin_fee_aed, reg = loan ? loan * C.mortgage_reg_rate : 0;
    return { dld_fee_aed: rhu(dld), admin_fee_aed: admin, mortgage_registration_aed: rhu(reg),
      total_aed: rhu(dld) + admin + rhu(reg), dld_rate_pct: rhu(C.dld_fee_rate * 100, 2), mortgage_reg_rate_pct: rhu(C.mortgage_reg_rate * 100, 2) };
  }
  function transactionCosts(price, loan, C) {
    const o = feesOf(price, loan, C); o.price_aed = rhu(price); o.loan_aed = rhu(loan); o.financed = !!loan; return o;
  }
  const upfront = (price, loan, C) => (price - loan) + price * C.dld_fee_rate + C.dld_admin_fee_aed + loan * C.mortgage_reg_rate;

  function mortgageCheck(price, income, C, o) {
    const debt = o.debt || 0, cash = o.cash, first = o.first, offplan = o.offplan;
    const rate = o.rate == null ? C.default_rate_pct : o.rate, tenor = o.tenor == null ? C.default_tenor_years : o.tenor;
    const ltv = ltvFor(price, first, offplan, C), loanLtv = price * ltv;
    const cap = Math.max(income * C.dbr_max - debt, 0);
    const loanDbr = loanForPayment(cap, rate, tenor);
    const loan = Math.min(loanLtv, loanDbr);
    const instFull = pmt(loanLtv, rate, tenor), inst = pmt(loan, rate, tenor);
    const dbrUsed = income > 0 ? (instFull + debt) / income * 100 : 0;
    const incomeOk = loanLtv <= loanDbr;
    const up = upfront(price, loan, C);
    const out = {
      price_aed: rhu(price), income_aed: rhu(income), debt_aed: rhu(debt), rate_pct: rhu(rate, 2), tenor_years: rhu(tenor, 1),
      kind: ltvKind(first, offplan), ltv_pct: rhu(ltv * 100, 1), max_loan_ltv_aed: rhu(loanLtv), dbr_monthly_cap_aed: rhu(cap),
      max_loan_dbr_aed: rhu(loanDbr), loan_aed: rhu(loan), min_down_payment_aed: rhu(price - loan),
      instalment_full_ltv_aed: rhu(instFull), instalment_aed: rhu(inst), dbr_used_pct: rhu(dbrUsed, 1), dbr_limit_pct: rhu(C.dbr_max * 100, 1),
      income_ok: incomeOk, extra_down_payment_aed: rhu(Math.max(loanLtv - loanDbr, 0)), upfront_cash_aed: rhu(up),
    };
    const f = feesOf(price, loan, C);
    for (const k of ["dld_fee_aed", "admin_fee_aed", "mortgage_registration_aed", "total_aed"]) out["fees_" + k] = f[k];
    if (cash != null) { out.cash_aed = rhu(cash); out.cash_ok = cash >= up; out.cash_gap_aed = rhu(Math.max(up - cash, 0)); }
    return out;
  }
  function affordability(income, C, o) {
    const debt = o.debt || 0, cash = o.cash, first = o.first, offplan = o.offplan;
    const rate = o.rate == null ? C.default_rate_pct : o.rate, tenor = o.tenor == null ? C.default_tenor_years : o.tenor;
    const cap = Math.max(income * C.dbr_max - debt, 0);
    const loanMax = loanForPayment(cap, rate, tenor);
    const ltv = (p) => ltvFor(p, first, offplan, C);
    const loanAt = (p) => Math.min(p * ltv(p), loanMax);
    const p1 = loanMax / ltv(0);
    const priceFull = (first && !offplan && p1 > C.ltv_price_tier_aed) ? loanMax / C.ltv_first_over_5m : p1;
    const out = {
      income_aed: rhu(income), debt_aed: rhu(debt), rate_pct: rhu(rate, 2), tenor_years: rhu(tenor, 1), kind: ltvKind(first, offplan),
      dbr_monthly_cap_aed: rhu(cap), max_loan_dbr_aed: rhu(loanMax), dbr_limit_pct: rhu(C.dbr_max * 100, 1),
      price_full_ltv_aed: Math.floor(priceFull / 1000) * 1000, ltv_pct_at_full: rhu(ltv(priceFull) * 100, 1),
      cash_needed_full_ltv_aed: rhu(upfront(priceFull, priceFull * ltv(priceFull), C)),
    };
    if (cash != null) {
      let lo = 0, hi = 100000000;
      for (let i = 0; i < 100; i++) { const mid = (lo + hi) / 2; if (upfront(mid, loanAt(mid), C) <= cash) lo = mid; else hi = mid; }
      const p = lo, loan = loanAt(p);
      Object.assign(out, { cash_aed: rhu(cash), max_price_aed: Math.floor(p / 1000) * 1000, ltv_pct_at_max: rhu(ltv(p) * 100, 1),
        loan_at_max_aed: rhu(loan), upfront_at_max_aed: rhu(upfront(p, loan, C)), limited_by: loan >= loanMax - 1 ? "income" : "cash" });
    }
    return out;
  }
  function goldenVisa(price, C, o) {
    const outstanding = 0, threshold = C.golden_visa_threshold_aed, equity = price - outstanding;
    const loanScn = price * ltvFor(price, o.first, o.offplan, C), equityFin = price - loanScn;
    return { price_aed: rhu(price), threshold_aed: threshold, outstanding_aed: rhu(outstanding), paid_equity_aed: rhu(equity),
      eligible: equity >= threshold, shortfall_aed: rhu(Math.max(threshold - equity, 0)), financed_loan_aed: rhu(loanScn),
      financed_equity_aed: rhu(equityFin), financed_shortfall_aed: rhu(Math.max(threshold - equityFin, 0)),
      eligible_if_financed: equityFin >= threshold, max_outstanding_aed: rhu(Math.max(price - threshold, 0)),
      meets_value_threshold: price >= threshold, offplan: !!o.offplan };
  }
  function rentalYield(price, rent, service) {
    return { price_aed: rhu(price), rent_annual_aed: rhu(rent), service_annual_aed: rhu(service),
      gross_yield_pct: rhu(rent / price * 100, 2), net_yield_pct: rhu((rent - service) / price * 100, 2) };
  }
  function ltvRules(C) {
    return { first_under_aed: C.ltv_price_tier_aed, first_under_pct: rhu(C.ltv_first_under_5m * 100, 1), first_over_pct: rhu(C.ltv_first_over_5m * 100, 1),
      second_pct: rhu(C.ltv_second_plus * 100, 1), offplan_pct: rhu(C.ltv_offplan * 100, 1), dbr_pct: rhu(C.dbr_max * 100, 1) };
  }

  // ============================================================ catalog + tools (tools.py)
  function makeCatalog(listings) {
    const byId = {}; listings.forEach((l) => { byId[l.id] = l; });
    const stats = {};
    uniq(listings.map((l) => l.area)).forEach((area) => {
      const rows = listings.filter((l) => l.area === area), n = rows.length;
      stats[area] = { area, listings: n,
        avg_price_per_sqft_aed: rhu(rows.reduce((s, r) => s + r.price_aed / r.size_sqft, 0) / n),
        avg_yield_pct: rhu(rows.reduce((s, r) => s + r.yield_est_pct, 0) / n, 2),
        avg_service_charge_per_sqft_aed: rhu(rows.reduce((s, r) => s + r.service_charge_per_sqft, 0) / n, 1),
        min_price_aed: Math.min.apply(null, rows.map((r) => r.price_aed)), max_price_aed: Math.max.apply(null, rows.map((r) => r.price_aed)),
        ready: rows.filter((r) => r.status === "ready").length, off_plan: rows.filter((r) => r.status === "off-plan").length };
    });
    const cat = { listings, byId, stats, areas: Object.keys(stats).sort(), areaStats: (a) => stats[a] || null };
    cat.enrich = function (l) {
      const st = stats[l.area], ppsf = l.price_aed / l.size_sqft, svc = l.service_charge_per_sqft * l.size_sqft, rent = l.price_aed * l.yield_est_pct / 100;
      return Object.assign({}, l, { price_per_sqft_aed: rhu(ppsf), vs_area_avg_pct: rhu((ppsf / st.avg_price_per_sqft_aed - 1) * 100, 1),
        service_annual_aed: rhu(svc), rent_annual_est_aed: rhu(rent), net_yield_est_pct: rhu((rent - svc) / l.price_aed * 100, 2) });
    };
    return cat;
  }
  const cmpStr = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
  function searchProperties(cat, C, o) {
    const relaxed = []; let beds = o.bedrooms, op = o.bedroomsOp || "exact", bud = o.budget, typ = o.type, stat = o.status;
    const run = () => cat.listings.filter((r) =>
      (bud == null || r.price_aed <= bud) && (beds == null || (op === "exact" ? r.bedrooms === beds : r.bedrooms >= beds)) &&
      (!o.area || r.area === o.area) && (!typ || r.type === typ) && (!stat || r.status === stat));
    let rows = run();
    if (!rows.length && beds != null && op === "exact") { op = "min"; relaxed.push({ kind: "beds", beds }); rows = run(); }
    if (!rows.length && bud != null) {
      for (const pct of C.budget_stretch_steps_pct) {
        bud = rhu(o.budget * (1 + pct / 100)); rows = run();
        if (rows.length) { relaxed.push({ kind: "budget", pct, budget: bud }); break; }
      }
      if (!rows.length) bud = o.budget;
    }
    if (!rows.length && (typ || stat)) { typ = null; stat = null; rows = run(); if (rows.length) relaxed.push({ kind: "type" }); }
    let rel = relaxed; if (!rows.length) rel = [];
    rows = rows.slice().sort((a, b) => (b.yield_est_pct - a.yield_est_pct) || (a.price_aed - b.price_aed) || cmpStr(a.id, b.id));
    const items = rows.slice(0, 5).map(cat.enrich);
    let alternatives = [];
    if (!items.length) {
      const pool = cat.listings.filter((r) => !o.area || r.area === o.area)
        .sort((a, b) => ((o.budget ? Math.abs(a.price_aed - o.budget) : a.price_aed) - (o.budget ? Math.abs(b.price_aed - o.budget) : b.price_aed)) || cmpStr(a.id, b.id));
      alternatives = pool.slice(0, 3).map(cat.enrich);
    }
    return { items, total: rows.length, relaxed: rel, alternatives, effective: { budget: bud, bedrooms_op: op, type: typ, status: stat },
      criteria: { budget: o.budget, area: o.area, bedrooms: o.bedrooms, bedrooms_op: o.bedroomsOp || "exact", type: o.type, status: o.status } };
  }
  function compareListings(cat, ids, C, o) {
    const rows = ids.map((id) => {
      const e = cat.enrich(cat.byId[id]), offplan = e.status === "off-plan";
      const ltv = ltvFor(e.price_aed, o.first, offplan, C), loan = e.price_aed * ltv;
      e.min_cash_aed = rhu(upfront(e.price_aed, loan, C));
      if (o.income) {
        const cap = Math.max(o.income * C.dbr_max - (o.debt || 0), 0);
        e.income_ok = loan <= loanForPayment(cap, C.default_rate_pct, C.default_tenor_years);
      }
      return e;
    });
    const best = (key, low) => { const vals = rows.map((r) => r[key]); const target = low ? Math.min.apply(null, vals) : Math.max.apply(null, vals); return rows.find((r) => r[key] === target).id; };
    return { rows, best: { price: best("price_aed", true), price_per_sqft: best("price_per_sqft_aed", true), net_yield: best("net_yield_est_pct", false), size: best("size_sqft", false), min_cash: best("min_cash_aed", true) } };
  }
  function buildHandoff(session, cat, qualified) {
    const pick = (s, ks) => { const o = {}; ks.forEach((k) => { o[k] = s[k]; }); return o; };
    const K = ["id", "title", "area", "price_aed", "bedrooms", "status"];
    const profile = {}; Object.keys(session.profile).forEach((k) => { if (session.profile[k] != null) profile[k] = session.profile[k]; });
    return { profile, shortlist: session.shortlist.filter((i) => cat.byId[i]).map((i) => pick(cat.byId[i], K)),
      focus: session.focus_id && cat.byId[session.focus_id] ? pick(cat.byId[session.focus_id], K) : null,
      last_calc: session.last_calc, contact: Object.assign({}, session.contact), qualified, turns: session.turn_count, summary: "" };
  }

  // ============================================================ retrieval: BM25 + char n-gram TF-IDF (in the browser; no model)
  function makeRetriever(corpus, C) {
    const chunks = [];
    corpus.forEach((e) => ["en", "ar"].forEach((lang) => chunks.push({ id: e.id + "__" + lang, doc_id: e.id, title: e["title_" + lang], source: e.source, text: e["text_" + lang], language: lang, tags: e.tags || [] })));
    const tok = (s) => (normalizeArabic(s.toLowerCase()).match(/[A-Za-z0-9_À-ɏ؀-ۿ]+/g) || []);
    const docs = chunks.map((c) => tok(c.text + " " + c.title));
    const N = docs.length, avgdl = docs.reduce((s, d) => s + d.length, 0) / N;
    const df = {}; docs.forEach((d) => uniq(d).forEach((w) => { df[w] = (df[w] || 0) + 1; }));
    const idf = {}; let idfSum = 0, negs = [];
    Object.keys(df).forEach((w) => { const v = Math.log((N - df[w] + 0.5) / (df[w] + 0.5)); idf[w] = v; idfSum += v; if (v < 0) negs.push(w); });
    const eps = 0.25 * (idfSum / Object.keys(df).length); negs.forEach((w) => { idf[w] = eps; });
    const tfs = docs.map((d) => { const f = {}; d.forEach((w) => { f[w] = (f[w] || 0) + 1; }); return f; });
    const k1 = 1.5, b = 0.75;
    function bm25(q) { const qt = tok(q); return docs.map((d, i) => { let s = 0; qt.forEach((w) => { if (tfs[i][w]) s += (idf[w] || 0) * tfs[i][w] * (k1 + 1) / (tfs[i][w] + k1 * (1 - b + b * d.length / avgdl)); }); return s; }); }
    function grams(text) { const out = {}; normalizeArabic(text.toLowerCase()).split(/\s+/).filter(Boolean).forEach((w) => { const p = " " + w + " "; for (let n = 2; n <= 4; n++) for (let i = 0; i + n <= p.length; i++) { const g = p.slice(i, i + n); out[g] = (out[g] || 0) + 1; } }); return out; }
    const gdocs = chunks.map((c) => grams(c.text)), gdf = {};
    gdocs.forEach((g) => Object.keys(g).forEach((k) => { gdf[k] = (gdf[k] || 0) + 1; }));
    const gidf = (k) => Math.log((1 + N) / (1 + (gdf[k] || 0))) + 1;
    const vec = (g) => { const v = {}; let n2 = 0; Object.keys(g).forEach((k) => { const w = g[k] * gidf(k); v[k] = w; n2 += w * w; }); const nn = Math.sqrt(n2) || 1; Object.keys(v).forEach((k) => { v[k] /= nn; }); return v; };
    const dvecs = gdocs.map(vec);
    const retriever = { chunks, chunksById: {} };
    chunks.forEach((c) => { retriever.chunksById[c.id] = c; });
    retriever.search = function (query, topK, lang) {
      const bs = bm25(query), order = bs.map((s, i) => i).sort((a, c) => bs[c] - bs[a]).slice(0, Math.max(topK * 4, 20));
      const bmap = {}; order.forEach((i) => { bmap[chunks[i].id] = bs[i]; });
      const qv = vec(grams(query)), dmap = {};
      dvecs.forEach((dv, i) => { let s = 0; Object.keys(qv).forEach((k) => { if (dv[k]) s += qv[k] * dv[k]; }); dmap[chunks[i].id] = s; });
      const norm = (m) => { const v = Object.keys(m).map((k) => m[k]); const lo = Math.min.apply(null, v), hi = Math.max.apply(null, v); const o = {}; Object.keys(m).forEach((k) => { o[k] = hi - lo < 1e-9 ? 0 : (m[k] - lo) / (hi - lo); }); return o; };
      const bn = norm(bmap), dn = norm(dmap), ids = uniq(Object.keys(bn).concat(Object.keys(dn)));
      let res = ids.map((id) => Object.assign({}, retriever.chunksById[id], { hybrid_score: rhu((C.bm25_weight * (bn[id] || 0) + C.dense_weight * (dn[id] || 0)), 4) }));
      if (lang) { const f = res.filter((r) => r.language === lang); if (f.length) res = f; }
      res.sort((a, c) => c.hybrid_score - a.hybrid_score || cmpStr(a.id, c.id));
      return res.slice(0, topK);
    };
    return retriever;
  }
  function retrieveLaw(retriever, C, stopwords, query, language, hints) {
    const topK = 3;
    const q = uniq(tokens(query).filter((t) => !stopwords.has(t) && !/^\d+$/.test(t) && t.length > 2).map(stem));
    const ranked = retriever.search(query, 12, language);
    const chosen = [], seen = new Set();
    const coverage = (c) => { if (!q.length) return 0; const words = new Set(tokens(c.title + " " + c.text + " " + (c.tags || []).join(" ")).map(stem)); return q.filter((w) => words.has(w)).length / q.length; };
    hints.forEach((docId) => {
      const chunk = retriever.chunks.find((c) => c.doc_id === docId && c.language === language) || retriever.chunks.find((c) => c.doc_id === docId);
      if (chunk && !seen.has(chunk.id)) { seen.add(chunk.id); chosen.push(Object.assign({}, chunk, { relevance: rhu(coverage(chunk), 2), routed: true })); }
    });
    const scored = [];
    ranked.forEach((c) => { const cov = coverage(c); if (cov >= C.relevance_min_coverage && !seen.has(c.id)) scored.push([cov, c.hybrid_score, c]); });
    scored.sort((a, b) => b[0] - a[0] || b[1] - a[1] || cmpStr(a[2].id, b[2].id));
    for (const [cov, , c] of scored) { if (chosen.length >= topK) break; seen.add(c.id); chosen.push(Object.assign({}, c, { relevance: rhu(cov, 2), routed: false })); }
    return { citations: chosen.slice(0, Math.max(topK, hints.length)), query_terms: q };
  }

  // ============================================================ planner + executor (planner.py)
  const ORDER = ["shortlist", "afford", "mortgage", "ltv_rules", "search", "compare", "fees", "visa", "yield", "whatif", "area", "legal", "handoff"];
  const step = (tool, args) => ({ id: tool, tool, args: args || {}, status: "pending", detail: "" });
  function resolveRefs(refs, session, cat) {
    const ids = [], shown = session.last_results;
    refs.forEach((r) => {
      if (r.id !== undefined) { if (cat.byId[r.id]) ids.push(r.id); }
      else if (r.ord !== undefined) {
        if (r.ord === -1 && shown.length) ids.push(shown[shown.length - 1]);
        else if (r.ord >= 1 && r.ord <= shown.length) ids.push(shown[r.ord - 1]);
      } else if (r.multi !== undefined && shown.length) { const n = r.multi || Math.min(3, shown.length); shown.slice(0, n).forEach((x) => ids.push(x)); }
      else if (r.focus && session.focus_id) ids.push(session.focus_id);
    });
    return uniq(ids);
  }
  function makePlan(agent, nlu, session, goals, refIds) {
    const prof = session.profile, ent = nlu.entities, cat = agent.cat;
    const steps = [], asks = [], assumptions = [];
    const gset = new Set(goals);
    const inG = (...ks) => ks.some((k) => gset.has(k));
    if (gset.has("fees") && gset.has("legal") && !has(ent, "price") && !refIds.length && !/dld|transaction|closing|transfer|upfront|buy|purchase|costs/.test(nlu.text)) {
      gset.delete("fees"); goals = goals.filter((g) => g !== "fees");
    }
    const firstStated = has(prof, "first_property");
    const first = firstStated ? prof.first_property : true;
    if (!firstStated && inG("afford", "mortgage", "fees", "visa")) assumptions.push({ key: "as_first" });
    if (prof.nationality === "uae_national" && inG("afford", "mortgage")) assumptions.push({ key: "as_national" });

    let price = null, priceSrc = null, priceListing = null;
    if (has(ent, "price")) { price = ent.price; priceSrc = "stated"; }
    else if (refIds.length) { priceListing = cat.byId[refIds[0]]; price = priceListing.price_aed; priceSrc = "listing"; }
    else if (session.focus_id) { priceListing = cat.byId[session.focus_id]; price = priceListing.price_aed; priceSrc = "listing"; }
    else if (has(prof, "price")) { price = prof.price; priceSrc = "stated"; }
    else if (has(prof, "budget") && inG("fees", "visa", "mortgage", "yield")) { price = prof.budget; priceSrc = "budget"; }
    const offplan = priceListing ? priceListing.status === "off-plan" : prof.status === "off-plan";
    const priceAssumption = () => {
      if (priceSrc === "listing") assumptions.push({ key: "as_price_listing", title: priceListing.title, price });
      else if (priceSrc === "budget") assumptions.push({ key: "as_price_budget", price });
    };
    const income = has(prof, "income") ? prof.income : null, debt = prof.debt || 0;
    let cash = has(prof, "cash") ? prof.cash : null;
    if (cash === null && has(prof, "down_pct") && price !== null) { cash = price * prof.down_pct / 100; assumptions.push({ key: "as_down_pct", pct: prof.down_pct, cash }); }
    const calc = { income, debt, cash, rate: has(prof, "rate") ? prof.rate : null, tenor: has(prof, "tenor") ? prof.tenor : null, first, offplan };

    if (gset.has("shortlist")) {
      const op = nlu.shortlistOp;
      if (op === "add" || op === "remove") {
        let ids = refIds.length ? refIds : (session.focus_id ? [session.focus_id] : []);
        if (!ids.length && session.last_results.length === 1) ids = session.last_results.slice();
        if (ids.length) steps.push(step("shortlist", { op, ids })); else asks.push({ slot: "shortlist_ref", goals: ["shortlist"] });
      } else steps.push(step("shortlist", { op, ids: [] }));
    }
    if (inG("afford", "mortgage")) {
      if (income === null) {
        if (price !== null || gset.has("afford")) asks.push({ slot: "income", goals: goals.filter((g) => g === "afford" || g === "mortgage") });
        else steps.push(step("ltv_rules"));
      } else {
        const explicitPrice = has(ent, "price") || refIds.length > 0;
        if (price !== null && (gset.has("mortgage") || explicitPrice)) { steps.push(step("mortgage", Object.assign({ price, price_src: priceSrc }, calc))); priceAssumption(); }
        else steps.push(step("afford", Object.assign({}, calc)));
        assumptions.push({ key: "as_rate" });
        if (offplan) assumptions.push({ key: "as_offplan" });
      }
    }
    if (gset.has("search")) {
      const haveFilters = has(prof, "area") || has(prof, "budget");
      if (has(ent, "unknown_place") && !has(ent, "area")) steps.push(step("search", { unknown_place: ent.unknown_place }));
      else if (!haveFilters) asks.push({ slot: "search_filters", goals: ["search"] });
      else steps.push(step("search", { budget: has(prof, "budget") ? prof.budget : null, area: has(prof, "area") ? prof.area : null,
        bedrooms: has(prof, "bedrooms") ? prof.bedrooms : null, bedrooms_op: prof.bedrooms_op || "exact", type: prof.type || null, status: prof.status || null,
        cap_from_afford: steps.some((s) => s.tool === "afford") }));
    }
    if (gset.has("compare")) {
      const ids = refIds.length >= 2 ? refIds : (session.last_results.length >= 2 ? session.last_results.slice(0, 3) : (session.shortlist.length >= 2 ? session.shortlist.slice(0, 3) : []));
      if (ids.length >= 2) { if (refIds.length < 2) assumptions.push({ key: "as_compare_top" }); steps.push(step("compare", { ids: ids.slice(0, 3), income, debt, first })); }
      else asks.push({ slot: "compare_refs", goals: ["compare"] });
    }
    const priceGoals = () => { const g = goals.filter((x) => x === "fees" || x === "visa" || x === "yield"); return g; };
    if (gset.has("fees")) {
      if (price === null) asks.push({ slot: "price", goals: priceGoals().length ? priceGoals() : ["fees"] });
      else { steps.push(step("fees", { price, price_src: priceSrc, offplan, first })); if (!steps.some((s) => s.tool === "mortgage")) priceAssumption(); }
    }
    if (gset.has("visa")) {
      if (price === null) asks.push({ slot: "price", goals: priceGoals().length ? priceGoals() : ["visa"] });
      else { steps.push(step("visa", { price, price_src: priceSrc, first, offplan })); if (!steps.some((s) => s.tool === "mortgage" || s.tool === "fees")) priceAssumption(); assumptions.push({ key: "as_visa_cash" }); }
    }
    if (gset.has("yield")) {
      const rent = has(prof, "rent_annual") ? prof.rent_annual : null;
      if (price === null) asks.push({ slot: "price", goals: ["yield"] });
      else if (rent === null && priceListing === null) asks.push({ slot: "rent", goals: ["yield"] });
      else steps.push(step("yield", { price, rent, listing: priceListing ? priceListing.id : null }));
    }
    if (gset.has("whatif")) {
      const base = session.last_calc, overrides = {};
      ["rate", "tenor", "cash", "income", "debt", "price"].forEach((k) => { if (has(ent, k)) overrides[k] = ent[k]; });
      if (has(ent, "down_pct") && base && base.params.price) overrides.cash = base.params.price * ent.down_pct / 100;
      if (base === null) asks.push({ slot: "whatif_base", goals: ["whatif"] }); else steps.push(step("whatif", { overrides }));
    }
    if (gset.has("area_info")) (ent.areas || [ent.area]).slice(0, 3).forEach((a) => { if (a) steps.push(step("area", { area: a })); });
    const computed = steps.some((s) => ["afford", "mortgage", "fees", "visa", "yield"].indexOf(s.tool) >= 0);
    if (gset.has("legal") || computed) {
      const hints = [];
      ["fees", "visa", "mortgage", "afford"].forEach((g) => { if (gset.has(g) && hints.indexOf(agent.lex.topicDocs[g]) < 0) hints.push(agent.lex.topicDocs[g]); });
      steps.push(step("legal", { query: nlu.text, hints, language: nlu.language }));
    }
    if (gset.has("handoff")) {
      const have = session.shortlist.length || session.focus_id || (has(prof, "area") && has(prof, "budget"));
      if (have) steps.push(step("handoff")); else asks.push({ slot: "search_filters", goals: ["handoff"] });
    }
    steps.sort((a, b) => ORDER.indexOf(a.tool) - ORDER.indexOf(b.tool));
    const dedup = [], sn = new Set();
    steps.forEach((s) => { if (!sn.has(s.id)) { sn.add(s.id); dedup.push(s); } });
    const askOrder = ["income", "price", "rent", "search_filters", "compare_refs", "shortlist_ref", "whatif_base", "contact"];
    asks.sort((a, b) => { const ia = askOrder.indexOf(a.slot), ib = askOrder.indexOf(b.slot); return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib); });
    return { steps: dedup, asks: asks.slice(0, 1), assumptions };
  }

  function execute(agent, nlu, session, plan) {
    const cat = agent.cat, C = agent.C, results = {}, trace = [];
    plan.steps.forEach((st) => {
      const a = st.args, t0 = Date.now(); let res;
      try {
        const tool = st.tool;
        if (tool === "shortlist") res = shortlistTool(session, cat, a.op, a.ids);
        else if (tool === "afford") {
          res = affordability(a.income, C, { debt: a.debt, cash: a.cash, rate: a.rate, tenor: a.tenor, first: a.first, offplan: a.offplan });
          session.last_calc = { kind: "afford", params: { income: a.income, debt: a.debt, cash: a.cash, rate: a.rate, tenor: a.tenor, first: a.first, offplan: a.offplan } };
        } else if (tool === "mortgage") {
          res = mortgageCheck(a.price, a.income, C, { debt: a.debt, cash: a.cash, rate: a.rate, tenor: a.tenor, first: a.first, offplan: a.offplan });
          res.price_src = a.price_src;
          session.last_calc = { kind: "mortgage", params: { price: a.price, income: a.income, debt: a.debt, cash: a.cash, rate: a.rate, tenor: a.tenor, first: a.first, offplan: a.offplan } };
        } else if (tool === "ltv_rules") res = ltvRules(C);
        else if (tool === "search") res = searchTool(agent, a, results);
        else if (tool === "compare") res = compareListings(cat, a.ids, C, { income: a.income, debt: a.debt || 0, first: a.first });
        else if (tool === "fees") {
          const loan = results.mortgage ? results.mortgage.loan_aed : 0;
          res = transactionCosts(a.price, loan, C);
          const ltvLoan = a.price * ltvFor(a.price, a.first, a.offplan, C);
          res.reg_if_financed_aed = Math.trunc(feesOf(a.price, ltvLoan, C).mortgage_registration_aed);
          res.ltv_loan_aed = rhu(ltvLoan);
        } else if (tool === "visa") res = goldenVisa(a.price, C, { first: a.first, offplan: a.offplan });
        else if (tool === "yield") {
          let rent, svc, src;
          if (a.rent !== null) { rent = a.rent; svc = 0; src = "stated"; }
          else { const e = cat.enrich(cat.byId[a.listing]); rent = e.rent_annual_est_aed; svc = e.service_annual_aed; src = "listing"; }
          res = rentalYield(a.price, rent, svc); res.rent_src = src;
        } else if (tool === "whatif") res = whatifTool(agent, session, a.overrides);
        else if (tool === "area") res = cat.areaStats(a.area) || { area: a.area, listings: 0 };
        else if (tool === "legal") res = retrieveLaw(agent.retriever, C, agent.lex.stopwords, a.query, a.language, a.hints);
        else if (tool === "handoff") res = { packet: null };
        else throw new Error("unknown tool " + tool);
        st.status = "ok";
      } catch (e) { st.status = "failed"; st.detail = e.name + ": " + e.message; res = { error: st.detail }; }
      results[st.id] = res;
      trace.push({ agent: "Tool", action: st.tool, detail: summarise(st, res), ms: Date.now() - t0 });
      if (st.status === "ok") st.detail = trace[trace.length - 1].detail;
    });
    return { results, trace };
  }
  function summarise(st, res) {
    const t = st.tool;
    if (st.status === "failed") return res.error;
    if (t === "search") return res.unknown_place ? "no coverage for " + res.unknown_place : res.total + " match(es)" + (res.relaxed.length ? ", relaxed: " + res.relaxed.map((r) => r.kind).join(",") : "");
    if (t === "afford") return "loan capacity AED " + A(res.max_loan_dbr_aed);
    if (t === "mortgage") return "loan AED " + A(res.loan_aed) + ", income_ok=" + (res.income_ok ? "True" : "False");
    if (t === "legal") return res.citations.length + " cited section(s)";
    if (t === "compare") return res.rows.length + " listings";
    if (t === "shortlist") return res.op + " -> " + res.size + " saved";
    return "ok";
  }
  function shortlistTool(session, cat, op, ids) {
    const added = [], removed = [];
    if (op === "add") { ids.forEach((i) => { if (session.shortlist.indexOf(i) < 0) { session.shortlist.push(i); added.push(i); } }); if (ids.length === 1) session.focus_id = ids[0]; }
    else if (op === "remove") ids.forEach((i) => { const k = session.shortlist.indexOf(i); if (k >= 0) { session.shortlist.splice(k, 1); removed.push(i); } });
    else if (op === "clear") { session.shortlist.splice(0).forEach((i) => removed.push(i)); }
    return { op, added, removed, ids, size: session.shortlist.length, items: session.shortlist.map((i) => cat.enrich(cat.byId[i])) };
  }
  function searchTool(agent, a, results) {
    const cat = agent.cat, C = agent.C;
    if (a.unknown_place) return { items: [], total: 0, relaxed: [], alternatives: [], unknown_place: a.unknown_place, areas: cat.areas, criteria: {} };
    let budget = a.budget, capped = null;
    if (a.cap_from_afford && results.afford && !results.afford.error) {
      const r = results.afford, ceiling = has(r, "max_price_aed") ? r.max_price_aed : r.price_full_ltv_aed;
      if (budget === null || ceiling < budget) { budget = ceiling; capped = { ceiling, with_cash: has(r, "max_price_aed") }; }
    }
    const res = searchProperties(cat, C, { budget, area: a.area, bedrooms: a.bedrooms, bedroomsOp: a.bedrooms_op, type: a.type, status: a.status });
    res.capped_by_affordability = capped; res.unknown_place = null;
    return res;
  }
  function whatifTool(agent, session, overrides) {
    const C = agent.C, base = session.last_calc, p = Object.assign({}, base.params), np = Object.assign({}, p, overrides);
    const run = (pp) => base.kind === "afford"
      ? affordability(pp.income, C, { debt: pp.debt, cash: pp.cash, rate: pp.rate, tenor: pp.tenor, first: pp.first, offplan: pp.offplan })
      : mortgageCheck(pp.price, pp.income, C, { debt: pp.debt, cash: pp.cash, rate: pp.rate, tenor: pp.tenor, first: pp.first, offplan: pp.offplan });
    const oldR = run(p), newR = run(np);
    const keys = base.kind === "afford" ? ["max_loan_dbr_aed", "max_price_aed", "price_full_ltv_aed", "cash_needed_full_ltv_aed"] : ["loan_aed", "instalment_aed", "dbr_used_pct", "upfront_cash_aed", "min_down_payment_aed"];
    const changes = [];
    keys.forEach((k) => { if (has(oldR, k) && has(newR, k) && oldR[k] !== newR[k]) changes.push({ key: k, old: oldR[k], new: newR[k], delta: newR[k] - oldR[k] }); });
    session.last_calc = { kind: base.kind, params: np };
    return { kind: base.kind, overrides, old: oldR, new: newR, changes };
  }

  // ============================================================ composer (composer.py)
  const CALC_GOALS = new Set(["afford", "mortgage", "fees", "visa", "yield", "legal", "whatif"]);
  const lbl = (agent, t, key) => (("lbl_" + key) in agent.lex.i18n.en ? t("lbl_" + key) : key);
  const W = {
    shortlist(c, r) {
      const { t, lines, blocks, agent } = c, op = r.op, T = (i) => agent.cat.byId[i].title;
      if (op === "add" && r.added.length) lines.push(t("shortlist_added", { titles: r.added.map(T).join(", "), size: r.size }));
      else if (op === "add") lines.push(t("shortlist_added", { titles: r.ids.map(T).join(", "), size: r.size }));
      else if (op === "remove") lines.push(t("shortlist_removed", { size: r.size }));
      else if (op === "clear") lines.push(t("shortlist_cleared"));
      else if (r.size === 0) lines.push(t("shortlist_empty"));
      else { lines.push(t("shortlist_show", { size: r.size })); r.items.forEach((it, i) => lines.push((i + 1) + ". " + it.title + ", " + aed(it.price_aed) + " (" + it.area + ", " + it.bedrooms + "BR)")); }
      blocks.push({ type: "shortlist", data: r });
    },
    afford(c, r) {
      const { t, lines, blocks } = c;
      lines.push(t("afford_head", { income: A(r.income_aed), debt_part: r.debt_aed ? t("afford_debt", { debt: A(r.debt_aed) }) : "", loan: A(r.max_loan_dbr_aed), dbr: num(r.dbr_limit_pct), rate: num(r.rate_pct, 2), tenor: num(r.tenor_years) }));
      lines.push(t("afford_full", { ltv: num(r.ltv_pct_at_full), kind: r.kind, price: A(r.price_full_ltv_aed), cash_needed: A(r.cash_needed_full_ltv_aed) }));
      if (has(r, "max_price_aed")) lines.push(t("afford_cash", { cash: A(r.cash_aed), price: A(r.max_price_aed), limit: t("limit_" + r.limited_by), upfront: A(r.upfront_at_max_aed) }));
      blocks.push({ type: "afford", data: r });
    },
    mortgage(c, r) {
      const { t, lines, blocks } = c;
      if (r.income_ok) lines.push(t("mortgage_ok", { price: A(r.price_aed), loan: A(r.loan_aed), ltv: num(r.ltv_pct), inst: A(r.instalment_aed), dbr: num(r.dbr_used_pct), dbrlim: num(r.dbr_limit_pct) }));
      else lines.push(t("mortgage_no", { price: A(r.price_aed), ltv: num(r.ltv_pct), loan: A(r.loan_aed), extra: A(r.extra_down_payment_aed) }));
      lines.push(t("mortgage_upfront", { down: A(r.min_down_payment_aed), upfront: A(r.upfront_cash_aed) }));
      if (has(r, "cash_aed")) lines.push(r.cash_ok ? t("cash_ok", { cash: A(r.cash_aed) }) : t("cash_gap", { gap: A(r.cash_gap_aed), cash: A(r.cash_aed) }));
      blocks.push({ type: "mortgage", data: r });
    },
    ltv_rules(c, r) {
      c.lines.push(c.t("ltv_rules", { under: A(r.first_under_aed), u: num(r.first_under_pct), o: num(r.first_over_pct), s: num(r.second_pct), p: num(r.offplan_pct), dbr: num(r.dbr_pct) }));
      c.blocks.push({ type: "ltv_rules", data: r });
    },
    search(c, r) {
      const { t, lines, blocks } = c;
      if (r.unknown_place) {
        lines.push(t("unknown_place", { areas: r.areas.join(", "), place: titleCase(r.unknown_place) }));
        blocks.push({ type: "notice", data: { unknown_place: r.unknown_place, areas: r.areas } }); return;
      }
      const cap = r.capped_by_affordability;
      if (cap) lines.push(t(cap.with_cash ? "cap_afford_cash" : "cap_afford", { ceiling: A(cap.ceiling) }));
      r.relaxed.forEach((rel) => {
        if (rel.kind === "beds") lines.push(t("relaxed_beds", { beds: rel.beds }));
        else if (rel.kind === "budget") lines.push(t("relaxed_budget", { pct: rel.pct, budget: A(rel.budget) }));
        else lines.push(t("relaxed_type"));
      });
      if (r.items.length) {
        lines.push(t("found", { total: r.total, shown: r.items.length }));
        r.items.forEach((it, i) => lines.push((i + 1) + ". " + it.title + ", " + aed(it.price_aed) + " (" + it.area + ", " + it.bedrooms + "BR, " + A(it.size_sqft) + " sqft)"));
      } else {
        lines.push(t("no_results"));
        if (r.alternatives.length) { lines.push(t("closest")); r.alternatives.forEach((it, i) => lines.push((i + 1) + ". " + it.title + ", " + aed(it.price_aed) + " (" + it.area + ", " + it.bedrooms + "BR)")); }
      }
      blocks.push({ type: "properties", data: { items: r.items, alternatives: r.alternatives, total: r.total, relaxed: r.relaxed, criteria: r.criteria } });
    },
    compare(c, r) {
      const b = r.best, nm = (i) => c.agent.cat.byId[i].title;
      c.lines.push(c.t("compare_head", { n: r.rows.length, price: nm(b.price), ppsf: nm(b.price_per_sqft), yield: nm(b.net_yield), cash: nm(b.min_cash) }));
      c.blocks.push({ type: "compare", data: r });
    },
    fees(c, r) {
      const { t, lines, blocks } = c;
      lines.push(t("fees_head", { price: A(r.price_aed), dld: A(r.dld_fee_aed), admin: A(r.admin_fee_aed), reg: A(r.mortgage_registration_aed), total: A(r.total_aed) }));
      if (!r.mortgage_registration_aed) lines.push(t("fees_reg_note", { reg: A(r.reg_if_financed_aed), loan: A(r.ltv_loan_aed) }));
      blocks.push({ type: "fees", data: r });
    },
    visa(c, r) {
      const { t, lines, blocks } = c;
      if (r.eligible) lines.push(t("visa_yes", { price: A(r.price_aed), threshold: A(r.threshold_aed), equity: A(r.paid_equity_aed) }));
      else if (!r.meets_value_threshold) lines.push(t("visa_value_no", { price: A(r.price_aed), threshold: A(r.threshold_aed), short: A(r.shortfall_aed) }));
      else lines.push(t("visa_equity_no", { price: A(r.price_aed), equity: A(r.paid_equity_aed) }));
      if (r.meets_value_threshold) {
        const verdict = r.eligible_if_financed ? t("visa_ok") : t("visa_notok", { short: A(r.financed_shortfall_aed) });
        lines.push(t("visa_financed", { equity: A(r.financed_equity_aed), verdict }));
        lines.push(t("visa_max_out", { out: A(r.max_outstanding_aed) }));
      }
      blocks.push({ type: "visa", data: r });
    },
    yield(c, r) {
      c.lines.push(c.t("yield_head", { gross: num(r.gross_yield_pct, 2), rent: A(r.rent_annual_aed), price: A(r.price_aed), net: num(r.net_yield_pct, 2) }));
      c.blocks.push({ type: "yield", data: r });
    },
    whatif(c, r) {
      const { t, lines, blocks, agent } = c, parts = [];
      const keyMap = { rate: "ov_rate", tenor: "ov_tenor", cash: "ov_cash", income: "ov_income", debt: "ov_debt", price: "ov_price" };
      Object.keys(r.overrides).forEach((k) => parts.push(t(keyMap[k], { v: ["cash", "income", "debt", "price"].indexOf(k) >= 0 ? A(r.overrides[k]) : num(r.overrides[k], 2) })));
      lines.push(t("whatif_head", { what: parts.join(", ") }));
      if (!r.changes.length) lines.push(t("whatif_same"));
      r.changes.forEach((ch) => lines.push(t("whatif_line", { label: lbl(agent, t, ch.key), old: A(ch.old), new: A(ch.new), delta: (ch.delta > 0 ? "+" : "-") + A(Math.abs(ch.delta)) })));
      blocks.push({ type: "whatif", data: r });
    },
    area(c, r) {
      if (!r.listings) { c.lines.push(c.t("area_none", { area: r.area })); return; }
      c.lines.push(c.t("area_head", { area: r.area, n: r.listings, ppsf: A(r.avg_price_per_sqft_aed), yield: num(r.avg_yield_pct, 2), lo: A(r.min_price_aed), hi: A(r.max_price_aed) }));
      c.blocks.push({ type: "area", data: r });
    },
    legal(c, r) {
      const cites = r.citations;
      if (!cites.length) { c.lines.push(c.t("law_none")); return; }
      c.lines.push(c.t("law_head") + " " + cites.map((x) => x.title + " (" + x.source + ")").join("; "));
      c.blocks.push({ type: "citations", data: cites.map((x) => ({ id: x.id, doc_id: x.doc_id, title: x.title, source: x.source, text: x.text, relevance: x.relevance, routed: x.routed })) });
    },
    handoff(c, r) {
      const pk = r.packet, p = pk.profile, parts = [];
      ["area", "budget", "bedrooms", "income", "cash"].forEach((k) => { if (p[k] != null) parts.push(k + " " + (typeof p[k] === "number" ? A(p[k]) : p[k])); });
      if (pk.shortlist.length) parts.push(pk.shortlist.map((s) => s.title + " (" + aed(s.price_aed) + ")").join("; "));
      else if (pk.focus) parts.push(pk.focus.title + " (" + aed(pk.focus.price_aed) + ")");
      c.lines.push(c.t("handoff_ready", { parts: parts.length ? parts.join(", ") : "-" }));
      if (pk.qualified) c.lines.push(c.t("handoff_sent", { contact: pk.contact.name || pk.contact.phone || pk.contact.email }));
      c.blocks.push({ type: "handoff", data: pk });
    },
  };
  function titleCase(s) { return s.replace(/\b[a-z]/g, (m) => m.toUpperCase()); }

  function compose(agent, nlu, session, plan, ex, lang) {
    const lex = agent.lex, t = (k, kw) => lex.t(lang, k, kw), R = ex.results, lines = [], blocks = [];
    const ran = plan.steps.filter((s) => s.status === "ok").map((s) => s.tool);
    plan.steps.forEach((s) => { if (s.status === "failed") lines.push(t("fallback")); });
    const ctx = { t, lines, blocks, agent };
    ran.forEach((tool) => { if (W[tool]) W[tool](ctx, R[tool]); });
    const notes = [], prof = session.profile, C = agent.C;
    const calcRan = ran.some((x) => ["afford", "mortgage", "fees", "visa", "yield"].indexOf(x) >= 0);
    (calcRan ? plan.assumptions : []).forEach((a) => {
      const k = a.key;
      if (k === "as_rate") notes.push(t(k, { rate: num(has(prof, "rate") ? prof.rate : C.default_rate_pct, 2), tenor: num(has(prof, "tenor") ? prof.tenor : C.default_tenor_years) }));
      else if (k === "as_price_listing") notes.push(t(k, { title: a.title, price: A(a.price) }));
      else if (k === "as_price_budget") notes.push(t(k, { price: A(a.price) }));
      else if (k === "as_down_pct") notes.push(t(k, { pct: num(a.pct), cash: A(a.cash) }));
      else notes.push(t(k));
    });
    if (notes.length) { blocks.push({ type: "assumptions", data: notes }); lines.push(notes.join(" ")); }
    const disclaimer = ran.some((x) => CALC_GOALS.has(x));
    const ask = plan.asks.length ? plan.asks[0] : null;
    if (ask) lines.push(t("ask_" + ask.slot));
    return { text: lines.filter(Boolean).join("\n"), blocks, disclaimer, ask, disclaimer_text: disclaimer ? t("disclaimer") : "" };
  }
  function suggest(agent, session, ran, R, lang, ask) {
    const t = (k, kw) => agent.lex.t(lang, k, kw), out = [];
    const add = (key, goal, kw) => { const s = t(key, kw); out.push({ label: s, text: s, goal }); };
    if (ask) {
      const ex = { income: "ex_income", price: "ex_price", rent: "ex_rent", search_filters: "ex_filters", compare_refs: "ex_compare", contact: "ex_contact" }[ask.slot];
      if (ex) out.push({ label: t(ex), text: t(ex), goal: null, slot: ask.slot });
      return out;
    }
    const last = ran.filter((r) => r !== "shortlist" && r !== "legal");
    if (ran.indexOf("search") >= 0 && R.search.items && R.search.items.length) {
      if (R.search.items.length >= 2) add("sg_compare", "compare");
      add("sg_save", "shortlist"); add("sg_fees_first", "fees"); add("sg_afford_first", "afford");
    } else if (ran.indexOf("search") >= 0) { add("sg_search", "search", { area: "Dubai Marina" }); add("sg_afford", "afford"); }
    else if (ran.indexOf("afford") >= 0 && !R.afford.error) {
      const r = R.afford; add("sg_search_budget", "search", { budget: A(has(r, "max_price_aed") ? r.max_price_aed : r.price_full_ltv_aed) }); add("sg_whatif_rate", "whatif");
    } else if (ran.indexOf("mortgage") >= 0) { add("sg_whatif_rate", "whatif"); add("sg_whatif_cash", "whatif"); if (ran.indexOf("visa") < 0) add("sg_visa", "visa"); }
    else if (ran.indexOf("fees") >= 0) { if (ran.indexOf("visa") < 0) add("sg_visa", "visa"); }
    else if (ran.indexOf("visa") >= 0) add("sg_fees", "fees", { price: A(R.visa.price_aed) });
    else if (ran.indexOf("whatif") >= 0) add("sg_whatif_rate", "whatif");
    else if (ran.indexOf("compare") >= 0) add("sg_save", "shortlist");
    else if (!last.length) { add("sg_search", "search", { area: "Dubai Marina" }); add("sg_afford", "afford"); add("sg_fees", "fees", { price: A(1800000) }); }
    if ((session.shortlist.length || session.focus_id) && ran.indexOf("handoff") < 0) add("sg_handoff", "handoff");
    if (session.shortlist.length && ran.indexOf("shortlist") < 0) add("sg_show_shortlist", "shortlist");
    const seen = new Set(), final = [];
    out.forEach((s) => { if (!seen.has(s.text)) { seen.add(s.text); final.push(s); } });
    return final.slice(0, 4);
  }

  // ============================================================ verifier (verifier.py)
  const NUMRE = /(^|[^A-Za-z0-9.,])(\d[\d,]*(?:\.\d+)?)(?![A-Za-z\d])/g;
  function numbersIn(text) {
    const out = []; NUMRE.lastIndex = 0; let m;
    while ((m = NUMRE.exec(text)) !== null) { const v = parseFloat(m[2].replace(/,+$/, "").replace(/,/g, "")); if (!isNaN(v)) out.push(v); }
    return out;
  }
  function flat(obj, out) {
    if (typeof obj === "boolean" || obj === null || obj === undefined) return;
    if (typeof obj === "number") out.push(Math.abs(obj));
    else if (Array.isArray(obj)) obj.forEach((v) => flat(v, out));
    else if (typeof obj === "object") Object.keys(obj).forEach((k) => { if (k !== "text" && k !== "title" && k !== "source") flat(obj[k], out); });
  }
  function allowedNumbers(agent, nlu, session, plan, ex) {
    let vals = [];
    flat(ex.results, vals); flat(plan.assumptions, vals); flat(session.profile, vals); flat(agent.C, vals);
    vals = vals.concat(vals.filter((v) => v > 0 && v < 1).map((v) => v * 100));
    vals = vals.concat(numbersIn(nlu.text));
    Object.keys(ex.results).forEach((k) => { const r = ex.results[k]; ((r && r.citations) || []).forEach((c) => { vals = vals.concat(numbersIn(c.text || ""), numbersIn(c.title || ""), numbersIn(c.source || "")); }); });
    session.shortlist.forEach((i) => vals.push(agent.cat.byId[i].price_aed));
    return vals;
  }
  function checkNumbers(text, allowed) {
    const bad = [];
    numbersIn(text).forEach((v) => {
      const isInt = Number.isInteger(v);
      if ((v <= 31 && isInt) || (v >= 1900 && v <= 2100 && isInt)) return;
      const tol = Math.max(0.51, Math.abs(v) * 0.005);
      if (!allowed.some((a) => Math.abs(v - a) <= tol)) bad.push(v);
    });
    return { id: "numbers_traceable", ok: !bad.length, detail: bad.length ? "untraceable: [" + bad.join(", ") + "]" : "every figure matches a tool output or your input" };
  }
  function verify(agent, nlu, session, plan, ex, composed, finalText, lang) {
    const R = ex.results, ran = plan.steps.filter((s) => s.status === "ok").map((s) => s.tool), checks = [];
    checks.push(checkNumbers(finalText, allowedNumbers(agent, nlu, session, plan, ex)));
    if (ran.indexOf("legal") >= 0) {
      const cites = R.legal.citations, ok = cites.length > 0 || finalText.indexOf(agent.lex.t(lang, "law_none")) >= 0;
      checks.push({ id: "citations_for_legal", ok, detail: cites.length ? cites.length + " cited section(s)" : "no matching section; said so instead of guessing" });
    }
    if (ran.indexOf("search") >= 0 && !R.search.unknown_place) {
      const s = R.search, eff = s.effective, crit = s.criteria, cap = s.capped_by_affordability, bad = [];
      let budget = eff.budget; if (cap && (budget === null || budget === undefined || cap.ceiling < budget)) budget = cap.ceiling;
      s.items.forEach((it) => {
        const l = agent.cat.byId[it.id];
        if (budget != null && l.price_aed > budget) bad.push(it.id + ":budget");
        if (crit.area && l.area !== crit.area) bad.push(it.id + ":area");
        if (crit.bedrooms != null && ((eff.bedrooms_op === "exact" && l.bedrooms !== crit.bedrooms) || (eff.bedrooms_op === "min" && l.bedrooms < crit.bedrooms))) bad.push(it.id + ":beds");
        if (eff.type && l.type !== eff.type) bad.push(it.id + ":type");
        if (eff.status && l.status !== eff.status) bad.push(it.id + ":status");
      });
      checks.push({ id: "constraints_respected", ok: !bad.length, detail: bad.length ? "violations: [" + bad.join(", ") + "]" : "all " + s.items.length + " result(s) satisfy the filters shown" });
    }
    const bad = [];
    if (ran.indexOf("mortgage") >= 0) {
      const r = R.mortgage;
      if (r.loan_aed > r.max_loan_ltv_aed + 1 || r.income_ok !== (r.max_loan_ltv_aed <= r.max_loan_dbr_aed)) bad.push("mortgage");
      if (pmt(r.loan_aed, r.rate_pct, r.tenor_years) > r.dbr_monthly_cap_aed + 1) bad.push("instalment_over_cap");
      if (has(r, "cash_aed") && r.cash_ok !== (r.cash_aed >= r.upfront_cash_aed)) bad.push("cash_verdict");
    }
    if (ran.indexOf("afford") >= 0 && !R.afford.error) {
      const r = R.afford;
      if (pmt(r.max_loan_dbr_aed, r.rate_pct, r.tenor_years) > r.dbr_monthly_cap_aed + 1) bad.push("afford_cap");
      if (has(r, "max_price_aed") && r.upfront_at_max_aed > r.cash_aed + 1) bad.push("afford_cash");
    }
    if (ran.indexOf("visa") >= 0) { const r = R.visa; if (r.eligible !== (r.paid_equity_aed >= r.threshold_aed)) bad.push("visa"); }
    if (ran.indexOf("fees") >= 0) { const r = R.fees; if (Math.abs(r.total_aed - (r.dld_fee_aed + r.admin_fee_aed + r.mortgage_registration_aed)) > 1) bad.push("fees_total"); }
    if (ran.some((x) => ["mortgage", "afford", "visa", "fees"].indexOf(x) >= 0))
      checks.push({ id: "verdicts_consistent", ok: !bad.length, detail: bad.length ? "inconsistent: [" + bad.join(", ") + "]" : "verdicts re-derived from the inputs match" });
    const calcStep = plan.steps.find((s) => (s.tool === "afford" || s.tool === "mortgage") && s.status === "ok");
    if (calcStep) { const ok = calcStep.args.income === (has(session.profile, "income") ? session.profile.income : null); checks.push({ id: "no_invented_inputs", ok, detail: ok ? "income came from you" : "income not supplied by user" }); }
    if (ran.some((x) => CALC_GOALS.has(x))) checks.push({ id: "disclaimer_present", ok: finalText.indexOf(agent.lex.t(lang, "disclaimer")) >= 0, detail: "indicative-only notice included" });
    return { checks, verified: checks.every((c) => c.ok) };
  }

  // ============================================================ memory + core (memory.py, core.py)
  const PROFILE_KEYS = ["budget", "area", "bedrooms", "bedrooms_op", "type", "status", "income", "debt", "cash", "price", "rate", "tenor", "rent_annual", "first_property", "nationality", "down_pct"];
  function newSession(id) {
    return { id: id || Math.random().toString(16).slice(2, 14), profile: {}, shortlist: [], last_results: [], focus_id: null, last_calc: null, pending: null, contact: {}, turn_count: 0, lead_ids: [], searched: false };
  }
  const SLOT_FILLED = {
    income: (e) => has(e, "income"),
    price: (e) => has(e, "price") || has(e, "budget") || !!e.refs_present,
    rent: (e) => has(e, "rent_annual"),
    search_filters: (e) => ["area", "budget", "bedrooms", "type", "status"].some((k) => has(e, k)) || !!e.unknown_place,
    compare_refs: (e) => !!e.refs_present, shortlist_ref: (e) => !!e.refs_present,
    whatif_base: (e) => has(e, "income") || has(e, "price"),
    contact: (e) => !!(e.contact_email || e.contact_phone || e.contact_name),
  };
  function sha(str) { let h = 5381; for (let i = 0; i < str.length; i++) h = ((h << 5) + h + str.charCodeAt(i)) | 0; return (h >>> 0).toString(16); }

  function create(opts) {
    const lex = makeLexicon(opts.lexicon);
    const agent = { lex, C: lex.constants, cat: makeCatalog(opts.listings), retriever: makeRetriever(opts.corpus, lex.constants), leadSink: opts.leadSink || null };

    function merge(session, nlu) {
      const ent = nlu.entities;
      if (ent.area && session.profile.area && ent.area !== session.profile.area) ["bedrooms", "bedrooms_op", "type", "status"].forEach((k) => { delete session.profile[k]; });
      PROFILE_KEYS.forEach((k) => { if (has(ent, k)) session.profile[k] = ent[k]; });
      if (has(ent, "bedrooms")) session.profile.bedrooms_op = ent.bedrooms_op || "exact";
      [["contact_name", "name"], ["contact_phone", "phone"], ["contact_email", "email"]].forEach(([k, n]) => { if (ent[k]) session.contact[n] = ent[k]; });
    }
    function reply(session, lang, text, goals, plan, blocks, sugg, ask, ver, trace, lead) {
      return { answer: text, language: lang, session_id: session.id, goals, plan: plan.steps.map((s) => ({ tool: s.tool, status: s.status, detail: s.detail })),
        assumptions: plan.assumptions, blocks, suggestions: sugg, ask: ask ? ask.slot : null, checks: ver.checks, verified: ver.verified, trace,
        profile: Object.assign({}, session.profile), shortlist: session.shortlist.slice(), focus_id: session.focus_id, lead };
    }
    function simple(session, lang, key, trace) {
      trace.push({ agent: "Respond", action: key, detail: "", ms: 0 });
      return reply(session, lang, lex.t(lang, key), [], { steps: [], assumptions: [], asks: [] }, [], suggest(agent, session, [], {}, lang, null), null, { checks: [], verified: true }, trace, null);
    }
    function handle(text, session, language) {
      session.turn_count += 1;
      const pending = session.pending;
      const nlu = parse(text, lex, language || "auto", pending ? pending.slot : null);
      const lang = nlu.language;
      const trace = [{ agent: "Understand", action: "parse", detail: "language=" + lang + ", goals=" + (nlu.goals.join(",") || "none"), ms: 0 }];
      if (nlu.goals.indexOf("reset") >= 0) {
        const id = session.id; Object.keys(session).forEach((k) => delete session[k]); Object.assign(session, newSession(id));
        return simple(session, lang, "reset_done", trace);
      }
      const ent = nlu.entities;
      let goals = nlu.goals.slice();
      if (goals.indexOf("afford") >= 0 && goals.indexOf("mortgage") < 0 && (has(ent, "price") || nlu.refs.length)) goals = goals.map((g) => (g === "afford" ? "mortgage" : g));
      let resumed = false;
      if (pending) {
        const filled = (SLOT_FILLED[pending.slot] || (() => false))(ent);
        const own = goals.filter((g) => g !== "greeting" && g !== "help");
        const compatible = own.every((g) => pending.goals.indexOf(g) >= 0 || ["afford", "mortgage", "search"].indexOf(g) >= 0);
        if (filled && compatible) { goals = uniq(pending.goals.concat(own)); resumed = true; }
        else if (!own.length && (pending.tries || 0) < 1) { goals = pending.goals.slice(); pending.tries = (pending.tries || 0) + 1; resumed = true; }
        session.pending = !(resumed && !filled) ? null : pending;
      }
      if (resumed) trace.push({ agent: "Memory", action: "resume", detail: "continuing " + goals.join(","), ms: 0 });
      let actionable = goals.filter((g) => g !== "greeting" && g !== "help");
      if (!actionable.length && (ent.contact_email || ent.contact_phone) && (session.shortlist.length || session.focus_id)) { goals = ["handoff"]; actionable = goals; }
      if (!actionable.length && has(ent, "rent_annual") && (has(ent, "price") || session.focus_id || has(session.profile, "price"))) { goals = ["yield"]; actionable = goals; }
      if (!actionable.length && ["income", "cash", "debt", "rate", "tenor", "down_pct"].some((k) => has(ent, k))) { goals = ["afford"]; actionable = goals; }
      if (!actionable.length) {
        const key = goals.indexOf("help") >= 0 ? "help" : (goals.indexOf("greeting") >= 0 ? "hello" : "fallback");
        merge(session, nlu); return simple(session, lang, key, trace);
      }
      merge(session, nlu);
      const refIds = resolveRefs(nlu.refs, session, agent.cat);
      const plan = makePlan(agent, nlu, session, uniq(goals), refIds);
      trace.push({ agent: "Planner", action: "plan", detail: plan.steps.map((s) => s.tool).join(" -> ") + (plan.asks.length ? "; asks: " + plan.asks[0].slot : ""), ms: 0 });
      const ex = execute(agent, nlu, session, plan);
      ex.trace.forEach((x) => trace.push(x));
      const R = ex.results;
      if (R.search && R.search.items && R.search.items.length) {
        session.last_results = R.search.items.map((i) => i.id);
        if (session.last_results.length === 1) session.focus_id = session.last_results[0];
        session.searched = true;
      }
      if (refIds.length === 1 && goals.indexOf("compare") < 0) session.focus_id = refIds[0];
      let lead = null;
      if (R.handoff) {
        const qualified = !!(session.contact.phone || session.contact.email);
        R.handoff = { packet: buildHandoff(session, agent.cat, qualified) };
        if (qualified) {
          const key = sha(JSON.stringify([session.contact, session.shortlist, session.focus_id]));
          if (session.lead_ids.indexOf(key) < 0) {
            session.lead_ids.push(key);
            lead = Object.assign({}, R.handoff.packet, { lead_id: key, session_id: session.id, ts: Math.floor(Date.now() / 1000) });
            if (agent.leadSink) { try { agent.leadSink(lead); } catch (e) { trace.push({ agent: "Tool", action: "lead_sink", detail: "failed: " + e.message, ms: 0 }); } }
          }
        } else plan.asks = [{ slot: "contact", goals: ["handoff"] }];
      }
      const composed = compose(agent, nlu, session, plan, ex, lang);
      let final = composed.text;
      if (composed.disclaimer) final = final + "\n" + composed.disclaimer_text;
      const ver = verify(agent, nlu, session, plan, ex, composed, final, lang);
      trace.push({ agent: "Verifier", action: "self_check", detail: ver.checks.filter((c) => c.ok).length + "/" + ver.checks.length + " checks passed", ms: 0 });
      if (!ver.verified) final = lex.t(lang, "verify_failed") + "\n" + final;
      const ask = composed.ask || (plan.asks.length ? plan.asks[0] : null);
      session.pending = ask ? { goals: ask.goals, slot: ask.slot, tries: 0 } : null;
      const sugg = suggest(agent, session, plan.steps.filter((s) => s.status === "ok").map((s) => s.tool), R, lang, ask);
      trace.push({ agent: "Respond", action: "compose", detail: composed.blocks.length + " block(s)", ms: 0 });
      return reply(session, lang, final, goals, plan, composed.blocks, sugg, ask, ver, trace, lead);
    }
    return { handle, newSession, parse: (t, l, s) => parse(t, lex, l, s), lexicon: lex, catalog: agent.cat, SLOT_FILLED };
  }
  return { create, version: "1.0" };
});
