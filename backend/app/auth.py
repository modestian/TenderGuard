import hashlib, hmac, re, secrets, sqlite3, time, uuid
from contextlib import closing
from pathlib import Path
from threading import Lock

COOKIE_NAME = "tender_session"
SESSION_TTL = 30 * 24 * 3600
PBKDF2_ITERATIONS = 120_000
USERNAME_RE = re.compile(r"^[\w.\-]{2,32}$", re.UNICODE)
_INIT_LOCK = Lock()
_INITIALIZED = set()


class AuthError(ValueError):
    pass


class UsernameTaken(AuthError):
    pass


def _connect(db_path):
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(db_path):
    key = str(Path(db_path).resolve())
    if key in _INITIALIZED:
        return
    with _INIT_LOCK:
        if key in _INITIALIZED:
            return
        with closing(_connect(db_path)) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    password_hash TEXT NOT NULL,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
                CREATE INDEX IF NOT EXISTS idx_sessions_expires ON sessions(expires_at);
                """
            )
            conn.commit()
        _INITIALIZED.add(key)


def _hash_password(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def _verify_password(password, stored):
    try:
        scheme, iterations, salt_hex, digest_hex = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iterations))
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def _validate_credentials(username, password):
    name = (username or "").strip()
    if not USERNAME_RE.fullmatch(name):
        raise AuthError("账号需为 2-32 位字母、数字、中文、下划线、点或短横线")
    if not password or len(password) < 6 or len(password) > 128:
        raise AuthError("密码长度需为 6-128 位")
    return name


def _public_user(row):
    return {"id": row["id"], "username": row["username"]}


def register_user(db_path, username, password):
    init_db(db_path)
    name = _validate_credentials(username, password)
    user_id = uuid.uuid4().hex[:12]
    now = time.time()
    try:
        with closing(_connect(db_path)) as conn:
            conn.execute(
                "INSERT INTO users(id, username, password_hash, created_at) VALUES (?, ?, ?, ?)",
                (user_id, name, _hash_password(password), now),
            )
            conn.commit()
    except sqlite3.IntegrityError:
        raise UsernameTaken("账号已存在，请更换账号或直接登录")
    return {"id": user_id, "username": name}


def authenticate_user(db_path, username, password):
    init_db(db_path)
    name = (username or "").strip()
    if not name or not password:
        return None
    with closing(_connect(db_path)) as conn:
        row = conn.execute(
            "SELECT id, username, password_hash FROM users WHERE username = ?", (name,)
        ).fetchone()
    if not row or not _verify_password(password, row["password_hash"]):
        return None
    return _public_user(row)


def _token_hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session(db_path, user_id):
    init_db(db_path)
    token = secrets.token_urlsafe(32)
    now = time.time()
    with closing(_connect(db_path)) as conn:
        conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
        conn.execute(
            "INSERT INTO sessions(token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (_token_hash(token), user_id, now, now + SESSION_TTL),
        )
        conn.commit()
    return token


def get_session_user(db_path, token):
    if not token:
        return None
    init_db(db_path)
    now = time.time()
    digest = _token_hash(token)
    with closing(_connect(db_path)) as conn:
        row = conn.execute(
            """
            SELECT u.id, u.username, s.expires_at
            FROM sessions s JOIN users u ON u.id = s.user_id
            WHERE s.token_hash = ?
            """,
            (digest,),
        ).fetchone()
        if not row:
            return None
        if row["expires_at"] <= now:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (digest,))
            conn.commit()
            return None
    return {"id": row["id"], "username": row["username"]}


def delete_session(db_path, token):
    if not token:
        return
    init_db(db_path)
    with closing(_connect(db_path)) as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))
        conn.commit()


def list_user_ids(db_path):
    init_db(db_path)
    with closing(_connect(db_path)) as conn:
        return [row["id"] for row in conn.execute("SELECT id FROM users").fetchall()]
