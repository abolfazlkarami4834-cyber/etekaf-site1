from flask import Flask, render_template, request, redirect, url_for, session, flash, abort
from functools import wraps
from database import init_db, get_db
import hmac
import os
import re
import secrets
from datetime import datetime

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY")
if not app.secret_key:
    raise RuntimeError("SECRET_KEY must be configured.")

app.config["MAX_CONTENT_LENGTH"] = 3 * 1024 * 1024
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

ADMIN_USER = os.environ.get("ADMIN_USER")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD")
if not ADMIN_USER or not ADMIN_PASSWORD:
    raise RuntimeError("ADMIN_USER and ADMIN_PASSWORD must be configured.")

PERSIAN_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
ARABIC_DIGITS = "٠١٢٣٤٥٦٧٨٩"
ASCII_DIGITS = "0123456789"
DIGIT_TRANSLATION = str.maketrans(
    PERSIAN_DIGITS + ARABIC_DIGITS,
    ASCII_DIGITS + ASCII_DIGITS,
)

init_db()


@app.context_processor
def inject_csrf_token():
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_urlsafe(32)
    return {"csrf_token": session["_csrf_token"]}


@app.before_request
def validate_csrf_token():
    if request.method == "POST":
        expected = session.get("_csrf_token")
        submitted = request.form.get("_csrf_token", "")
        if not expected or not hmac.compare_digest(
            expected.encode("utf-8"), submitted.encode("utf-8")
        ):
            abort(400)


def admin_required(f):
    @wraps(f)
    def wrapped(*args, **kwargs):
        if not session.get("admin"):
            return redirect(url_for("admin_login"))
        return f(*args, **kwargs)
    return wrapped


def is_valid_national_code(value):
    if not re.fullmatch(r"[0-9]{10}", value) or len(set(value)) == 1:
        return False
    checksum = sum(int(value[index]) * (10 - index) for index in range(9)) % 11
    expected = checksum if checksum < 2 else 11 - checksum
    return expected == int(value[-1])


def normalize_birth_date(value):
    value = value.translate(DIGIT_TRANSLATION)
    match = re.fullmatch(
        r"(?P<year>1[34][0-9]{2})/(?P<month>0?[1-9]|1[0-2])/"
        r"(?P<day>0?[1-9]|[12][0-9]|3[01])",
        value,
    )
    if not match:
        return None

    month = int(match.group("month"))
    day = int(match.group("day"))
    max_day = 31 if month <= 6 else 30
    if day > max_day:
        return None
    return f"{match.group('year')}/{month:02d}/{day:02d}"


def settings():
    db = get_db()
    try:
        # استفاده از cursor برای اجرای کوئری در turso_serverless
        cursor = db.cursor()
        cursor.execute("SELECT key, value FROM settings")
        rows = cursor.fetchall()
    finally:
        db.close()
    # Keep settings as a mapping for template access.
    return {row["key"]: row["value"] for row in rows}


def stats():
    db = get_db()
    try:
        cursor = db.cursor()
        cursor.execute("SELECT value FROM settings WHERE key='capacity'")
        row = cursor.fetchone()
        total = int(row["value"]) if row else 0

        cursor.execute(
            "SELECT COUNT(*) AS count FROM registrations WHERE status != 'لغو شده'"
        )
        count = cursor.fetchone()["count"]

        cursor.execute(
            "SELECT COUNT(*) AS count FROM registrations "
            "WHERE status='ثبت‌نام نهایی شده'"
        )
        confirmed = cursor.fetchone()["count"]

        cursor.execute(
            "SELECT COUNT(*) AS count FROM registrations "
            "WHERE status NOT IN ('ثبت‌نام نهایی شده','لغو شده')"
        )
        pending = cursor.fetchone()["count"]
    finally:
        db.close()
        
    return {
        "capacity": total,
        "count": count,
        "remaining": max(0, total - count),
        "confirmed": confirmed,
        "pending": pending,
        "percent": min(100, round(count * 100 / total)) if total else 100,
    }


@app.route("/")
def index():
    return render_template("index.html", settings=settings(), stats=stats())


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        data = {k: request.form.get(k, "").strip() for k in
                ["full_name", "father_name", "national_code", "birth_date",
                 "grade", "school", "phone", "address"]}
        data["national_code"] = data["national_code"].translate(DIGIT_TRANSLATION)
        data["phone"] = data["phone"].translate(DIGIT_TRANSLATION)
        data["birth_date"] = data["birth_date"].translate(DIGIT_TRANSLATION)
        birth_date = normalize_birth_date(data["birth_date"])

        if any(not v for v in data.values()):
            flash("لطفاً همه فیلدها را تکمیل کنید.", "error")
        elif not is_valid_national_code(data["national_code"]):
            flash("کد ملی واردشده معتبر نیست.", "error")
        elif not re.fullmatch(r"09[0-9]{9}", data["phone"]):
            flash("شماره تماس باید با 09 شروع شده و ۱۱ رقم باشد.", "error")
        elif not birth_date:
            flash("تاریخ تولد را به‌صورت سال/ماه/روز شمسی وارد کنید.", "error")
        else:
            data["birth_date"] = birth_date
            db = get_db()
            try:
                cursor = db.cursor()
                cursor.execute("BEGIN IMMEDIATE")
                cursor.execute(
                    "SELECT value FROM settings WHERE key='registration_open'"
                )
                open_row = cursor.fetchone()
                cursor.execute("SELECT value FROM settings WHERE key='capacity'")
                cap_row = cursor.fetchone()
                capacity = int(cap_row["value"]) if cap_row else 0

                cursor.execute("SELECT id FROM registrations WHERE national_code=? AND status!='لغو شده'", (data["national_code"],))
                exists = cursor.fetchone()

                cursor.execute(
                    "SELECT COUNT(*) AS count FROM registrations "
                    "WHERE status!='لغو شده'"
                )
                current = cursor.fetchone()["count"]
                cursor.execute("SELECT key, value FROM settings")
                success_settings = {
                    row["key"]: row["value"] for row in cursor.fetchall()
                }

                if exists:
                    db.rollback()
                    flash("با این کد ملی قبلاً ثبت‌نام انجام شده است.", "error")
                elif not open_row or open_row["value"] != "1":
                    db.rollback()
                    flash("ثبت‌نام در حال حاضر بسته است.", "error")
                elif current >= capacity:
                    db.rollback()
                    flash("ظرفیت تکمیل شده است؛ از ثبت‌نام شما معذوریم.", "error")
                else:
                    cursor.execute(
                        """INSERT INTO registrations
                           (full_name, father_name, national_code, birth_date,
                            grade, school, phone, address, status, created_at)
                           VALUES (?,?,?,?,?,?,?,?,?,?)""",
                        (data["full_name"], data["father_name"], data["national_code"],
                         data["birth_date"], data["grade"], data["school"],
                         data["phone"], data["address"],
                         "در انتظار پرداخت",
                         datetime.now().strftime("%Y-%m-%d %H:%M"))
                    )
                    db.commit()
                    return render_template("success.html", settings=success_settings)
            except Exception:
                db.rollback()
                raise
            finally:
                db.close()
        return redirect(url_for("register"))
    return render_template("register.html", settings=settings(), stats=stats())


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        submitted_password = request.form.get("password", "")
        submitted_username = request.form.get("username", "")
        if (
            hmac.compare_digest(
                submitted_username.encode("utf-8"), ADMIN_USER.encode("utf-8")
            )
            and hmac.compare_digest(
                submitted_password.encode("utf-8"), ADMIN_PASSWORD.encode("utf-8")
            )
        ):
            session.clear()
            session["admin"] = True
            return redirect(url_for("dashboard"))
        flash("نام کاربری یا رمز عبور اشتباه است.", "error")
    return render_template("admin/login.html", settings=settings())


@app.route("/admin/logout", methods=["POST"])
def admin_logout():
    session.clear()
    return redirect(url_for("admin_login"))


@app.route("/admin")
@admin_required
def dashboard():
    db = get_db()
    try:
        cursor = db.cursor()
        cursor.execute("SELECT * FROM registrations ORDER BY id DESC LIMIT 8")
        recent = cursor.fetchall()
    finally:
        db.close()
    return render_template("admin/dashboard.html",
                           stats=stats(), recent=recent, settings=settings())


@app.route("/admin/registrations")
@admin_required
def registrations():
    q = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "").strip()
    db = get_db()
    try:
        cursor = db.cursor()
        sql = "SELECT * FROM registrations"
        clauses, params = [], []
        if q:
            clauses.append("(full_name LIKE ? OR national_code LIKE ? OR phone LIKE ? OR school LIKE ?)")
            params.extend([f"%{q}%"] * 4)
        if status_filter:
            clauses.append("status = ?")
            params.append(status_filter)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY id DESC"
        cursor.execute(sql, params)
        rows = cursor.fetchall()
    finally:
        db.close()
    return render_template(
        "admin/registrations.html",
        rows=rows, q=q, status_filter=status_filter,
        settings=settings(), stats=stats()
    )


@app.route("/admin/registration/<int:rid>", methods=["GET", "POST"])
@admin_required
def registration_detail(rid):
    db = get_db()
    try:
        cursor = db.cursor()
        cursor.execute("SELECT * FROM registrations WHERE id=?", (rid,))
        row = cursor.fetchone()
        if not row:
            abort(404)
        if request.method == "POST":
            status = request.form.get("status", "در انتظار پرداخت")
            allowed = ["در انتظار پرداخت", "رسید ارسال شده", "در انتظار تأیید مسئول",
                       "پرداخت تأیید شده", "ثبت‌نام نهایی شده", "لغو شده"]
            if status in allowed:
                cursor.execute("UPDATE registrations SET status=? WHERE id=?", (status, rid))
                db.commit()
                flash("وضعیت ثبت‌نام به‌روزرسانی شد.", "success")
            else:
                flash("وضعیت نامعتبر است.", "error")
            return redirect(url_for("registration_detail", rid=rid))
    finally:
        db.close()
    return render_template("admin/detail.html", row=row, settings=settings())


@app.route("/admin/registration/<int:rid>/delete", methods=["POST"])
@admin_required
def delete_registration(rid):
    db = get_db()
    try:
        cursor = db.cursor()
        cursor.execute(
            "UPDATE registrations SET status='لغو شده' WHERE id=?",
            (rid,),
        )
        if cursor.rowcount == 0:
            abort(404)
        db.commit()
    finally:
        db.close()
    flash("ثبت‌نام لغو شد و ظرفیت دوباره محاسبه شد.", "success")
    return redirect(url_for("registrations"))


@app.route("/admin/capacity", methods=["GET", "POST"])
@admin_required
def capacity():
    db = get_db()
    try:
        cursor = db.cursor()
        if request.method == "POST":
            try:
                cap = int(request.form.get("capacity", ""))
                if cap < 1 or cap > 10000:
                    raise ValueError()
                registration_open = request.form.get("registration_open")
                if registration_open not in {"0", "1"}:
                    raise ValueError()
                cursor.execute(
                    "INSERT INTO settings (key, value) VALUES ('capacity', ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (str(cap),),
                )
                cursor.execute(
                    "INSERT INTO settings (key, value) VALUES ('registration_open', ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (registration_open,),
                )
                db.commit()
                flash("تنظیمات ظرفیت ذخیره شد.", "success")
            except ValueError:
                flash("ظرفیت باید عددی بین ۱ تا ۱۰۰۰۰ باشد.", "error")
    finally:
        db.close()
    return render_template("admin/capacity.html",
                           stats=stats(), settings=settings())


@app.route("/admin/settings", methods=["GET", "POST"])
@admin_required
def admin_settings():
    db = get_db()
    try:
        cursor = db.cursor()
        keys = ["event_title", "event_date", "event_location", "fee",
                "contact_name", "contact_phone", "ita_link", "about_text"]
        if request.method == "POST":
            for key in keys:
                cursor.execute(
                    "INSERT INTO settings (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (key, request.form.get(key, "").strip()),
                )
            db.commit()
            flash("اطلاعات سایت ذخیره شد.", "success")
    finally:
        db.close()
    return render_template("admin/settings.html", settings=settings())


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(debug=False, host="0.0.0.0", port=port)
