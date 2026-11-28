// Runs tests/fixtures/agent_cases.json against docs/assets/agent.js and (optionally) diffs against a Python dump.
// usage: node tests/run_js_fixtures.js [python_dump.json]
const fs = require("fs"), path = require("path");
const root = path.join(__dirname, "..");
const U = require(path.join(root, "docs/assets/agent.js"));
const rd = (p) => JSON.parse(fs.readFileSync(path.join(root, p), "utf8"));
const agent = U.create({ corpus: rd("docs/corpus.json"), listings: rd("docs/listings.json"), lexicon: rd("docs/agent_lexicon.json") });
const cases = rd("tests/fixtures/agent_cases.json");
const dump = process.argv[2] ? JSON.parse(fs.readFileSync(process.argv[2], "utf8")) : null;
let fail = 0, n = 0;
const bad = (msg) => { fail++; console.log("FAIL", msg); };
cases.forEach((c, ci) => {
  const s = agent.newSession();
  c.turns.forEach((turn, ti) => {
    const r = agent.handle(turn.say, s), e = turn.expect, ctx = c.name + " | " + turn.say; n++;
    (e.goals || []).forEach((g) => { if (r.goals.indexOf(g) < 0) bad(ctx + " goal " + g + " got " + r.goals); });
    if (Array.isArray(e.goals) && !e.goals.length && r.goals.length) bad(ctx + " goals not empty");
    if ("ask" in e && r.ask !== e.ask) bad(ctx + " ask " + r.ask + " != " + e.ask);
    (e.blocks || []).forEach((b) => { if (!r.blocks.some((x) => x.type === b)) bad(ctx + " block " + b); });
    if (Array.isArray(e.blocks) && !e.blocks.length && r.blocks.length) bad(ctx + " blocks not empty");
    (e.answer_has || []).forEach((x) => { if (r.answer.indexOf(x) < 0) bad(ctx + " answer lacks '" + x + "'"); });
    (e.answer_lacks || []).forEach((x) => { if (r.answer.indexOf(x) >= 0) bad(ctx + " answer has '" + x + "'"); });
    if ("verified" in e && r.verified !== e.verified) bad(ctx + " verified " + r.verified);
    if (!r.verified) bad(ctx + " unverified " + JSON.stringify(r.checks.filter((x) => !x.ok)));
    if ("language" in e && r.language !== e.language) bad(ctx + " language");
    if ("shortlist_len" in e && r.shortlist.length !== e.shortlist_len) bad(ctx + " shortlist_len");
    if ("lead" in e && !!r.lead !== e.lead) bad(ctx + " lead");
    Object.keys(e.profile || {}).forEach((k) => { if (r.profile[k] !== e.profile[k]) bad(ctx + " profile " + k); });
    (e.profile_lacks || []).forEach((k) => { if (k in r.profile) bad(ctx + " profile has " + k); });
    if (e.profile && !Object.keys(e.profile).length && Object.keys(r.profile).length) bad(ctx + " profile not empty");
    if (dump) {
      const p = dump[ci][ti];
      if (JSON.stringify(p.goals) !== JSON.stringify(r.goals)) bad(ctx + " goals differ py=" + p.goals + " js=" + r.goals);
      if (p.ask !== r.ask) bad(ctx + " ask differs");
      if (JSON.stringify(p.blocks) !== JSON.stringify(r.blocks.map((b) => b.type))) bad(ctx + " blocks differ py=" + p.blocks + " js=" + r.blocks.map((b) => b.type));
      const strip = (a) => a.split("\n").filter((l) => l.indexOf("From the source documents") < 0 && l.indexOf("من المستندات المرجعية") < 0).join("\n");
      if (strip(p.answer) !== strip(r.answer)) bad(ctx + " answer differs\n  py: " + strip(p.answer).slice(0, 300) + "\n  js: " + strip(r.answer).slice(0, 300));
      if (JSON.stringify(p.profile) !== JSON.stringify(r.profile)) bad(ctx + " profile differs");
      if (JSON.stringify(p.suggestions) !== JSON.stringify(r.suggestions.map((x) => x.text))) bad(ctx + " suggestions differ");
    }
  });
});
console.log(fail ? fail + " FAILURES" : "OK: " + n + " turns" + (dump ? " (parity with Python)" : ""));
process.exit(fail ? 1 : 0);
