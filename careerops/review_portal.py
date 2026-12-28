"""Authenticated, persistent browser workspace for the isolated review zone.
No live-send route, no subprocess collector, no credential-bearing external HTTP.
A trusted runtime provides a review-only database scope and separate public inbox.
"""
from base64 import b64encode
from datetime import datetime, timezone
from hashlib import sha256
from hmac import compare_digest
from html import escape
from http.server import BaseHTTPRequestHandler, HTTPServer
import re
import secrets
import unicodedata
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from careerops.batch import plan_batch
from careerops.cv_store import approved_document
from careerops.dashboard_snapshot import read_dashboard
from careerops.domain import _normalise
from careerops.portal_feed import encode, digest, stamp
from careerops.portal_vault import VaultError
from careerops.review_policy import admit_operator_snapshot
from scripts.mvp_review_dashboard import prepare_mvp_review

CSS = """
:root{color-scheme:light;--text:#172b3a;--sub:#566573;--line:#dce3e8;--accent:#176c69;--bg:#f4f6f7}
*{box-sizing:border-box}body{margin:0;color:var(--text);background:var(--bg);font:15px/1.5 system-ui,sans-serif}
header{background:#fff;border-bottom:1px solid var(--line);padding:16px max(20px,calc((100vw - 1200px)/2));display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.brand{font-size:20px;font-weight:700;color:var(--accent)}.muted,small{color:var(--sub)}
main{max-width:1220px;margin:auto;padding:28px 20px}nav{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:24px;border-bottom:1px solid var(--line);padding-bottom:10px}
nav a{color:var(--sub);padding:8px;text-decoration:none}nav a[aria-current=page]{color:var(--accent);font-weight:700;border-bottom:2px solid var(--accent)}
h1{font-size:30px;margin:0 0 8px;letter-spacing:-.7px}h2{font-size:19px;margin:0 0 12px}p{margin:0 0 12px}
a{color:var(--accent)}.panel,.tile{background:#fff;border:1px solid var(--line);border-radius:8px;padding:18px;margin:0 0 14px}
.grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}.num{font-size:32px;font-weight:700;line-height:1.3}
.actions{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin:10px 0}
button,.btn{font:inherit;font-weight:600;background:var(--accent);color:white;border:1px solid var(--accent);border-radius:6px;padding:9px 14px;cursor:pointer;text-decoration:none}
button:disabled{background:#e5e9ec;color:#566573;border-color:#dce3e8;cursor:not-allowed}.secondary{background:white;color:var(--accent)}
.notice{border-left:4px solid #b98c46;background:#fff7e9;padding:12px 16px;margin:12px 0}.ok{border-color:var(--accent);background:#eaf5f2}
.table-scroll{overflow:auto}table{width:100%;border-collapse:collapse;text-align:left}th,td{padding:10px 8px;border-bottom:1px solid var(--line);vertical-align:top}th{color:var(--sub);font-size:13px;font-weight:600}td{overflow-wrap:anywhere}
input[type=checkbox]{width:19px;height:19px;accent-color:var(--accent)}.detail{max-width:80ch;white-space:pre-wrap;overflow-wrap:anywhere}
footer{color:var(--sub);font-size:13px;margin-top:20px}button:focus-visible,a:focus-visible,input:focus-visible{outline:2px solid #176c69;outline-offset:3px}
@media(max-width:750px){.grid{grid-template-columns:repeat(2,minmax(0,1fr))}main{padding:20px 12px}h1{font-size:25px}th,td{padding:9px 6px}}
"""
PAGES={"/dashboard":"Vue d’ensemble","/dashboard/offres":"Offres","/dashboard/documents":"CV et candidatures",
       "/dashboard/statistiques":"Statistiques"}
CS = b64encode(sha256(CSS.encode()).digest()).decode("ascii")
CSP = "default-src 'none'; style-src 'sha256-"+CS+"'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'; object-src 'none'; script-src 'none'; connect-src 'none'"
MESSAGES={
    "refresh":"Collecte demandée. Elle est effectuée par le service public séparé. Actualisez cette page.",
    "approved":"Sources explicitement approuvées pour la revue locale.",
    "generated":"CV générés et conservés dans le coffre privé. Aucun envoi.",
    "validated":"CV validé pour revue. Il n'a pas été envoyé.",
    "selection":"Sélection refusée : choisissez de 1 à 10 offres distinctes et disponibles dans le lot actuel.",
    "stale":"Le lot a changé, a expiré ou n'a pas été approuvé. Actualisez et approuvez le lot.",
    "blocked":"Génération bloquée par les contrôles de la zone de revue ou le quota.",
    "failure":"Action non terminée. Les documents déjà conservés restent disponibles. Aucun envoi.",
}
def esc(value):
    return escape(str(value),quote=True)

def utc_now():
    return datetime.now(timezone.utc)

def day_for(now):
    return now.astimezone(ZoneInfo("Europe/Paris")).date().isoformat()

def offer_key(offer):
    return digest(encode([offer.source,offer.external_id]))

def occupational_check(offer):
    """Conservative browser shortlist. The existing engine still checks all
    admitted offers. Never count company age as years of required experience."""
    def normalized(value):
        return "".join(c for c in unicodedata.normalize("NFKD",_normalise(value)) if not unicodedata.combining(c))
    title=normalized(offer.title)
    # Employer names appended to titles must not qualify nontechnical positions.
    if re.search(r"\b(manager|management|talent acquisition|recruteur|recruiter|architect|architecte|senior|lead|principal|staff|experimente|confirme|commercial|sales|business developer|candidature spontanee)\b",title):
        return "Fonction ou niveau à vérifier"
    role=title.split(" - ")[0]
    if not re.search(r"\b(devops|sre|site reliability|cloud engineer|ingenieur cloud|platform engineer|production|exploitation|infrastructure|devsecops|it ops|itops|observability|observabilite)\b",role):
        return "Intitulé hors cible technique"
    body=normalized(offer.description)
    # A title can omit the senior level required by the actual job description.
    # Do not reject descriptions which only mention senior colleagues or mentors.
    if re.search(r"\b(?:as (?:a|an)|we are looking for (?:a|an)) senior (?:site reliability engineer|sre|devops engineer|cloud engineer|platform engineer|infrastructure engineer)\b",body):
        return "Fonction ou niveau à vérifier"
    if re.search(r"\b(?:[3-9]|[1-9][0-9])\s+(?:ans|years)\s+(?:minimum|at least)\s+(?:d[’']experience|of experience)\b",body):
        return "Expérience minimale à vérifier"
    if re.search(r"\b(?:minimum|au moins|at least)\s+(?:[3-9]|[1-9][0-9])\s*(?:\+\s*)?(?:ans|years)\b|\b(?:[3-9]|[1-9][0-9])\+\s*(?:ans|years)\b|\b(?:[3-9]|[1-9][0-9])\s+ans\s+d[’']experience\b|\b(?:[3-9]|[1-9][0-9])\s+years\s+of\s+experience\b",body):
        return "Expérience minimale à vérifier"
    return ""

def _form(token,action,content):
    return '<form method="post" action="'+action+'"><input type="hidden" name="csrf" value="'+esc(token)+'">'+content+'</form>'

def _hidden(name,value):
    return '<input type="hidden" name="'+esc(name)+'" value="'+esc(value)+'">'

def render(path,title,body,notice=""):
    nav="".join('<a href="'+p+'"'+(' aria-current="page"' if p==path else '')+'>'+esc(label)+'</a>' for p,label in PAGES.items())
    banner='<div class="notice ok" role="status">'+esc(MESSAGES[notice])+'</div>' if notice in MESSAGES else ""
    return ('<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>CareerOps AI — '+esc(title)+'</title><style>'+CSS+'</style></head><body><header><span class="brand">CareerOps AI</span>'
            '<span class="muted">Espace privé · Revue uniquement · Zéro envoi</span></header><main><nav aria-label="Navigation">'+nav+'</nav>'
            '<h1>'+esc(title)+'</h1>'+banner+body+'<footer>Les brouillons et validations ne sont pas des candidatures transmises.</footer></main></body></html>')

def tiles(stats):
    return '<section class="grid">'+''.join('<div class="tile"><small>'+esc(label)+'</small><div class="num">'+str(stats[k])+'</div></div>' for label,k in
        (("CV conservés","drafts"),("CV validés","approved"),("Aujourd’hui","today"),("Envois CareerOps","sent")))+'</section>'


class ReviewPortal:
    def __init__(self, scope, inbox, vault, *, clock=utc_now, doc_version=3):
        self.scope=scope
        self.inbox=inbox
        self.vault=vault
        self.clock=clock
        self.doc_version=doc_version
        self.csrf=secrets.token_urlsafe(32)

    def lot(self):
        now=self.clock()
        inputs,snapshots,errors=self.inbox.read(now)
        ordered=sorted(inputs)
        lot_id=digest(encode([[slug,digest(inputs[slug][0]),digest(inputs[slug][1])] for slug in ordered]))
        approval=self.vault.approval(lot_id) if ordered else None
        offers=[]
        trusted=[]
        for slug in ordered:
            cat,raw=inputs[slug]
            offers.extend(snapshots[slug].offers_at(now))
            if approval:
                auth=encode({"version":1,"source":snapshots[slug].source,
                             "catalog_sha256":digest(cat),"snapshot_sha256":digest(raw),
                             "approved_at":approval,"approved":True,"egress_qualified":True})
                admitted=admit_operator_snapshot(cat,raw,auth,now=now)
                admitted.offers_at(now)
                trusted.append((cat,raw,auth))
        return lot_id,offers,trusted,errors,sorted(inputs)

    def approve(self, lot_id):
        current,offers,_,_,sources=self.lot()
        if not sources or current!=lot_id:
            raise PermissionError("Changed source lot")
        self.vault.approve(current,stamp(self.clock()))
        # Fail closed if policy now rejects the explicit approval.
        self.lot()

    def candidates(self, offers):
        with self.scope() as repository:
            if approved_document(repository).version!=self.doc_version:
                raise PermissionError("Approved profile required")
            state=read_dashboard(repository)
            if not state.simulation_reservations_allowed:
                raise PermissionError("Review zone stopped")
            plan=plan_batch(repository,offers)
            tenant=repository.tenant_id
        existing,canonical=self.vault.known()
        capacity=min(plan["remaining_capacity"],self.vault.available(day_for(self.clock())))
        result=[]
        for item in plan["items"]:
            o=item.offer
            reason=occupational_check(o)
            if (o.source,o.external_id) in existing or o.canonical_key(tenant) in canonical:
                reason="CV déjà conservé"
            elif item.decision not in ("planned_simulation","deferred") or item.reason not in ("priority","daily_capacity"):
                reason=reason or {"canonical_duplicate":"Doublon","ambiguous_reference":"Annonce ambiguë","source_identity_conflict":"Identité incohérente"}.get(item.reason,"Adéquation à vérifier")
            result.append((item,reason))
        return result,capacity

    def generate(self, lot_id, choices):
        current,offers,trusted,_,_=self.lot()
        if current!=lot_id or not trusted:
            raise PermissionError("Unapproved or changed lot")
        rows,capacity=self.candidates(offers)
        allowed={offer_key(item.offer):item.offer for item,reason in rows if not reason}
        if (not 1<=len(choices)<=capacity or len(set(choices))!=len(choices)
                or not set(choices)<=allowed.keys()):
            raise ValueError("Invalid selection")
        selected=[allowed[key] for key in choices]
        # Identical role descriptions from the same employer/location are not
        # separate applications. Never force ten documents for near variants.
        keys=[(_normalise(o.employer),_normalise(o.location),_normalise(o.description)) for o in selected]
        if len(set(keys))!=len(keys):
            raise ValueError("Duplicate description")
        ids=[(o.source,o.external_id) for o in selected]
        # Existing engine rechecks complete admitted lot, stop, quota and profiles.
        with self.scope() as repository:
            review=prepare_mvp_review(repository,trusted,selected_ids=ids,
                                      documentary_version=self.doc_version,clock=self.clock)
            # Do not publish a partial lot after a gate/freshness change.
            if len(review.drafts)!=len(ids):
                raise PermissionError("Incomplete review")
            now=self.clock()
            if not read_dashboard(repository).simulation_reservations_allowed:
                raise PermissionError("Review zone stopped")
            return self.vault.save(review,repository.tenant_id,day_for(now),stamp(now))

    def home(self):
        stats=self.vault.statistics(day_for(self.clock()))
        return tiles(stats)+'<section class="panel"><h2>Préparer mes candidatures</h2><p>Collectez les offres, approuvez les sources, sélectionnez les postes puis générez vos CV.</p><div class="actions"><a class="btn" href="/dashboard/offres">Voir les offres</a><a class="btn secondary" href="/dashboard/documents">Mes CV conservés</a></div></section>'

    def offers_page(self):
        refresh=_form(self.csrf,"/dashboard/collecte",'<button type="submit">Rechercher / actualiser les offres</button>')
        out='<div class="actions">'+refresh+'<a href="/dashboard/offres">Actualiser la page</a></div>'
        try:
            lot_id,offers,trusted,errors,sources=self.lot()
        except (ValueError,TypeError,KeyError,PermissionError):
            return out+'<div class="notice">Lot indisponible ou expiré. Demandez une nouvelle collecte.</div>'
        if errors:
            out+='<section class="panel"><h2>État des sources</h2>'+''.join('<p>'+esc(k)+' : '+esc(v)+'</p>' for k,v in sorted(errors.items()))+'</section>'
        out+='<p>'+str(len(offers))+' annonces vérifiées · '+esc(", ".join(sources))+'</p>'
        if not sources:return out+'<p>Demandez une première collecte. Les sources sont séparées de vos données personnelles.</p>'
        if not trusted:
            rows=''.join('<tr><td>'+esc(o.employer)+'</td><td>'+esc(o.title)+'</td><td>'+esc(o.location)+'</td></tr>' for o in offers)
            button=_form(self.csrf,"/dashboard/approuver",_hidden("lot",lot_id)+'<button type="submit">Approuver ces instantanés pour revue</button>')
            return out+'<div class="notice">Approuvez les sources disponibles avant la qualification.</div>'+button+'<div class="panel table-scroll"><table><thead><tr><th>Entreprise</th><th>Intitulé</th><th>Lieu</th></tr></thead><tbody>'+rows+'</tbody></table></div>'
        try:
            rows,capacity=self.candidates(offers)
        except (ValueError,PermissionError):
            return out+'<div class="notice">La génération est arrêtée dans la zone de revue. Aucun contrôle du VPS réel n’est modifié.</div>'
        body=""
        for item,reason in rows:
            o=item.offer
            check=('<input type="checkbox" name="offer" value="'+offer_key(o)+'" aria-label="Sélectionner '+esc(o.title)+'">'
                   if not reason and capacity else "—")
            body+='<tr><td>'+check+'</td><td><strong>'+esc(o.title)+'</strong><div class="muted">'+esc(o.employer)+' · '+esc(o.location)+' · '+esc(o.contract)+'</div><details><summary>Description de l’offre</summary><p class="detail">'+esc(o.description)+'</p></details><a href="'+esc(o.url)+'" target="_blank" rel="noopener noreferrer">Annonce originale</a></td><td>'+str(item.qualification.score)+'</td><td>'+esc(reason or "Admissible pour revue")+'</td></tr>'
        content=_hidden("lot",lot_id)+'<div class="panel"><p>Vous pouvez générer '+str(capacity)+' CV aujourd’hui. Choisissez uniquement les postes adaptés, sans variantes du même poste.</p><div class="table-scroll"><table><thead><tr><th>Choix</th><th>Offre</th><th>Score</th><th>État</th></tr></thead><tbody>'+body+'</tbody></table></div><div class="actions"><button type="submit"'+(" disabled" if not capacity else "")+'>Générer les CV sélectionnés</button></div></div>'
        return out+_form(self.csrf,"/dashboard/generer",content)

    def documents_page(self):
        records=self.vault.history(); rows=""
        for r in records:
            identity=r["id"]
            action=_form(self.csrf,"/dashboard/valider",_hidden("id",identity)+'<button class="secondary" type="submit">Valider le CV</button>') if r["status"]=="review" else "Validé"
            rows+='<tr><td><strong>'+esc(r["title"])+'</strong><div class="muted">'+esc(r["employer"])+'</div></td><td>'+esc(r["created_at"])+'</td><td>'+('À relire' if r["status"]=="review" else "Validé · non envoyé")+'</td><td><a href="/dashboard/cv/'+identity+'">PDF</a> · <a href="/dashboard/message/'+identity+'">Message</a></td><td>'+action+'</td></tr>'
        if not rows:return '<section class="panel"><p>Aucun CV conservé pour le moment.</p><a class="btn" href="/dashboard/offres">Choisir mes offres</a></section>'
        return '<section class="panel table-scroll"><table><thead><tr><th>Poste</th><th>Date UTC</th><th>État</th><th>Documents</th><th>Action</th></tr></thead><tbody>'+rows+'</tbody></table><p class="muted">100 derniers CV affichés. Les statistiques comptent tout le coffre.</p></section>'

    def statistics_page(self):
        stats=self.vault.statistics(day_for(self.clock()))
        rows="".join('<tr><td>'+esc(day)+'</td><td>'+str(n)+'</td></tr>' for day,n in stats["days"])
        return tiles(stats)+'<section class="panel"><h2>CV générés par jour</h2><table><thead><tr><th>Date</th><th>CV</th></tr></thead><tbody>'+rows+'</tbody></table><p class="muted">Taux de réponse non mesuré : aucun connecteur d’envoi actif dans cet espace.</p></section>'


def build_portal_server(portal, password, *, port=8766, origin=None):
    if (not isinstance(password,str) or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}",password)
            or type(port) is not int or not 0<=port<=65535):
        raise ValueError("Invalid operator configuration")
    expected=b"Basic "+b64encode(("operator:"+password).encode("ascii"))
    class Handler(BaseHTTPRequestHandler):
        timeout=10
        server_version="CareerOps"
        sys_version=""
        def log_message(self,*_): pass
        def _reply(self,code,body,kind="text/plain; charset=utf-8",location=None):
            data=body.encode("utf-8") if isinstance(body,str) else body
            self.send_response(code)
            self.send_header("Content-Type",kind)
            self.send_header("Content-Length",str(len(data)))
            self.send_header("Cache-Control","no-store")
            self.send_header("Content-Security-Policy",CSP)
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("X-Frame-Options","DENY")
            # Same-origin form navigations must retain Origin. External
            # announcement links already use noreferrer and this policy
            # also suppresses referrers to other origins.
            self.send_header("Referrer-Policy","same-origin")
            self.send_header("Connection","close")
            if code==401:self.send_header("WWW-Authenticate",'Basic realm="CareerOps", charset="UTF-8"')
            if location:self.send_header("Location",location)
            if kind=="application/pdf":self.send_header("Content-Disposition",'attachment; filename="careerops-cv.pdf"')
            self.end_headers()
            if self.command!="HEAD":self.wfile.write(data)
            self.close_connection=True
        def _screen(self,path,title,body,notice=""):
            self._reply(200,render(path,title,body,notice),"text/html; charset=utf-8")
        def _guard(self):
            if self.headers.get_all("Host",[])!=[self.server.expected_host]:
                self._reply(400,"Hôte invalide");return False
            credentials=self.headers.get_all("Authorization",[])
            if len(credentials)!=1 or not compare_digest(credentials[0].encode("utf-8"),expected):
                self._reply(401,"Authentification requise");return False
            if self.headers.get_all("Transfer-Encoding"):
                self._reply(400,"Requête invalide");return False
            return True
        def do_GET(self):
            if not self._guard():return
            if self.headers.get_all("Content-Length",[]) not in ([],["0"]):
                return self._reply(400,"Requête invalide")
            url=urlsplit(self.path)
            path=url.path
            if url.scheme or url.netloc or url.fragment: return self._reply(400,"Requête invalide")
            notice=""
            if url.query:
                if path not in PAGES or not re.fullmatch(r"notice=[a-z]+",url.query) or url.query[7:] not in MESSAGES:
                    return self._reply(400,"Requête invalide")
                notice=url.query[7:]
            if path=="/":return self._reply(303,b"",location="/dashboard")
            try:
                if path in PAGES:
                    body={"/dashboard":portal.home,"/dashboard/offres":portal.offers_page,
                          "/dashboard/documents":portal.documents_page,"/dashboard/statistiques":portal.statistics_page}[path]()
                    return self._screen(path,PAGES[path],body,notice)
                m=re.fullmatch(r"/dashboard/(cv|message)/([a-f0-9]{32})",path)
                if m:
                    record=portal.vault.get(m.group(2))
                    if m.group(1)=="cv":return self._reply(200,record["pdf"],"application/pdf")
                    return self._screen("/dashboard/documents",record["title"],'<section class="panel"><h2>'+esc(record["subject"])+'</h2><p class="detail">'+esc(record["body"])+'</p><a href="/dashboard/documents">Retour aux CV</a></section>')
                return self._reply(404,"Ressource introuvable")
            except KeyError:return self._reply(404,"Document introuvable")
            except Exception:return self._reply(503,"Espace momentanément indisponible. Aucun envoi.")
        def do_POST(self):
            if not self._guard():return
            path=self.path
            if path not in ("/dashboard/collecte","/dashboard/approuver","/dashboard/generer","/dashboard/valider"):
                return self._reply(404,"Ressource introuvable")
            if self.headers.get_all("Origin",[])!=[self.server.expected_origin]:
                return self._reply(403,"Origine refusée")
            sizes=self.headers.get_all("Content-Length",[])
            if (len(sizes)!=1 or not re.fullmatch(r"[0-9]{1,5}",sizes[0]) or not 0<int(sizes[0])<=16384
                    or self.headers.get_all("Content-Type",[])!=["application/x-www-form-urlencoded"]):
                return self._reply(400,"Formulaire invalide")
            try:
                raw=self.rfile.read(int(sizes[0]))
                if len(raw)!=int(sizes[0]): raise ValueError("Truncated")
                fields=parse_qs(raw.decode("ascii"),strict_parsing=True,max_num_fields=12,keep_blank_values=True)
                if len(fields.get("csrf",[]))!=1 or not compare_digest(fields["csrf"][0],portal.csrf):
                    return self._reply(403,"Formulaire expiré")
                expected_fields={"/dashboard/collecte":{"csrf"},"/dashboard/approuver":{"csrf","lot"},
                                 "/dashboard/generer":{"csrf","lot","offer"},"/dashboard/valider":{"csrf","id"}}[path]
                if set(fields)!=expected_fields or any(len(values)!=1 for k,values in fields.items() if k!="offer"):
                    raise ValueError("Invalid form fields")
                if path=="/dashboard/collecte":
                    portal.inbox.refresh();notice="refresh"
                elif path=="/dashboard/approuver":
                    portal.approve(fields["lot"][0]);notice="approved"
                elif path=="/dashboard/generer":
                    portal.generate(fields["lot"][0],fields["offer"]);notice="generated"
                else:
                    portal.vault.approve_draft(fields["id"][0]);notice="validated"
            except ValueError:notice="selection"
            except PermissionError:notice="blocked"
            except VaultError:notice="failure"
            except Exception:notice="failure"
            target="/dashboard/documents" if notice in ("generated","validated") or path=="/dashboard/valider" else "/dashboard/offres"
            # Post/Redirect/Get: browser refresh never repeats the mutation.
            return self._reply(303,b"",location=target+"?notice="+notice)
        def _unsupported(self):self._reply(405,"Méthode interdite")
        do_PUT=do_PATCH=do_DELETE=do_OPTIONS=do_HEAD=_unsupported
    class Server(HTTPServer):
        request_queue_size=8
        def get_request(self):
            sock,addr=super().get_request();sock.settimeout(10);return sock,addr
        def handle_error(self,*_):pass
    server=Server(("127.0.0.1",port),Handler)
    configured=origin or f"http://127.0.0.1:{server.server_port}"
    url=urlsplit(configured)
    if (url.scheme not in ("http","https") or not url.netloc or url.username or url.password or url.path or url.query or url.fragment
            or (url.scheme=="http" and url.netloc!=f"127.0.0.1:{server.server_port}")):
        server.server_close();raise ValueError("Invalid portal origin")
    server.expected_origin=configured;server.expected_host=url.netloc
    return server
