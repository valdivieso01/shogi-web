"""
Dojo Shogi Online - Database Layer
Supports PostgreSQL (Neon / Supabase via DATABASE_URL) and fallback to local SQLite (shogi.db).
"""

import json
import os
import sqlite3
import time
from typing import Any, Dict, List, Optional, Tuple

DATABASE_URL = (
    os.environ.get("DATABASE_URL")
    or os.environ.get("POSTGRES_URL")
    or os.environ.get("STORAGE_URL")
    or os.environ.get("POSTGRES_PRISMA_URL")
    or os.environ.get("STORAGE_DATABASE_URL")
    or os.environ.get("POSTGRES_URL_NON_POOLING")
    or ""
)

_IS_SERVERLESS_PROD = bool(os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))
_IS_POSTGRES = False
_PG_MODULE = None

if DATABASE_URL and (DATABASE_URL.startswith("postgres://") or DATABASE_URL.startswith("postgresql://")):
    # Try importing psycopg2 or pg8000
    try:
        import psycopg2
        import psycopg2.extras
        _PG_MODULE = "psycopg2"
        _IS_POSTGRES = True
    except ImportError:
        try:
            import pg8000.dbapi
            _PG_MODULE = "pg8000"
            _IS_POSTGRES = True
        except ImportError:
            _IS_POSTGRES = False

if _IS_SERVERLESS_PROD and not _IS_POSTGRES:
    raise RuntimeError(
        "FATAL: Running in Vercel/Serverless production without a valid PostgreSQL DATABASE_URL / POSTGRES_URL configured."
    )

# Local SQLite database path (only used in local development outside Vercel)
SQLITE_PATH = os.path.join(os.path.dirname(__file__), "shogi.db")


def get_connection():
    if _IS_POSTGRES:
        url = DATABASE_URL
        if url.startswith("postgres://"):
            url = url.replace("postgres://", "postgresql://", 1)
        if _PG_MODULE == "psycopg2":
            import psycopg2
            return psycopg2.connect(url)
        elif _PG_MODULE == "pg8000":
            import pg8000.dbapi
            import urllib.parse
            import ssl
            p = urllib.parse.urlparse(url)
            use_ssl = "neon.tech" in (p.hostname or "") or "sslmode=require" in url
            ssl_ctx = ssl.create_default_context() if use_ssl else None
            return pg8000.dbapi.connect(
                user=p.username,
                password=p.password,
                host=p.hostname,
                port=p.port or 5432,
                database=p.path.lstrip("/"),
                ssl_context=ssl_ctx,
            )
    if _IS_SERVERLESS_PROD:
        raise RuntimeError("FATAL: SQLite fallback is disabled in Vercel production.")
    conn = sqlite3.connect(SQLITE_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _run_query(query: str, params: tuple = (), fetch_one: bool = False, fetch_all: bool = False, commit: bool = True):
    conn = get_connection()
    try:
        cur = conn.cursor()
        q = query
        if _IS_POSTGRES:
            q = query.replace("?", "%s")
        cur.execute(q, params)
        result = None
        if fetch_one:
            row = cur.fetchone()
            if row:
                if hasattr(cur, "description") and cur.description:
                    cols = [d[0] for d in cur.description]
                    result = dict(zip(cols, row))
                else:
                    result = dict(row)
        elif fetch_all:
            rows = cur.fetchall()
            if hasattr(cur, "description") and cur.description:
                cols = [d[0] for d in cur.description]
                result = [dict(zip(cols, r)) for r in rows]
            else:
                result = [dict(r) for r in rows]
        if commit:
            conn.commit()
        cur.close()
        return result
    finally:
        conn.close()


def init_db():
    try:
        conn = get_connection()
        try:
            cur = conn.cursor()
            if _IS_POSTGRES:
                cur.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id SERIAL PRIMARY KEY,
                    google_id VARCHAR(128) UNIQUE NOT NULL,
                    email VARCHAR(255),
                    name VARCHAR(128) NOT NULL,
                    picture VARCHAR(512),
                    rating INTEGER DEFAULT 1200,
                    wins INTEGER DEFAULT 0,
                    losses INTEGER DEFAULT 0,
                    draws INTEGER DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS matches (
                    id SERIAL PRIMARY KEY,
                    room_code VARCHAR(32),
                    sente_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    gote_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    sente_name VARCHAR(128) NOT NULL,
                    gote_name VARCHAR(128) NOT NULL,
                    sente_picture VARCHAR(512),
                    gote_picture VARCHAR(512),
                    winner_color VARCHAR(16) NOT NULL,
                    winner_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    end_reason VARCHAR(64),
                    move_count INTEGER DEFAULT 0,
                    story_chapter INTEGER DEFAULT NULL,
                    played_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token VARCHAR(64) PRIMARY KEY,
                    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS active_rooms (
                    room_code VARCHAR(32) PRIMARY KEY,
                    state_json TEXT NOT NULL,
                    updated_at DOUBLE PRECISION NOT NULL
                );
                """)
                try:
                    cur.execute("ALTER TABLE matches ADD COLUMN IF NOT EXISTS story_chapter INTEGER DEFAULT NULL;")
                except Exception:
                    pass
                try:
                    cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS story_chapters_completed TEXT DEFAULT '[]';")
                except Exception:
                    pass
            else:
                cur.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    google_id TEXT UNIQUE NOT NULL,
                    email TEXT,
                    name TEXT NOT NULL,
                    picture TEXT,
                    rating INTEGER DEFAULT 1200,
                    wins INTEGER DEFAULT 0,
                    losses INTEGER DEFAULT 0,
                    draws INTEGER DEFAULT 0,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                );
                """)
                cur.execute("""
                CREATE TABLE IF NOT EXISTS matches (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    room_code TEXT,
                    sente_user_id INTEGER,
                    gote_user_id INTEGER,
                    sente_name TEXT NOT NULL,
                    gote_name TEXT NOT NULL,
                    sente_picture TEXT,
                    gote_picture TEXT,
                    winner_color TEXT NOT NULL,
                    winner_user_id INTEGER,
                    end_reason TEXT,
                    move_count INTEGER DEFAULT 0,
                    story_chapter INTEGER DEFAULT NULL,
                    played_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (sente_user_id) REFERENCES users(id),
                    FOREIGN KEY (gote_user_id) REFERENCES users(id),
                    FOREIGN KEY (winner_user_id) REFERENCES users(id)
                );
                """)
                try:
                    cur.execute("ALTER TABLE matches ADD COLUMN story_chapter INTEGER DEFAULT NULL;")
                except Exception:
                    pass
                try:
                    cur.execute("ALTER TABLE users ADD COLUMN story_chapters_completed TEXT DEFAULT '[]';")
                except Exception:
                    pass
                cur.execute("""
                CREATE TABLE IF NOT EXISTS sessions (
                    token TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users(id)
                );
                """)
                cur.execute("""
                CREATE TABLE IF NOT EXISTS active_rooms (
                    room_code TEXT PRIMARY KEY,
                    state_json TEXT NOT NULL,
                    updated_at REAL NOT NULL
                );
                """)
            conn.commit()
            cur.close()
        finally:
            conn.close()
    except Exception as exc:
        if _IS_SERVERLESS_PROD:
            raise RuntimeError(f"FATAL: PostgreSQL initialization failed in production: {exc}") from exc
        print(f"[database] init_db notice: {exc}")


def upsert_user(google_id: str, email: str, name: str, picture: str) -> Dict[str, Any]:
    """Insert or update user upon Google sign in and return user profile dict."""
    user = _run_query(
        "SELECT * FROM users WHERE google_id = ?",
        (google_id,),
        fetch_one=True
    )
    if user:
        _run_query(
            "UPDATE users SET name = ?, picture = ?, email = ? WHERE google_id = ?",
            (name, picture, email, google_id)
        )
        user["name"] = name
        user["picture"] = picture
        user["email"] = email
        return user
    else:
        _run_query(
            "INSERT INTO users (google_id, email, name, picture, rating, wins, losses, draws) VALUES (?, ?, ?, ?, 1200, 0, 0, 0)",
            (google_id, email, name, picture)
        )
        return _run_query(
            "SELECT * FROM users WHERE google_id = ?",
            (google_id,),
            fetch_one=True
        )


def get_user_by_id(user_id: int) -> Optional[Dict[str, Any]]:
    return _run_query("SELECT * FROM users WHERE id = ?", (user_id,), fetch_one=True)


_STORY_BOSS_MATCH_PATTERNS = (
    (1, "ashigaru"),
    (2, "hattori"),
    (2, "hanzo"),
    (2, "hanzō"),
    (3, "takeda"),
    (3, "shingen"),
    (4, "nobunaga"),
    (5, "ohashi"),
    (5, "ōhashi"),
    (5, "sokei"),
    (5, "sōkei"),
)


def get_user_story_progress(user_id: int) -> List[int]:
    """
    Returns sorted list of Story Mode chapters (1..5) defeated by this user.
    Combines `users.story_chapters_completed` with historical victories in `matches`
    so progress is preserved across domains, browsers, and devices.
    """
    chapters = set()
    user_row = _run_query(
        "SELECT story_chapters_completed FROM users WHERE id = ?",
        (user_id,),
        fetch_one=True,
    )
    if user_row and user_row.get("story_chapters_completed"):
        try:
            raw = json.loads(user_row["story_chapters_completed"])
            if isinstance(raw, list):
                for c in raw:
                    if isinstance(c, int) and 1 <= c <= 5:
                        chapters.add(c)
        except Exception:
            pass

    match_rows = (
        _run_query(
            """
            SELECT story_chapter, gote_name
            FROM matches
            WHERE (sente_user_id = ? OR winner_user_id = ?)
              AND winner_color = 'negro'
            """,
            (user_id, user_id),
            fetch_all=True,
        )
        or []
    )
    for m in match_rows:
        sc = m.get("story_chapter")
        if sc is not None:
            try:
                sc_int = int(sc)
                if 1 <= sc_int <= 5:
                    chapters.add(sc_int)
                    continue
            except (ValueError, TypeError):
                pass
        gote_lower = (m.get("gote_name") or "").lower()
        for ch_num, needle in _STORY_BOSS_MATCH_PATTERNS:
            if needle in gote_lower:
                chapters.add(ch_num)
                break

    return sorted(chapters)


def sync_user_story_progress(user_id: int, extra_chapters: List[int]) -> List[int]:
    """Merges client/new completed chapters with DB history and persists on `users`."""
    merged = set(get_user_story_progress(user_id))
    for c in extra_chapters or []:
        try:
            c_int = int(c)
            if 1 <= c_int <= 5:
                merged.add(c_int)
        except (ValueError, TypeError):
            pass
    ordered = sorted(merged)
    _run_query(
        "UPDATE users SET story_chapters_completed = ? WHERE id = ?",
        (json.dumps(ordered), user_id),
    )
    return ordered


def calculate_elo(rating_a: int, rating_b: int, score_a: float, k: int = 32) -> Tuple[int, int]:
    """
    Standard Elo rating calculation.
    score_a: 1.0 (win), 0.5 (draw), 0.0 (loss).
    Returns (new_rating_a, new_rating_b).
    """
    expected_a = 1.0 / (1.0 + 10.0 ** ((rating_b - rating_a) / 400.0))
    expected_b = 1.0 - expected_a
    new_a = int(round(rating_a + k * (score_a - expected_a)))
    new_b = int(round(rating_b + k * ((1.0 - score_a) - expected_b)))
    return max(100, new_a), max(100, new_b)


def record_match(
    room_code: str,
    sente_user: Optional[Dict[str, Any]],
    gote_user: Optional[Dict[str, Any]],
    sente_name: str,
    gote_name: str,
    winner_color: str,
    end_reason: str,
    move_count: int,
    story_chapter: Optional[int] = None,
    gote_picture_override: str = "",
) -> Optional[Dict[str, Any]]:
    """
    Records a match (PvP registered, PvP guest, or Story Mode campaign).
    If players are registered, updates wins, losses and Elo ratings.
    If players are guests (unregistered) or playing Story Mode, records the match row for global, guest & story statistics.
    """
    sente_id = sente_user.get("id") if sente_user else None
    gote_id = gote_user.get("id") if gote_user else None

    sente_pic = sente_user.get("picture") if sente_user else ""
    gote_pic = gote_picture_override or (gote_user.get("picture") if gote_user else "")

    winner_id = None
    if winner_color == "negro":
        winner_id = sente_id
    elif winner_color == "blanco":
        winner_id = gote_id

    # Update stats & Elo only when at least one player is registered
    if sente_id and gote_id:
        # Both registered: calculate Elo delta
        s_score = 1.0 if winner_color == "negro" else (0.5 if winner_color == "tablas" else 0.0)
        new_s_rating, new_g_rating = calculate_elo(sente_user.get("rating", 1200), gote_user.get("rating", 1200), s_score)
        if winner_color == "negro":
            _run_query("UPDATE users SET rating = ?, wins = wins + 1 WHERE id = ?", (new_s_rating, sente_id))
            _run_query("UPDATE users SET rating = ?, losses = losses + 1 WHERE id = ?", (new_g_rating, gote_id))
        elif winner_color == "blanco":
            _run_query("UPDATE users SET rating = ?, losses = losses + 1 WHERE id = ?", (new_s_rating, sente_id))
            _run_query("UPDATE users SET rating = ?, wins = wins + 1 WHERE id = ?", (new_g_rating, gote_id))
        else:
            _run_query("UPDATE users SET rating = ?, draws = draws + 1 WHERE id = ?", (new_s_rating, sente_id))
            _run_query("UPDATE users SET rating = ?, draws = draws + 1 WHERE id = ?", (new_g_rating, gote_id))
    elif sente_id and not gote_id:
        # Sente is registered vs guest or Story Boss
        if winner_color == "negro":
            _run_query("UPDATE users SET wins = wins + 1, rating = rating + 8 WHERE id = ?", (sente_id,))
        elif winner_color == "blanco":
            _run_query("UPDATE users SET losses = losses + 1, rating = GREATEST(100, rating - 8) WHERE id = ?" if _IS_POSTGRES else "UPDATE users SET losses = losses + 1, rating = MAX(100, rating - 8) WHERE id = ?", (sente_id,))
        else:
            _run_query("UPDATE users SET draws = draws + 1 WHERE id = ?", (sente_id,))
    elif gote_id and not sente_id:
        # Gote is registered vs guest
        if winner_color == "blanco":
            _run_query("UPDATE users SET wins = wins + 1, rating = rating + 8 WHERE id = ?", (gote_id,))
        elif winner_color == "negro":
            _run_query("UPDATE users SET losses = losses + 1, rating = GREATEST(100, rating - 8) WHERE id = ?" if _IS_POSTGRES else "UPDATE users SET losses = losses + 1, rating = MAX(100, rating - 8) WHERE id = ?", (gote_id,))
        else:
            _run_query("UPDATE users SET draws = draws + 1 WHERE id = ?", (gote_id,))

    # Insert match row (works for registered, guest, and story matches alike)
    _run_query("""
    INSERT INTO matches (
        room_code, sente_user_id, gote_user_id,
        sente_name, gote_name, sente_picture, gote_picture,
        winner_color, winner_user_id, end_reason, move_count, story_chapter
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        room_code, sente_id, gote_id,
        sente_name, gote_name, sente_pic, gote_pic,
        winner_color, winner_id, end_reason, move_count, story_chapter
    ))

    if sente_id and story_chapter and winner_color == "negro":
        try:
            sync_user_story_progress(sente_id, [int(story_chapter)])
        except Exception as e:
            print(f"[DB Warning] sync_user_story_progress: {e}")

    return {
        "recorded": True,
        "winner_color": winner_color,
        "winner_user_id": winner_id,
        "is_guest": not bool(sente_id or gote_id),
        "story_chapter": story_chapter,
    }


def get_leaderboard(limit: int = 15) -> List[Dict[str, Any]]:
    """Returns top players ordered by rating and wins."""
    query = """
    SELECT id, name, picture, rating, wins, losses, draws,
           (wins + losses + draws) AS total_games,
           CASE WHEN (wins + losses) > 0
                THEN ROUND((wins * 100.0) / (wins + losses), 1)
                ELSE 0.0 END AS win_rate
    FROM users
    WHERE (wins + losses + draws) > 0
    ORDER BY rating DESC, wins DESC
    LIMIT ?
    """
    return _run_query(query, (limit,), fetch_all=True) or []


def get_recent_matches(limit: int = 10) -> List[Dict[str, Any]]:
    """Returns recent recorded matches (registered competitive and Story Mode chapters) on public lobby."""
    query = """
    SELECT m.id, m.room_code, m.sente_name, m.gote_name,
           m.sente_picture, m.gote_picture, m.winner_color,
           m.winner_user_id, m.end_reason, m.move_count, m.story_chapter, m.played_at,
           CASE WHEN m.winner_color = 'negro' THEN m.sente_name
                WHEN m.winner_color = 'blanco' THEN m.gote_name
                ELSE 'Tablas' END AS winner_name
    FROM matches m
    WHERE (m.sente_user_id IS NOT NULL OR m.gote_user_id IS NOT NULL OR m.story_chapter IS NOT NULL)
    ORDER BY m.id DESC
    LIMIT ?
    """
    return _run_query(query, (limit,), fetch_all=True) or []


def save_session(token: str, user_id: int):
    """Persists auth token so sessions survive serverless cold starts."""
    if _IS_POSTGRES:
        _run_query(
            "INSERT INTO sessions (token, user_id) VALUES (?, ?) ON CONFLICT (token) DO UPDATE SET user_id = EXCLUDED.user_id",
            (token, user_id),
        )
    else:
        _run_query("INSERT OR REPLACE INTO sessions (token, user_id) VALUES (?, ?)", (token, user_id))


def get_user_by_session(token: str) -> Optional[Dict[str, Any]]:
    """Retrieves user profile associated with a session token."""
    query = """
    SELECT u.id, u.google_id, u.email, u.name, u.picture, u.rating, u.wins, u.losses, u.draws, u.created_at
    FROM users u
    JOIN sessions s ON u.id = s.user_id
    WHERE s.token = ?
    """
    return _run_query(query, (token,), fetch_one=True)


def delete_session(token: str):
    """Removes a session token on logout."""
    _run_query("DELETE FROM sessions WHERE token = ?", (token,))


def get_admin_overview() -> Dict[str, Any]:
    """Calculates all key metrics and statistics for the Admin Dashboard."""
    users_cnt = (_run_query("SELECT COUNT(*) AS cnt FROM users", fetch_one=True) or {}).get("cnt", 0)
    total_matches_cnt = (_run_query("SELECT COUNT(*) AS cnt FROM matches", fetch_one=True) or {}).get("cnt", 0)
    reg_matches_cnt = (_run_query("SELECT COUNT(*) AS cnt FROM matches WHERE sente_user_id IS NOT NULL OR gote_user_id IS NOT NULL", fetch_one=True) or {}).get("cnt", 0)
    guest_matches_cnt = (_run_query("SELECT COUNT(*) AS cnt FROM matches WHERE sente_user_id IS NULL AND gote_user_id IS NULL", fetch_one=True) or {}).get("cnt", 0)
    story_matches_cnt = (_run_query("SELECT COUNT(*) AS cnt FROM matches WHERE story_chapter IS NOT NULL", fetch_one=True) or {}).get("cnt", 0)
    story_wins_cnt = (_run_query("SELECT COUNT(*) AS cnt FROM matches WHERE story_chapter IS NOT NULL AND winner_color = 'negro'", fetch_one=True) or {}).get("cnt", 0)
    story_losses_cnt = (_run_query("SELECT COUNT(*) AS cnt FROM matches WHERE story_chapter IS NOT NULL AND winner_color = 'blanco'", fetch_one=True) or {}).get("cnt", 0)

    # Global stats
    sente_wins = (_run_query("SELECT COUNT(*) AS cnt FROM matches WHERE winner_color = 'negro'", fetch_one=True) or {}).get("cnt", 0)
    gote_wins = (_run_query("SELECT COUNT(*) AS cnt FROM matches WHERE winner_color = 'blanco'", fetch_one=True) or {}).get("cnt", 0)
    draws = (_run_query("SELECT COUNT(*) AS cnt FROM matches WHERE winner_color = 'tablas'", fetch_one=True) or {}).get("cnt", 0)
    checkmate = (_run_query("SELECT COUNT(*) AS cnt FROM matches WHERE end_reason = 'checkmate'", fetch_one=True) or {}).get("cnt", 0)
    resignation = (_run_query("SELECT COUNT(*) AS cnt FROM matches WHERE end_reason = 'resignation'", fetch_one=True) or {}).get("cnt", 0)
    avg_moves_row = _run_query("SELECT AVG(move_count) AS avg_m FROM matches", fetch_one=True) or {}
    avg_moves = round(float(avg_moves_row.get("avg_m") or 0), 1)

    # Guest specific stats
    guest_sente = (_run_query("SELECT COUNT(*) AS cnt FROM matches WHERE (sente_user_id IS NULL AND gote_user_id IS NULL) AND winner_color = 'negro'", fetch_one=True) or {}).get("cnt", 0)
    guest_gote = (_run_query("SELECT COUNT(*) AS cnt FROM matches WHERE (sente_user_id IS NULL AND gote_user_id IS NULL) AND winner_color = 'blanco'", fetch_one=True) or {}).get("cnt", 0)
    guest_avg_moves_row = _run_query("SELECT AVG(move_count) AS avg_m FROM matches WHERE sente_user_id IS NULL AND gote_user_id IS NULL", fetch_one=True) or {}
    guest_avg_moves = round(float(guest_avg_moves_row.get("avg_m") or 0), 1)

    return {
        "total_users": users_cnt,
        "total_matches": total_matches_cnt,
        "registered_matches": reg_matches_cnt,
        "guest_matches": guest_matches_cnt,
        "story_matches": story_matches_cnt,
        "story_wins": story_wins_cnt,
        "story_losses": story_losses_cnt,
        "sente_wins": sente_wins,
        "gote_wins": gote_wins,
        "draws": draws,
        "checkmate_count": checkmate,
        "resignation_count": resignation,
        "avg_moves": avg_moves,
        "guest_sente_wins": guest_sente,
        "guest_gote_wins": guest_gote,
        "guest_avg_moves": guest_avg_moves,
    }


def get_admin_matches(limit: int = 100, offset: int = 0, filter_type: str = "all") -> List[Dict[str, Any]]:
    """Returns detailed historical match records for Admin analysis."""
    where_clause = ""
    if filter_type == "registered":
        where_clause = "WHERE (m.sente_user_id IS NOT NULL OR m.gote_user_id IS NOT NULL)"
    elif filter_type == "guest":
        where_clause = "WHERE (m.sente_user_id IS NULL AND m.gote_user_id IS NULL)"
    elif filter_type == "story":
        where_clause = "WHERE m.story_chapter IS NOT NULL"

    query = f"""
    SELECT m.id, m.room_code, m.sente_name, m.gote_name,
           m.sente_user_id, m.gote_user_id,
           m.sente_picture, m.gote_picture, m.winner_color,
           m.winner_user_id, m.end_reason, m.move_count, m.story_chapter, m.played_at,
           CASE WHEN m.winner_color = 'negro' THEN m.sente_name
                WHEN m.winner_color = 'blanco' THEN m.gote_name
                ELSE 'Tablas' END AS winner_name,
           CASE WHEN (m.sente_user_id IS NOT NULL OR m.gote_user_id IS NOT NULL)
                THEN 1 ELSE 0 END AS is_registered
    FROM matches m
    {where_clause}
    ORDER BY m.id DESC
    LIMIT ? OFFSET ?
    """
    return _run_query(query, (limit, offset), fetch_all=True) or []


def get_admin_users(limit: int = 100, offset: int = 0) -> List[Dict[str, Any]]:
    """Returns complete list of registered users for Admin overview."""
    query = """
    SELECT id, google_id, email, name, picture, rating, wins, losses, draws,
           (wins + losses + draws) AS total_games,
           CASE WHEN (wins + losses) > 0
                THEN ROUND((wins * 100.0) / (wins + losses), 1)
                ELSE 0.0 END AS win_rate,
           created_at, updated_at
    FROM users
    ORDER BY id DESC
    LIMIT ? OFFSET ?
    """
    return _run_query(query, (limit, offset), fetch_all=True) or []


def save_active_room(room_code: str, state_dict: Dict[str, Any], updated_at: float):
    """Persists active GameRoom state so Vercel serverless instances share rooms without 404s."""
    try:
        payload = json.dumps(state_dict, default=str)
        if _IS_POSTGRES:
            _run_query(
                """
                INSERT INTO active_rooms (room_code, state_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT (room_code) DO UPDATE
                SET state_json = EXCLUDED.state_json, updated_at = EXCLUDED.updated_at
                """,
                (room_code, payload, float(updated_at)),
            )
        else:
            _run_query(
                "INSERT OR REPLACE INTO active_rooms (room_code, state_json, updated_at) VALUES (?, ?, ?)",
                (room_code, payload, float(updated_at)),
            )
    except Exception as exc:
        print(f"[database] save_active_room error for {room_code}: {exc}")


def load_active_room(room_code: str) -> Optional[Dict[str, Any]]:
    """Loads persisted GameRoom state from database when a serverless worker does not have it in RAM."""
    try:
        row = _run_query(
            "SELECT state_json FROM active_rooms WHERE room_code = ?",
            (room_code,),
            fetch_one=True,
        )
        if row and row.get("state_json"):
            return json.loads(row["state_json"])
    except Exception as exc:
        print(f"[database] load_active_room error for {room_code}: {exc}")
    return None


def delete_active_room(room_code: str):
    """Removes an expired or closed room from active_rooms."""
    try:
        _run_query("DELETE FROM active_rooms WHERE room_code = ?", (room_code,))
    except Exception:
        pass


def cleanup_old_active_rooms(cutoff_timestamp: float):
    """Deletes rooms older than cutoff_timestamp."""
    try:
        _run_query("DELETE FROM active_rooms WHERE updated_at < ?", (float(cutoff_timestamp),))
    except Exception:
        pass
