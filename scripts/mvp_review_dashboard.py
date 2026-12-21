"""One private MVP review session, outside the live dashboard and n8n.

Trusted operator supplies approved, fresh source envelopes and the existing
tenant-bound READ ONLY repository scope (isolated clone). No source enabling,
control changes, filesystem exports, reservation, email or submission.
Serve only on local loopback or through an explicitly approved SSH tunnel.
"""
from base64 import b64encode
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from hmac import compare_digest
from html import escape
from http.server import BaseHTTPRequestHandler, HTTPServer
import re
from time import monotonic

from careerops.batch import plan_batch
from careerops.cv_store import approved_document
from careerops.dashboard_web import CSS, content_security_policy
from careerops.review_batch import prepare_review_batch
from careerops.review_policy import admit_operator_snapshot
from careerops.review_sources import MAX_SNAPSHOT_OFFERS
from scripts.review_archive import MAX_PDF_BYTES, MAX_MESSAGE_BYTES


PATH = "/dashboard/revue"
TARGET = 10
MAX_SOURCES = 10
# These labels describe only observed decisions from the existing batch planner.
# They do not change qualification, quota or source policy.
REVIEW_REASONS = {
    "source_identity_conflict": "Identifiant de source incohérent",
    "ambiguous_reference": "Référence de poste ambiguë — vérification manuelle",
    "canonical_duplicate": "Doublon confirmé",
    "qualification_review": "Adéquation au profil à vérifier",
    "daily_capacity": "Capacité quotidienne restante atteinte",
}


def _utc_now():
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class MVPReview:
    batch: object = field(repr=False)
    documentary_version: int
    generated_at: datetime
    admitted_count: int
    manually_selected: bool

    @property
    def drafts(self):
        return tuple(item for item in self.batch.items if item.bundle is not None)


def _select_offers(repository, offers, selected_ids):
    """Explicit private shortlist, never a new source authorization.

    Check collisions against the *entire* admitted lot before any filtering.
    A selected identity cannot hide an ambiguous or duplicate full-lot result.
    The regular review planner then applies the quota, qualification and stop
    again to this shortlist; an unqualified entry is not automatically replaced.
    """
    if (type(selected_ids) not in (list, tuple) or not 1 <= len(selected_ids) <= TARGET
            or any(type(pair) not in (list, tuple) or len(pair) != 2
                   or any(type(value) is not str or not value or len(value) > 500 for value in pair)
                   for pair in selected_ids)):
        raise ValueError("Invalid private offer shortlist")
    ids = {tuple(pair) for pair in selected_ids}
    if len(ids) != len(selected_ids):
        raise ValueError("Duplicate shortlist identity")
    available = {(offer.source, offer.external_id): offer for offer in offers}
    if len(available) != len(offers) or not ids <= available.keys():
        raise PermissionError("Unknown or ambiguous shortlist identity")
    full_plan = plan_batch(repository, offers)
    blocked = {"source_identity_conflict", "ambiguous_reference", "canonical_duplicate"}
    if any((item.offer.source, item.offer.external_id) in ids and item.reason in blocked
           for item in full_plan["items"]):
        raise PermissionError("Shortlist contains unresolved full-lot duplicate or ambiguity")
    return [offer for offer in offers if (offer.source, offer.external_id) in ids]


def prepare_mvp_review(repository, source_inputs, *, selected_ids=None, documentary_version=3, clock=_utc_now):
    """Use exactly the existing approval/qualification gates on one combined lot.

    Each source input is (catalog bytes, snapshot bytes, approval bytes)
    from separately trusted operator-controlled inputs. No source self-approval.
    An incomplete lot is displayed as incomplete, never padded with fake offers.
    Optional selected_ids are exact (source, external_id) pairs from a separate
    human review, never a substitute for complete snapshots or policy approval.
    """
    if type(documentary_version) is not int or documentary_version < 1:
        raise ValueError("Approved documentary version required")
    if not isinstance(source_inputs, (list, tuple)) or not 1 <= len(source_inputs) <= MAX_SOURCES:
        raise ValueError("One to ten approved sources required")
    if approved_document(repository).version != documentary_version:
        raise PermissionError("Expected documentary profile version absent")
    now = clock()
    snapshots = []
    offers = []
    for source in source_inputs:
        if not isinstance(source, (tuple, list)) or len(source) != 3:
            raise ValueError("Exact source inputs required")
        snapshot = admit_operator_snapshot(*source, now=now)
        if any(previous.source == snapshot.source for previous in snapshots):
            raise ValueError("Duplicate source snapshot")
        snapshots.append(snapshot)
        offers.extend(snapshot.offers_at(now))
        if len(offers) > MAX_SNAPSHOT_OFFERS:
            raise ValueError("Combined review batch too large")
    admitted_count = len(offers)
    if selected_ids is not None:
        offers = _select_offers(repository, offers, selected_ids)
    batch = prepare_review_batch(repository, offers)
    completed = clock()
    for snapshot in snapshots:
        snapshot.offers_at(completed)
    if approved_document(repository).version != documentary_version:
        raise PermissionError("Documentary profile changed")
    for item in batch.items:
        if item.bundle is None:
            continue
        if item.bundle.documentary_version != documentary_version:
            raise PermissionError("Documentary profile mismatch")
        if (len(item.bundle.pdf) > MAX_PDF_BYTES
                or len((item.bundle.message.subject + "\n" + item.bundle.message.body).encode()) > MAX_MESSAGE_BYTES):
            raise ValueError("Review document too large")
    return MVPReview(batch, documentary_version, completed, admitted_count, selected_ids is not None)


def _review_reasons(review):
    """Explain every omitted draft, with the counts from this exact lot."""
    counts = Counter(item.plan.reason for item in review.batch.items if item.bundle is None)
    if not counts:
        return ""
    # No raw offer content or reason supplied by the request is reflected.
    rows = "".join(
        f'<li>{escape(label)} : <strong>{counts[reason]}</strong></li>'
        for reason, label in REVIEW_REASONS.items() if counts[reason]
    )
    unknown = sum(counts.values()) - sum(counts[reason] for reason in REVIEW_REASONS)
    if unknown:
        rows += f'<li>Motif non reconnu — vérification manuelle : <strong>{unknown}</strong></li>'
    return (
        '<section class="panel"><h2>Offres sans CV</h2>'
        '<p class="hint">Les motifs ci-dessous expliquent les offres non retenues dans cette session.</p>'
        f'<ul>{rows}</ul></section>'
    )


def render_review_page(review):
    """Operator-only page, with no external assets, scripts or form actions."""
    drafts = review.drafts
    state = "Lot prêt pour revue manuelle" if len(drafts) == TARGET else "Lot incomplet — aucune offre artificielle ajoutée"
    rows = []
    for number, item in enumerate(drafts, 1):
        offer = item.plan.offer
        bundle = item.bundle
        text = "".join("<p>" + escape(line) + "</p>" for line in bundle.message.body.splitlines() if line)
        rows.append(f'<tr><td>{escape(offer.title)}<br><small>{escape(offer.employer)} · {escape(offer.location)}</small></td>'
                    f'<td><a href="{escape(offer.url, quote=True)}" rel="noreferrer noopener" target="_blank">Voir l’offre originale</a></td>'
                    f'<td><a href="{PATH}/cv/{number}" download="cv-{number}.pdf">Télécharger le CV PDF</a>'
                    f'<details><summary>Message préparé</summary><p><strong>{escape(bundle.message.subject)}</strong></p>{text}</details></td>'
                    '<td>À relire — non envoyée</td></tr>')
    if not rows:
        rows.append('<tr><td colspan="4">Aucun brouillon admissible.</td></tr>')
    counts = review.batch.summary()
    missing = TARGET - len(drafts)
    reasons_html = _review_reasons(review)
    selection_html = (f'<p>Revue humaine : {counts["offers"]} offre(s) sélectionnée(s) sur '
                      f'{review.admitted_count} annonce(s) admise(s). Aucun remplacement automatique.</p>'
                      if review.manually_selected else "")
    advice = ("Consulter les motifs ci-dessous ou compléter les sources autorisées."
              if reasons_html else "Le lot admis ne suffit pas ; compléter les sources autorisées.")
    shortage = (f'<p>Il manque {missing} CV pour atteindre l’objectif de {TARGET}. {advice}</p>'
                if missing else "")
    return f"""<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>CareerOps AI — Revue des candidatures</title>
<style>{CSS}</style></head><body><header><div class="brand">CareerOps <strong>AI</strong></div>
<div class="meta">Recette privée · simulation · lot en mémoire</div></header><main>
<div class="intro"><div><h1>Mes candidatures à relire</h1><p class="hint">Profil documentaire V{review.documentary_version} · {escape(review.generated_at.isoformat())}</p></div></div>
<section class="notice"><strong>{state}</strong> Aucun envoi ni réservation. Ceci est une revue, pas une preuve d’envoi.{selection_html}{shortage}</section>
<section class="grid"><div class="tile"><span>Offres analysées</span><div class="num">{counts["offers"]}</div></div>
<div class="tile"><span>CV personnalisés</span><div class="num">{len(drafts)}/{TARGET}</div></div>
<div class="tile"><span>Réservations créées</span><div class="num">0</div></div>
<div class="tile"><span>Candidatures envoyées</span><div class="num">0</div></div></section>
<section class="panel"><h2>Offres et CV à vérifier</h2><div class="table-scroll"><table><thead><tr>
<th scope="col">Poste</th><th scope="col">Source</th><th scope="col">Documents</th><th scope="col">État</th>
</tr></thead><tbody>{"".join(rows)}</tbody></table></div></section>
{reasons_html}
<footer class="foot">Données de la session de revue, non synchronisées avec le dashboard de production. Les PDF téléchargés sont des documents privés.</footer>
</main></body></html>"""


def build_mvp_review_server(repository_scope, source_inputs, dashboard_password, *,
                            selected_ids=None, documentary_version=3, port=0, clock=_utc_now):
    """One bounded private review session; no DB access after report preparation.

    Use a freshly generated local-only credential, distinct from existing
    services. The caller must close the server at the end of the session.
    """
    if (type(dashboard_password) is not str
            or re.fullmatch(r"[A-Za-z0-9_-]{32,128}", dashboard_password) is None):
        raise ValueError("Dedicated operator credential required")
    if type(port) is not int or not 0 <= port <= 65535:
        raise ValueError("Invalid local port")
    with repository_scope() as repository:
        review = prepare_mvp_review(repository, source_inputs, selected_ids=selected_ids,
                                    documentary_version=documentary_version, clock=clock)
    html = render_review_page(review).encode("utf-8")
    files = {f"{PATH}/cv/{i}": item.bundle.pdf for i, item in enumerate(review.drafts, 1)}
    auth = b"Basic " + b64encode(("operator:" + dashboard_password).encode("ascii"))
    expires = monotonic() + 1800

    class Handler(BaseHTTPRequestHandler):
        server_version = "CareerOps"
        sys_version = ""

        def log_message(self, *_):
            pass

        def _reply(self, status, body, *, html_response=False, pdf_response=False):
            self.send_response(status)
            # All header values are server constants, never derived from self.path.
            if pdf_response:
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Disposition", "attachment")
            elif html_response:
                self.send_header("Content-Type", "text/html; charset=utf-8")
            else:
                self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", content_security_policy())
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Connection", "close")
            if status == 401:
                self.send_header("WWW-Authenticate", 'Basic realm="CareerOps review", charset="UTF-8"')
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
            self.close_connection = True

        def do_GET(self):
            if self.headers.get_all("Host", []) != [f"127.0.0.1:{self.server.server_port}"]:
                return self._reply(400, b"Invalid host")
            credentials = self.headers.get_all("Authorization", [])
            if len(credentials) != 1 or not compare_digest(credentials[0].encode("utf-8"), auth):
                return self._reply(401, b"Authentication required")
            if (self.headers.get_all("Transfer-Encoding")
                    or self.headers.get_all("Content-Length", []) not in ([], ["0"])):
                return self._reply(400, b"Invalid request")
            if monotonic() >= expires:
                return self._reply(410, b"Review session expired")
            if self.path == PATH:
                return self._reply(200, html, html_response=True)
            if self.path in files:
                return self._reply(200, files[self.path], pdf_response=True)
            return self._reply(404, b"Not found")

        def _unsupported(self):
            self._reply(405, b"Method denied")

        do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_HEAD = _unsupported

    class LocalServer(HTTPServer):
        request_queue_size = 4

        def handle_error(self, request, client_address):
            # A disconnected browser must not emit a traceback containing data.
            pass

        def get_request(self):
            conn, peer = super().get_request()
            conn.settimeout(5)
            return conn, peer

    return LocalServer(("127.0.0.1", port), Handler)
