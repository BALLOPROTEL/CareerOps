"""Validate and render the bounded private business projection (no writes)."""
from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

PAGE_LIMIT = 25
PAGES = {
    "/dashboard/offres": "Offres",
    "/dashboard/candidatures": "Candidatures",
    "/dashboard/documents": "Documents",
    "/dashboard/activite": "Activité",
}
STATUS_LABEL = {"prepared": "Préparée", "reserved": "Réservée en simulation",
                "simulated_not_sent": "Simulée · non envoyée"}
CHANNEL_LABEL = {"email": "E-mail", "portal": "Portail", "spontaneous": "Spontanée"}

# Exact response shape. No profile contents, raw CV, message, contact, provider
# credential, external URI, tenant identifier, or arbitrary query parameter.
_FIELDS = {
    "offers": ("offer_count", {"id", "employer", "title", "created_at"}),
    "applications": ("application_count", {"id", "employer", "title", "channel", "status", "created_at"}),
    "profile_versions": ("profile_version_count", {"version", "approved", "created_at"}),
    "artifacts": ("artifact_count", {"application_id", "documentary_version", "employer", "title", "created_at"}),
    "simulations": ("simulation_count", {"application_id", "employer", "title", "status", "recorded_at"}),
}


def _timestamp(value):
    if not isinstance(value, str) or len(value) != 20:
        raise ValueError("Invalid activity date")
    parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    if parsed.strftime("%Y-%m-%dT%H:%M:%SZ") != value:
        raise ValueError("Invalid activity date")
    return value


def _positive_id(value):
    return type(value) is int and 1 <= value <= 9223372036854775807


def _offer_label(value):
    return isinstance(value, str) and 1 <= len(value) <= 250


def _valid_date(value):
    _timestamp(value)
    return True


def _valid_channel(value):
    return isinstance(value, str) and value in CHANNEL_LABEL


def _validate_row(kind, row, fields):
    if not isinstance(row, dict) or set(row) != fields:
        raise ValueError("Invalid activity row")
    allowed = {"simulated_not_sent"} if kind == "simulations" else STATUS_LABEL
    validators = {
        "id": _positive_id, "application_id": _positive_id,
        "version": _positive_id, "documentary_version": _positive_id,
        "employer": _offer_label, "title": _offer_label,
        "created_at": _valid_date, "recorded_at": _valid_date,
        "approved": lambda value: type(value) is bool,
        "channel": _valid_channel,
        "status": lambda value: isinstance(value, str) and value in allowed,
    }
    if any(not validators[key](value) for key, value in row.items()):
        raise ValueError("Invalid activity value")


def read_activity(repository):
    """Validate the entire projection; unknown/partial payloads fail closed."""
    raw = repository.dashboard_activity()
    expected = set(_FIELDS) | {count for count, _ in _FIELDS.values()}
    if not isinstance(raw, dict) or set(raw) != expected:
        raise ValueError("Invalid activity snapshot")
    for kind, (count, fields) in _FIELDS.items():
        total, rows = raw[count], raw[kind]
        if (type(total) is not int or total < 0 or not isinstance(rows, list)
                or len(rows) != min(total, PAGE_LIMIT)):
            raise ValueError("Invalid activity count")
        for row in rows:
            _validate_row(kind, row, fields)
    return raw


def canonical_business_path(request_path):
    """Select a server-owned constant; never reflect a request string in HTML."""
    match request_path:
        case "/dashboard/offres":
            return "/dashboard/offres"
        case "/dashboard/candidatures":
            return "/dashboard/candidatures"
        case "/dashboard/documents":
            return "/dashboard/documents"
        case "/dashboard/activite":
            return "/dashboard/activite"
        case _:
            return None


def navigation(active):
    pages = {"/dashboard": "Vue d’ensemble", **PAGES}
    links = []
    for path, label in pages.items():
        current = ' aria-current="page"' if path == active else ''
        links.append(f'<a href="{path}"{current}>{label}</a>')
    return '<nav class="navigation" aria-label="Pages du dashboard">' + ''.join(links) + '</nav>'


def _date(value):
    # The validated SQL projection emits UTC. Convert for operator display.
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.astimezone(ZoneInfo("Europe/Paris")).strftime("%d/%m/%Y · %H:%M")


def _table(title, total, columns, rows, empty):
    head = ''.join(f'<th scope="col">{escape(column)}</th>' for column in columns)
    shown = ''.join('<tr>' + ''.join(f'<td>{escape(str(cell))}</td>' for cell in row) + '</tr>' for row in rows)
    if not rows:
        shown = f'<tr><td colspan="{len(columns)}" class="hint">{escape(empty)}</td></tr>'
    return (f'<section class="panel list-panel"><h2>{escape(title)}</h2>'
            f'<p class="hint">{len(rows)} affiché(s) sur {total} · maximum {PAGE_LIMIT} derniers éléments</p>'
            f'<div class="table-scroll" tabindex="0" role="region" aria-label="{escape(title)}">'
            f'<table><thead><tr>{head}</tr></thead><tbody>{shown}</tbody></table></div></section>')


def _offers(data):
    return _table("Offres enregistrées", data["offer_count"], ("Intitulé", "Entreprise", "Enregistrée le"),
                  [(x["title"], x["employer"], _date(x["created_at"])) for x in data["offers"]],
                  "Aucune offre enregistrée par CareerOps.")


def _applications(data):
    return _table("Dossiers de candidature", data["application_count"],
                  ("Intitulé", "Entreprise", "Canal", "État", "Créé le"),
                  [(x["title"], x["employer"], CHANNEL_LABEL[x["channel"]], STATUS_LABEL[x["status"]],
                    _date(x["created_at"])) for x in data["applications"]],
                  "Aucun dossier de candidature enregistré par CareerOps.")


def _documents(data):
    versions = _table("Versions du profil documentaire", data["profile_version_count"],
                      ("Version", "Approbation", "Créée le"),
                      [(f'V{x["version"]}', "Approuvée" if x["approved"] else "À valider", _date(x["created_at"]))
                       for x in data["profile_versions"]], "Aucun profil documentaire enregistré.")
    artifacts = _table("Documents générés et enregistrés", data["artifact_count"],
                      ("Intitulé", "Entreprise", "Profil", "Généré le"),
                      [(x["title"], x["employer"], f'V{x["documentary_version"]}', _date(x["created_at"]))
                       for x in data["artifacts"]], "Aucun artefact enregistré dans la base métier.")
    return versions + artifacts


def _activity(data):
    events = _table("Registre des simulations", data["simulation_count"],
                    ("Intitulé", "Entreprise", "État", "Enregistrée le"),
                    [(x["title"], x["employer"], STATUS_LABEL[x["status"]], _date(x["recorded_at"]))
                     for x in data["simulations"]], "Aucune simulation inscrite dans le registre.")
    return events + ('<section class="panel list-panel"><h2>Exécutions n8n</h2>'
                     '<p class="hint">Non mesurées : le pont métier n8n n’est pas encore qualifié. '
                     'Ce registre ne représente pas les exécutions n8n ni l’automatisation ChatGPT.</p></section>')


_RENDERERS = {"/dashboard/offres": _offers, "/dashboard/candidatures": _applications,
              "/dashboard/documents": _documents, "/dashboard/activite": _activity}


def render_business_document(path, data, snapshot, observed_at, css):
    title = escape(PAGES[path])
    refresh_path = escape(path, quote=True)
    content = _RENDERERS[path](data)
    timestamp = observed_at.astimezone(ZoneInfo("Europe/Paris"))
    stop = ("Arrêt d’urgence actif · réservations bloquées" if snapshot.emergency_stop
            else "Simulation uniquement")
    return f'''<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CareerOps AI — {title}</title><style>{css}</style></head>
<body><header><div class="brand">CareerOps <strong>AI</strong></div><div class="meta">Données métier privées · PostgreSQL</div></header>
<main>{navigation(path)}<div class="intro"><div><h1>{title}</h1>
<p class="hint">Dernière lecture réussie : <time datetime="{timestamp.isoformat(timespec='seconds')}">{timestamp.strftime('%d/%m/%Y · %H:%M:%S')} (Paris)</time></p></div>
<div class="actions"><span class="tag">Lecture seule</span><a class="refresh-link" href="{refresh_path}">Actualiser</a></div></div>
<section class="notice" role="status"><strong>{stop}</strong>Aucun envoi réel autorisé.</section>
{content}<footer class="foot">CareerOps AI — pilote technique en simulation. Hors automatisation ChatGPT existante. Aucune modification possible depuis cette interface.</footer></main></body></html>'''
