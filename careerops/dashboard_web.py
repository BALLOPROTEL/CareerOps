"""Private, read-only operator dashboard, with an explicit offline preview mode.

No external assets, scripts, forms, cookies, database writes or control routes.
A trusted caller owns binding, TLS/SSH transport, credential delivery and the
repository scope. This module is not a public-facing server entry point.
"""
from base64 import b64encode
from datetime import datetime
from hashlib import sha256
from hmac import compare_digest
from html import escape
from http.server import BaseHTTPRequestHandler
from zoneinfo import ZoneInfo

from careerops.dashboard_activity import (canonical_business_path, navigation, read_activity,
                                         render_business_document)
from careerops.dashboard_snapshot import read_dashboard

DASHBOARD_PATH = "/dashboard"
AUTO_REFRESH_PATH = "/dashboard?refresh=30"


CSS = """
:root{color-scheme:light;--bg:#f4f6f8;--card:#fff;--line:#dce2e7;--text:#172b3a;--sub:#4c6575;--teal:#086f75;--muted:#e7f2ef;--warn:#923511;--warn-bg:#fff2e8}
*{box-sizing:border-box}body{margin:0;color:var(--text);background:var(--bg);font:15px/1.5 system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif} 
header{background:#fff;border-bottom:1px solid var(--line);padding:17px max(24px,calc((100vw - 1200px)/2));display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap}
.brand{font-weight:750;font-size:19px;letter-spacing:-.4px}.brand strong{color:var(--teal)}.meta{font-size:13px;color:var(--sub)}
main{max-width:1248px;margin:0 auto;padding:32px 24px 40px}h1{font-size:clamp(25px,3vw,34px);line-height:1.15;letter-spacing:-.7px;margin:0 0 8px}h2{font-size:17px;line-height:1.3;margin:0 0 14px}p{margin:0}
.intro{display:flex;justify-content:space-between;gap:16px;align-items:flex-start;flex-wrap:wrap;margin-bottom:22px}
.tag{border:1px solid #afd3ce;color:#085e5e;background:#edf7f4;padding:6px 12px;border-radius:6px;font-size:13px;font-weight:650}.actions{display:flex;align-items:center;justify-content:flex-end;gap:8px;flex-wrap:wrap}.refresh-link{border:1px solid var(--line);border-radius:6px;padding:6px 12px;color:var(--teal);background:var(--card);font-size:13px;font-weight:600;text-decoration:none}.refresh-link:hover{text-decoration:underline}.refresh-link:focus-visible{outline:2px solid var(--teal);outline-offset:2px}
.notice{border:1px solid #deae8e;border-left:4px solid #a34a24;border-radius:6px;padding:13px 15px;background:var(--warn-bg);color:var(--warn);margin:0 0 20px}
.notice strong{display:block;font-size:15px;margin-bottom:2px}.notice.ok{color:#175b49;border-color:#a6c5b7;background:#eff8f3}
.grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;margin-bottom:22px}.tile,.panel{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:18px}
.tile span{display:block;color:var(--sub);font-weight:550;font-size:13px}.num{font-size:34px;font-weight:720;letter-spacing:-1px;line-height:1.25;margin:7px 0 5px;font-variant-numeric:tabular-nums}.tile small{font-size:12px;color:var(--sub)}
.panels{display:grid;grid-template-columns:1.1fr .9fr;gap:14px;margin-bottom:14px}.panel dl{margin:0}.detail{display:flex;align-items:start;gap:14px;justify-content:space-between;border-top:1px solid var(--line);padding:11px 0;flex-wrap:wrap}.detail:first-of-type{border-top:0;padding-top:0}.detail:last-child{padding-bottom:0}.detail dt{color:var(--sub)}.detail dd{margin:0;font-weight:600;text-align:right}
.level{font-size:30px;font-weight:720;letter-spacing:-.7px;margin:0 0 10px}.level small{color:var(--sub);font-size:15px;font-weight:500;letter-spacing:0}progress{width:100%;height:13px;accent-color:var(--teal);display:block}.quota-labels{display:flex;justify-content:space-between;color:var(--sub);font-size:12px;margin:8px 0 17px}.hint{font-size:13px;color:var(--sub);line-height:1.5}
.unknown{color:var(--sub);font-weight:500}.foot{color:var(--sub);margin-top:22px;border-top:1px solid var(--line);padding-top:14px;font-size:12px}.preview{font-weight:600;color:#734626}
.navigation{display:flex;flex-wrap:wrap;gap:6px;border-bottom:1px solid var(--line);padding-bottom:10px;margin-bottom:24px}.navigation a{padding:7px 10px;color:var(--sub);text-decoration:none;border-radius:4px;font-weight:600}.navigation a[aria-current=page]{background:var(--muted);color:var(--teal)}.navigation a:focus-visible,.table-scroll:focus-visible{outline:2px solid var(--teal);outline-offset:2px}.navigation a:hover{text-decoration:underline}.list-panel{margin-bottom:14px}.table-scroll{overflow-x:auto;margin-top:12px}table{width:100%;border-collapse:collapse;text-align:left}th,td{padding:10px 12px;border-bottom:1px solid var(--line);vertical-align:top;overflow-wrap:anywhere}th{font-size:13px;color:var(--sub);font-weight:600;background:var(--bg)}td{font-size:14px}tr:last-child td{border-bottom:0}
@media(max-width:850px){.grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:600px){main{padding:24px 15px}header{padding:14px 15px}.grid,.panels{grid-template-columns:1fr}.tile,.panel{padding:15px}.detail dd{text-align:left}.num{font-size:29px}}
"""


def content_security_policy():
    style_hash = b64encode(sha256(CSS.encode("utf-8")).digest()).decode("ascii")
    return ("default-src 'none'; style-src 'sha256-" + style_hash +
            "'; script-src 'none'; frame-ancestors 'none'; form-action 'none'; "
            "base-uri 'none'; object-src 'none'; connect-src 'none'")


def render_document(snapshot, *, preview=False, observed_at=None, auto_refresh=False):
    """Render a validated aggregate snapshot. No personal data in the template."""
    day = escape(snapshot.quota_day)
    used = snapshot.reservations_simulated_today
    limit = snapshot.daily_limit
    remaining = snapshot.remaining_simulation_quota
    sent = snapshot.applications_sent_by_careerops
    stopped = snapshot.emergency_stop
    if stopped:
        title = "Arrêt d’urgence actif"
        explanation = "Les réservations en simulation sont bloquées. Aucun envoi réel autorisé."
        banner_class = "notice"
    elif remaining == 0:
        title = "Quota de simulation épuisé"
        explanation = "Les nouvelles réservations sont bloquées. Aucun envoi réel autorisé."
        banner_class = "notice"
    else:
        title = "Simulation uniquement"
        explanation = "Quota disponible pour les réservations simulées. Aucun envoi réel autorisé."
        banner_class = "notice ok"
    if used > limit:
        explanation += " Les réservations dépassent le plafond actuellement configuré."
    origin = ("Aperçu hors connexion · dernière recette opérateur du 18/12/2026 "
              "· pas de connexion en direct au VPS" if preview
              else "Lecture privée de PostgreSQL à l’ouverture de cette page")
    control = "Bloquées" if not snapshot.simulation_reservations_allowed else "Admissibles en simulation"
    preview_class = "meta preview" if preview else "meta"
    nav = "" if preview else navigation(DASHBOARD_PATH)
    refresh_meta = ""
    observation = ""
    actions = '<span class="tag">Lecture seule</span>'
    if not preview and observed_at is not None:
        stamp = observed_at.astimezone(ZoneInfo("Europe/Paris"))
        observation = (f'<p class="hint">Dernière lecture réussie : '
                       f'<time datetime="{stamp.isoformat(timespec="seconds")}">'
                       f'{stamp.strftime("%d/%m/%Y · %H:%M:%S")} (Paris)</time></p>')
        refresh_meta = '<meta http-equiv="refresh" content="30">' if auto_refresh else ""
        toggle_path = DASHBOARD_PATH if auto_refresh else AUTO_REFRESH_PATH
        toggle_label = "Arrêter l’actualisation auto" if auto_refresh else "Actualiser toutes les 30 s"
        refresh_path = AUTO_REFRESH_PATH if auto_refresh else DASHBOARD_PATH
        actions += (f'<a class="refresh-link" href="{refresh_path}">Actualiser</a>'
                    f'<a class="refresh-link" href="{toggle_path}">{toggle_label}</a>')
    return f"""<!doctype html>
<html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{refresh_meta}<title>CareerOps AI — Pilotage</title>
<style>{CSS}</style></head>
<body><header><div class="brand">CareerOps <strong>AI</strong></div><div class="{preview_class}">{origin}</div></header>
<main>{nav}<div class="intro"><div><h1>Dashboard de pilotage</h1>
<p class="hint">Journée du {day} · Europe/Paris</p>{observation}</div><div class="actions">{actions}</div></div>
<section class="{banner_class}" role="status"><strong>{title}</strong>{explanation}</section>
<section class="grid" aria-label="Indicateurs du jour">
<div class="tile"><span>Réservations simulées</span><div class="num" data-metric="reserved">{used}</div><small>Ce ne sont pas des candidatures envoyées</small></div>
<div class="tile"><span>Quota restant</span><div class="num" data-metric="remaining">{remaining}</div><small>Sur un plafond de {limit} par jour</small></div>
<div class="tile"><span>Envois réels CareerOps</span><div class="num" data-metric="sent">{sent}</div><small>Hors automatisation ChatGPT</small></div>
<div class="tile"><span>Plafond quotidien</span><div class="num" data-metric="limit">{limit}</div><small>Limite configurée en simulation</small></div>
</section>
<div class="panels"><section class="panel"><h2>Consommation du quota</h2>
<div class="level">{used} <small>/ {limit} réservations</small></div>
<progress aria-label="Réservations sur le quota journalier" max="{limit}" value="{min(used, limit)}">{used} sur {limit}</progress>
<div class="quota-labels"><span>0</span><span>{limit}</span></div>
<p class="hint">Le quota est un plafond de réservations, pas un objectif garanti. L’autorisation effective est contrôlée par PostgreSQL.</p></section>
<section class="panel"><h2>Contrôles de sécurité</h2><dl>
<div class="detail"><dt>Mode</dt><dd>Simulation</dd></div>
<div class="detail"><dt>Arrêt d’urgence</dt><dd>{"Actif" if stopped else "Inactif"}</dd></div>
<div class="detail"><dt>Réservations</dt><dd>{control}</dd></div>
<div class="detail"><dt>Envois réels</dt><dd>Interdits</dd></div>
</dl></section></div>
<section class="panel"><h2>Indicateurs de performance</h2><dl>
<div class="detail"><dt>Taux d’automatisation</dt><dd class="unknown">Non mesuré</dd></div>
<div class="detail"><dt>Taux de soumission</dt><dd class="unknown">Non mesuré</dd></div>
<div class="detail"><dt>Taux de réponse recruteur</dt><dd class="unknown">Non mesuré</dd></div>
<div class="detail"><dt>Coût des fournisseurs</dt><dd class="unknown">Non mesuré</dd></div>
</dl><p class="hint">Ces métriques ne seront affichées qu’à partir de preuves durables et vérifiées.</p></section>
<footer class="foot">CareerOps AI — pilote technique en simulation. Aucun contrôle modifiable depuis cette interface.</footer>
</main></body></html>"""


def render_preview(raw_status):
    """Offline snapshot display explicitly labelled as not live."""
    class _Snapshot:
        def simulation_status(self):
            return raw_status
    return render_document(read_dashboard(_Snapshot()), preview=True)


def make_dashboard_handler(repository_scope, password):
    """Separate operator Basic auth; use only with verified SSH/TLS transport."""
    if (not isinstance(password, str) or not 32 <= len(password) <= 128
            or not password.isascii()
            or not all(c.isalnum() or c in "-_" for c in password)):
        raise ValueError("Invalid dashboard password")
    expected = b"Basic " + b64encode(("operator:" + password).encode("ascii"))

    class DashboardHandler(BaseHTTPRequestHandler):
        timeout = 15
        server_version = "CareerOps"
        sys_version = ""

        def log_message(self, *_):
            pass

        def _respond(self, code, body, *, html=False, challenge=False):
            data = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "text/html; charset=utf-8" if html else "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", content_security_policy())
            self.send_header("Connection", "close")
            if challenge:
                self.send_header("WWW-Authenticate", 'Basic realm="CareerOps operator", charset="UTF-8"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)
            self.close_connection = True

        def do_GET(self):
            business_path = canonical_business_path(self.path)
            if self.path not in (DASHBOARD_PATH, AUTO_REFRESH_PATH) and business_path is None:
                return self._respond(404, "Ressource introuvable")
            auth = self.headers.get_all("Authorization", [])
            if len(auth) != 1 or not compare_digest(auth[0].encode("utf-8"), expected):
                return self._respond(401, "Authentification requise", challenge=True)
            if (self.headers.get_all("Transfer-Encoding")
                    or self.headers.get_all("Content-Length", []) not in ([], ["0"])):
                return self._respond(400, "Requête invalide")
            try:
                with repository_scope() as repository:
                    snapshot = read_dashboard(repository)
                    activity = read_activity(repository) if business_path is not None else None
                observed_at = datetime.now(ZoneInfo("Europe/Paris"))
                if activity is not None:
                    body = render_business_document(business_path, activity, snapshot, observed_at, CSS)
                else:
                    body = render_document(snapshot, observed_at=observed_at,
                                           auto_refresh=self.path == AUTO_REFRESH_PATH)
            except Exception:
                return self._respond(503, "État indisponible — aucune action autorisée")
            return self._respond(200, body, html=True)

        def _unsupported(self):
            return self._respond(405, "Méthode interdite")

        do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_HEAD = _unsupported

    return DashboardHandler

