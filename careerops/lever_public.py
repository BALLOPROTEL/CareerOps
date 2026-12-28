"""Fixed public Lever filters and bounded TLS pagination, from the operator-qualified collector."""
from datetime import datetime, timezone
from hashlib import sha256
from http.client import HTTPSConnection, HTTPException
from ipaddress import ip_address
import json
import os
import socket
import ssl
import time
from urllib.parse import urlsplit, urlencode

HOST = "api.lever.co"
SOURCES = (("theodo", "Theodo"), ("sfeir", "SFEIR"),
           ("scaleway", "Scaleway"), ("margo-group", "MARGO"))
MAX_BYTES = 2 * 1024 * 1024
MAX_OFFERS = 500
# Narrow the public query at the provider, never silently slice a complete board.
FILTERS = {"theodo": ("department", ("Theodo Cloud", "Run")),
           "sfeir": ("team", ("Cloud",)),
           "scaleway": ("department", ("Engineering",)),
           "margo-group": ("team", ("Cloud Transformation",))}
PAGE_LIMIT = 10
MAX_REQUESTS_PER_SOURCE = 30
READ_TIMEOUT = 20
TOTAL_TIMEOUT = 300
CA_FILE = "/etc/ssl/certs/ca-certificates.crt"


class ReceiptRefused(ValueError):
    pass


class ReceiptDeadline(Exception):
    pass


def require(condition, reason):
    if not condition:
        raise ReceiptRefused(reason)


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "champ JSON duplique")
        result[key] = value
    return result


def invalid_constant(_):
    raise ValueError("constante JSON non valide")


def addresses():
    items = socket.getaddrinfo(HOST, 443, type=socket.SOCK_STREAM,
                               proto=socket.IPPROTO_TCP)
    require(bool(items), "DNS vide")
    result = []
    for family, kind, proto, _, addr in items:
        require(family in (socket.AF_INET, socket.AF_INET6), "famille IP inattendue")
        ip = ip_address(addr[0])
        require(ip.is_global and not ip.is_multicast and not ip.is_reserved,
                "adresse DNS non publique")
        if (family, kind, proto, addr) not in result:
            result.append((family, kind, proto, addr))
    # Prefer IPv4 on WSL but don't substitute unchecked addresses.
    return sorted(result, key=lambda a: a[0] != socket.AF_INET)


def tls_context():
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_verify_locations(cafile=CA_FILE)
    require(ctx.check_hostname and ctx.verify_mode == ssl.CERT_REQUIRED,
            "verification TLS non active")
    return ctx


def connect_tls(resolved, context):
    for family, kind, proto, addr in resolved[:4]:
        sock = socket.socket(family, kind, proto)
        try:
            sock.settimeout(READ_TIMEOUT)
            sock.connect(addr)
            return context.wrap_socket(sock, server_hostname=HOST)
        except ssl.SSLError:
            sock.close()
            raise  # Never try another endpoint to get around a TLS refusal.
        except OSError:
            sock.close()
        except BaseException:
            sock.close()
            raise
    raise ConnectionError("connexion TLS directe indisponible")


class FixedHTTPS(HTTPSConnection):
    def __init__(self, resolved, context):
        super().__init__(HOST, port=443, timeout=READ_TIMEOUT, context=context)
        self.resolved = resolved
        self.context = context

    def connect(self):
        self.sock = connect_tls(self.resolved, self.context)


def utc_stamp():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def decode_page(slug, payload, limit):
    require(slug in dict(SOURCES), "source non autorisee")
    require(type(payload) is bytes and 0 < len(payload) <= MAX_BYTES,
            "taille de reponse invalide")
    rows = json.loads(payload.decode("utf-8"), object_pairs_hook=unique_pairs,
                      parse_constant=invalid_constant)
    require(type(rows) is list and len(rows) <= limit,
            "pagination non respectee ou flux invalide")
    key_filter, val_filter = FILTERS[slug]
    seen = set()
    for row in rows:
        require(type(row) is dict, "offre non objet")
        key = row.get("id")
        require(type(key) in (str, int) and str(key).strip() and len(str(key)) <= 500,
                "identifiant d'offre invalide")
        require(str(key) not in seen, "identifiant duplique")
        seen.add(str(key))
        title = row.get("text")
        require(type(title) is str and title.strip() and len(title) <= 250,
                "titre d'offre invalide")
        categories = row.get("categories")
        require(type(categories) is dict and categories.get(key_filter) in val_filter,
                "filtre metier non respecte par le flux")
        url = row.get("hostedUrl")
        require(type(url) is str and len(url) <= 2000 and all(33 <= ord(c) != 127 for c in url)
                and "\\" not in url, "URL d'offre invalide")
        u = urlsplit(url)
        require(u.scheme == "https" and u.hostname == "jobs.lever.co"
                and not u.username and not u.password and u.port in (None, 443)
                and u.path.strip("/").split("/")[0].lower() == slug,
                "URL hors du board autorise")
    return rows


def encode_snapshot(slug, rows, observed_at):
    # Keep every field and every row; only JSON serialization changes. Original
    # response bytes and query/digest metadata are retained for independent review.
    raw = json.dumps({"version": 1, "source": "lever:global:" + slug,
                      "observed_at": observed_at, "payload": rows},
                     ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8") + b"\n"
    require(len(raw) <= MAX_BYTES and len(rows) <= MAX_OFFERS,
            "snapshot filtre complet au-dela des limites : aucun lot produit")
    return raw


class PageTooLarge(ReceiptRefused):
    pass


def fetch_page(slug, skip, limit, resolved, context):
    require(slug in dict(SOURCES) and type(skip) is int and 0 <= skip <= MAX_OFFERS
            and type(limit) is int and 1 <= limit <= PAGE_LIMIT, "requete hors politique")
    key, values = FILTERS[slug]
    path = f"/v0/postings/{slug}?" + urlencode(
        [("mode", "json"), *((key, value) for value in values),
         ("skip", skip), ("limit", limit)])
    conn = FixedHTTPS(resolved, context)
    try:
        conn.request("GET", path, headers={
            "Host": HOST, "Accept": "application/json", "Accept-Encoding": "identity",
            "User-Agent": "CareerOps-MVP-read-only/3.0", "Connection": "close"})
        with conn.getresponse() as response:
            require(response.status == 200, "HTTP non 200 : " + str(response.status))
            require(response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
                    == "application/json", "type de contenu non JSON")
            require(response.getheader("Content-Encoding", "identity").lower() == "identity",
                    "encodage de reponse inattendu")
            lengths = response.headers.get_all("Content-Length") or []
            transfer = response.headers.get_all("Transfer-Encoding") or []
            require(len(lengths) <= 1 and len(transfer) <= 1 and not (lengths and transfer),
                    "en-tetes de longueur ambigus")
            require(not transfer or transfer[0].strip().lower() == "chunked",
                    "encodage de transfert inattendu")
            length = lengths[0].strip() if lengths else None
            require(length is None or (length.isascii() and length.isdecimal() and len(length) <= 16),
                    "taille HTTP invalide")
            if length is not None and int(length) > MAX_BYTES:
                raise PageTooLarge("page HTTP trop volumineuse")
            payload = response.read(MAX_BYTES + 1)
            if len(payload) > MAX_BYTES:
                raise PageTooLarge("page HTTP trop volumineuse")
            require(length is None or len(payload) == int(length), "reponse incomplete")
        stamp = utc_stamp()
        rows = decode_page(slug, payload, limit)
        return rows, payload, stamp, path
    finally:
        conn.close()


def fetch(slug, resolved, context):
    rows = []
    pages = []
    ids = set()
    total_bytes = 0
    limit = PAGE_LIMIT
    requests = 0
    retried = False
    print(f"COLLECTE {slug} | filtre={FILTERS[slug][0]}:{','.join(FILTERS[slug][1])}", flush=True)
    while True:
        require(requests < MAX_REQUESTS_PER_SOURCE, "budget de requetes epuise")
        requests += 1
        try:
            page, payload, stamp, path = fetch_page(slug, len(rows), limit, resolved, context)
        except PageTooLarge:
            if limit == 1:
                raise
            limit = max(1, limit // 2)
            print(f"PAGE {slug} | taille excessive | nouvelle taille de page={limit}", flush=True)
            continue
        except TimeoutError:
            if retried:
                raise
            retried = True
            print(f"PAGE {slug} | delai depasse | une nouvelle tentative", flush=True)
            time.sleep(1)
            continue
        retried = False
        total_bytes += len(payload)
        require(total_bytes <= MAX_BYTES, "flux filtre complet au-dela de 2 Mio")
        require(len(rows) + len(page) <= MAX_OFFERS, "flux filtre complet au-dela de 500 offres")
        for row in page:
            key = str(row["id"])
            require(key not in ids, "doublon entre pages : flux instable, aucun lot")
            ids.add(key)
        # Do not stop on a short page; request the next offset until empty.
        pages.append((path, stamp, payload, len(page)))
        rows.extend(page)
        print(f"PAGE {slug} | HTTP=200 | offres={len(page)} | cumul={len(rows)}", flush=True)
        if not page:
            break
    observed = pages[0][1]  # Earliest successful page, conservative freshness.
    snapshot = encode_snapshot(slug, rows, observed)
    return snapshot, len(rows), observed, pages


