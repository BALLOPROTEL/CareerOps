"""Run with the system Python/ReportLab and Poppler in the dedicated PDF CI."""
from dataclasses import replace
from pathlib import Path
import subprocess
import tempfile
import unittest
from careerops.cv_document import load_document
from careerops.cv_pdf import render_cv, LayoutError
from careerops.cv_facts import CVSelection
from careerops.cv_editorial import display_text

FIXTURE=Path(__file__).resolve().parents[1]/"fixtures"/"cv.synthetic.json"

class PDFTests(unittest.TestCase):
    def setUp(self):
        self.profile=load_document(FIXTURE.read_text(encoding="utf-8"))
    def test_ten_tailored_selectable_pdfs(self):
        variants=[["Linux"],["Kubernetes"],["Docker"],["CI/CD"],["Git"],["production"],["automatisation"],["PostgreSQL"],["GitHub Actions"],["AWS","scripting"]]
        seen=set()
        with tempfile.TemporaryDirectory() as d:
            for i,words in enumerate(variants):
                selection=self.profile.select(words,limit=5)
                pdf=render_cv(self.profile,selection)
                seen.add(pdf)
                path=Path(d)/f"cv-{i}.pdf"
                path.write_bytes(pdf)
                info=subprocess.check_output(["pdfinfo",str(path)],text=True)
                self.assertRegex(info,r"(?m)^Pages:\s+1$")
                extracted=subprocess.check_output(["pdftotext",str(path),"-"],text=True)
                flat=" ".join(extracted.split())
                self.assertIn(self.profile.name,flat)
                self.assertNotIn("Certification AWS non vérifiée",flat)
                for f in selection.facts:
                    self.assertIn(" ".join(display_text(f.text,f.context).split()),flat)
                fonts=subprocess.check_output(["pdffonts",str(path)],text=True)
                self.assertIn("DejaVuSans",fonts)
                # Embedded Unicode fonts are expected for the content; base Helvetica may be unused.
                for line in fonts.splitlines():
                    if "DejaVuSans" in line:
                        self.assertRegex(line,r"\byes\s+yes\s+yes\b")
            self.assertGreaterEqual(len(seen),3)
        print("PASS: 10 one-page PDFs, extracted factual text, embedded Unicode fonts, no unsupported claim",flush=True)
    def test_fail_closed(self):
        s=self.profile.select(["Linux"])
        with self.assertRaises(PermissionError): render_cv(replace(self.profile,approved=False),s)
        altered=replace(s.facts[0],text="Invented experience")
        with self.assertRaises(PermissionError): render_cv(self.profile,CVSelection((altered,),()))
        long=tuple(replace(s.facts[0],id=f"long-{i}",text="Expérience fictive détaillée. "*19) for i in range(14))
        p=replace(self.profile,facts=long)
        with self.assertRaises(LayoutError): render_cv(p,p.select(["Linux"],limit=14))
    def test_glyph_guard(self):
        p=replace(self.profile,name="Camille\u200bExemple")
        with self.assertRaises(LayoutError): render_cv(p,p.select(["Linux"]))
