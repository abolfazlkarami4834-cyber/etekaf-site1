from flask import Flask, render_template, request, redirect, url_for, session, flash, abort
from functools import wraps
from database import init_db, get_db
import os, re
from datetime import datetime

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key-before-deployment")
app.config["MAX_CONTENT_LENGTH"] = 3 * 1024 * 1024

ADMIN_USER = (
    os.environ.get("ADMIN_USER")
    or os.environ.get("ADMIN_USERNAME")
    or "admin"
).strip()
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "ChangeMe123!").strip()

init_db()


def admin_required(f):
    @wraps(f)
    def wrapped(*args, **kwargs):
        if not session.get("admin"):
            return redirect(url_for("admin_login"))
        return f(*args, **kwargs)
    return wrapped


def settings():
    db = get_db()
    try:
        # استفاده از cursor برای اجرای کوئری در turso_serverless
        cursor = db.cursor()
        cursor.execute("SELECT key, value FROM settings")
        rows = cursor.fetchall()
    finally:
        db.close()
    # تبدیل تاپل‌ها به دیکشنری (ستون 0 = key، ستون 1 = value)
    return {r[0]: r[1] for r in rows}


def rows_as_dicts(cursor, rows):
    columns = [column[0] for column in cursor.description]
    return [dict(zip(columns, row)) for row in rows]


def row_as_dict(cursor, row):
    return dict(zip((column[0] for column in cursor.description), row))


def stats():
    db = get_db()
    try:
        cursor = db.cursor()
        # خواندن ظرفیت
        cursor.execute("SELECT value FROM settings WHERE key='capacity'")
        row = cursor.fetchone()
        total = int(row[0]) if row else 0
        
        # شمارش تعداد کل ثبت‌نام‌ها (به جز لغو شده)
        cursor.execute("SELECT COUNT(*) FROM registrations WHERE status != 'لغو شده'")
        count = cursor.fetchone()[0]
        
        # شمارش ثبت‌نام‌های نهایی شده
        cursor.execute("SELECT COUNT(*) FROM registrations WHERE status='ثبت‌نام نهایی شده'")
        confirmed = cursor.fetchone()[0]
        
        # شمارش ثبت‌نام‌های در انتظار
        cursor.execute("SELECT COUNT(*) FROM registrations WHERE status NOT IN ('ثبت‌نام نهایی شده','لغو شده')")
        pending = cursor.fetchone()[0]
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
    s, st = settings(), stats()
    if request.method == "POST":
        if s.get("registration_open", "1") != "1" or st["remaining"] <= 0:
            flash("ظرفیت تکمیل شده یا ثبت‌نام بسته است.", "error")
            return redirect(url_for("register"))

        data = {k: request.form.get(k, "").strip() for k in
                ["full_name", "father_name", "national_code", "birth_date",
                 "grade", "school", "phone", "address"]}

        if any(not v for v in data.values()):
            flash("لطفاً همه فیلدها را تکمیل کنید.", "error")
        elif not re.fullmatch(r"\d{10}", data["national_code"]):
            flash("کد ملی باید ۱۰ رقم باشد.", "error")
        elif not re.fullmatch(r"09\d{9}", data["phone"]):
            flash("شماره تماس باید با 09 شروع شده و ۱۱ رقم باشد.", "error")
        else:
            db = get_db()
            try:
                cursor = db.cursor()
                # در Turso برای شروع تراکنش نیازی به BEGIN IMMEDIATE نیست، متد commit خودش مدیریت می‌کند
                # اما برای جلوگیری از تداخل، از همان روش قبلی استفاده می‌کنیم
                cursor.execute("SELECT id FROM registrations WHERE national_code=? AND status!='لغو شده'", (data["national_code"],))
                exists = cursor.fetchone()
                
                cursor.execute("SELECT COUNT(*) FROM registrations WHERE status!='لغو شده'")
                current = cursor.fetchone()[0]
                
                cursor.execute("SELECT value FROM settings WHERE key='capacity'")
                cap_row = cursor.fetchone()
                capacity = int(cap_row[0]) if cap_row else 0

                if exists:
                    flash("با این کد ملی قبلاً ثبت‌نام انجام شده است.", "error")
                elif current >= capacity or s.get("registration_open", "1") != "1":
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
                    db.close()
                    return render_template("success.html", settings=settings())
            except Exception as e:
                print(f"Database error: {e}")
                raise
            finally:
                try:
                    db.close()
                except Exception:
                    pass
        return redirect(url_for("register"))
    return render_template("register.html", settings=s, stats=st)


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        submitted_username = request.form.get("username", "").strip()
        submitted_password = request.form.get("password", "").strip()
        if submitted_username == ADMIN_USER and submitted_password == ADMIN_PASSWORD:
            session["admin"] = True
            return redirect(url_for("dashboard"))
        flash("نام کاربری یا رمز عبور اشتباه است.", "error")
    return render_template("admin/login.html", settings=settings())


@app.route("/admin/logout")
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
        recent = rows_as_dicts(cursor, cursor.fetchall())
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
        rows = rows_as_dicts(cursor, cursor.fetchall())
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
        row = row_as_dict(cursor, row)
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
        cursor.execute("DELETE FROM registrations WHERE id=?", (rid,))
        db.commit()
    finally:
        db.close()
    flash("ثبت‌نام حذف شد و ظرفیت دوباره محاسبه شد.", "success")
    return redirect(url_for("registrations"))


@app.route("/admin/capacity", methods=["GET", "POST"])
@admin_required
def capacity():
    db = get_db()
    try:
        cursor = db.cursor()
        if request.method == "POST":
            try:
                cap = int(request.form.get("capacity", "150"))
                if cap < 1 or cap > 10000:
                    raise ValueError()
                cursor.execute("UPDATE settings SET value=? WHERE key='capacity'", (str(cap),))
                cursor.execute("UPDATE settings SET value=? WHERE key='registration_open'",
                           (request.form.get("registration_open", "1"),))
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
                cursor.execute("UPDATE settings SET value=? WHERE key=?",
                           (request.form.get(key, "").strip(), key))
            db.commit()
            flash("اطلاعات سایت ذخیره شد.", "success")
    finally:
        db.close()
    return render_template("admin/settings.html", settings=settings())


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(debug=False, host="0.0.0.0", port=port)
