"""Single-column French CV PDF. Fail closed on overflow or unsupported glyphs."""
from io import BytesIO
from pathlib import Path
from threading import RLock
import unicodedata
from careerops.cv_document import DocumentProfile
from careerops.cv_facts import CVSelection, SECTIONS

LABELS={"experience":"Expérience professionnelle","project":"Projets techniques","education":"Formation","certification":"Certifications","training":"Formations complémentaires","skill":"Compétences","language":"Langues"}
CONTEXT={"production":"Production","project":"Projet","training":"Formation","education":"Études","personal":"Personnel","other":"Autre"}
_LOCK=RLock()

class LayoutError(ValueError):
    pass

def render_cv(profile,selection,*,target_title=None,font_dir="/usr/share/fonts/truetype/dejavu"):
    """Return PDF bytes for manual review; no file IO except installed fonts, no network.
    Facts must be exact members of the approved document. No truncation or hidden content.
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
        margin=39
        y=height-45
        content_width=width-2*margin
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
        def write(value,font,size,leading,color,x=margin):
            nonlocal y
            for line in lines(value,font,size,width-margin-x):
                if y-leading<margin:
                    raise LayoutError("CV exceeds one page; revise selection explicitly")
                c.setFont(font,size)
                c.setFillColor(HexColor(color))
                c.drawString(x,y,line)
                y-=leading
        write(profile.name,"CareerOpsBold",21,27,"#142B3D")
        write(profile.headline,"CareerOpsSans",12,17,"#253C4C")
        if target_title is not None:
            if not isinstance(target_title,str) or not target_title.strip() or len(target_title)>150:
                raise LayoutError("Invalid target title")
            if target_title.strip().casefold()!=profile.headline.split("|",1)[0].strip().casefold():
                write("Candidature : "+target_title,"CareerOpsBold",10,15,"#253C4C")
        for contact in profile.contact:
            write(contact,"CareerOpsSans",9,13,"#36444E")
        y-=7
        c.setStrokeColor(HexColor("#A9B6BF"))
        c.setLineWidth(.65)
        c.line(margin,y,width-margin,y)
        y-=18
        for section in SECTIONS:
            facts=[f for f in selection.facts if f.section==section]
            if not facts: continue
            write(LABELS[section].upper(),"CareerOpsBold",10.5,17,"#142B3D")
            # The document order is the reviewed source order, not relevance order.
            # Group only identical explicit prefixes in the same section/context.
            # No fact text is rewritten: prefix + separator + tail reconstructs it.
            facts.sort(key=profile.facts.index)
            groups={}
            for fact in facts:
                prefix,sep,tail=fact.text.partition(" — ")
                key=(fact.context,prefix) if section in {"experience","project"} and sep and prefix.strip() and tail.strip() else None
                if key is not None: groups.setdefault(key,[]).append(fact)
            printed=set()
            for fact in facts:
                prefix,sep,tail=fact.text.partition(" — ")
                key=(fact.context,prefix)
                members=groups.get(key,[])
                if len(members)>1:
                    if key in printed: continue
                    printed.add(key)
                    write(prefix,"CareerOpsBold",10,14,"#253C4C",margin+3)
                    for member in members:
                        write("• "+member.text.partition(" — ")[2],"CareerOpsSans",10,13,"#202B33",margin+10)
                        y-=1
                else:
                    label={"production":"Production IT","project":"Projets techniques","other":"Autres compétences"}.get(fact.context,CONTEXT[fact.context])
                    lead=label+" : " if section=="skill" else ""
                    write(lead+fact.text,"CareerOpsSans",10,13,"#202B33",margin+3)
                    y-=2
            y-=5
        c.showPage()
        c.save()
        return buffer.getvalue()
