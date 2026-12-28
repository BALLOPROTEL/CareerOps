"""Private persistent review history. No submission transport, no live database writes."""
from base64 import b64decode, b64encode
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
from uuid import uuid4

from scripts.review_archive import MAX_PDF_BYTES, MAX_MESSAGE_BYTES, _AGE_RECIPIENT

MAX_PAYLOAD = 3 * 1024 * 1024


class VaultError(RuntimeError):
    pass


class AgeCipher:
    """Only the fixed age program and a service-owned identity are permitted."""
    def __init__(self, recipient, identity):
        self.identity = Path(identity)
        if not isinstance(recipient, str) or not _AGE_RECIPIENT.fullmatch(recipient):
            raise ValueError("Invalid archive recipient")
        info = self.identity.lstat()
        if (not self.identity.is_absolute() or not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o400
                or info.st_nlink != 1):
            raise PermissionError("Private archive identity required")
        self.recipient = recipient
        result = self._run(["/usr/bin/age-keygen", "-y", str(self.identity)], b"", 128)
        if result.decode("ascii").strip() != recipient:
            raise PermissionError("Archive identity mismatch")

    @staticmethod
    def _run(args, payload, maximum):
        try:
            result = subprocess.run(args, input=payload, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, check=False, timeout=30)
        except (OSError, subprocess.SubprocessError):
            raise VaultError("Document encryption unavailable") from None
        if result.returncode or not 0 < len(result.stdout) <= maximum:
            raise VaultError("Document encryption unavailable")
        return result.stdout

    def encrypt(self, raw):
        if not 0 < len(raw) <= MAX_PAYLOAD:
            raise ValueError("Invalid document size")
        result = self._run(["/usr/bin/age", "-e", "-r", self.recipient], raw, MAX_PAYLOAD + 65536)
        if not result.startswith(b"age-encryption.org/v1\n"):
            raise VaultError("Invalid archive")
        return result

    def decrypt(self, raw):
        if not 0 < len(raw) <= MAX_PAYLOAD + 65536 or not raw.startswith(b"age-encryption.org/v1\n"):
            raise VaultError("Invalid archive")
        return self._run(["/usr/bin/age", "-d", "-i", str(self.identity)], raw, MAX_PAYLOAD)


class ReviewVault:
    """SQLite stores bounded metadata and only age ciphertext for PDF/message.
    One directory, service UID, 0700, DB 0600. No user-supplied paths.
    """
    def __init__(self, directory, cipher):
        self.directory = Path(directory)
        info = self.directory.lstat()
        if (not self.directory.is_absolute() or not stat.S_ISDIR(info.st_mode)
                or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700):
            raise PermissionError("Private vault directory required")
        self.path = self.directory / "reviews.sqlite"
        if not self.path.exists():
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            os.close(fd)
        self.cipher = cipher
        with self._connect() as con:
            con.executescript("""
                CREATE TABLE IF NOT EXISTS approved_lots (
                    digest TEXT PRIMARY KEY, approved_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS drafts (
                    id TEXT PRIMARY KEY, source TEXT NOT NULL, external_id TEXT NOT NULL,
                    canonical TEXT NOT NULL UNIQUE, employer TEXT NOT NULL, title TEXT NOT NULL,
                    linked_url TEXT NOT NULL, created_at TEXT NOT NULL, day TEXT NOT NULL,
                    document_version INTEGER NOT NULL, score INTEGER NOT NULL,
                    cv_sha256 TEXT NOT NULL, message_sha256 TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('review','approved')),
                    ciphertext BLOB NOT NULL, UNIQUE(source,external_id)
                );
            """)

    def _connect(self):
        info = self.path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
            raise PermissionError("Private vault database required")
        con = sqlite3.connect(self.path, timeout=3)
        con.row_factory = sqlite3.Row
        return _ClosingConnection(con)

    def approve(self, digest, stamp):
        if not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise ValueError("Invalid lot identity")
        with self._connect() as con:
            con.execute("INSERT OR IGNORE INTO approved_lots VALUES (?,?)", (digest, stamp))

    def approval(self, digest):
        with self._connect() as con:
            row = con.execute("SELECT approved_at FROM approved_lots WHERE digest=?", (digest,)).fetchone()
        return row[0] if row else None

    def available(self, day):
        with self._connect() as con:
            count = con.execute("SELECT count(*) FROM drafts WHERE day=?", (day,)).fetchone()[0]
        return max(0, 10 - count)

    def known(self):
        with self._connect() as con:
            rows = con.execute("SELECT source,external_id,canonical FROM drafts").fetchall()
        return {(r[0],r[1]) for r in rows}, {r[2] for r in rows}

    def save(self, review, tenant, day, stamp):
        items = review.drafts
        if not 1 <= len(items) <= 10:
            raise VaultError("Aucun brouillon admissible")
        records = []
        for item in items:
            b, o = item.bundle, item.plan.offer
            message = b.message.subject + "\n" + b.message.body
            if (not 0 < len(b.pdf) <= MAX_PDF_BYTES or len(message.encode()) > MAX_MESSAGE_BYTES
                    or sha256(b.pdf).hexdigest() != b.cv_sha256
                    or sha256(message.encode()).hexdigest() != b.message_sha256
                    or b.requires_review is not True or b.applications_sent != 0):
                raise ValueError("Invalid draft")
            encrypted = self.cipher.encrypt(json.dumps({
                "pdf": b64encode(b.pdf).decode("ascii"),
                "subject": b.message.subject, "body": b.message.body
            }, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode())
            records.append((uuid4().hex,o.source,o.external_id,o.canonical_key(tenant),o.employer,o.title,
                            o.url,stamp,day,b.documentary_version,item.plan.qualification.score,
                            b.cv_sha256,b.message_sha256,"review",encrypted))
        try:
            with self._connect() as con:
                con.execute("BEGIN IMMEDIATE")
                count = con.execute("SELECT count(*) FROM drafts WHERE day=?", (day,)).fetchone()[0]
                if count + len(records) > 10:
                    raise VaultError("Limite quotidienne de 10 brouillons atteinte")
                con.executemany("INSERT INTO drafts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", records)
        except sqlite3.IntegrityError:
            raise VaultError("Un CV de cette offre existe déjà") from None
        return len(records)

    def history(self, *, limit=100):
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("Invalid limit")
        with self._connect() as con:
            rows = con.execute("""SELECT id,source,external_id,employer,title,linked_url,created_at,
                document_version,score,status FROM drafts ORDER BY created_at DESC,id DESC LIMIT ?""",
                               (limit,)).fetchall()
        return [dict(r) for r in rows]

    def statistics(self, day):
        with self._connect() as con:
            row = con.execute("""SELECT count(*),coalesce(sum(status='approved'),0),
                coalesce(sum(day=?),0) FROM drafts""", (day,)).fetchone()
            series = con.execute("SELECT day,count(*) FROM drafts GROUP BY day ORDER BY day DESC LIMIT 30").fetchall()
        return {"drafts":row[0],"approved":row[1],"today":row[2],"sent":0,"days":[tuple(r) for r in series]}

    def approve_draft(self, identity):
        self._id(identity)
        with self._connect() as con:
            if con.execute("UPDATE drafts SET status='approved' WHERE id=?", (identity,)).rowcount != 1:
                raise KeyError("Unknown draft")

    @staticmethod
    def _id(identity):
        if not isinstance(identity,str) or not re.fullmatch(r"[a-f0-9]{32}",identity):
            raise KeyError("Unknown draft")

    def get(self, identity):
        self._id(identity)
        with self._connect() as con:
            row = con.execute("SELECT * FROM drafts WHERE id=?", (identity,)).fetchone()
        if row is None:
            raise KeyError("Unknown draft")
        raw = self.cipher.decrypt(bytes(row["ciphertext"]))
        data = json.loads(raw.decode("utf-8"))
        if set(data) != {"pdf","subject","body"}:
            raise VaultError("Invalid document archive")
        pdf = b64decode(data["pdf"],validate=True)
        if (not pdf.startswith(b"%PDF-") or len(pdf)>MAX_PDF_BYTES
                or sha256(pdf).hexdigest()!=row["cv_sha256"]
                or sha256((data["subject"]+"\n"+data["body"]).encode()).hexdigest()!=row["message_sha256"]):
            raise VaultError("Invalid document integrity")
        return {"pdf":pdf,"subject":data["subject"],"body":data["body"],"title":row["title"]}


class _ClosingConnection:
    def __init__(self, connection):
        self.connection = connection
    def __enter__(self):
        return self.connection.__enter__()
    def __exit__(self, kind, value, trace):
        try:
            return self.connection.__exit__(kind,value,trace)
        finally:
            self.connection.close()
