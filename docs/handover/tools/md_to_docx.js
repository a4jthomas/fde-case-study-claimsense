// Converts the ClaimSense handover pack (markdown) to Word documents.
//
//   cd docs/handover/tools && npm ci && node md_to_docx.js
//   (or from the repository root: make handover-docx)
//
// Reads the markdown in docs/handover/ and writes docs/handover/word/*.docx. Optional arguments: <packDir> <outDir>.
// Links between pack documents become links between the .docx files. Links to other repository files are shown as text with
// the path. The date on the cover line is the "as of" date in docs/handover/README.md (today's date if it has none).
const fs = require("fs");
const path = require("path");
const {
  Document, Packer, Paragraph, TextRun, Table, TableRow, TableCell, WidthType, BorderStyle, ShadingType,
  HeadingLevel, AlignmentType, LevelFormat, Footer, PageNumber, ExternalHyperlink, InternalHyperlink, Bookmark,
  TabStopType, PageOrientation,
} = require("docx");
const { marked } = require("marked");

const packDir = path.resolve(process.argv[2] || path.join(__dirname, ".."));
const outDir = path.resolve(process.argv[3] || path.join(__dirname, "..", "word"));
fs.mkdirSync(outDir, { recursive: true });
const readme = fs.existsSync(path.join(packDir, "README.md")) ? fs.readFileSync(path.join(packDir, "README.md"), "utf8") : "";
const DATE = (readme.match(/as of (\d{4}-\d{2}-\d{2})/i) || [])[1] || new Date().toISOString().slice(0, 10);
const FONT = "Arial";
const MONO = "Consolas";

// markdown file -> output name
const OUT = {
  "README.md": "00-Handover-Index.docx",
  "01-feature-guide.md": "01-Feature-Guide.docx",
  "02-runbook.md": "02-Operations-Runbook.docx",
  "03-observability-guide.md": "03-Dashboard-Guide.docx",
  "04-correction-of-errors.md": "04-Correction-of-Errors.docx",
  "05-known-limits-and-open-items.md": "05-Known-Limits-and-Open-Items.docx",
  "06-acceptance-checklist.md": "06-Acceptance-Checklist.docx",
  "07-demo-run-sheet.md": "07-Demo-Run-Sheet.docx",
  "08-incident-drill-report.md": "08-Incident-Drill-Report.docx",
  "09-engagement-artefacts.md": "09-Engagement-Artefacts.docx",
};

const decode = (s) => s.replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, "&");
const slugify = (t) => t.trim().toLowerCase().replace(/[^a-z0-9 _-]/g, "").replace(/ /g, "-");

function plain(tokens) {
  let s = "";
  for (const t of tokens || []) {
    if (t.tokens && t.type !== "link") s += plain(t.tokens);
    else if (t.type === "link") s += plain(t.tokens);
    else if (t.type === "br") s += " ";
    else s += decode(t.text || "");
  }
  return s;
}

function convert(mdName) {
  const mdPath = path.join(packDir, mdName);
  const src = fs.readFileSync(mdPath, "utf8").replace(/\r\n/g, "\n");
  const tokens = marked.lexer(src);

  // ---- headings -> bookmark ids (so same-document anchor links work)
  const slugToBm = new Map();
  let bmN = 0;
  for (const t of tokens) {
    if (t.type === "heading") {
      const slug = slugify(plain(t.tokens));
      if (!slugToBm.has(slug)) slugToBm.set(slug, "sec" + ++bmN);
    }
  }
  const h2 = tokens.filter((t) => t.type === "heading" && t.depth === 2);

  // landscape if any table is wide
  const wide = mdName === "06-acceptance-checklist.md" || tokens.some((t) => t.type === "table" && t.header.length >= 7);
  const PAGE_W = 12240, PAGE_H = 15840, MARGIN = 1440;
  const CONTENT = (wide ? PAGE_H : PAGE_W) - 2 * MARGIN;

  let listInstance = 0;

  // ---------- inline ----------
  function linkRuns(t, style) {
    const href = t.href || "";
    const inner = inline(t.tokens, style);
    if (/^https?:\/\//i.test(href)) {
      return [new ExternalHyperlink({ link: href, children: inline(t.tokens, { ...style, link: true }) })];
    }
    if (href.startsWith("#")) {
      const bm = slugToBm.get(href.slice(1));
      if (bm) return [new InternalHyperlink({ anchor: bm, children: inline(t.tokens, { ...style, link: true }) })];
      return inner;
    }
    const [relPath] = href.split("#");
    const abs = path.resolve(path.dirname(mdPath), relPath);
    const rel = path.relative(packDir, abs).replace(/\\/g, "/");
    if (OUT[rel]) {
      return [new ExternalHyperlink({ link: OUT[rel], children: inline(t.tokens, { ...style, link: true }) })];
    }
    // a file elsewhere in the repository: not a clickable link in Word; show where it lives
    const repoRoot = path.resolve(packDir, "..", "..");
    const repoRel = path.relative(repoRoot, abs).replace(/\\/g, "/");
    const label = plain(t.tokens).toLowerCase();
    const base = path.basename(repoRel).toLowerCase();
    const shown = label.includes(base) || label.includes(repoRel.toLowerCase());
    if (shown) return inner;
    return [...inner, new TextRun({ text: ` (${repoRel})`, font: FONT, size: style.size ? style.size - 2 : 18, color: "595959" })];
  }

  function inline(toks, style = {}) {
    const out = [];
    const base = style.inherit ? { font: FONT } : { font: FONT, size: style.size || 22 };
    for (const t of toks || []) {
      switch (t.type) {
        case "text":
        case "escape": {
          if (t.tokens && t.tokens.length) out.push(...inline(t.tokens, style));
          else {
            const text = decode(t.text).replace(/\s*\n\s*/g, " ");
            if (text) out.push(new TextRun({ ...base, text, bold: style.bold, italics: style.italics, color: style.link ? "0563C1" : style.color, underline: style.link ? {} : undefined }));
          }
          break;
        }
        case "strong": out.push(...inline(t.tokens, { ...style, bold: true })); break;
        case "em": out.push(...inline(t.tokens, { ...style, italics: true })); break;
        case "del": out.push(...inline(t.tokens, style)); break;
        case "codespan":
          out.push(new TextRun({ font: MONO, size: style.inherit ? 22 : (style.size || 22) - 2, text: decode(t.text), bold: style.bold, color: style.link ? "0563C1" : "1F1F1F", shading: { type: ShadingType.CLEAR, fill: "EFEFEF", color: "auto" } }));
          break;
        case "link": out.push(...linkRuns(t, style)); break;
        case "br": out.push(new TextRun({ ...base, break: 1 })); break;
        case "html":
          if (/^<br\s*\/?>$/i.test(t.text.trim())) out.push(new TextRun({ ...base, break: 1 }));
          break;
        default:
          if (t.text) out.push(new TextRun({ ...base, text: decode(t.text) }));
      }
    }
    return out;
  }

  // ---------- blocks ----------
  const children = [];

  function codeBlock(t) {
    const lines = t.text.replace(/\n$/, "").split("\n");
    lines.forEach((line, i) => {
      children.push(new Paragraph({
        spacing: { before: i === 0 ? 80 : 0, after: i === lines.length - 1 ? 160 : 0, line: 240 },
        indent: { left: 200, right: 100 },
        shading: { type: ShadingType.CLEAR, fill: "F2F2F2", color: "auto" },
        keepLines: true,
        children: [new TextRun({ text: line, font: MONO, size: 18 })],
      }));
    });
  }

  function listBlock(list, level, out) {
    const ordered = list.ordered;
    const inst = ++listInstance;
    for (const item of list.items) {
      const first = [];
      const extras = [];
      for (const sub of item.tokens) {
        if (sub.type === "text" || sub.type === "paragraph") first.push(...inline(sub.tokens || [{ type: "text", text: sub.text }]));
        else extras.push(sub);
      }
      if (item.task) first.unshift(new TextRun({ text: item.checked ? "☒ " : "☐ ", font: "Segoe UI Symbol", size: 22 }));
      out.push(new Paragraph({
        numbering: { reference: ordered ? "numbers" : "bullets", level: Math.min(level, 2), instance: ordered ? inst : undefined },
        spacing: { after: 60 },
        children: first,
      }));
      for (const sub of extras) {
        if (sub.type === "list") listBlock(sub, level + 1, out);
        else if (sub.type === "code") {
          const lines = sub.text.replace(/\n$/, "").split("\n");
          lines.forEach((line, i) => out.push(new Paragraph({
            spacing: { before: i === 0 ? 60 : 0, after: i === lines.length - 1 ? 100 : 0, line: 240 },
            indent: { left: 720 + 360 * level },
            shading: { type: ShadingType.CLEAR, fill: "F2F2F2", color: "auto" },
            children: [new TextRun({ text: line, font: MONO, size: 18 })],
          })));
        }
      }
    }
  }

  function tableBlock(t) {
    const cols = t.header.length;
    const lens = t.header.map((h, c) => {
      let m = plain(h.tokens).length;
      for (const r of t.rows) m = Math.max(m, plain(r[c].tokens).length);
      return Math.max(6, Math.min(m, 70));
    });
    const sum = lens.reduce((a, b) => a + b, 0);
    let widths = lens.map((l) => Math.max(760, Math.floor((l / sum) * CONTENT)));
    let diff = CONTENT - widths.reduce((a, b) => a + b, 0);
    widths[widths.indexOf(Math.max(...widths))] += diff;
    const border = { style: BorderStyle.SINGLE, size: 4, color: "BFBFBF" };
    const borders = { top: border, bottom: border, left: border, right: border };
    const cell = (c, w, header) => new TableCell({
      width: { size: w, type: WidthType.DXA },
      borders,
      shading: header ? { type: ShadingType.CLEAR, fill: "D9E2F3", color: "auto" } : undefined,
      margins: { top: 60, bottom: 60, left: 100, right: 100 },
      children: [new Paragraph({ spacing: { after: 0 }, children: inline(c.tokens, { size: 18, bold: header }) })],
    });
    const rows = [
      new TableRow({ tableHeader: true, cantSplit: true, children: t.header.map((h, i) => cell(h, widths[i], true)) }),
      ...t.rows.map((r) => new TableRow({ cantSplit: true, children: r.map((c, i) => cell(c, widths[i], false)) })),
    ];
    children.push(new Table({ width: { size: CONTENT, type: WidthType.DXA }, columnWidths: widths, rows }));
    children.push(new Paragraph({ spacing: { after: 120 }, children: [] }));
  }

  let title = "";
  let sawTitle = false;
  let pendingBreak = false;
  const HEAD = [HeadingLevel.HEADING_1, HeadingLevel.HEADING_1, HeadingLevel.HEADING_1, HeadingLevel.HEADING_2, HeadingLevel.HEADING_3, HeadingLevel.HEADING_4];

  for (const t of tokens) {
    switch (t.type) {
      case "heading": {
        if (t.depth === 1 && !sawTitle) {
          sawTitle = true;
          title = plain(t.tokens);
          children.push(new Paragraph({ style: "Title", children: [new TextRun({ text: title, font: FONT })] }));
          children.push(new Paragraph({ style: "DocSub", children: [new TextRun({ text: `ClaimSense client handover pack · ${DATE}`, font: FONT })] }));
          if (h2.length >= 6) {
            children.push(new Paragraph({ style: "ContentsHead", children: [new TextRun({ text: "Contents", font: FONT })] }));
            for (const h of h2) {
              const bm = slugToBm.get(slugify(plain(h.tokens)));
              children.push(new Paragraph({
                spacing: { after: 40 }, indent: { left: 240 },
                children: [new InternalHyperlink({ anchor: bm, children: [new TextRun({ text: plain(h.tokens), font: FONT, size: 21, color: "0563C1", underline: {} })] })],
              }));
            }
          }
          break;
        }
        const bm = slugToBm.get(slugify(plain(t.tokens)));
        const level = HEAD[t.depth - 1 + 1 > 5 ? 5 : t.depth] ; // md h2 -> Heading 1 ...
        const brk = pendingBreak; pendingBreak = false;
        children.push(new Paragraph({
          pageBreakBefore: brk,
          heading: level,
          children: [new Bookmark({ id: bm, children: inline(t.tokens, { inherit: true }) })],
        }));
        break;
      }
      case "paragraph":
        children.push(new Paragraph({ spacing: { after: 120 }, children: inline(t.tokens) }));
        break;
      case "list": {
        const out = [];
        listBlock(t, 0, out);
        children.push(...out);
        children.push(new Paragraph({ spacing: { after: 60 }, children: [] }));
        break;
      }
      case "table": tableBlock(t); break;
      case "code": codeBlock(t); break;
      case "hr":
        if (mdName === "04-correction-of-errors.md") { pendingBreak = true; break; }
        children.push(new Paragraph({ spacing: { before: 120, after: 120 }, border: { bottom: { style: BorderStyle.SINGLE, size: 6, color: "A6A6A6", space: 1 } }, children: [] }));
        break;
      case "blockquote":
        children.push(new Paragraph({ indent: { left: 360 }, border: { left: { style: BorderStyle.SINGLE, size: 12, color: "A6A6A6", space: 8 } }, spacing: { after: 120 }, children: inline(plainBlock(t)) }));
        break;
      default: break; // space, html comments
    }
  }

  function plainBlock(t) {
    const out = [];
    for (const s of t.tokens || []) if (s.tokens) out.push(...s.tokens);
    return out;
  }

  const bullets = [0, 1, 2].map((l) => ({ level: l, format: LevelFormat.BULLET, text: ["•", "–", "•"][l], alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 540 + 360 * l, hanging: 270 } } } }));
  const numbers = [0, 1, 2].map((l) => ({ level: l, format: l === 1 ? LevelFormat.LOWER_LETTER : LevelFormat.DECIMAL, text: `%${l + 1}.`, alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 540 + 360 * l, hanging: 360 } } } }));

  const doc = new Document({
    creator: "Forgepoint FDE team",
    title: `ClaimSense handover: ${title}`,
    description: "ClaimSense client handover pack",
    styles: {
      default: { document: { run: { font: FONT, size: 22 } } },
      paragraphStyles: [
        { id: "Title", name: "Title", basedOn: "Normal", next: "Normal", run: { font: FONT, size: 40, bold: true, color: "1F3864" }, paragraph: { spacing: { before: 0, after: 80 }, keepNext: true } },
        { id: "DocSub", name: "Doc Subtitle", basedOn: "Normal", next: "Normal", run: { font: FONT, size: 20, color: "595959" }, paragraph: { spacing: { after: 240 }, border: { bottom: { style: BorderStyle.SINGLE, size: 8, color: "1F3864", space: 4 } } } },
        { id: "ContentsHead", name: "Contents Head", basedOn: "Normal", next: "Normal", run: { font: FONT, size: 24, bold: true, color: "1F3864" }, paragraph: { spacing: { before: 120, after: 80 }, keepNext: true } },
        { id: "Heading1", name: "Heading 1", basedOn: "Normal", next: "Normal", quickFormat: true, run: { font: FONT, size: 30, bold: true, color: "1F3864" }, paragraph: { spacing: { before: 360, after: 120 }, keepNext: true, outlineLevel: 0 } },
        { id: "Heading2", name: "Heading 2", basedOn: "Normal", next: "Normal", quickFormat: true, run: { font: FONT, size: 25, bold: true, color: "2F5496" }, paragraph: { spacing: { before: 280, after: 100 }, keepNext: true, outlineLevel: 1 } },
        { id: "Heading3", name: "Heading 3", basedOn: "Normal", next: "Normal", quickFormat: true, run: { font: FONT, size: 23, bold: true, color: "404040" }, paragraph: { spacing: { before: 220, after: 80 }, keepNext: true, outlineLevel: 2 } },
        { id: "Heading4", name: "Heading 4", basedOn: "Normal", next: "Normal", quickFormat: true, run: { font: FONT, size: 22, bold: true, italics: true, color: "404040" }, paragraph: { spacing: { before: 180, after: 60 }, keepNext: true, outlineLevel: 3 } },
      ],
    },
    numbering: { config: [{ reference: "bullets", levels: bullets }, { reference: "numbers", levels: numbers }] },
    sections: [{
      properties: {
        page: {
          size: { width: PAGE_W, height: PAGE_H, orientation: wide ? PageOrientation.LANDSCAPE : PageOrientation.PORTRAIT },
          margin: { top: MARGIN, bottom: MARGIN, left: MARGIN, right: MARGIN },
        },
      },
      footers: {
        default: new Footer({
          children: [new Paragraph({
            tabStops: [{ type: TabStopType.RIGHT, position: CONTENT }],
            children: [
              new TextRun({ text: `ClaimSense handover pack · ${title}`, font: FONT, size: 16, color: "666666" }),
              new TextRun({ children: ["\t", "Page ", PageNumber.CURRENT, " of ", PageNumber.TOTAL_PAGES], font: FONT, size: 16, color: "666666" }),
            ],
          })],
        }),
      },
      children,
    }],
  });
  return { doc, title, wide };
}

(async () => {
  for (const [md, out] of Object.entries(OUT)) {
    const { doc, wide } = convert(md);
    const buf = await Packer.toBuffer(doc);
    fs.writeFileSync(path.join(outDir, out), buf);
    console.log(out, wide ? "(landscape)" : "", buf.length + " bytes");
  }
})();
