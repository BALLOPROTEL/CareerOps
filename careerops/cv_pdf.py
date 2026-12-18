"""Single-column French CV PDF. Fail closed on overflow or unsupported glyphs."""
from io import BytesIO
from pathlib import Path
from threading import RLock
import unicodedata
from careerops.cv_document import DocumentProfile
from careerops.cv_facts import CVSelection
from careerops.cv_editorial import role_parts, employer_key, display_text, intro_text, relevance, skill_label, skill_text

LABELS={"experience":"Expérience professionnelle","project":"Projets techniques","education":"Formation","certification":"Certifications","training":"Formations complémentaires","skill":"Compétences","language":"Langues"}
ORDER=("experience","project","skill","language","certification","training","education")
INK="#15334B"
ACCENT="#007D83"
BODY="#263A4D"
_LOCK=RLock()

class LayoutError(ValueError):
    pass

def render_cv(profile,selection,*,target_title=None,keywords=(),availability=None,contract_types=(),font_dir="/usr/share/fonts/truetype/dejavu"):
    """Return PDF bytes for manual review; no file IO except installed fonts, no network.
    Facts must be exact members of the approved document; controlled presentation
    substitutions do not modify the source. No truncation or hidden content.
    """
    if not isinstance(profile,DocumentProfile) or not profile.approved or not isinstance(selection,CVSelection):
        raise PermissionError("Approved document and valid selection required")
    if not selection.requires_review or selection.applications_sent!=0 or not selection.facts or len(selection.facts)>30:
        raise ValueError("Invalid selection")
    if len({f.id for f in selection.facts})!=len(selection.facts) or any(not f.approved or f not in profile.facts for f in selection.facts):
        raise PermissionError("Selection contains unapproved or altered facts")
    from reportlab.pdfgen import canvas
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.colors import HexColor
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    with _LOCK:
        fonts={"CareerOpsSans":"DejaVuSans.ttf","CareerOpsBold":"DejaVuSans-Bold.ttf"}
        for label,filename in fonts.items():
            pdfmetrics.registerFont(TTFont(label,str(Path(font_dir)/filename)))
        buffer=BytesIO()
        c=canvas.Canvas(buffer,pagesize=A4,pageCompression=1,invariant=1,initialFontName="CareerOpsSans")
        c.setTitle("CV - "+profile.name)
        c.setAuthor(profile.name)
        c.setSubject("Curriculum vitae")
        width,height=A4
        margin=36
        y=height-39
        def lines(value,font,size,max_width):
            glyphs=pdfmetrics.getFont(font).face.charWidths
            if any(ord(ch) not in glyphs or unicodedata.category(ch) in {"Cf","Cs","Cc"} for ch in value):
                raise LayoutError("Unsupported or invisible character")
            out=[]
            line=""
            for word in value.split():
                if pdfmetrics.stringWidth(word,font,size)>max_width:
                    raise LayoutError("Unbreakable text exceeds column")
                candidate=(line+" "+word).strip()
                if line and pdfmetrics.stringWidth(candidate,font,size)>max_width:
                    out.append(line)
                    line=word
                else:
                    line=candidate
            if line: out.append(line)
            return out
        def write(value,font,size,leading,color,x=margin,bullet=False):
            nonlocal y
            indent=9 if bullet else 0
            for i,line in enumerate(lines(value,font,size,width-margin-x-indent)):
                if y-leading<margin:
                    raise LayoutError("CV exceeds one page; revise selection explicitly")
                c.setFont(font,size)
                c.setFillColor(HexColor(color))
                if bullet and i==0: c.drawString(x,y,"•")
                c.drawString(x+indent,y,line)
                y-=leading
        # Validate even characters in the source portions rearranged by the renderer.
        for fact in selection.facts:
            if any(unicodedata.category(ch) in {"Cf","Cs","Cc"} for ch in fact.text):
                raise LayoutError("Unsupported or invisible character")
        write(profile.name,"CareerOpsBold",21,25,INK)
        heading=profile.headline
        if target_title is not None:
            if not isinstance(target_title,str) or not target_title.strip() or len(target_title)>150:
                raise LayoutError("Invalid target title")
            if target_title.strip().casefold()!=profile.headline.split("|",1)[0].strip().casefold():
                heading="Candidature : "+target_title
        write(heading,"CareerOpsBold",11.5,15,ACCENT)
        for contact in profile.contact:
            write(contact,"CareerOpsSans",9,12,"#40576B")
        summary=intro_text(selection,keywords,availability=availability,contract_types=contract_types)
        if summary:
            y-=4
            write(summary,"CareerOpsSans",9.5,12,BODY)
        y-=4

        def section_heading(label):
            nonlocal y
            y-=3
            write(label.upper(),"CareerOpsBold",10.5,15,ACCENT)
            c.setStrokeColor(HexColor("#CADDE0"))
            c.setLineWidth(.55)
            c.line(margin,y+3,width-margin,y+3)
            y-=7

        def paragraph(value,*,bold=False,bullet=False,context=None):
            value=display_text(value,context) if context else value
            write(value,"CareerOpsBold" if bold else "CareerOpsSans",
                  9.6,12.2,INK if bold else BODY,
                  margin+(2 if bullet else 0),bullet=bullet)

        for section in ORDER:
            facts=[f for f in selection.facts if f.section==section]
            if not facts: continue
            section_heading(LABELS[section])
            facts.sort(key=profile.facts.index)
            if section in {"experience","project"}:
                groups={}
                for f in facts:
                    groups.setdefault(employer_key(f),[]).append(f)
                ordered_groups=list(groups.values())
                if section=="project":
                    ordered_groups.sort(key=lambda members:-max(relevance(f,keywords) for f in members))
                for members in ordered_groups:
                    anchors=[(f,role_parts(f)) for f in members if role_parts(f) is not None]
                    # Inspect the full approved record, not just the selected subset.
                    full_anchors=[f for f in profile.facts if f.approved and f.section==section
                                  and employer_key(f)==employer_key(members[0]) and role_parts(f) is not None]
                    if section=="experience" and len(anchors)==1 and len(full_anchors)==1:
                        anchor,parts=anchors[0]
                        employer,role,when,mission=parts
                        paragraph(employer+" — "+role+" | "+when,bold=True,context=anchor.context)
                        missions=[(anchor,mission)] if mission else []
                        missions.extend((f,f.text.partition(" — ")[2]) for f in members if f!=anchor)
                        for member,value in sorted(missions,key=lambda item:-relevance(item[0],keywords)):
                            paragraph(value,bullet=True,context=member.context)
                    elif section=="project" and all(" — " in f.text for f in members):
                        paragraph(members[0].text.partition(" — ")[0],bold=True)
                        for member in sorted(members,key=lambda f:-relevance(f,keywords)):
                            paragraph(member.text.partition(" — ")[2],bullet=True,context=member.context)
                    elif section=="experience" and len(members)>1 and not full_anchors:
                        paragraph(members[0].text.partition(" — ")[0],bold=True)
                        for member in sorted(members,key=lambda f:-relevance(f,keywords)):
                            paragraph(member.text.partition(" — ")[2],bullet=True,context=member.context)
                    else:
                        # Ambiguous multiple roles: do not assign an unlinked mission
                        # to a particular role or invent chronology.
                        for member in members:
                            parts=role_parts(member)
                            if parts:
                                employer,role,when,mission=parts
                                paragraph(employer+" — "+role+" | "+when,bold=True,context=member.context)
                                if mission: paragraph(mission,bullet=True,context=member.context)
                            else:
                                paragraph(member.text,context=member.context)
                    y-=3
            elif section=="skill":
                for fact in sorted(facts,key=lambda f:-relevance(f,keywords)):
                    paragraph(skill_label(fact)+" : "+skill_text(fact.text,fact.context))
            else:
                for fact in facts:
                    paragraph(fact.text,context=fact.context)
            y-=3
        c.showPage()
        c.save()
        return buffer.getvalue()
