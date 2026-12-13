import sqlite3, os

DB_PATH = os.path.join(os.path.dirname(__file__), "retakaf.sqlite3")


def get_db():
    db = sqlite3.connect(DB_PATH, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA foreign_keys=ON")
    return db


def init_db():
    db = get_db()
    db.execute("""CREATE TABLE IF NOT EXISTS registrations (
      id INTEGER PRIMARY KEY AUTOINCREMENT, full_name TEXT NOT NULL, father_name TEXT NOT NULL,
      national_code TEXT NOT NULL, birth_date TEXT NOT NULL, grade TEXT NOT NULL, school TEXT NOT NULL,
      phone TEXT NOT NULL, address TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'در انتظار پرداخت',
      created_at TEXT NOT NULL)""")
    db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    defaults = {
      "capacity": "150", "registration_open": "1", "event_title": "اعتکاف دخترانه",
      "event_date": "تاریخ مراسم به‌زودی اعلام می‌شود",
      "event_location": "محل برگزاری به‌زودی اعلام می‌شود",
      "fee": "جهت اطلاع از هزینه تماس بگیرید", "contact_name": "صادقی",
      "contact_phone": "۰۹۹۰۱۶۰۶۹۴۷", "ita_link": "",
      "about_text": "فرصتی برای آرامش، خلوت با خدا و شروعی دوباره"
    }
    for k, v in defaults.items():
        db.execute("INSERT OR IGNORE INTO settings(key,value) VALUES (?,?)", (k, v))
    db.commit()
    db.close()