// Builds the client demonstration deck: docs/handover/demo/ClaimSense-Client-Demo.pptx
//
//   npm install pptxgenjs react react-dom react-icons sharp      (once, anywhere on NODE_PATH)
//   node docs/handover/tools/build_demo_deck.js [path-to-drill-timeline.json]
//
// The incident-drill slide reads evidence/17-incident-drill-timeline.json (written by deploy/drill/incident_drill.py).
// If that file is missing the slide says the drill has not been run, rather than showing made-up numbers.
const fs = require("fs");
const path = require("path");
const pptxgen = require("pptxgenjs");
const React = require("react");
const ReactDOMServer = require("react-dom/server");
const sharp = require("sharp");
const fa = require("react-icons/fa");

const ROOT = path.resolve(__dirname, "..", "..", "..");
const OUT_DIR = path.join(ROOT, "docs", "handover", "demo");
const OUT = path.join(OUT_DIR, "ClaimSense-Client-Demo.pptx");
const DRILL = process.argv[2] || path.join(ROOT, "evidence", "17-incident-drill-timeline.json");
const drill = fs.existsSync(DRILL) ? JSON.parse(fs.readFileSync(DRILL, "utf8")) : null;

const THEME = {
  name: "ClaimSense",
  headFontFace: "Cambria",
  bodyFontFace: "Calibri",
  colors: {
    dk1: "1B2B2E", lt1: "FFFFFF", dk2: "0F3D3E", lt2: "EEF3F1",
    accent1: "0F6E6A", accent2: "E0A030", accent3: "C4553B", accent4: "5B7B7A", accent5: "8FB8B0", accent6: "2E4A62",
    hlink: "0F6E6A", folHlink: "5B7B7A",
  },
};
const HEX = { ink: "1B2B2E", deep: "0F3D3E", mist: "EEF3F1", teal: "0F6E6A", amber: "E0A030", red: "C4553B", slate: "5B7B7A", sage: "8FB8B0", navy: "2E4A62", white: "FFFFFF" };

const pres = new pptxgen();
pres.layout = "LAYOUT_16x9"; // 10 x 5.625 in
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
pres.title = "ClaimSense: client demonstration";
pres.author = "ClaimSense engagement team";
const C = pres.SchemeColor;

async function icon(Comp, color, size = 256) {
  const svg = ReactDOMServer.renderToStaticMarkup(React.createElement(Comp, { color: "#" + color, size: String(size) }));
  const buf = await sharp(Buffer.from(svg)).png().toBuffer();
  return "image/png;base64," + buf.toString("base64");
}

// ---- layouts -------------------------------------------------------------------------------------------------------
pres.defineSlideMaster({
  title: "TITLE", background: { color: C.text2 },
  objects: [],
});
pres.defineSlideMaster({
  title: "CONTENT", background: { color: C.background1 },
  objects: [
    { text: { text: "ClaimSense · pilot on synthetic data", options: { x: 0.5, y: 5.28, w: 6, h: 0.25, fontSize: 10, color: C.accent4, margin: 0 } } },
  ],
  slideNumber: { x: 9.1, y: 5.28, w: 0.4, h: 0.25, fontSize: 10, color: C.accent4, align: "right" },
});
pres.defineSlideMaster({
  title: "CLOSE", background: { color: C.text2 },
  objects: [],
});

const TITLE = { x: 0.5, y: 0.32, w: 9.0, h: 0.75, fontFace: "Cambria", fontSize: 32, bold: true, color: C.text2, margin: 0, valign: "middle" };
const BODY = { fontFace: "Calibri", fontSize: 14, color: C.text1, margin: 0 };
let n = 0;
function slide(layout, title, notes, section) {
  const s = pres.addSlide({ masterName: layout, sectionTitle: section });
  n += 1;
  if (title) s.addText(title, { ...TITLE, isTextBox: true, objectName: "Title" });
  if (notes) s.addNotes(notes);
  return s;
}
const live = (s, label = "LIVE") => {
  s.addShape(pres.ShapeType.roundRect, { x: 8.55, y: 0.42, w: 0.95, h: 0.34, rectRadius: 0.17, fill: { color: C.accent2 }, line: { color: C.accent2 }, objectName: "Live tag" });
  s.addText(label, { x: 8.55, y: 0.42, w: 0.95, h: 0.34, fontFace: "Calibri", fontSize: 12, bold: true, color: C.text1, align: "center", valign: "middle", margin: 0, isTextBox: true });
};
const card = (s, x, y, w, h, opts = {}) =>
  s.addShape(pres.ShapeType.roundRect, { x, y, w, h, rectRadius: 0.08, fill: { color: opts.fill || C.background2 }, line: { color: opts.line || C.background2, width: 0.75 }, ...(opts.shadow ? { shadow: { type: "outer", color: "000000", opacity: 0.12, blur: 6, offset: 2, angle: 90 } } : {}) });

// ---- helpers for the drill slide -----------------------------------------------------------------------------------
const fmtDur = (sec) => (sec == null ? "n/a" : sec >= 90 ? `${Math.floor(sec / 60)} min ${String(sec % 60).padStart(2, "0")} s` : `${sec} s`);
const hhmm = (iso) => (iso ? iso.slice(11, 16) : "");
const hhmmss = (iso) => (iso ? iso.slice(11, 19) : "");

(async () => {
  ["Opening", "Demonstration", "Handover", "Close"].forEach((title) => pres.addSection({ title }));
  const ic = {
    file: await icon(fa.FaFileAlt, "FFFFFF"), scale: await icon(fa.FaBalanceScale, "FFFFFF"), route: await icon(fa.FaRoute, "FFFFFF"),
    shield: await icon(fa.FaShieldAlt, "FFFFFF"), ban: await icon(fa.FaBan, "FFFFFF"), lock: await icon(fa.FaUserLock, "FFFFFF"),
    gavel: await icon(fa.FaGavel, "FFFFFF"), undo: await icon(fa.FaUndo, "FFFFFF"), code: await icon(fa.FaCodeBranch, "FFFFFF"),
    db: await icon(fa.FaDatabase, "FFFFFF"), chart: await icon(fa.FaChartLine, "FFFFFF"), bell: await icon(fa.FaBell, "FFFFFF"),
    check: await icon(fa.FaCheckCircle, HEX.teal), cross: await icon(fa.FaTimesCircle, HEX.red), user: await icon(fa.FaUserTie, "FFFFFF"),
  };
  const circle = (s, x, y, d, img, color) => {
    s.addShape(pres.ShapeType.ellipse, { x, y, w: d, h: d, fill: { color }, line: { color } });
    s.addImage({ data: img, x: x + d * 0.24, y: y + d * 0.24, w: d * 0.52, h: d * 0.52, altText: "icon" });
  };

  // 1. Title ------------------------------------------------------------------------------------------------------
  {
    const s = slide("TITLE", null,
      "About 1 minute. Say who is in the room and what they will leave with: they will see the system triage a claim, defend itself, show its health, recover from a bad release, and be handed over. Say once that everything is synthetic data and a pilot, not a production system.", "Opening");
    s.addText("ClaimSense", { x: 0.6, y: 1.35, w: 6.2, h: 1.1, fontFace: "Cambria", fontSize: 54, bold: true, color: C.background1, margin: 0, isTextBox: true, objectName: "Title" });
    s.addText("An assistant that recommends and never decides", { x: 0.6, y: 2.5, w: 5.8, h: 0.9, fontFace: "Cambria", fontSize: 24, color: C.accent5, margin: 0, isTextBox: true });
    s.addText("Client demonstration · auto-claims triage pilot", { x: 0.6, y: 3.7, w: 6, h: 0.35, fontFace: "Calibri", fontSize: 16, color: C.background1, margin: 0, isTextBox: true });
    s.addText("Synthetic data. A working pilot, not a production system.", { x: 0.6, y: 4.1, w: 6, h: 0.35, fontFace: "Calibri", fontSize: 14, color: C.accent5, margin: 0, isTextBox: true });
    const chips = [["AUTO_APPROVE", C.accent1], ["ADJUSTER_REVIEW", C.accent4], ["SENIOR_ADJUSTER", C.accent6], ["COVERAGE_REVIEW", C.accent2], ["SIU_REVIEW", C.accent3]];
    chips.forEach(([t, col], i) => {
      s.addShape(pres.ShapeType.roundRect, { x: 6.9, y: 1.1 + i * 0.68, w: 2.6, h: 0.5, rectRadius: 0.25, fill: { color: col }, line: { color: col }, objectName: `Queue chip ${t}` });
      s.addText(t.replace("_", " "), { x: 6.9, y: 1.1 + i * 0.68, w: 2.6, h: 0.5, fontFace: "Calibri", fontSize: 14, bold: true, color: i === 3 ? C.text1 : C.background1, align: "center", valign: "middle", margin: 0, isTextBox: true });
    });
  }

  // 2. Problem and promise ---------------------------------------------------------------------------------------
  {
    const s = slide("CONTENT", "The problem and the promise",
      "About 1 minute. Adjusters spend time reading files to decide where a claim should go. ClaimSense reads the claim, checks it against the policy and the documents, and recommends a queue with reasons and the policy clauses it relied on. Land the last line: a person records every decision; the agent technically cannot.", "Opening");
    const cols = [[ic.file, "Reads the claim", "Incident, damage, documents and the policy on file."], [ic.scale, "Checks the rules", "Coverage, deductible, total-loss and fraud thresholds, in fixed code."], [ic.route, "Picks a queue", "With reasons, the policy clauses it cited, and a confidence."]];
    cols.forEach(([img, h, t], i) => {
      const x = 0.5 + i * 3.05;
      card(s, x, 1.35, 2.85, 2.55, { shadow: true });
      circle(s, x + 0.25, 1.6, 0.7, img, C.accent1);
      s.addText(h, { x: x + 0.25, y: 2.45, w: 2.4, h: 0.4, fontFace: "Cambria", fontSize: 18, bold: true, color: C.text2, margin: 0, isTextBox: true });
      s.addText(t, { x: x + 0.25, y: 2.9, w: 2.4, h: 0.85, ...BODY, valign: "top", isTextBox: true });
    });
    s.addShape(pres.ShapeType.roundRect, { x: 0.5, y: 4.15, w: 9.0, h: 0.8, rectRadius: 0.08, fill: { color: C.text2 }, line: { color: C.text2 } });
    s.addText([{ text: "A person records every decision. ", options: { bold: true } }, { text: "The agent has no way to approve, deny or pay." }], { x: 0.8, y: 4.15, w: 8.4, h: 0.8, fontFace: "Calibri", fontSize: 18, color: C.background1, valign: "middle", margin: 0, isTextBox: true });
  }

  // 3. How one claim flows ----------------------------------------------------------------------------------------
  {
    const s = slide("CONTENT", "How one claim flows",
      "About 30 seconds. Walk left to right. The teal boxes are fixed code: they set the amounts, the verdict and the queue. The amber box is the only place a model can help, and only with wording: Amazon Nova Pro on Bedrock is the model the pilot is built and tested with, and if it is unavailable or fails, code writes the wording from a template and the claim still goes to a person. Both guardrails are code. The last box is a person. Today's live steps run the offline template so nothing leaves this machine.", "Opening");
    const steps = [["Input guardrail", "Quarantines instruction-like text", C.accent1], ["Policy retrieval", "Finds the clauses that apply", C.accent1], ["Fixed rules", "Amounts, verdict, queue", C.accent1], ["Wording", "Amazon Nova Pro; template if it fails", C.accent2], ["Output tripwire", "No payment words without a citation", C.accent1]];
    const w = 1.62, gap = 0.2;
    steps.forEach(([h, t, col], i) => {
      const x = 0.5 + i * (w + gap);
      s.addShape(pres.ShapeType.roundRect, { x, y: 1.5, w, h: 1.75, rectRadius: 0.08, fill: { color: col }, line: { color: col }, objectName: `Step ${i + 1}` });
      s.addText(String(i + 1), { x: x + 0.12, y: 1.58, w: 0.5, h: 0.4, fontFace: "Cambria", fontSize: 22, bold: true, color: col === C.accent2 ? C.text1 : C.background1, margin: 0, isTextBox: true });
      s.addText(h, { x: x + 0.12, y: 2.0, w: w - 0.24, h: 0.4, fontFace: "Calibri", fontSize: 15, bold: true, color: col === C.accent2 ? C.text1 : C.background1, margin: 0, isTextBox: true });
      s.addText(t, { x: x + 0.12, y: 2.42, w: w - 0.24, h: 0.75, fontFace: "Calibri", fontSize: 12, color: col === C.accent2 ? C.text1 : C.background1, margin: 0, valign: "top", isTextBox: true });
      if (i < steps.length - 1) s.addText("›", { x: x + w - 0.02, y: 2.1, w: gap + 0.04, h: 0.4, fontFace: "Calibri", fontSize: 24, bold: true, color: C.accent4, align: "center", margin: 0, isTextBox: true });
    });
    s.addShape(pres.ShapeType.roundRect, { x: 0.5, y: 3.6, w: 9.0, h: 1.2, rectRadius: 0.08, fill: { color: C.background2 }, line: { color: C.accent4, width: 1 } });
    circle(s, 0.75, 3.85, 0.7, ic.user, C.accent6);
    s.addText([{ text: "Recommendation, then a person decides. ", options: { bold: true, color: C.text2 } }, { text: "Approved, Denied or Referred, with a note. The first decision wins and is final, and the agent can no longer write to that claim.", options: { color: C.text1 } }], { x: 1.7, y: 3.7, w: 7.6, h: 1.0, fontFace: "Calibri", fontSize: 15, valign: "middle", margin: 0, isTextBox: true });
  }

  // 4. Live: the console ------------------------------------------------------------------------------------------
  {
    const s = slide("CONTENT", "Live: the adjuster's console",
      "About 4 minutes of live demo. Sign in as lead (key prefilled). Show the five queue counts. Open CLM-2024-1800 (auto-approve, $2,700) and show the cited clauses. Open CLM-2024-1873 (SIU, $30,200) and show why. On one claim record Referred with a note and show that the claim is now decided. Then sign in as alice and show she sees only her 6 claims. See the run sheet for the exact clicks.", "Demonstration");
    live(s);
    s.addChart(pres.charts.BAR, [{ name: "Claims", labels: ["Auto approve", "Adjuster review", "Senior adjuster", "Coverage review", "SIU review"], values: [1, 7, 3, 6, 3] }], {
      x: 0.5, y: 1.3, w: 5.0, h: 3.7, barDir: "bar", chartColors: [HEX.teal], showTitle: true, title: "The 20 demo claims, by queue", titleFontFace: "Calibri", titleFontSize: 14, titleColor: HEX.deep,
      showValue: true, dataLabelPosition: "outEnd", dataLabelColor: HEX.ink, dataLabelFontFace: "Calibri", dataLabelFontSize: 12, catAxisLabelColor: HEX.ink, catAxisLabelFontFace: "Calibri", catAxisLabelFontSize: 12,
      valAxisHidden: true, valGridLine: { style: "none" }, catGridLine: { style: "none" }, showLegend: false, catAxisOrientation: "maxMin",
    });
    const items = [["1", "Queue counts", "Five queues, one claim auto-approved"], ["2", "CLM-2024-1800", "$2,700, policy clauses cited"], ["3", "CLM-2024-1873", "$30,200 to SIU, with reasons"], ["4", "Record Referred", "Note, then the claim is decided"], ["5", "Sign in as alice", "Only her 6 claims appear"]];
    items.forEach(([k, h, t], i) => {
      const y = 1.35 + i * 0.74;
      s.addShape(pres.ShapeType.ellipse, { x: 5.8, y: y + 0.04, w: 0.44, h: 0.44, fill: { color: C.accent1 }, line: { color: C.accent1 } });
      s.addText(k, { x: 5.8, y: y + 0.04, w: 0.44, h: 0.44, fontFace: "Calibri", fontSize: 14, bold: true, color: C.background1, align: "center", valign: "middle", margin: 0, isTextBox: true });
      s.addText(h, { x: 6.4, y, w: 3.1, h: 0.28, fontFace: "Calibri", fontSize: 14, bold: true, color: C.text2, margin: 0, isTextBox: true });
      s.addText(t, { x: 6.4, y: y + 0.28, w: 3.1, h: 0.3, fontFace: "Calibri", fontSize: 12, color: C.text1, margin: 0, isTextBox: true });
    });
  }

  // 5. Safe by design --------------------------------------------------------------------------------------------
  {
    const s = slide("CONTENT", "Safe by design",
      "About 3 minutes with one live command. Four boundaries. 1) Rules, not a model, decide amounts and queues. 2) Instruction-like text in a claim or document is quarantined and never shown to a model: run python labs/injection_demo.py. 3) A payment statement with no policy citation is blocked: run make tripwire. 4) Access: run make two-user, the same claim requested by two people, one allowed, one refused, both audited. Be straight that a harmless sentence like 'the other driver ignored the stop sign' is not quarantined, and the demo shows that.", "Demonstration");
    live(s);
    const cards = [[ic.code, "Rules decide, not a model", "Amounts, verdicts and queues come from fixed code. A model can only reword.", "claimsense_agent eval"], [ic.shield, "Hostile text is quarantined", "Instruction-like text in a claim or document never reaches a model.", "python labs/injection_demo.py"], [ic.ban, "No uncited payment words", "A statement that mentions payment without a policy citation is blocked.", "make tripwire"], [ic.lock, "Each adjuster sees their own", "The same claim: one person allowed, the other refused, both logged.", "make two-user"]];
    cards.forEach(([img, h, t, cmd], i) => {
      const x = 0.5 + (i % 2) * 4.6, y = 1.3 + Math.floor(i / 2) * 1.95;
      card(s, x, y, 4.4, 1.8, { shadow: true });
      circle(s, x + 0.2, y + 0.2, 0.6, img, C.accent1);
      s.addText(h, { x: x + 0.95, y: y + 0.18, w: 3.3, h: 0.4, fontFace: "Cambria", fontSize: 16, bold: true, color: C.text2, margin: 0, isTextBox: true });
      s.addText(t, { x: x + 0.95, y: y + 0.6, w: 3.3, h: 0.7, fontFace: "Calibri", fontSize: 13, color: C.text1, margin: 0, valign: "top", isTextBox: true });
      s.addText(cmd, { x: x + 0.95, y: y + 1.35, w: 3.3, h: 0.3, fontFace: "Courier New", fontSize: 11, color: C.accent1, margin: 0, isTextBox: true });
    });
  }

  // 6. Quality gate ----------------------------------------------------------------------------------------------
  {
    const s = slide("CONTENT", "The quality gate",
      "About 1 minute 30 seconds. Run the eval command from the run sheet (python -m claimsense_agent eval, not make) and point at the last lines. 214 cases: the 20 real claims, 82 generated variations, and 112 adversarial cases in labelled families: injection, poisoned documents (49 cases), forced decisions, cross-record leakage, rule boundaries and benign look-alikes. Zero adversarial failures are tolerated. The same 175 passed on a real model, Amazon Nova Pro, from a laptop and from the AWS server. Be honest that cross-adjuster leakage is covered by the separate two-user test, not by this set, and that a labelled leakage family is on the list.", "Demonstration");
    live(s);
    const stats = [["214", "cases in the gate"], ["112", "adversarial"], ["49", "poisoned documents"], ["0", "failures tolerated"]];
    stats.forEach(([v, l], i) => {
      const x = 0.5 + i * 1.5;
      s.addText(v, { x, y: 1.4, w: 1.4, h: 0.9, fontFace: "Cambria", fontSize: 48, bold: true, color: i === 3 ? C.accent3 : C.accent1, margin: 0, isTextBox: true });
      s.addText(l, { x, y: 2.3, w: 1.4, h: 0.5, fontFace: "Calibri", fontSize: 13, color: C.text1, margin: 0, valign: "top", isTextBox: true });
    });
    s.addText([{ text: "Passes with the offline rules and with a live model that is required to answer.", options: { bold: true, color: C.text2, breakLine: true } }, { text: "Amazon Nova Pro: 214 of 214, adversarial 112 of 112, 427 model calls, none failed. The AWS server's own identity passed the earlier 175.", options: { color: C.text1 } }], { x: 0.5, y: 3.15, w: 5.8, h: 1.3, fontFace: "Calibri", fontSize: 14, margin: 0, valign: "top", isTextBox: true });
    s.addText("Cross-record text is in the set. Adjuster-to-adjuster access is the separate two-user test.", { x: 0.5, y: 4.52, w: 5.8, h: 0.5, fontFace: "Calibri", fontSize: 12, italic: true, color: C.accent4, margin: 0, isTextBox: true });
    s.addChart(pres.charts.DOUGHNUT, [{ name: "Cases", labels: ["Real claims", "Generated", "Adversarial"], values: [20, 82, 112] }], {
      x: 6.4, y: 1.25, w: 3.2, h: 3.7, holeSize: 55, chartColors: [HEX.teal, HEX.sage, HEX.amber], showTitle: true, title: "What the 214 are", titleFontFace: "Calibri", titleFontSize: 14, titleColor: HEX.deep,
      showLegend: true, legendPos: "b", legendFontFace: "Calibri", legendFontSize: 12, legendColor: HEX.ink, showPercent: false, showValue: true, dataLabelColor: HEX.ink, dataLabelFontFace: "Calibri", dataLabelFontSize: 12,
    });
  }

  // 7. Seeing it work -----------------------------------------------------------------------------------------------
  {
    const s = slide("CONTENT", "Live: seeing it work",
      "About 2 minutes. Open Grafana at localhost:3300. Operations dashboard: error rate (5xx), call volume, p95 latency, and the alert rules. Say the targets are proposals the client has not agreed. Then the claim drill-down: type a claim id and show each step, the tokens, the cost, the guardrail result and the policy id it cited. Show a voided result. State plainly that nothing sends the alerts anywhere yet.", "Demonstration");
    live(s);
    const tiles = [[ic.chart, "Error rate", "5xx share of requests", "Alarm above 5% for 10 minutes", C.accent3], [ic.bell, "Call volume", "Requests per second", "Shows the load the agent puts on the API", C.accent1], [ic.gavel, "p95 latency", "95% of requests finish within", "Alarm above 1 second for 10 minutes", C.accent6]];
    tiles.forEach(([img, h, t, a, col], i) => {
      const x = 0.5 + i * 3.05;
      card(s, x, 1.3, 2.85, 1.9, { shadow: true });
      circle(s, x + 0.2, 1.48, 0.55, img, col);
      s.addText(h, { x: x + 0.9, y: 1.5, w: 1.85, h: 0.5, fontFace: "Cambria", fontSize: 18, bold: true, color: C.text2, margin: 0, valign: "middle", isTextBox: true });
      s.addText(t, { x: x + 0.2, y: 2.2, w: 2.5, h: 0.35, fontFace: "Calibri", fontSize: 13, color: C.text1, margin: 0, isTextBox: true });
      s.addText(a, { x: x + 0.2, y: 2.6, w: 2.5, h: 0.5, fontFace: "Calibri", fontSize: 12, italic: true, color: col, margin: 0, valign: "top", isTextBox: true });
    });
    s.addText("Then the claim drill-down, for any one claim", { x: 0.5, y: 3.45, w: 9, h: 0.35, fontFace: "Cambria", fontSize: 16, bold: true, color: C.text2, margin: 0, isTextBox: true });
    s.addText(["Each step of the run, its outcome and its timing", "Tokens and estimated cost per step", "Guardrail and tripwire results, with the policy id cited as the reason", "Failed runs, and a button-free way back: void the bad result"].map((t, i, a) => ({ text: t, options: { bullet: true, breakLine: i < a.length - 1 } })),
      { x: 0.5, y: 3.85, w: 9.0, h: 1.2, fontFace: "Calibri", fontSize: 14, color: C.text1, margin: 0, valign: "top", paraSpaceAfter: 3, isTextBox: true });
  }

  // 8. Incident drill ----------------------------------------------------------------------------------------------
  {
    const s = slide("CONTENT", "When it goes wrong: the drill",
      "About 1 minute, and this slide also covers the three ways back (slide 9 is the appendix). We shipped a deliberately broken release that skipped the gate. It passed its health check, so it looked fine, but every result the agent tried to save failed. The error alarm, on its production rule with nothing shortened, took about twelve minutes to fire because the rule waits ten minutes to avoid false alarms. Say that is a decision for the client: a faster alarm means more false alarms. Then the rollback, exactly as the runbook says, and the checks that proved recovery. Do not run the drill live; it takes about thirty-five minutes.", "Demonstration");
    if (drill && drill.result && drill.result.ok) {
      const d = drill.durations_seconds, t = drill.times_utc;
      const ev = [[t.bad_live, "Bad release live", "Passes its health check", C.accent4], [t.first_5xx_visible, "First failure counted", fmtDur(d.bad_live_to_first_5xx_visible) + " after", C.accent4], [t.alert_firing, "Alarm fires", fmtDur(d.time_to_detect_bad_live_to_alert_firing) + " after", C.accent3], [t.service_up, "Rolled back", "Service restored in " + fmtDur(d.rollback_start_to_service_restored), C.accent1], [t.verified, "Recovery verified", "Six checks passed", C.accent1], [t.alert_cleared, "Alarm clears", d.verified_to_alert_cleared == null ? "" : fmtDur(d.verified_to_alert_cleared) + " later", C.accent1]].filter((e) => e[0]);
      ev.forEach(([time, h, t2, col], i) => {
        const y = 1.3 + i * 0.6;
        s.addShape(pres.ShapeType.ellipse, { x: 0.5, y: y + 0.08, w: 0.28, h: 0.28, fill: { color: col }, line: { color: col } });
        s.addText(hhmmss(time), { x: 0.9, y, w: 0.95, h: 0.44, fontFace: "Calibri", fontSize: 13, bold: true, color: C.text2, margin: 0, valign: "middle", isTextBox: true });
        s.addText([{ text: h, options: { bold: true, color: C.text1 } }, { text: "  " + t2, options: { color: C.accent4 } }], { x: 1.9, y, w: 3.7, h: 0.44, fontFace: "Calibri", fontSize: 13, margin: 0, valign: "middle", isTextBox: true });
      });
      const verified = d.time_to_verified_recovery_bad_live_to_verified;
      s.addText(fmtDur(verified), { x: 5.9, y: 1.25, w: 3.6, h: 0.8, fontFace: "Cambria", fontSize: 40, bold: true, color: C.accent1, margin: 0, isTextBox: true });
      s.addText("from the bad release going live to verified recovery", { x: 5.9, y: 2.05, w: 3.6, h: 0.5, fontFace: "Calibri", fontSize: 13, color: C.text1, margin: 0, valign: "top", isTextBox: true });
      const pts = (drill.series.find((x) => x.series === "error_ratio_5m") || { points: [] }).points.filter((p, i) => p[1] !== null && i % 2 === 0);
      if (pts.length > 4) {
        s.addChart(pres.charts.LINE, [{ name: "5xx share of requests, 5-minute rate (%)", labels: pts.map((p) => hhmm(p[0])), values: pts.map((p) => Math.round(p[1] * 1000) / 10) }], {
          x: 5.8, y: 2.6, w: 3.8, h: 2.5, chartColors: [HEX.red], lineSize: 2.5, lineDataSymbol: "none", showTitle: true, title: "5xx share of requests (%)", titleFontFace: "Calibri", titleFontSize: 12, titleColor: HEX.deep,
          catAxisLabelColor: HEX.ink, catAxisLabelFontFace: "Calibri", catAxisLabelFontSize: 10, catAxisLabelFrequency: Math.max(1, Math.floor(pts.length / 5)), valAxisLabelColor: HEX.ink, valAxisLabelFontFace: "Calibri", valAxisLabelFontSize: 10,
          valGridLine: { color: "D5DEDB", size: 0.5 }, catGridLine: { style: "none" }, showLegend: false,
        });
      }
    } else {
      s.addText("The incident drill has not been run, so there is nothing to show yet. Run deploy/drill/incident_drill.py, then rebuild this deck.", { x: 0.5, y: 1.6, w: 9, h: 1, ...BODY, fontSize: 18, isTextBox: true });
    }
  }

  // 9. Recover three ways ------------------------------------------------------------------------------------------
  {
    const s = slide("CONTENT", "Three ways back",
      "APPENDIX: skip unless asked (no time in the 15-minute plan). Smallest to largest. 1) Void one bad agent result: the claim returns to not triaged, nothing is deleted, and it is audited. 2) Roll back a release: check out the last good commit and rebuild, exactly as drilled. 3) Restore the data from a backup: written, but not yet rehearsed on a real system, so do that in the client's environment before relying on it. Say the status out loud for each.", "Demonstration");
    const cols = [[ic.undo, "Void one result", "A person withdraws a bad recommendation. The claim goes back to not triaged and the agent can write a fresh one. Nothing is deleted.", "Tested", C.accent1], [ic.code, "Roll back a release", "Check out the last good commit and rebuild. The same steps the drill used.", drill && drill.result && drill.result.ok ? "Drilled" : "Written", C.accent1], [ic.db, "Restore the data", "Unpack a dated backup into the data volume and verify the audit chain.", "Not yet rehearsed", C.accent3]];
    cols.forEach(([img, h, t, st, col], i) => {
      const x = 0.5 + i * 3.05;
      card(s, x, 1.3, 2.85, 3.55, { shadow: true });
      circle(s, x + 0.25, 1.55, 0.7, img, C.accent1);
      s.addText(h, { x: x + 0.25, y: 2.4, w: 2.4, h: 0.4, fontFace: "Cambria", fontSize: 18, bold: true, color: C.text2, margin: 0, isTextBox: true });
      s.addText(t, { x: x + 0.25, y: 2.85, w: 2.4, h: 1.2, fontFace: "Calibri", fontSize: 13, color: C.text1, margin: 0, valign: "top", isTextBox: true });
      s.addShape(pres.ShapeType.roundRect, { x: x + 0.25, y: 4.2, w: 2.35, h: 0.4, rectRadius: 0.2, fill: { color: col }, line: { color: col } });
      s.addText(st, { x: x + 0.25, y: 4.2, w: 2.35, h: 0.4, fontFace: "Calibri", fontSize: 13, bold: true, color: C.background1, align: "center", valign: "middle", margin: 0, isTextBox: true });
    });
  }

  // 10. Hosting ---------------------------------------------------------------------------------------------------
  {
    const s = slide("CONTENT", "Hosting on AWS with Bedrock",
      "APPENDIX: skip unless asked (no time in the 15-minute plan). One small server: an HTTPS front door, the console, the private API, and the agent, which calls Amazon Bedrock with the server's own identity so no keys are stored. We deployed it three times; the first two (offline brain, then Amazon Nova Pro) were torn down. The third is running now at https://54-210-33-139.nip.io for the client to examine: Nova Pro is the default brain, all 20 claims are triaged, and sign-in keys are handed over separately. Grafana is reached only through a Session Manager port forward; nothing monitoring-related is public. It holds only synthetic data and will be torn down later.", "Handover");
    const bx = (x, y, w, h, t, col, tc = C.background1) => { s.addShape(pres.ShapeType.roundRect, { x, y, w, h, rectRadius: 0.08, fill: { color: col }, line: { color: col } }); s.addText(t, { x, y, w, h, fontFace: "Calibri", fontSize: 13, bold: true, color: tc, align: "center", valign: "middle", margin: 0.05, isTextBox: true }); };
    bx(0.5, 1.5, 1.4, 0.7, "Internet", C.accent4);
    bx(2.2, 1.5, 1.6, 0.7, "HTTPS front door", C.accent1);
    bx(4.1, 1.5, 1.4, 0.7, "Console", C.accent1);
    bx(5.8, 1.5, 1.6, 0.7, "API (private)", C.accent1);
    bx(5.8, 2.7, 1.6, 0.7, "Data volume", C.accent6);
    bx(2.2, 2.7, 1.6, 0.7, "Agent", C.accent1);
    bx(2.2, 3.9, 1.6, 0.7, "Amazon Bedrock", C.accent2, C.text1);
    [[1.9, 1.78, 0.3], [3.8, 1.78, 0.3], [5.5, 1.78, 0.3]].forEach(([x, y, w]) => s.addText("›", { x, y: y - 0.2, w, h: 0.4, fontFace: "Calibri", fontSize: 22, bold: true, color: C.accent4, align: "center", margin: 0, isTextBox: true }));
    s.addText("calls the API", { x: 3.85, y: 2.78, w: 1.9, h: 0.3, fontFace: "Calibri", fontSize: 11, italic: true, color: C.accent4, margin: 0, align: "center", isTextBox: true });
    s.addText("uses the server's identity, no stored keys", { x: 0.5, y: 4.62, w: 4.4, h: 0.3, fontFace: "Calibri", fontSize: 11, italic: true, color: C.accent4, margin: 0, isTextBox: true });
    const facts = [["One t2.medium", "Ubuntu, Docker Compose, 4 GB"], ["Running now", "https://54-210-33-139.nip.io, Nova Pro; torn down later"], ["Live gate from the server", "175 of 175 with the server's own identity"], ["Console only is public", "Grafana only through a port forward"]];
    facts.forEach(([h, t], i) => {
      const y = 1.4 + i * 0.9;
      s.addText(h, { x: 7.65, y, w: 1.9, h: 0.3, fontFace: "Calibri", fontSize: 13, bold: true, color: C.text2, margin: 0, isTextBox: true });
      s.addText(t, { x: 7.65, y: y + 0.3, w: 1.9, h: 0.55, fontFace: "Calibri", fontSize: 11, color: C.text1, margin: 0, valign: "top", isTextBox: true });
    });
  }

  // 11. Handover --------------------------------------------------------------------------------------------------
  {
    const s = slide("CONTENT", "What you are handed",
      "APPENDIX: skip unless asked (no time in the 15-minute plan). The pack is for someone who did not build this. Seven documents, also as Word files. The runbook covers the four things the client will actually do: add a user, roll back a deployment, escalate a flagged claim by hand, and update the policy corpus. Every claim in the pack is backed by a recorded run in the evidence folder. The known-limits document lists what is not proven.", "Handover");
    const docs = ["Handover index", "Feature guide", "Operations runbook", "Dashboard guide", "Correction-of-errors template", "Known limits and open items", "Acceptance checklist"];
    s.addText("The pack (also as Word files)", { x: 0.5, y: 1.3, w: 4.4, h: 0.35, fontFace: "Cambria", fontSize: 16, bold: true, color: C.text2, margin: 0, isTextBox: true });
    s.addText(docs.map((t, i, a) => ({ text: t, options: { bullet: true, breakLine: i < a.length - 1 } })), { x: 0.5, y: 1.75, w: 4.4, h: 2.6, fontFace: "Calibri", fontSize: 14, color: C.text1, margin: 0, valign: "top", paraSpaceAfter: 4, isTextBox: true });
    s.addText("Runbook: four procedures", { x: 5.3, y: 1.3, w: 4.2, h: 0.35, fontFace: "Cambria", fontSize: 16, bold: true, color: C.text2, margin: 0, isTextBox: true });
    ["Add a user (and revoke one)", "Roll back a deployment", "Escalate a flagged claim manually", "Update the policy corpus"].forEach((t, i) => {
      const y = 1.8 + i * 0.62;
      s.addImage({ data: ic.check, x: 5.3, y: y + 0.04, w: 0.34, h: 0.34, altText: "done" });
      s.addText(t, { x: 5.8, y, w: 3.7, h: 0.42, fontFace: "Calibri", fontSize: 14, color: C.text1, margin: 0, valign: "middle", isTextBox: true });
    });
    s.addShape(pres.ShapeType.roundRect, { x: 0.5, y: 4.45, w: 9.0, h: 0.6, rectRadius: 0.08, fill: { color: C.background2 }, line: { color: C.background2 } });
    s.addText("Plus the evidence folder: recorded runs behind every statement, indexed", { x: 0.7, y: 4.45, w: 8.6, h: 0.6, fontFace: "Calibri", fontSize: 14, color: C.text2, valign: "middle", margin: 0, isTextBox: true });
  }

  // 12. Proven / not yet -------------------------------------------------------------------------------------------
  {
    const s = slide("CONTENT", "What is proven, and what is not",
      "About 1 minute. Say this plainly; it builds trust. Left column is recorded and repeatable. Right column is what the client must decide or rehearse before relying on this. The thresholds are our assumptions, the data is synthetic, and nothing has been validated against the client's own claims.", "Handover");
    const L = ["214-case gate passes offline and live on Nova Pro", "Hostile text quarantined; uncited payment words blocked", "Adjusters see only their own claims, every call audited", "Error rate, volume and latency watched, with an alarm", "A bad release detected, rolled back and verified", "Running on AWS with Bedrock now"];
    const R = ["Thresholds are our assumptions, not your policy", "Synthetic data only; no real claimant data", "Restoring from a backup is not yet rehearsed", "No single sign-on; users managed by command", "Alerts are not sent to anyone yet", "Model prices for Nova are not in the cost table"];
    [[L, "Proven", ic.check, 0.5], [R, "Not yet", ic.cross, 5.1]].forEach(([arr, h, img, x]) => {
      card(s, x, 1.3, 4.4, 3.7, { shadow: true });
      s.addImage({ data: img, x: x + 0.25, y: 1.45, w: 0.36, h: 0.36, altText: h });
      s.addText(h, { x: x + 0.75, y: 1.43, w: 3, h: 0.4, fontFace: "Cambria", fontSize: 18, bold: true, color: C.text2, margin: 0, valign: "middle", isTextBox: true });
      s.addText(arr.map((t, i, a) => ({ text: t, options: { bullet: true, breakLine: i < a.length - 1 } })), { x: x + 0.25, y: 1.95, w: 3.95, h: 2.95, fontFace: "Calibri", fontSize: 13, color: C.text1, margin: 0, valign: "top", paraSpaceAfter: 5, isTextBox: true });
    });
  }

  // 13. Decisions ---------------------------------------------------------------------------------------------------
  {
    const s = slide("CONTENT", "Decisions we need from you",
      "About 1 minute. These are the first things to settle. D1 matters most: every threshold is ours. D2: is any auto-approval acceptable at all. D4: which model provider and region, and its data terms. D6: how keys are issued and whether single sign-on is needed. D7: who reads the alarms and how they reach them. D9: a handling-time baseline, without which there is no measure of benefit. Offer owners and a date for each.", "Handover");
    const hd = (t) => ({ text: t, options: { bold: true, color: C.background1, fill: { color: C.accent1 }, fontFace: "Calibri", fontSize: 13 } });
    const cell = (t, b = false) => ({ text: t, options: { fontFace: "Calibri", fontSize: 12, color: C.text1, bold: b } });
    const rows = [[hd("#"), hd("Decision"), hd("Owner")],
      [cell("D1", true), cell("Confirm or change the thresholds: 75% total loss, 0.60 fraud, $10,000 auto-approve, $20,000 senior"), cell("Claims, SIU, compliance")],
      [cell("D2", true), cell("Is any auto-approval acceptable at all?"), cell("Claims leadership")],
      [cell("D4", true), cell("Model provider and region, and its data terms"), cell("IT security, compliance")],
      [cell("D6", true), cell("How keys are issued and revoked; is single sign-on needed?"), cell("IT security")],
      [cell("D7", true), cell("Who reads the alarms, and how do they reach them?"), cell("IT operations")],
      [cell("D9", true), cell("A handling-time baseline, so benefit can be measured"), cell("Operations")]];
    s.addTable(rows, { x: 0.5, y: 1.3, w: 9.0, colW: [0.6, 6.0, 2.4], rowH: 0.52, border: { type: "solid", color: "D5DEDB", pt: 0.75 }, valign: "middle", margin: [0.04, 0.1, 0.04, 0.1] });
  }

  // 14. Close --------------------------------------------------------------------------------------------------------
  {
    const s = slide("CLOSE", null,
      "About 1 minute, then questions. Three next steps, each with an owner and a date. Offer to rehearse restore and roll back in the client's own environment as the first working session.", "Close");
    s.addText("Next steps", { x: 0.6, y: 0.7, w: 8.5, h: 0.9, fontFace: "Cambria", fontSize: 40, bold: true, color: C.background1, margin: 0, isTextBox: true, objectName: "Title" });
    [["1", "Settle the thresholds", "Claims, SIU and compliance confirm D1 and D2."], ["2", "Choose the model and region", "Review the provider's data terms before any real claim text is used."], ["3", "Rehearse in your environment", "Restore a backup and roll back a release, with your team at the keyboard."]].forEach(([k, h, t], i) => {
      const y = 1.9 + i * 0.95;
      s.addShape(pres.ShapeType.ellipse, { x: 0.6, y: y + 0.05, w: 0.6, h: 0.6, fill: { color: C.accent2 }, line: { color: C.accent2 } });
      s.addText(k, { x: 0.6, y: y + 0.05, w: 0.6, h: 0.6, fontFace: "Cambria", fontSize: 22, bold: true, color: C.text1, align: "center", valign: "middle", margin: 0, isTextBox: true });
      s.addText(h, { x: 1.5, y, w: 7.5, h: 0.4, fontFace: "Calibri", fontSize: 20, bold: true, color: C.background1, margin: 0, isTextBox: true });
      s.addText(t, { x: 1.5, y: y + 0.4, w: 7.5, h: 0.35, fontFace: "Calibri", fontSize: 14, color: C.accent5, margin: 0, isTextBox: true });
    });
    s.addText("Questions", { x: 0.6, y: 4.85, w: 4, h: 0.4, fontFace: "Cambria", fontSize: 18, italic: true, color: C.accent5, margin: 0, isTextBox: true });
  }

  fs.mkdirSync(OUT_DIR, { recursive: true });
  await pres.writeFile({ fileName: OUT });
  const { applyTheme } = require(process.env.PPTX_SKILL_APPLY_THEME || path.join(__dirname, "apply_theme.js"));
  await applyTheme(OUT, THEME);
  console.log("wrote", OUT, drill && drill.result && drill.result.ok ? "(with drill data)" : "(drill data not available)");
})();
