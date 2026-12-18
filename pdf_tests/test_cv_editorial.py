"""V2.1: editorial normalization and offer-specific rendering, synthetic only."""
from dataclasses import replace
from pathlib import Path
import subprocess
import tempfile
import unittest
from careerops.cv_document import load_document
from careerops.cv_facts import Fact, CVSelection
from careerops.cv_editorial import display_text, role_parts, intro_text, skill_text, skill_line
from careerops.cv_pdf import render_cv
from careerops.cv_message import make_message, message_evidence

F=Path(__file__).resolve().parents[1]/"fixtures"/"cv.synthetic.json"

class EditorialTests(unittest.TestCase):
    def setUp(self):
        p=load_document(F.read_text(encoding="utf-8"))
        self.facts=(
            Fact("prod1","experience","production","Société Alpha — Alternant IT Ops, depuis octobre 2025. Préparation des changements et déploiements.",("déploiements","changements"),"fixture:p1",True),
            Fact("prod2","experience","production","Société Alpha — Supervision Linux et suivi des incidents.",("Linux","incidents"),"fixture:p2",True),
            Fact("web","experience","other","Société Bêta — Développeur web, mai–juin 2022. Développement React et PHP.",("React","PHP"),"fixture:web",True),
            Fact("kube","project","project","Projet Gamma — Déploiement Kubernetes (Kind, laboratoire).",("Kubernetes",),"fixture:kube",True),
            Fact("git","project","project","Projet Gamma — Automatisation des pipelines Git.",("Git","CI/CD"),"fixture:git",True),
            Fact("skill-k","skill","project","Docker, Kubernetes (laboratoire).",("Docker","Kubernetes"),"fixture:skill",True),
        )+tuple(f for f in p.facts if f.section in {"education","training","language","certification"})
        self.p=replace(p,headline="DevOps junior | Production",facts=self.facts)
    def extract(self,p,s,words,title="DevOps junior"):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"review.pdf"
            path.write_bytes(render_cv(p,s,target_title=title,keywords=words))
            self.assertRegex(subprocess.check_output(["pdfinfo",str(path)],text=True),r"(?m)^Pages:\s+1$")
            return " ".join(subprocess.check_output(["pdftotext",str(path),"-"],text=True).split())

    def test_explicit_headers_and_authorized_display(self):
        words=["Linux","incidents","Kubernetes","changements","Git"]
        s=self.p.select(words,limit=15)
        flat=self.extract(self.p,s,words)
        self.assertIn("Société Alpha — Alternant IT Ops | depuis octobre 2025",flat)
        self.assertIn("Société Bêta — Développeur web | mai–juin 2022",flat)
        self.assertNotIn("• Alternant",flat)
        self.assertIn("Préparation du change et déploiements.",flat)
        self.assertIn("Kubernetes (Kind)",flat)
        self.assertNotIn("laboratoire",flat)
        self.assertIn("PROJETS TECHNIQUES",flat)
        self.assertIn("CI/CD & projets techniques",flat)
        self.assertIn("En production IT, j’interviens notamment",flat)
        self.assertIn("le traitement d’incidents",flat)
        self.assertNotIn("Certification AWS non vérifiée",flat)
        self.assertEqual(self.p.facts,self.facts)
        self.assertIn("changements",self.p.facts[0].text)
        self.assertIn("laboratoire",self.p.facts[3].text)
        self.assertEqual(display_text("Travail en laboratoire","other"),"Travail en laboratoire")
        self.assertEqual(role_parts(self.facts[1]),None)

    def test_offer_specific_summary_and_message(self):
        infra=["Linux","incidents","Kubernetes"]
        dev=["React","PHP","Git"]
        a=self.p.select(infra,limit=15); b=self.p.select(dev,limit=15)
        self.assertNotEqual(intro_text(a,infra),intro_text(b,dev))
        flat=self.extract(self.p,b,dev,"Développeur junior")
        self.assertIn("Candidature : Développeur junior",flat)
        self.assertNotIn("DevOps junior | Production",flat)
        self.assertIn("React",flat)
        msg=make_message(self.p,b,employer="Recruteur fictif",title="Développeur junior",keywords=dev)
        self.assertEqual(msg.evidence_ids[0],"web")
        self.assertTrue(msg.requires_review)
        self.assertEqual(msg.applications_sent,0)

    def test_ambiguous_role_no_invented_attribution(self):
        second=replace(self.facts[0],id="second",text="Société Alpha — Technicien IT, janvier 2024. Support.")
        p=replace(self.p,facts=self.facts+(second,))
        # Only one role is selected, but the approved source has two.
        s=CVSelection((self.facts[0],self.facts[1]),())
        flat=self.extract(p,s,[])
        self.assertIn("Société Alpha — Supervision Linux",flat)

    def test_activity_labels_and_grounded_narrative(self):
        skill=Fact("prodskill","skill","production","AutoSys, Linux, incidents, changements, déploiements.",("AutoSys","Linux","incidents","changements"),"fixture:prodskill",True)
        edu=Fact("master","education","education","2025–2027 — École fictive : Mastère informatique, Bac+5 (en cours).",("informatique",),"fixture:master",True)
        p=replace(self.p,facts=self.facts+(skill,edu))
        s=p.select(["incidents","changements","AutoSys","Linux","Kubernetes"],limit=15)
        result=intro_text(s,["incidents","changements","AutoSys","Linux","Kubernetes"],availability="2027-09-01",contract_types=("CDI",))
        self.assertIn("Alternant IT Ops chez Société Alpha",result)
        self.assertIn("Mastère informatique, Bac+5",result)
        self.assertIn("le traitement d’incidents",result)
        self.assertIn("CDI à partir de septembre 2027",result)
        self.assertIn("Mes projets techniques",result)
        self.assertEqual(skill_text(skill.text,skill.context),"AutoSys, Linux, traitements d’incidents, gestion du change, déploiements.")
        self.assertEqual(skill_text("Suivi des incidents.","production"),"Suivi des incidents.")
        self.assertNotIn("Kubernetes",result.split("Mes projets techniques")[0])

    def test_diverse_projects_and_relevance(self):
        p2=Fact("p2","project","project","Projet Delta — Déploiement d'une PWA et tests Playwright.",("PWA","Playwright"),"fixture:delta",True)
        p3=Fact("p3","project","project","Projet Epsilon — Automatisation Jenkins et contrôles Trivy.",("Jenkins","Trivy"),"fixture:epsilon",True)
        unapproved=replace(p3,id="unapproved-extra",text="Projet interdit — Certification imaginaire.",approved=False)
        p=replace(self.p,facts=self.facts+(p2,p3,unapproved))
        a=p.select(["Kubernetes","Jenkins","Trivy"],limit=12)
        b=p.select(["PWA","Playwright","Kubernetes"],limit=12)
        self.assertTrue({"p3","kube"}<={f.id for f in a.facts})
        self.assertTrue({"p2","kube"}<={f.id for f in b.facts})
        self.assertNotIn("unapproved-extra",{f.id for f in a.facts+b.facts})
        text=self.extract(p,a,["Kubernetes","Jenkins","Trivy"])
        self.assertIn("Projet Epsilon",text)
        self.assertIn("Projet Gamma",text)
        self.assertLess(text.index("Projet Epsilon"),text.index("Projet Gamma"))
        self.assertNotIn("Projet interdit",text)

    def test_full_selection_keeps_operational_proof_and_project_lead(self):
        extra=(
            Fact("prod3","experience","production","Société Alpha — Ordonnancement AutoSys et automatisation.",("AutoSys","automatisation"),"fixture:p3",True),
            Fact("obs","skill","other","Dynatrace, observabilité.",("Dynatrace","observabilité"),"fixture:obs",True),
            Fact("ops","skill","production","AutoSys, Linux, incidents.",("AutoSys","Linux","incidents"),"fixture:ops",True),
            Fact("lead","project","project","Projet Gamma — Lead Dev ; architecture microservices.",("Lead Dev","microservices"),"fixture:lead",True),
            Fact("second-project","project","project","Projet Delta — Automatisation Jenkins.",("Jenkins",),"fixture:delta",True),
        )
        p=replace(self.p,facts=self.facts+extra)
        words=["Linux","incidents","AutoSys","automatisation","Kubernetes","Dynatrace","Jenkins","Git","CI/CD"]
        s=p.select(words,limit=18)
        ids={f.id for f in s.facts}
        self.assertTrue({"prod1","prod2","prod3","obs","ops","lead","second-project"}<=ids)
        flat=self.extract(p,s,words)
        self.assertIn("Lead Dev",flat)
        self.assertIn("Observabilité : Dynatrace.",flat)
        self.assertNotIn("Dynatrace, observabilité",flat)
        self.assertEqual(skill_line(extra[1]),"Observabilité : Dynatrace.")
        self.assertNotIn("laboratoire",flat)

    def test_editorial_articles_and_concise_message(self):
        projects=(
            Fact("obs-project","project","project","Projet fictif — Observabilité et sauvegardes.",("observabilité","sauvegarde"),"fixture:obs",True),
        )
        s=CVSelection(projects,())
        summary=intro_text(s,["observabilité","sauvegarde"],availability="2027-09-01",contract_types=("CDI",))
        self.assertIn("l’observabilité et les sauvegardes",summary)
        self.assertIn("Je recherche un CDI à partir de septembre 2027",summary)
        self.assertIn("Dans le cadre de Projet fictif",message_evidence(projects[0]))
        self.assertNotIn("Le projet Projet",message_evidence(projects[0]))

    def test_message_keeps_relevant_production_and_normalizes_project(self):
        words=["Linux","incidents","déploiements","changements"]
        s=self.p.select(words,limit=15)
        msg=make_message(self.p,s,employer="Recruteur fictif",title="Production IT junior",keywords=words)
        self.assertEqual(set(msg.evidence_ids),{"prod1","prod2"})
        self.assertNotIn("Société Bêta",msg.body)
        self.assertNotIn("Autre élément :",msg.body)
        self.assertIn("du change",msg.body)
        self.assertIn("Kubernetes (Kind)",message_evidence(self.facts[3]))
        self.assertNotIn("laboratoire",message_evidence(self.facts[3]))
        self.assertTrue(msg.requires_review)
        self.assertEqual(msg.applications_sent,0)
