import os
import sqlite3
import secrets
import uuid
from datetime import datetime, timedelta
from functools import wraps
from flask import Flask, request, redirect, url_for, session, flash, render_template_string, abort
from starlette.middleware.wsgi import WSGIMiddleware

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(APP_DIR, "attendance.sqlite3")

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=timedelta(days=180),
)

OWNER_USER = "gedbeds"
OWNER_PASS = "GIATDA"

def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
            device_id TEXT NOT NULL UNIQUE, first_seen TEXT NOT NULL,
            last_seen TEXT NOT NULL, visits INTEGER DEFAULT 1,
            attendance_count INTEGER DEFAULT 0, banned INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS bans (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER,
            name TEXT NOT NULL, device_id TEXT NOT NULL, reason TEXT NOT NULL,
            browser TEXT NOT NULL, device TEXT NOT NULL, created_at TEXT NOT NULL,
            active INTEGER DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS attendance (
            id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
            created_at TEXT NOT NULL, deadline TEXT NOT NULL, token TEXT NOT NULL UNIQUE
        );
        CREATE TABLE IF NOT EXISTS attendance_names (
            id INTEGER PRIMARY KEY AUTOINCREMENT, attendance_id INTEGER NOT NULL,
            name TEXT NOT NULL, position INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS marks (
            id INTEGER PRIMARY KEY AUTOINCREMENT, attendance_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL, selected_name TEXT NOT NULL,
            marked_at TEXT NOT NULL, UNIQUE(attendance_id, user_id)
        );
        """)
        if not c.execute("SELECT value FROM settings WHERE key='owner_device'").fetchone():
            c.execute("INSERT INTO settings(key,value) VALUES('owner_device','')")
        if not c.execute("SELECT value FROM settings WHERE key='secret_key'").fetchone():
            c.execute("INSERT INTO settings(key,value) VALUES('secret_key',?)", (secrets.token_hex(32),))
init_db()
with db() as _c:
    app.config["SECRET_KEY"] = _c.execute("SELECT value FROM settings WHERE key='secret_key'").fetchone()["value"]

def now():
    return datetime.now().astimezone()

def stamp(dt=None):
    return (dt or now()).isoformat(timespec="seconds")

def device_id():
    if not session.get("device_id"):
        session["device_id"] = secrets.token_urlsafe(18)
        session.permanent = True
    return session["device_id"]

def browser_info():
    ua = request.headers.get("User-Agent", "نامشخص")
    browser = "نامشخص"
    for key in ("Edg/", "Chrome/", "Firefox/", "Safari/", "OPR/"):
        if key in ua:
            browser = key.rstrip("/")
            break
    device = "موبایل" if any(x in ua.lower() for x in ("android", "iphone", "mobile")) else "رایانه/تبلت"
    return browser, device

def current_user():
    if not session.get("user_id"):
        return None
    with db() as c:
        return c.execute("SELECT * FROM users WHERE id=?", (session["user_id"],)).fetchone()

def is_banned():
    did = device_id()
    with db() as c:
        row = c.execute("SELECT * FROM bans WHERE device_id=? AND active=1 ORDER BY id DESC LIMIT 1", (did,)).fetchone()
        user = c.execute("SELECT banned FROM users WHERE device_id=?", (did,)).fetchone()
    return bool(row or (user and user["banned"]))

def owner_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not session.get("owner"):
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapped

BASE = r"""
<!doctype html><html lang="fa" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{ title or 'سامانه حضور و غیاب' }}</title>
<style>
@import url('https://fonts.googleapis.com/css2?family=Vazirmatn:wght@300;400;500;600;700;800&display=swap');
:root{--bg:#0b1020;--panel:#151d32;--panel2:#1b2741;--gold:#e5bd70;--muted:#a9b4c9;--line:#2b3854}
*{box-sizing:border-box}body{margin:0;background:radial-gradient(ellipse at top,#1b2a49 0,#0b1020 55%);color:#f5f2eb;font-family:Vazirmatn,Tahoma,sans-serif;min-height:100vh}
a{color:inherit;text-decoration:none}.wrap{max-width:1120px;margin:auto;padding:28px 18px}.top{display:flex;justify-content:space-between;align-items:center;gap:14px;margin-bottom:28px}.brand{font-weight:800;color:var(--gold);font-size:20px}.nav{display:flex;gap:8px;flex-wrap:wrap}
.btn,button{display:inline-block;border:1px solid #80683f;background:linear-gradient(135deg,#d9b66f,#a78343);color:#17130b;padding:10px 17px;border-radius:12px;font:700 14px Vazirmatn;cursor:pointer}
.btn.secondary,button.secondary{background:#202d48;border-color:#344766;color:#e9edf6}.btn.danger,button.danger{background:#4a2330;border-color:#8b4055;color:#ffe8ee}
.card{background:linear-gradient(145deg,rgba(26,37,61,.96),rgba(17,25,43,.96));border:1px solid var(--line);border-radius:20px;padding:24px;box-shadow:0 18px 55px #0004;margin-bottom:18px}
.hero{text-align:center;padding:58px 24px}.hero h1{font-size:clamp(28px,5vw,46px);color:var(--gold);margin:8px 0}.muted{color:var(--muted)}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:14px}
.tile{display:block;padding:22px;border-radius:16px;background:#1c2943;border:1px solid #344563;transition:.2s}.tile:hover{transform:translateY(-3px);border-color:var(--gold)}.tile b{display:block;color:var(--gold);font-size:18px;margin-bottom:5px}
input,textarea,select{width:100%;padding:12px 14px;margin:6px 0 15px;border-radius:11px;border:1px solid #3a4967;background:#0e1729;color:#fff;font:14px Vazirmatn}
label{color:#d8dfeb;font-size:14px}textarea{min-height:110px}.row{display:grid;grid-template-columns:1fr 1fr;gap:12px}
table{width:100%;border-collapse:collapse;margin-top:12px}th,td{text-align:right;padding:11px;border-bottom:1px solid var(--line);font-size:14px}th{color:var(--gold)}
.flash{padding:12px 15px;background:#263a35;border:1px solid #426e5c;border-radius:12px;margin:10px 0}.bad{background:#442632;border-color:#85465a}
.stat{font-size:28px;color:var(--gold);font-weight:800}.center{text-align:center}.small{font-size:12px;color:var(--muted)}.pill{display:inline-block;padding:4px 9px;border-radius:20px;background:#293b56;color:#dce7f7;font-size:12px}
@media(max-width:620px){.row{grid-template-columns:1fr}.top{align-items:flex-start;flex-direction:column}.card{padding:18px}}
</style></head><body><main class="wrap">
<div class="top"><a class="brand" href="{{ url_for('home') }}">✦ سامانه حضور و غیاب</a>
<div class="nav">{% if session.get('owner') %}<a class="btn secondary" href="{{url_for('dashboard')}}">پنل مالک</a><a class="btn secondary" href="{{url_for('logout')}}">خروج</a>{% else %}<a class="btn secondary" href="{{url_for('login')}}">ورود</a>{% endif %}</div></div>
{% with messages=get_flashed_messages(with_categories=true) %}{% for cat,msg in messages %}<div class="flash {{'bad' if cat=='error' else ''}}">{{msg}}</div>{% endfor %}{% endwith %}
{{ body|safe }}
<footer class="center small" style="padding:25px">سامانه خصوصی مدیریت حضور و غیاب</footer></main></body></html>
"""

def page(body, title=""):
    return render_template_string(BASE, body=render_template_string(body, **(getattr(request, "_page_ctx", {}) or {})), title=title)

@app.before_request
def block_banned():
    if request.endpoint in ("static", "ban_page") or request.path.startswith("/static"):
        return
    if is_banned():
        return redirect(url_for("ban_page"))

@app.route("/")
def home():
    body = """<section class="card hero"><div class="small">خوش آمدید</div><h1>به نام خداوند</h1><p class="muted">سامانه هوشمند مدیریت حضور و غیاب</p><div style="margin-top:25px"><a class="btn" href="{{url_for('login')}}">ورود به سامانه</a> <a class="btn secondary" href="{{url_for('guest')}}">ورود مهمان</a></div></section>"""
    return page(body, "به نام خداوند")

@app.route("/login", methods=["GET","POST"])
def login():
    did = device_id()
    if request.method == "POST":
        username = request.form.get("username","").strip()
        password = request.form.get("password","")
        key = "attempts_" + did
        attempts = session.get(key, 0)
        if username == OWNER_USER and password == OWNER_PASS:
            with db() as c:
                owner_device = c.execute("SELECT value FROM settings WHERE key='owner_device'").fetchone()["value"]
                if not owner_device:
                    c.execute("UPDATE settings SET value=? WHERE key='owner_device'", (did,))
                elif owner_device != did:
                    browser, device = browser_info()
                    c.execute("INSERT INTO bans(name,device_id,reason,browser,device,created_at) VALUES(?,?,?,?,?,?)",
                              ("ورود مالک",did,"تلاش برای ورود مالک از شناسه مرورگر دیگر",browser,device,stamp()))
                    return redirect(url_for("ban_page"))
            session["owner"] = True
            session.pop(key, None)
            return redirect(url_for("dashboard"))
        attempts += 1
        session[key] = attempts
        if attempts >= 4:
            browser, device = browser_info()
            with db() as c:
                c.execute("INSERT INTO bans(name,device_id,reason,browser,device,created_at) VALUES(?,?,?,?,?,?)",
                          ("ورودی ناموفق",did,"چهار بار ورود ناموفق",browser,device,stamp()))
            return redirect(url_for("ban_page"))
        flash(f"نام کاربری یا رمز عبور اشتباه است. تلاش {attempts} از ۴", "error")
    body = """<div class="card" style="max-width:480px;margin:45px auto"><h2 class="center" style="color:var(--gold)">ورود به حساب</h2><form method="post"><label>نام کاربری</label><input name="username" autocomplete="username" required><label>رمز عبور</label><input name="password" type="password" autocomplete="current-password" required><button style="width:100%">ورود</button></form><p class="center muted">ورود مهمان در حال حاضر غیرفعال است.</p><div class="center"><a class="btn secondary" href="{{url_for('home')}}">بازگشت</a></div></div>"""
    return page(body, "ورود")

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))

@app.route("/guest", methods=["GET","POST"])
def guest():
    if request.method == "POST":
        flash("قسمت مهمان غیرفعال می‌باشد.", "error")
    body = """<div class="card center"><h2 style="color:var(--gold)">ورود مهمان</h2><p>قسمت مهمان غیرفعال می‌باشد.</p><a class="btn secondary" href="{{url_for('home')}}">بازگشت</a></div>"""
    return page(body, "مهمان")

@app.route("/ban")
def ban_page():
    did = device_id()
    with db() as c:
        b = c.execute("SELECT * FROM bans WHERE device_id=? AND active=1 ORDER BY id DESC LIMIT 1",(did,)).fetchone()
    body = """<div class="card center"><h1 style="color:#e58a9c">دسترسی مسدود شده است</h1><p>شما از دسترسی به سامانه محروم شده‌اید. لطفاً با پشتیبانی تماس بگیرید.</p><p>شماره پیگیری دستگاه:</p><div class="stat" style="font-size:18px;direction:ltr;word-break:break-all">{{did}}</div><p class="small">این شناسه تصادفی مرورگر است و شناسه سخت‌افزاری واقعی دستگاه نیست.</p>{% if b %}<p class="muted">دلیل: {{b['reason']}}</p>{% endif %}</div>"""
    return render_template_string(BASE, body=render_template_string(body,did=did,b=b),title="دسترسی مسدود")

@app.route("/dashboard")
@owner_required
def dashboard():
    with db() as c:
        stats = {
            "users": c.execute("SELECT COUNT(*) n FROM users").fetchone()["n"],
            "online": c.execute("SELECT COUNT(*) n FROM users WHERE last_seen>=?",((now()-timedelta(minutes=5)).isoformat(),)).fetchone()["n"],
            "att": c.execute("SELECT COUNT(*) n FROM attendance").fetchone()["n"],
            "bans": c.execute("SELECT COUNT(*) n FROM bans WHERE active=1").fetchone()["n"],
        }
    body = """<div class="card"><h1 style="color:var(--gold)">پنل مدیریت مالک</h1><p class="muted">مدیریت کاربران، حضور و غیاب و دسترسی‌ها</p><div class="grid">{% for label,key in [('کل افراد','users'),('آنلاین در ۵ دقیقه اخیر','online'),('حضور و غیاب‌ها','att'),('بن‌های فعال','bans')] %}<div class="tile"><span class="muted">{{label}}</span><div class="stat">{{stats[key]}}</div></div>{% endfor %}</div></div><div class="grid">
<a class="tile" href="{{url_for('create_attendance')}}"><b>＋ ساخت حضور و غیاب</b><span class="muted">تعریف عنوان، اسامی و مهلت</span></a>
<a class="tile" href="{{url_for('attendance_list')}}"><b>▤ لیست حضور و غیاب</b><span class="muted">گزارش حاضرین و غایبین</span></a>
<a class="tile" href="{{url_for('people')}}"><b>♙ لیست افراد</b><span class="muted">جست‌وجو و مشخصات کاربران</span></a>
<a class="tile" href="{{url_for('bans')}}"><b>⛔ لیست بن‌ها</b><span class="muted">مشاهده و رفع مسدودی</span></a>
<a class="tile" href="{{url_for('ban_user')}}"><b>⚑ بن کردن کاربر</b><span class="muted">مسدودسازی با انتخاب کاربر</span></a>
<a class="tile" href="{{url_for('people')}}"><b>☷ مشخصات کاربران</b><span class="muted">جزئیات حساب‌ها</span></a></div>"""
    return page(body, "پنل مالک").replace("{{stats", "{{stats") if False else render_template_string(BASE, body=render_template_string(body,stats=stats),title="پنل مالک")

@app.route("/attendance/create", methods=["GET","POST"])
@owner_required
def create_attendance():
    previous = []
    with db() as c:
        previous = c.execute("SELECT id,title,created_at FROM attendance ORDER BY id DESC").fetchall()
    if request.method == "POST":
        title = request.form.get("title","").strip()
        raw = request.form.get("names","")
        minutes = request.form.get("minutes","")
        template_id = request.form.get("template_id","")
        names = [x.strip() for x in raw.splitlines() if x.strip()]
        if template_id:
            with db() as c:
                old = c.execute("SELECT name FROM attendance_names WHERE attendance_id=? ORDER BY position",(template_id,)).fetchall()
            names = [r["name"] for r in old] + names
        try: mins = max(1,min(10080,int(minutes)))
        except: mins = 30
        if not title or not names:
            flash("عنوان و حداقل یک اسم لازم است.", "error")
        else:
            token = secrets.token_urlsafe(16)
            deadline = now()+timedelta(minutes=mins)
            with db() as c:
                cur = c.execute("INSERT INTO attendance(title,created_at,deadline,token) VALUES(?,?,?,?)",(title,stamp(),stamp(deadline),token))
                aid = cur.lastrowid
                c.executemany("INSERT INTO attendance_names(attendance_id,name,position) VALUES(?,?,?)",[(aid,n,i+1) for i,n in enumerate(names)])
            flash("حضور و غیاب ساخته شد. لینک اختصاصی را کپی کنید.")
            return redirect(url_for("attendance_detail",aid=aid))
    body = """<div class="card"><h2 style="color:var(--gold)">ساخت حضور و غیاب جدید</h2><form method="post"><label>عنوان</label><input name="title" placeholder="مثلاً حضور و غیاب کلاس..." required><label>اسامی (هر اسم در یک خط)</label><textarea name="names" placeholder="علی احمدی&#10;محمد فرخی&#10;رضا ناصری" required></textarea><div class="row"><div><label>مدت زمان (دقیقه)</label><input name="minutes" type="number" min="1" value="30" required></div><div><label>استفاده از مشخصات قبلی</label><select name="template_id"><option value="">بدون الگو</option>{% for p in previous %}<option value="{{p['id']}}">{{p['title']}}</option>{% endfor %}</select></div></div><button>ساخت لینک</button></form></div>"""
    return render_template_string(BASE,body=render_template_string(body,previous=previous),title="ساخت حضور و غیاب")

@app.route("/attendance/<int:aid>")
@owner_required
def attendance_detail(aid):
    with db() as c:
        a = c.execute("SELECT * FROM attendance WHERE id=?",(aid,)).fetchone()
        if not a: abort(404)
    link = request.url_root.rstrip("/") + url_for("public_attendance",token=a["token"])
    body = """<div class="card"><h2 style="color:var(--gold)">{{a['title']}}</h2><p>مهلت: {{a['deadline']}}</p><label>لینک اختصاصی</label><input value="{{link}}" readonly onclick="this.select()"><button onclick="navigator.clipboard.writeText('{{link}}')">کپی لینک</button> <a class="btn secondary" href="{{url_for('attendance_report',aid=a['id'])}}">مشاهده گزارش</a></div>"""
    return render_template_string(BASE,body=render_template_string(body,a=a,link=link),title=a["title"])

@app.route("/a/<token>", methods=["GET","POST"])
def public_attendance(token):
    did = device_id()
    with db() as c:
        a = c.execute("SELECT * FROM attendance WHERE token=?",(token,)).fetchone()
        if not a: abort(404)
        names = c.execute("SELECT name FROM attendance_names WHERE attendance_id=? ORDER BY position",(a["id"],)).fetchall()
        user = c.execute("SELECT * FROM users WHERE device_id=?",(did,)).fetchone()
        prior = c.execute("SELECT * FROM marks WHERE attendance_id=? AND user_id=?",(a["id"],user["id"])).fetchone() if user else None
    if request.method == "POST":
        name = request.form.get("name","").strip()
        selected = request.form.get("selected","").strip()
        if not user:
            if not name or len(name)>60:
                flash("نام معتبر وارد کنید.", "error")
                return redirect(request.url)
            with db() as c:
                cur = c.execute("INSERT INTO users(name,device_id,first_seen,last_seen) VALUES(?,?,?,?)",(name,did,stamp(),stamp()))
                uid = cur.lastrowid
            session["user_id"] = uid
            user = {"id":uid,"name":name}
        else:
            with db() as c:
                c.execute("UPDATE users SET last_seen=?,visits=visits+1 WHERE id=?",(stamp(),user["id"]))
        allowed = [r["name"] for r in names]
        if selected not in allowed:
            flash("لطفاً فقط یکی از اسامی فهرست را انتخاب کنید.", "error")
            return redirect(request.url)
        if user and user["name"] and user["name"] != selected:
            browser, device = browser_info()
            with db() as c:
                c.execute("INSERT INTO bans(user_id,name,device_id,reason,browser,device,created_at) VALUES(?,?,?,?,?,?,?)",
                          (user["id"], user["name"], did, "تلاش برای ثبت حضور با نام متفاوت", browser, device, stamp()))
                c.execute("UPDATE users SET banned=1 WHERE id=?", (user["id"],))
            return redirect(url_for("ban_page"))
        if user and not user["name"]:
            with db() as c:
                c.execute("UPDATE users SET name=? WHERE id=?", (selected, user["id"]))
        with db() as c:
            try:
                c.execute("INSERT INTO marks(attendance_id,user_id,selected_name,marked_at) VALUES(?,?,?,?)",(a["id"],user["id"],selected,stamp()))
                c.execute("UPDATE users SET attendance_count=attendance_count+1 WHERE id=?",(user["id"],))
            except sqlite3.IntegrityError:
                flash("حضور شما قبلاً ثبت شده است.", "error")
                return redirect(request.url)
        return render_template_string(BASE,body='<div class="card center"><h2 style="color:var(--gold)">حضور شما ثبت شد ✓</h2><p>با تشکر!</p></div>',title="ثبت حضور")
    expired = now() > datetime.fromisoformat(a["deadline"])
    body = """<div class="card"><h2 style="color:var(--gold)">{{a['title']}}</h2><p class="muted">مهلت ثبت: {{a['deadline']}}</p>{% if expired %}<p class="flash bad">مهلت این حضور و غیاب به پایان رسیده است.</p>{% elif prior %}<p class="flash">حضور شما قبلاً ثبت شده است.</p>{% else %}<form method="post">{% if not user %}<label>نام شما</label><input name="name" required maxlength="60" placeholder="نام و نام خانوادگی">{% else %}<p>خوش آمدید، {{user['name']}}</p>{% endif %}<label>نام خود را از فهرست انتخاب کنید</label><select name="selected" required><option value="">انتخاب نام</option>{% for n in names %}<option>{{n['name']}}</option>{% endfor %}</select><button>ثبت حضور</button></form>{% endif %}</div>"""
    return render_template_string(BASE,body=render_template_string(body,a=a,names=names,user=user,prior=prior,expired=expired),title=a["title"])

@app.route("/attendance")
@owner_required
def attendance_list():
    with db() as c: rows=c.execute("SELECT * FROM attendance ORDER BY id DESC").fetchall()
    body="""<div class="card"><h2 style="color:var(--gold)">همه حضور و غیاب‌ها</h2>{% if rows %}<table><tr><th>عنوان</th><th>زمان ساخت</th><th>مهلت</th><th>گزارش</th></tr>{% for a in rows %}<tr><td>{{a['title']}}</td><td>{{a['created_at']}}</td><td>{{a['deadline']}}</td><td><a class="btn secondary" href="{{url_for('attendance_report',aid=a['id'])}}">جزئیات</a></td></tr>{% endfor %}</table>{% else %}<p>هنوز موردی ساخته نشده است.</p>{% endif %}</div>"""
    return render_template_string(BASE,body=render_template_string(body,rows=rows),title="لیست حضور و غیاب")

@app.route("/attendance/<int:aid>/report")
@owner_required
def attendance_report(aid):
    with db() as c:
        a=c.execute("SELECT * FROM attendance WHERE id=?",(aid,)).fetchone()
        if not a: abort(404)
        names=c.execute("SELECT name FROM attendance_names WHERE attendance_id=? ORDER BY position",(aid,)).fetchall()
        marks=c.execute("SELECT m.*,u.name AS real_name FROM marks m JOIN users u ON u.id=m.user_id WHERE attendance_id=? ORDER BY marked_at",(aid,)).fetchall()
    marked={m["selected_name"]:m for m in marks}
    rows=[]
    for n in names:
        m=marked.get(n["name"])
        if m:
            dt=datetime.fromisoformat(m["marked_at"]); deadline=datetime.fromisoformat(a["deadline"])
            late=max(0,int((dt-deadline).total_seconds()//60))
            rows.append((n["name"],"ثبت شده با تأخیر "+str(late)+" دقیقه" if late else "به‌موقع",m["marked_at"]))
        else: rows.append((n["name"],"غایب","—"))
    body="""<div class="card"><h2 style="color:var(--gold)">{{a['title']}}</h2><table><tr><th>نام</th><th>وضعیت</th><th>زمان ثبت</th></tr>{% for r in rows %}<tr><td>{{r[0]}}</td><td>{{r[1]}}</td><td>{{r[2]}}</td></tr>{% endfor %}</table></div>"""
    return render_template_string(BASE,body=render_template_string(body,a=a,rows=rows),title="گزارش")

@app.route("/people")
@owner_required
def people():
    q=request.args.get("q","").strip()
    with db() as c:
        rows=c.execute("SELECT * FROM users WHERE name LIKE ? ORDER BY id DESC",("%"+q+"%",)).fetchall()
    body="""<div class="card"><h2 style="color:var(--gold)">لیست افراد</h2><form><input name="q" value="{{q}}" placeholder="جست‌وجوی نام"><button>جست‌وجو</button></form><table><tr><th>نام</th><th>شماره پیگیری</th><th>ورودها</th><th>حضورها</th><th>وضعیت</th><th>جزئیات</th></tr>{% for u in rows %}<tr><td>{{u['name']}}</td><td class="small">{{u['device_id'][:10]}}...</td><td>{{u['visits']}}</td><td>{{u['attendance_count']}}</td><td>{{'مسدود' if u['banned'] else 'فعال'}}</td><td><a class="btn secondary" href="{{url_for('person_detail',uid=u['id'])}}">مشاهده</a></td></tr>{% endfor %}</table></div>"""
    return render_template_string(BASE,body=render_template_string(body,rows=rows,q=q),title="افراد")

@app.route("/person/<int:uid>")
@owner_required
def person_detail(uid):
    with db() as c:
        u=c.execute("SELECT * FROM users WHERE id=?",(uid,)).fetchone()
        if not u: abort(404)
        marks=c.execute("SELECT m.*,a.title FROM marks m JOIN attendance a ON a.id=m.attendance_id WHERE user_id=? ORDER BY m.id DESC",(uid,)).fetchall()
        bcount=c.execute("SELECT COUNT(*) n FROM bans WHERE user_id=?",(uid,)).fetchone()["n"]
    body="""<div class="card"><h2 style="color:var(--gold)">{{u['name']}}</h2><p>شناسه مرورگر: {{u['device_id']}}</p><p>اولین ورود: {{u['first_seen']}}</p><p>آخرین فعالیت: {{u['last_seen']}}</p><p>تعداد ورود ثبت‌شده: {{u['visits']}}</p><p>تعداد حضورها: {{u['attendance_count']}}</p><p>تعداد دفعات بن: {{bcount}}</p><p>وضعیت: {{'مسدود' if u['banned'] else 'فعال'}}</p><a class="btn danger" href="{{url_for('ban_user',uid=u['id'])}}">بن کردن</a><h3>سوابق حضور</h3>{% for m in marks %}<p>{{m['title']}} — {{m['selected_name']}} — {{m['marked_at']}}</p>{% else %}<p>بدون سابقه</p>{% endfor %}</div>"""
    return render_template_string(BASE,body=render_template_string(body,u=u,marks=marks,bcount=bcount),title="مشخصات کاربر")

@app.route("/ban-user", methods=["GET","POST"])
@owner_required
def ban_user():
    q=request.args.get("q","").strip()
    uid=request.args.get("uid",type=int)
    with db() as c:
        rows=c.execute("SELECT * FROM users WHERE name LIKE ? ORDER BY id DESC",("%"+q+"%",)).fetchall()
    if request.method=="POST":
        uid=request.form.get("uid",type=int)
        reason=request.form.get("reason","مسدودسازی توسط مالک").strip()
        with db() as c:
            u=c.execute("SELECT * FROM users WHERE id=?",(uid,)).fetchone()
            if u:
                browser,device=browser_info()
                c.execute("UPDATE users SET banned=1 WHERE id=?",(uid,))
                c.execute("INSERT INTO bans(user_id,name,device_id,reason,browser,device,created_at) VALUES(?,?,?,?,?,?,?)",(uid,u["name"],u["device_id"],reason,browser,device,stamp()))
                flash("کاربر مسدود شد.")
        return redirect(url_for("bans"))
    body="""<div class="card"><h2 style="color:var(--gold)">بن کردن کاربر</h2><form><input name="q" value="{{q}}" placeholder="جست‌وجوی نام"><button>جست‌وجو</button></form>{% for u in rows %}<form method="post" class="tile"><b>{{u['name']}}</b><p class="small">شناسه: {{u['device_id']}} | ورودها: {{u['visits']}} | حضورها: {{u['attendance_count']}}</p><input type="hidden" name="uid" value="{{u['id']}}"><input name="reason" placeholder="دلیل مسدودسازی" value="مسدودسازی توسط مالک"><button class="danger">مسدود کردن این کاربر</button></form>{% else %}<p>کاربری پیدا نشد.</p>{% endfor %}</div>"""
    return render_template_string(BASE,body=render_template_string(body,rows=rows,q=q),title="بن کاربر")

@app.route("/bans")
@owner_required
def bans():
    with db() as c: rows=c.execute("SELECT * FROM bans ORDER BY id DESC").fetchall()
    body="""<div class="card"><h2 style="color:var(--gold)">لیست بن‌ها</h2><table><tr><th>نام</th><th>شناسه دستگاه/مرورگر</th><th>نوع دستگاه</th><th>مرورگر</th><th>دلیل</th><th>تاریخ</th><th>عملیات</th></tr>{% for b in rows %}<tr><td>{{b['name']}}</td><td class="small">{{b['device_id']}}</td><td>{{b['device']}}</td><td>{{b['browser']}}</td><td>{{b['reason']}}</td><td>{{b['created_at']}}</td><td>{% if b['active'] %}<form method="post" action="{{url_for('unban',bid=b['id'])}}"><button class="secondary">رفع بن</button></form>{% else %}<span class="pill">رفع شده</span>{% endif %}</td></tr>{% endfor %}</table></div>"""
    return render_template_string(BASE,body=render_template_string(body,rows=rows),title="لیست بن‌ها")

@app.route("/unban/<int:bid>",methods=["POST"])
@owner_required
def unban(bid):
    with db() as c:
        b=c.execute("SELECT * FROM bans WHERE id=?",(bid,)).fetchone()
        if b:
            c.execute("UPDATE bans SET active=0 WHERE id=?",(bid,))
            if b["user_id"]:
                still=c.execute("SELECT COUNT(*) n FROM bans WHERE user_id=? AND active=1",(b["user_id"],)).fetchone()["n"]
                if not still: c.execute("UPDATE users SET banned=0 WHERE id=?",(b["user_id"],))
    flash("مسدودی رفع شد.")
    return redirect(url_for("bans"))

# ASGI adapter for deployments started with Uvicorn (e.g. Render).
# Keep the Flask application as `app`; Uvicorn should target `asgi_app`.
asgi_app = WSGIMiddleware(app)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False)
