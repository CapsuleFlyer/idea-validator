// Component tests for the one-page UI: the real index.html runs in jsdom with the gateway faked.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { JSDOM } from "jsdom";

const html = readFileSync(new URL("../index.html", import.meta.url), "utf8").replace('<script src="/config.js"></script>', "");

const VERDICT = { verdict: "GO", stability: "STABLE", score: 80, confidence: 0.9, reason: "score 80 >= T_go 70",
  gates: { evidence: "pass", feasibility: "pass", risk: "pass", duplicate: "pass" }, missing: [], what_would_make_go: [],
  versions: { engine: "m11@v1" } };
const SCORES = ["demand_pain", "competition", "differentiation", "feasibility", "learning", "risk"].map((d, i) =>
  ({ dimension: d, score: 3.5, confidence: 0.8, evidence_ids: [`c${i}#c0`], reason: `${d} is shown by c${i}#c0` }));

function boot(routes) {
  const dom = new JSDOM(html, { runScripts: "dangerously", url: "http://localhost/", pretendToBeVisual: true });
  const w = dom.window, calls = [];
  w.alert = (m) => calls.push(["alert", m]);
  w.Element.prototype.scrollIntoView = () => {};
  w.fetch = async (url, opts = {}) => {
    const path = url.replace("/api", ""), method = opts.method || "GET";
    calls.push([method, path, opts.body ? JSON.parse(opts.body) : null]);
    const hit = routes[`${method} ${path.split("?")[0]}`];
    if (!hit) return { ok: false, statusText: "no route", json: async () => ({ message: `no route ${method} ${path}` }) };
    return { ok: true, json: async () => (typeof hit === "function" ? hit(path) : hit) };
  };
  class ES { constructor(u) { this.u = u; setTimeout(() => this.handlers.end?.(), 0); } handlers = {};
    addEventListener(n, f) { this.handlers[n] = f; } close() {} }
  w.EventSource = ES;
  return { w, doc: w.document, calls };
}
const tick = (ms = 30) => new Promise((r) => setTimeout(r, ms));

test("Discover shows ranked ideas, the dropped ones with their objections, and fills the form from 'Validate this'", async () => {
  const { w, doc, calls } = boot({
    "POST /discover": { run_id: "run_d" },
    "GET /runs/run_d": { status: "done", result: {
      ideas: [{ idea: { title: "FlashSlide", description: "Slides to flashcards for students." }, niche: "education", verdict: "GO",
                score: 80, stability: "STABLE", reason: "score 80 >= T_go 70" }],
      dropped: [{ idea: { title: "Doomed idea" }, round: 1, objections: [{ text: "Anki already exists <b>x</b>" }, { text: "second one" }] }],
      debate: { rounds: 2, engine: "llm" } } },
  });
  doc.getElementById("niche").value = "education";
  w.discover();
  await tick();
  assert.deepEqual(calls.find((c) => c[1] === "/discover")[2], { niche: "education" });
  assert.match(doc.getElementById("ideas").textContent, /FlashSlide.*GO.*80/s);
  const dropped = doc.getElementById("dropped");
  assert.match(dropped.textContent, /Doomed idea.*round 1.*Anki already exists/s);
  assert.ok(dropped.textContent.includes("<b>x</b>"), "objection text is shown as literal text");
  assert.equal(dropped.querySelectorAll("b").length, 1, "only the idea title is bold: the injected <b> was not turned into markup");
  assert.match(doc.getElementById("out").textContent, /2 debate round\(s\) · ideator: a language model/);
  doc.querySelector("[data-use]").click();
  assert.equal(doc.getElementById("title").value, "FlashSlide");
});

test("Discover with no survivors says so", async () => {
  const { w, doc } = boot({ "POST /discover": { run_id: "r" }, "GET /runs/r": { status: "done", result: { ideas: [], dropped: [], debate: { rounds: 3 } } } });
  w.discover(); await tick();
  assert.match(doc.getElementById("out").textContent, /No idea survived the debate/);
});

test("Challenge button posts the score's claim with its evidence ids and shows the critic's outcome", async () => {
  const { w, doc, calls } = boot({
    "POST /validate": { run_id: "run_v" },
    "GET /runs/run_v": { status: "done", result: { run_id: "run_v", verdict: VERDICT, scores: SCORES } },
    "POST /ideas/run_v/challenge": { outcome: "defended", check: { reason: "cited evidence supports it (overlap 80%)" } },
  });
  w.validate(); await tick();
  const buttons = doc.querySelectorAll("[data-challenge]");
  assert.equal(buttons.length, 6);
  buttons[1].click(); await tick();
  const sent = calls.find((c) => c[1] === "/ideas/run_v/challenge")[2];
  assert.deepEqual(sent, { claim: { text: "competition is shown by c1#c0", evidence_ids: ["c1#c0"] } });
  assert.match(doc.getElementById("challenges").textContent, /Competition: critic defended: cited evidence supports it/);
});

test("History lists ideas and Compare shows all six dimensions side by side", async () => {
  const dims = ["demand_pain", "competition", "differentiation", "feasibility", "risk", "learning"];
  const { w, doc, calls } = boot({
    "GET /ideas": { runs: [], ideas: [{ id: "i1", title: "SlideCards", latest_version: 2 }, { id: "i2", title: "GlazeBook", latest_version: 1 }] },
    "GET /compare": { a: { title: "SlideCards", version: 2, verdict: "GO" }, b: { title: "GlazeBook", version: 1, verdict: "INSUFFICIENT_EVIDENCE" },
      dimensions: dims.map((d, i) => ({ dimension: d, a: 3.5, b: i ? null : 1, difference: i ? null : -2.5 })) },
  });
  w.history_(); await tick();
  assert.equal(doc.querySelectorAll("#histTable tr").length, 3);
  doc.getElementById("cmpA").value = "i1"; doc.getElementById("cmpB").value = "i2";
  doc.getElementById("cmpBtn").click(); await tick();
  assert.ok(calls.some((c) => c[1] === "/compare?a=i1&b=i2"));
  assert.equal(doc.querySelectorAll("#cmp tr").length, 7);
  assert.match(doc.getElementById("cmp").textContent, /GlazeBook v1 \(INSUFFICIENT_EVIDENCE\)/);
});

test("History with nothing saved says so, and an API error is shown not swallowed", async () => {
  const a = boot({ "GET /ideas": { runs: [], ideas: [] } });
  a.w.history_(); await tick();
  assert.match(a.doc.getElementById("hist").textContent, /No ideas yet/);
  const b = boot({});
  b.w.history_(); await tick();
  const msg = b.doc.getElementById("msg");
  assert.match(msg.textContent, /no route/);
  assert.equal(msg.className, "err");
});

test("A 401 tells the user to log in instead of showing a raw error", async () => {
  const { w, doc } = boot({});
  w.fetch = async () => ({ ok: false, status: 401, statusText: "Unauthorized", json: async () => ({ message: "bad token" }) });
  w.validate(); await tick();
  assert.equal(doc.getElementById("msg").textContent, "Please log in first.");
});

const EVIDENCE = [
  { evidence_id: "c0#c0", card_id: "c0", name: "Anki", quote: "Anki makes flashcards by hand", source: "hackernews", url: "https://news.ycombinator.com/item?id=1", published_at: "2026-01-02" },
  { evidence_id: "c1#c0", card_id: "c1", name: "Evil", quote: "x", source: "github", url: "javascript:alert(1)" },
];

test("Verdict card shows gates, gauge, weights, and evidence as links, and never links a javascript: URL", async () => {
  const v = { ...VERDICT, verdict: "PIVOT", stability: "BORDERLINE", weakest_dimension: "competition",
    gates: { evidence: "pass", feasibility: "fail", risk: "pass", duplicate: "pass" }, gate_reasons: ["needs about 47 h but only 2 h available"],
    thresholds: { T_go: 70, T_no: 50, floor: 1.5 }, weights: { demand_pain: 15, competition: 15 },
    sensitivity: { runs: 14, flipped: 3, flips: ["feasibility weight -20%"] } };
  const scores = SCORES.map((s, i) => ({ ...s, evidence_ids: i === 0 ? ["c0#c0", "c1#c0"] : [] }));
  const { w, doc } = boot({ "POST /validate": { run_id: "run_e" }, "GET /runs/run_e": { status: "done", result: { run_id: "run_e", verdict: v, scores, evidence: EVIDENCE } } });
  w.validate(); await tick();
  const out = doc.getElementById("out");
  assert.match(out.textContent, /PIVOT/); assert.match(out.textContent, /BORDERLINE/);
  assert.match(out.textContent, /feasibility weight -20%/);
  assert.match(out.textContent, /needs about 47 h/);
  assert.equal(out.querySelectorAll(".pill.fail").length, 1);
  assert.equal(out.querySelectorAll(".gauge b").length, 2, "T_no and T_go markers");
  assert.equal(out.querySelector("tr.weak td").textContent, "Competition");
  const hrefs = [...out.querySelectorAll("a")].map((a) => a.getAttribute("href"));
  assert.ok(hrefs.includes("https://news.ycombinator.com/item?id=1"));
  assert.ok(!hrefs.some((h) => /^javascript:/i.test(h)), "unsafe URL must not become a link");
  assert.match(out.querySelector("details").textContent, /Anki makes flashcards by hand/);
});

test("INSUFFICIENT_EVIDENCE says what is missing and shows abstained scores without guessing", async () => {
  const v = { ...VERDICT, verdict: "INSUFFICIENT_EVIDENCE", score: 0, missing: ["found 0 sources on 0 platforms, need at least 3 on 2"],
    gates: { evidence: "fail", feasibility: "pass", risk: "pass", duplicate: "pass" } };
  const scores = SCORES.map((s) => ({ ...s, score: 0, evidence_ids: [], abstained: true }));
  const { w, doc } = boot({ "POST /validate": { run_id: "r" }, "GET /runs/r": { status: "done", result: { run_id: "r", verdict: v, scores, evidence: [] } } });
  w.validate(); await tick();
  const out = doc.getElementById("out");
  assert.match(out.textContent, /INSUFFICIENT EVIDENCE/);
  assert.match(out.textContent, /What is missing:.*need at least 3 on 2/);
  assert.equal(out.querySelectorAll("tr.abstained").length, 6);
});

test("Discover says plainly when the ideator was rule-based, and why a fallback happened", async () => {
  for (const [engine, expected] of [["rules", /no model is configured/], ["rules (fallback: hosted call failed: HTTP 429)", /model call failed \(hosted call failed: HTTP 429\)/]]) {
    const { w, doc } = boot({ "POST /discover": { run_id: "r" }, "GET /runs/r": { status: "done", result: { ideas: [], dropped: [], debate: { rounds: 1, engine } } } });
    w.discover(); await tick();
    assert.match(doc.getElementById("out").textContent, expected);
  }
});

test("Buttons are disabled while a run is going and enabled again after", async () => {
  const { w, doc } = boot({ "POST /discover": { run_id: "r" }, "GET /runs/r": { status: "done", result: { ideas: [], dropped: [], debate: {} } } });
  let during;
  const orig = w.EventSource; w.EventSource = class extends orig { constructor(u) { super(u); during = doc.getElementById("discoverBtn").disabled; } };
  w.discover(); await tick();
  assert.equal(during, true);
  assert.equal(doc.getElementById("discoverBtn").disabled, false);
});
