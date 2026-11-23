import re, sys, os
from docx import Document
from docx.shared import Pt, Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

SRC = sys.argv[1]      # milestone dir
OUT = sys.argv[2]
DIAGRAM = sys.argv[3]

FILES = [
    ("Statement of Work", "01-statement-of-work.md"),
    ("Architecture", "02-architecture.md"),
    ("Pricing Model", "03-pricing-model.md"),
    ("Integration Contracts", "04-integration-contracts.md"),
    ("Risk Register", "05-risk-register.md"),
    ("Synthetic Data Shapes", "06-synthetic-data-shapes.md"),
]

BLUE = RGBColor(0x1F, 0x3A, 0x5F)
FONT = "Calibri"
MONO = "Consolas"

doc = Document()

# ---- base styles
st = doc.styles
n = st["Normal"]; n.font.name = FONT; n.font.size = Pt(10.5)
n.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
n.paragraph_format.space_after = Pt(5); n.paragraph_format.line_spacing = 1.08
for name, size, before, after in [("Heading 1", 20, 0, 8), ("Heading 2", 14, 12, 4), ("Heading 3", 11.5, 8, 3)]:
    h = st[name]; h.font.name = FONT; h.font.size = Pt(size); h.font.bold = True; h.font.color.rgb = BLUE
    h.element.rPr.rFonts.set(qn("w:ascii"), FONT); h.element.rPr.rFonts.set(qn("w:hAnsi"), FONT)
    h.paragraph_format.space_before = Pt(before); h.paragraph_format.space_after = Pt(after)
    h.paragraph_format.keep_with_next = True
t = st["Title"]; t.font.name = FONT; t.font.size = Pt(30); t.font.bold = True; t.font.color.rgb = BLUE
t.element.rPr.rFonts.set(qn("w:ascii"), FONT); t.element.rPr.rFonts.set(qn("w:hAnsi"), FONT)

sec = doc.sections[0]
sec.page_width, sec.page_height = Inches(8.5), Inches(11)
for a in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
    setattr(sec, a, Inches(1))

# ---- footer page number
def add_field(par, instr):
    r = par.add_run()
    for typ, txt in (("begin", None), (None, instr), ("end", None)):
        if typ:
            el = OxmlElement("w:fldChar"); el.set(qn("w:fldCharType"), typ)
        else:
            el = OxmlElement("w:instrText"); el.set(qn("xml:space"), "preserve"); el.text = txt
        r._r.append(el)
    r.font.size = Pt(9)

fp = sec.footer.paragraphs[0]
fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = fp.add_run("ClaimSense milestone documentation, DRAFT  |  Page "); r.font.size = Pt(9)
add_field(fp, "PAGE")

# ---- helpers
INLINE = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`)")
def add_inline(par, text, size=None, bold=False):
    for part in INLINE.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**"):
            run = par.add_run(part[2:-2]); run.bold = True
        elif part.startswith("`") and part.endswith("`"):
            run = par.add_run(part[1:-1]); run.font.name = MONO
            run._r.get_or_add_rPr().rFonts.set(qn("w:hAnsi"), MONO)
            run.font.size = Pt((size or 10.5) - 1)
            continue
        else:
            run = par.add_run(part); run.bold = bold or None
        if size: run.font.size = Pt(size)

def shade(cell, hexcolor):
    tcPr = cell._tc.get_or_add_tcPr()
    sh = OxmlElement("w:shd"); sh.set(qn("w:val"), "clear"); sh.set(qn("w:color"), "auto"); sh.set(qn("w:fill"), hexcolor)
    tcPr.append(sh)

def set_borders(table):
    tblPr = table._tbl.tblPr
    b = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        e = OxmlElement(f"w:{edge}"); e.set(qn("w:val"), "single"); e.set(qn("w:sz"), "4")
        e.set(qn("w:space"), "0"); e.set(qn("w:color"), "A6A6A6"); b.append(e)
    tblPr.append(b)

def cell_margins(table):
    tblPr = table._tbl.tblPr
    m = OxmlElement("w:tblCellMar")
    for edge, w in (("top", 40), ("left", 80), ("bottom", 40), ("right", 80)):
        e = OxmlElement(f"w:{edge}"); e.set(qn("w:w"), str(w)); e.set(qn("w:type"), "dxa"); m.append(e)
    tblPr.append(m)

def add_table(rows, total_in=6.5):
    ncol = len(rows[0])
    rows = [r + [""] * (ncol - len(r)) for r in rows]
    weights = []
    for c in range(ncol):
        longest = max(len(re.sub(r"[`*]", "", r[c])) for r in rows)
        weights.append(min(max(longest, 6), 55) ** 0.8 + 3)
    tot = sum(weights)
    widths = [int(total_in * 1440 * w / tot) for w in weights]
    fs = 9 if ncol <= 4 else 8.5
    table = doc.add_table(rows=len(rows), cols=ncol)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    set_borders(table); cell_margins(table)
    tblPr = table._tbl.tblPr
    lay = OxmlElement("w:tblLayout"); lay.set(qn("w:type"), "fixed"); tblPr.append(lay)
    grid = table._tbl.tblGrid
    for i, gc in enumerate(grid.findall(qn("w:gridCol"))):
        gc.set(qn("w:w"), str(widths[i]))
    for ri, row in enumerate(rows):
        tr = table.rows[ri]
        if ri == 0:
            trPr = tr._tr.get_or_add_trPr()
            h = OxmlElement("w:tblHeader"); trPr.append(h)
        cant = OxmlElement("w:cantSplit"); tr._tr.get_or_add_trPr().append(cant)
        for ci, txt in enumerate(row):
            cell = tr.cells[ci]; cell.width = Emu_dxa(widths[ci])
            p = cell.paragraphs[0]; p.paragraph_format.space_after = Pt(0); p.paragraph_format.line_spacing = 1.0
            add_inline(p, txt, size=fs, bold=(ri == 0))
            if ri == 0:
                shade(cell, "DCE6F2")
    doc.add_paragraph().paragraph_format.space_after = Pt(2)

def Emu_dxa(dxa):
    from docx.shared import Twips
    return Twips(dxa)

def add_code(lines):
    for ln in lines:
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(0); p.paragraph_format.line_spacing = 1.0
        p.paragraph_format.left_indent = Inches(0.1)
        pPr = p._p.get_or_add_pPr()
        sh = OxmlElement("w:shd"); sh.set(qn("w:val"), "clear"); sh.set(qn("w:color"), "auto"); sh.set(qn("w:fill"), "F2F2F2")
        pPr.append(sh)
        run = p.add_run(ln if ln else " "); run.font.name = MONO
        run._r.get_or_add_rPr().rFonts.set(qn("w:hAnsi"), MONO)
        run.font.size = Pt(8)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)

def add_list(text, numbered, num=None):
    if numbered:
        p = doc.add_paragraph()
        p.paragraph_format.left_indent = Inches(0.3); p.paragraph_format.first_line_indent = Inches(-0.25)
        p.add_run(f"{num}.  ")
    else:
        p = doc.add_paragraph(style="List Bullet")
    p.paragraph_format.space_after = Pt(2)
    add_inline(p, text)

def landscape_diagram():
    s = doc.add_section(WD_SECTION.NEW_PAGE)
    s.orientation = WD_ORIENT.LANDSCAPE
    s.page_width, s.page_height = Inches(11), Inches(8.5)
    s.left_margin = s.right_margin = Inches(0.8)
    s.top_margin = s.bottom_margin = Inches(0.8)
    cap = doc.add_paragraph(); r = cap.add_run("Figure 1. Architecture and labelled data flows"); r.bold = True; r.font.size = Pt(11)
    p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run().add_picture(DIAGRAM, width=Inches(9.2))
    cap2 = doc.add_paragraph(); cap2.alignment = WD_ALIGN_PARAGRAPH.CENTER
    rr = cap2.add_run("Blue area: deterministic code. Orange dashed zone: the only places a language model runs. Grey: client systems. Flow IDs are defined in the table that follows.")
    rr.italic = True; rr.font.size = Pt(9)
    s2 = doc.add_section(WD_SECTION.NEW_PAGE)
    s2.orientation = WD_ORIENT.PORTRAIT
    s2.page_width, s2.page_height = Inches(8.5), Inches(11)
    for a in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(s2, a, Inches(1))

# ---- cover
for _ in range(7):
    doc.add_paragraph()
doc.add_paragraph("ClaimSense", style="Title")
sub = doc.add_paragraph(); r = sub.add_run("Auto-Claims Triage Pilot: Milestone Documentation"); r.font.size = Pt(16); r.font.color.rgb = BLUE
meta = doc.add_paragraph(); r = meta.add_run("DRAFT for client review. Not yet validated with the client."); r.italic = True
doc.add_paragraph()
c = doc.add_paragraph(); c.add_run("Contents").bold = True
for i, (title, _) in enumerate(FILES, 1):
    cp = doc.add_paragraph(f"{i}.  {title}"); cp.paragraph_format.space_after = Pt(2); cp.paragraph_format.left_indent = Inches(0.2)
doc.add_paragraph()
note = doc.add_paragraph()
rn = note.add_run("Items marked TO CONFIRM are assumptions the charter has not validated with the client. All pricing figures are illustrative placeholders, not a quote.")
rn.font.size = Pt(9.5); rn.italic = True

# ---- body
for idx, (title, fname) in enumerate(FILES):
    lines = open(os.path.join(SRC, fname), encoding="utf-8").read().splitlines()
    doc.add_page_break()
    i = 0
    first_h1 = True
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("```"):
            lang = ln[3:].strip(); i += 1; block = []
            while i < len(lines) and not lines[i].startswith("```"):
                block.append(lines[i]); i += 1
            i += 1
            if lang == "mermaid":
                landscape_diagram()
            else:
                add_code(block)
            continue
        if ln.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                    rows.append(cells)
                i += 1
            add_table(rows)
            continue
        if ln.startswith("# "):
            doc.add_heading(f"{idx + 1}. {ln[2:].strip()}", level=1)
        elif ln.startswith("## "):
            doc.add_heading(ln[3:].strip(), level=2)
        elif ln.startswith("### "):
            doc.add_heading(ln[4:].strip(), level=3)
        elif ln.strip() == "---" or not ln.strip():
            pass
        elif re.match(r"^\s*[-*] ", ln):
            add_list(re.sub(r"^\s*[-*] ", "", ln), False)
        elif re.match(r"^\d+\. ", ln):
            m = re.match(r"^(\d+)\. (.*)", ln); add_list(m.group(2), True, m.group(1))
        else:
            p = doc.add_paragraph(); add_inline(p, ln)
        i += 1

doc.core_properties.title = "ClaimSense Milestone Documentation"
doc.core_properties.author = "Forgepoint FDE team"
doc.save(OUT)
print("saved", OUT)
