# Milestone build tools

Rebuild `../ClaimSense-Milestone-Documentation.docx` from the markdown files in `..`.

Needs Python 3.10+ with `python-docx` and `matplotlib` (`pip install python-docx matplotlib`).

Run from this folder:

```bash
python diagram.py diagram.png
python build_docx.py .. ../ClaimSense-Milestone-Documentation.docx diagram.png
```

- `diagram.py` draws the architecture figure. If you change a data flow in `02-architecture.md`, update the boxes and arrows here too; the figure is not generated from the Mermaid block.
- `build_docx.py` converts the six markdown files, in order, into one Word document. A Mermaid block is replaced by the figure on a landscape page.
- `diagram.png` is a build output and is git-ignored.
