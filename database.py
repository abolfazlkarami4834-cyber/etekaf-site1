import os

import turso_serverless


DEFAULT_SETTINGS = {
    "capacity": "150",
    "registration_open": "1",
    "event_title": "اعتکاف دخترانه",
    "event_date": "",
    "event_location": "",
    "fee": "",
    "contact_name": "",
    "contact_phone": "",
    "ita_link": "",
    "about_text": "",
}


def _dict_row(cursor, row):
    return {
        column[0]: row[index]
        for index, column in enumerate(cursor.description or ())
    }


def get_db():
    url = os.environ.get("TURSO_DATABASE_URL")
    token = os.environ.get("TURSO_AUTH_TOKEN")

    if not url or not token:
        raise ValueError(
            "TURSO_DATABASE_URL and TURSO_AUTH_TOKEN environment variables must be set."
        )

    conn = turso_serverless.connect(url, auth_token=token)
    conn.row_factory = _dict_row
    return conn


def init_db():
    db = get_db()
    try:
        cursor = db.cursor()
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS registrations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name TEXT NOT NULL,
                father_name TEXT NOT NULL,
                national_code TEXT NOT NULL,
                birth_date TEXT NOT NULL,
                grade TEXT NOT NULL,
                school TEXT NOT NULL,
                phone TEXT NOT NULL,
                address TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'در انتظار پرداخت',
                created_at TEXT NOT NULL
            )
            """
        )
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY NOT NULL,
                value TEXT NOT NULL
            )
            """
        )
        cursor.execute(
            """
            SELECT COUNT(*) AS duplicates
            FROM (
                SELECT national_code
                FROM registrations
                WHERE status != 'لغو شده'
                GROUP BY national_code
                HAVING COUNT(*) > 1
            )
            """
        )
        if cursor.fetchone()["duplicates"]:
            raise RuntimeError(
                "Duplicate active national codes exist; resolve them before startup."
            )
        cursor.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS
                idx_registrations_active_national_code
            ON registrations (national_code)
            WHERE status != 'لغو شده'
            """
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_registrations_status "
            "ON registrations (status)"
        )
        cursor.executemany(
            "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
            DEFAULT_SETTINGS.items(),
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
