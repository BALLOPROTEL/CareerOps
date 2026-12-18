"""Regression tests for the documentary quality review, using fictitious data only."""
from dataclasses import replace
from pathlib import Path
import subprocess
import tempfile
import unittest

from careerops.cv_document import load_document
from careerops.cv_facts import Fact
from careerops.cv_editorial import display_text
from careerops.cv_message import make_message, message_evidence
from careerops.cv_pdf import render_cv

F=Path(__file__).resolve().parents[1]/"fixtures"/"cv.synthetic.json"

class QualityTests(unittest.TestCase):
    def setUp(self):
        p=load_document(F.read_text(encoding="utf-8"))
        facts=(
            Fact("prod-role","experience","production","Société Fictive — Alternance IT Ops, 2025–2027.",("production",),"fixture:role",True),
            Fact("prod-task","experience","production","Société Fictive — Déploiements Linux et suivi des incidents.",("Linux",),"fixture:task",True),
            Fact("other-job","experience","other","Autre entreprise fictive — Développement web.",("web",),"fixture:other",True),
            Fact("edu-other","education","education","2023–2024 — École fictive : Bachelor informatique.",("informatique",),"fixture:edu",True),
        )+tuple(f for f in p.facts if f.section!="experience")
        self.profile=replace(p,headline="DevOps junior | Profil fictif",facts=facts)
        self.selection=self.profile.select(["Linux","Kubernetes","Docker","CI/CD"],limit=15)

    def test_breadth_and_grouping(self):
        ids={f.id for f in self.selection.facts}
        self.assertTrue({"prod-role","prod-task","other-job","edu-other","edu1","lang1"}<=ids)
        self.assertNotIn("unverified",ids)
        self.assertTrue(all(f in self.profile.facts and f.approved for f in self.selection.facts))
        pdf=render_cv(self.profile,self.selection,target_title="DevOps junior")
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"review.pdf"
            path.write_bytes(pdf)
            info=subprocess.check_output(["pdfinfo",str(path)],text=True)
            self.assertRegex(info,r"(?m)^Pages:\s+1$")
            flat=" ".join(subprocess.check_output(["pdftotext",str(path),"-"],text=True).split())
            self.assertEqual(flat.count("Société Fictive"),1)
            self.assertLess(flat.index("Alternance IT Ops"),flat.index("Déploiements Linux"))
            self.assertNotIn("Candidature : DevOps junior",flat)
            for f in self.selection.facts:
                expected=f.text
                if f.id=="prod-role":
                    expected="Alternance IT Ops | 2025–2027"
                elif f.id=="prod-task":
                    expected=f.text.partition(" — ")[2]
                self.assertIn(" ".join(display_text(expected,f.context).split()),flat)
            self.assertNotIn("Certification AWS non vérifiée",flat)

    def test_production_first_in_message(self):
        msg=make_message(self.profile,self.selection,employer="Recruteur fictif",title="Ingénieur DevOps junior",keywords=["Kubernetes","Docker","Linux"])
        first=next(f for f in self.selection.facts if f.id==msg.evidence_ids[0])
        self.assertEqual(first.context,"production")
        self.assertEqual(first.section,"experience")
        self.assertNotIn("au poste de Ingénieur",msg.body)
        self.assertIn("« Ingénieur DevOps junior »",msg.body)
        for fid in msg.evidence_ids:
            self.assertIn(message_evidence(next(f for f in self.selection.facts if f.id==fid)),msg.body)
        self.assertTrue(msg.requires_review)
        self.assertEqual(msg.applications_sent,0)
