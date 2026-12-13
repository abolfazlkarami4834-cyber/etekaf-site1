import os
import turso_serverless

def get_db():
    # خواندن آدرس دیتابیس و توکن از متغیرهای محیطی تنظیم شده در Render
    url = os.environ.get("TURSO_DATABASE_URL")
    token = os.environ.get("TURSO_AUTH_TOKEN")

    if not url or not token:
        raise ValueError("TURSO_DATABASE_URL and TURSO_AUTH_TOKEN environment variables must be set.")

    # ⚠️ نکته مهم: پارامتر اول باید بدون نام (positional) باشد و نام آن database نباشد
    conn = turso_serverless.connect(url, auth_token=token)
    return conn

def init_db():
    try:
        db = get_db()
        # در اینجا می‌توانید کوئری‌های ساخت جدول را اجرا کنید
        # مثال:
        # cursor = db.cursor()
        # cursor.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT)")
        # db.commit()
        print("Database initialized successfully.")
    except Exception as e:
        print(f"Error initializing database: {e}")
        raise e
