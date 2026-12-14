import os
import json
import secrets
import re
import unicodedata
import difflib
import threading
from datetime import datetime, timedelta
from functools import wraps
from flask import Flask, request, redirect, url_for, session, flash, render_template_string, abort
from starlette.middleware.wsgi import WSGIMiddleware

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_PATH = os.environ.get("DATA_PATH", os.path.join(APP_DIR, "data.json"))
DATA_LOCK = threading.RLock()

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "1") == "1",
    PERMANENT_SESSION_LIFETIME=timedelta(days=180),
)

OWNER_USER = os.environ.get("OWNER_USER", "gedbeds")
OWNER_PASS = os.environ.get("OWNER_PASS", "GIATDA")

def empty_data():
    return {
        "settings": {"owner_device": ""},
        "users": [],
        "bans": [],
        "attendance": [],
        "attendance_names": [],
        "marks": [],
        "counters": {"user": 0, "ban": 0, "attendance": 0, "attendance_name": 0, "mark": 0}
    }

def save_data(data):
    folder = os.path.dirname(DATA_PATH) or "."
    os.makedirs(folder, exist_ok=True)
    temp_path = DATA_PATH + ".tmp"
    with open(temp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp_path, DATA_PATH)

def load_data():
    with DATA_LOCK:
        if not os.path.exists(DATA_PATH):
            data = empty_data()
            save_data(data)
            return data
        try:
            with open(DATA_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            defaults = empty_data()
            for key, value in defaults.items():
                if key not in data:
                    data[key] = value
            return data
        except (json.JSONDecodeError, OSError):
            # Keep a damaged file as a backup rather than silently destroying it.
            backup = DATA_PATH + ".broken-" + datetime.now().strftime("%Y%m%d-%H%M%S")
            try:
                os.replace(DATA_PATH, backup)
            except OSError:
                pass
            data = empty_data()
            save_data(data)
            return data

def update_data(callback):
    with DATA_LOCK:
        data = load_data()
        result = callback(data)
        save_data(data)
        return result

def reset_data():
    with DATA_LOCK:
        save_data(empty_data())

def next_id(data, key):
    data["counters"][key] = int(data["counters"].get(key, 0)) + 1
    return data["counters"][key]

def now():
    return datetime.now().astimezone()

def stamp(dt=None):
    return (dt or now()).isoformat(timespec="seconds")

def device_id():
    # A persistent random browser token; browsers do not expose a reliable hardware ID.
    did = request.cookies.get("attendance_device")
    if not did or not re.fullmatch(r"[A-Za-z0-9_-]{30,100}", did):
        did = secrets.token_urlsafe(32)
        request._new_device_cookie = did
    return did

@app.after_request
def set_device_cookie(response):
    did = getattr(request, "_new_device_cookie", None)
    if did:
        response.set_cookie(
            "attendance_device", did, max_age=60*60*24*365*2,
            httponly=True, secure=app.config["SESSION_COOKIE_SECURE"],
            samesite="Lax"
        )
    return response

def browser_info():
    ua = request.headers.get("User-Agent", "نامشخص")
    browser = "نامشخص"
    for key in ("Edg/", "Chrome/", "Firefox/", "Safari/", "OPR/"):
        if key in ua:
            browser = key.rstrip("/")
            break
    device = "موبایل" if any(x in ua.lower() for x in ("android", "iphone", "mobile")) else "رایانه/تبلت"
    return browser, device

def get_user_by_device(data, did):
    return next((u for u in data["users"] if u["device_id"] == did), None)

def get_attendance(data, aid):
    return next((a for a in data["attendance"] if a["id"] == aid), None)

def get_ban(data, bid):
    return next((b for b in data["bans"] if b["id"] == bid), None)

def is_banned():
    did = device_id()
    data = load_data()
    if any(b["device_id"] == did and b.get("active", True) for b in data["bans"]):
        return True
    user = get_user_by_device(data, did)
    return bool(user and user.get("banned"))

def current_user():
    uid = session.get("user_id")
    if not uid:
        return None
    data = load_data()
    return next((u for u in data["users"] if u["id"] == uid), None)

def owner_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not session.get("owner"):
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapped

def normalize_name(value):
    value = unicodedata.normalize("NFKC", value or "")
    value = value.translate(str.maketrans({"ي":"ی", "ى":"ی", "ك":"ک", "ۀ":"ه", "ة":"ه"}))
    value = value.lower()
    # Ignore Arabic/Persian diacritics and tatweel.
    value = "".join(ch for ch in value if ch != "\u0640" and unicodedata.category(ch) != "Mn")
    # Ignore spaces, half-spaces, punctuation and common separators for matching.
    value = re.sub(r"[\s\u200c\u200d\-_.,،؛:!؟'\"()\[\]{}]+", "", value)
    return value

def names_match(a, b):
    na, nb = normalize_name(a), normalize_name(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    # A cautious fuzzy threshold: avoids accepting clearly different names.
    return difflib.SequenceMatcher(None, na, nb).ratio() >= 0.90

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

def page(body, title="", **context):
    return render_template_string(BASE, body=render_template_string(body, **context), title=title)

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
        attempts = int(session.get("owner_login_attempts", 0))
        if secrets.compare_digest(username, OWNER_USER) and secrets.compare_digest(password, OWNER_PASS):
            session["owner"] = True
            session.pop("owner_login_attempts", None)
            return redirect(url_for("dashboard"))
        attempts += 1
        session["owner_login_attempts"] = attempts
        if attempts >= 4:
            browser, device = browser_info()
            def add_ban(data):
                bid = next_id(data, "ban")
                data["bans"].append({
                    "id": bid, "user_id": None, "name": "ورودی ناموفق",
                    "device_id": did, "reason": "چهار بار ورود ناموفق",
                    "browser": browser, "device": device, "created_at": stamp(), "active": True
                })
            update_data(add_ban)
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
    data = load_data()
    b = next((b for b in reversed(data["bans"]) if b["device_id"] == did and b.get("active", True)), None)
    body = """<div class="card center"><h1 style="color:#e58a9c">دسترسی مسدود شده است</h1><p>شما از دسترسی به سامانه محروم شده‌اید. لطفاً با مالک سامانه تماس بگیرید.</p><p>شناسه مرورگر:</p><div class="stat" style="font-size:18px;direction:ltr;word-break:break-all">{{did}}</div><p class="small">این شناسه تصادفی مرورگر است، نه شناسه سخت‌افزاری واقعی دستگاه.</p>{% if b %}<p class="muted">دلیل: {{b['reason']}}</p>{% endif %}</div>"""
    return page(body, "دسترسی مسدود", did=did, b=b)

@app.route("/dashboard")
@owner_required
def dashboard():
    data = load_data()
    stats = {
        "users": len(data["users"]),
        "online": sum(1 for u in data["users"] if u.get("last_seen","") >= (now()-timedelta(minutes=5)).isoformat()),
        "att": len(data["attendance"]),
        "bans": sum(1 for b in data["bans"] if b.get("active", True)),
    }
    body = """<div class="card"><h1 style="color:var(--gold)">پنل مدیریت مالک</h1><p class="muted">مدیریت کاربران، حضور و غیاب و دسترسی‌ها</p><div class="grid">{% for label,key in [('کل افراد','users'),('آنلاین در ۵ دقیقه اخیر','online'),('حضور و غیاب‌ها','att'),('بن‌های فعال','bans')] %}<div class="tile"><span class="muted">{{label}}</span><div class="stat">{{stats[key]}}</div></div>{% endfor %}</div></div><div class="grid">
<a class="tile" href="{{url_for('create_attendance')}}"><b>＋ ساخت حضور و غیاب</b><span class="muted">تعریف عنوان، اسامی و مهلت</span></a>
<a class="tile" href="{{url_for('attendance_list')}}"><b>▤ لیست حضور و غیاب</b><span class="muted">گزارش حاضرین و غایبین</span></a>
<a class="tile" href="{{url_for('people')}}"><b>♙ لیست افراد</b><span class="muted">جست‌وجو و مشخصات کاربران</span></a>
<a class="tile" href="{{url_for('bans')}}"><b>⛔ لیست بن‌ها</b><span class="muted">مشاهده و رفع مسدودی</span></a>
<a class="tile" href="{{url_for('ban_user')}}"><b>⚑ بن کردن کاربر</b><span class="muted">مسدودسازی با انتخاب کاربر</span></a></div>"""
    return page(body, "پنل مالک", stats=stats)

@app.route("/attendance/create", methods=["GET","POST"])
@owner_required
def create_attendance():
    data = load_data()
    previous = sorted(data["attendance"], key=lambda a:a["id"], reverse=True)
    if request.method == "POST":
        title = request.form.get("title","").strip()
        raw = request.form.get("names","")
        minutes = request.form.get("minutes","")
        template_id = request.form.get("template_id","")
        names = [x.strip() for x in raw.splitlines() if x.strip()]
        if template_id:
            try: tid = int(template_id)
            except ValueError: tid = -1
            old_names = sorted([n for n in data["attendance_names"] if n["attendance_id"] == tid], key=lambda n:n["position"])
            names = [n["name"] for n in old_names] + names
        try: mins = max(1,min(10080,int(minutes)))
        except (ValueError, TypeError): mins = 30
        if not title or not names:
            flash("عنوان و حداقل یک اسم لازم است.", "error")
        else:
            token = secrets.token_urlsafe(16)
            deadline = now()+timedelta(minutes=mins)
            def create(data):
                aid = next_id(data, "attendance")
                data["attendance"].append({"id":aid,"title":title,"created_at":stamp(),"deadline":stamp(deadline),"token":token})
                for i, name in enumerate(names, 1):
                    nid = next_id(data, "attendance_name")
                    data["attendance_names"].append({"id":nid,"attendance_id":aid,"name":name,"position":i})
                return aid
            aid = update_data(create)
            flash("حضور و غیاب ساخته شد. لینک اختصاصی را کپی کنید.")
            return redirect(url_for("attendance_detail",aid=aid))
    body = """<div class="card"><h2 style="color:var(--gold)">ساخت حضور و غیاب جدید</h2><form method="post"><label>عنوان</label><input name="title" placeholder="مثلاً حضور و غیاب کلاس..." required><label>اسامی (هر اسم در یک خط)</label><textarea name="names" placeholder="علی احمدی&#10;محمد فرخی&#10;رضا ناصری"></textarea><div class="row"><div><label>مدت زمان (دقیقه)</label><input name="minutes" type="number" min="1" value="30" required></div><div><label>استفاده از مشخصات قبلی</label><select name="template_id"><option value="">بدون الگو</option>{% for p in previous %}<option value="{{p['id']}}">{{p['title']}}</option>{% endfor %}</select></div></div><button>ساخت لینک</button></form></div>"""
    return page(body, "ساخت حضور و غیاب", previous=previous)

@app.route("/attendance/<int:aid>")
@owner_required
def attendance_detail(aid):
    data = load_data()
    a = get_attendance(data, aid)
    if not a: abort(404)
    link = request.url_root.rstrip("/") + url_for("public_attendance",token=a["token"])
    body = """<div class="card"><h2 style="color:var(--gold)">{{a['title']}}</h2><p>مهلت: {{a['deadline']}}</p><label>لینک اختصاصی</label><input value="{{link}}" readonly onclick="this.select()"><button onclick="navigator.clipboard.writeText('{{link}}')">کپی لینک</button> <a class="btn secondary" href="{{url_for('attendance_report',aid=a['id'])}}">مشاهده گزارش</a></div>"""
    return page(body, a["title"], a=a, link=link)

@app.route("/a/<token>", methods=["GET","POST"])
def public_attendance(token):
    did = device_id()
    data = load_data()
    a = next((a for a in data["attendance"] if a["token"] == token), None)
    if not a: abort(404)
    names = sorted([n for n in data["attendance_names"] if n["attendance_id"] == a["id"]], key=lambda n:n["position"])
    user = get_user_by_device(data, did)
    prior = any(m["attendance_id"] == a["id"] and user and m["user_id"] == user["id"] for m in data["marks"])
    if request.method == "POST":
        if now() > datetime.fromisoformat(a["deadline"]):
            flash("مهلت این حضور و غیاب به پایان رسیده است.", "error")
            return redirect(request.url)
        entered_name = request.form.get("name","").strip()
        selected = request.form.get("selected","").strip()
        allowed = [n["name"] for n in names]
        matched = next((n for n in allowed if names_match(n, selected)), None)
        if not matched:
            flash("نام انتخاب‌شده در فهرست نیست؛ لطفاً دقیقاً یکی از نام‌ها را انتخاب کنید.", "error")
            return redirect(request.url)
        selected = matched
        if not user:
            if not entered_name or len(entered_name)>60:
                flash("نام معتبر وارد کنید.", "error")
                return redirect(request.url)
            # If the entered display name resembles the selected roster name, accept it.
            # Otherwise ask the person to correct it; do not silently merge two identities.
            if not names_match(entered_name, selected):
                flash("نام واردشده با نام انتخابی در فهرست همخوانی ندارد. نام را بررسی کنید.", "error")
                return redirect(request.url)
            browser, device = browser_info()
            def add_user(data):
                existing = get_user_by_device(data, did)
                if existing:
                    existing["last_seen"] = stamp()
                    existing["visits"] = existing.get("visits",1)+1
                    return existing["id"]
                uid = next_id(data, "user")
                data["users"].append({"id":uid,"name":selected,"device_id":did,"first_seen":stamp(),"last_seen":stamp(),"visits":1,"attendance_count":0,"banned":False})
                return uid
            uid = update_data(add_user)
            session["user_id"] = uid
            user = next(u for u in load_data()["users"] if u["id"] == uid)
        else:
            def touch(data):
                u = get_user_by_device(data, did)
                if u:
                    u["last_seen"] = stamp()
                    u["visits"] = u.get("visits",1)+1
            update_data(touch)
        if user and not names_match(user["name"], selected):
            browser, device = browser_info()
            def ban_mismatch(data):
                u = get_user_by_device(data, did)
                if u: u["banned"] = True
                bid = next_id(data, "ban")
                data["bans"].append({"id":bid,"user_id":user["id"],"name":user["name"],"device_id":did,"reason":"تلاش برای ثبت حضور با نام متفاوت","browser":browser,"device":device,"created_at":stamp(),"active":True})
            update_data(ban_mismatch)
            return redirect(url_for("ban_page"))
        latest = load_data()
        if any(m["attendance_id"] == a["id"] and m["user_id"] == user["id"] for m in latest["marks"]):
            flash("حضور شما قبلاً ثبت شده است.", "error")
            return redirect(request.url)
        def add_mark(data):
            mid = next_id(data, "mark")
            data["marks"].append({"id":mid,"attendance_id":a["id"],"user_id":user["id"],"selected_name":selected,"marked_at":stamp()})
            u = get_user_by_device(data, did)
            if u: u["attendance_count"] = u.get("attendance_count",0)+1
        update_data(add_mark)
        return render_template_string(BASE,body='<div class="card center"><h2 style="color:var(--gold)">حضور شما ثبت شد ✓</h2><p>با تشکر!</p></div>',title="ثبت حضور")
    expired = now() > datetime.fromisoformat(a["deadline"])
    body = """<div class="card"><h2 style="color:var(--gold)">{{a['title']}}</h2><p class="muted">مهلت ثبت: {{a['deadline']}}</p>{% if expired %}<p class="flash bad">مهلت این حضور و غیاب به پایان رسیده است.</p>{% elif prior %}<p class="flash">حضور شما قبلاً ثبت شده است.</p>{% else %}<form method="post">{% if not user %}<label>نام شما (مطابق فهرست)</label><input name="name" required maxlength="60" placeholder="نام و نام خانوادگی">{% else %}<p>خوش آمدید، {{user['name']}}</p>{% endif %}<label>نام خود را از فهرست انتخاب کنید</label><select name="selected" required><option value="">انتخاب نام</option>{% for n in names %}<option>{{n['name']}}</option>{% endfor %}</select><button>ثبت حضور</button></form>{% endif %}</div>"""
    return page(body, a["title"], a=a, names=names, user=user, prior=prior, expired=expired)

@app.route("/attendance")
@owner_required
def attendance_list():
    rows = sorted(load_data()["attendance"], key=lambda a:a["id"], reverse=True)
    body="""<div class="card"><h2 style="color:var(--gold)">همه حضور و غیاب‌ها</h2>{% if rows %}<table><tr><th>عنوان</th><th>زمان ساخت</th><th>مهلت</th><th>گزارش</th></tr>{% for a in rows %}<tr><td>{{a['title']}}</td><td>{{a['created_at']}}</td><td>{{a['deadline']}}</td><td><a class="btn secondary" href="{{url_for('attendance_report',aid=a['id'])}}">جزئیات</a></td></tr>{% endfor %}</table>{% else %}<p>هنوز موردی ساخته نشده است.</p>{% endif %}</div>"""
    return page(body, "لیست حضور و غیاب", rows=rows)

@app.route("/attendance/<int:aid>/report")
@owner_required
def attendance_report(aid):
    data = load_data()
    a = get_attendance(data, aid)
    if not a: abort(404)
    names = sorted([n for n in data["attendance_names"] if n["attendance_id"] == aid], key=lambda n:n["position"])
    marks = [m for m in data["marks"] if m["attendance_id"] == aid]
    rows = []
    for n in names:
        m = next((m for m in marks if names_match(m["selected_name"], n["name"])), None)
        if m:
            dt = datetime.fromisoformat(m["marked_at"])
            deadline = datetime.fromisoformat(a["deadline"])
            late = max(0, int((dt-deadline).total_seconds()//60))
            rows.append((n["name"], "ثبت شده با تأخیر "+str(late)+" دقیقه" if late else "به‌موقع", m["marked_at"]))
        else:
            rows.append((n["name"], "غایب", "—"))
    body="""<div class="card"><h2 style="color:var(--gold)">{{a['title']}}</h2><table><tr><th>نام</th><th>وضعیت</th><th>زمان ثبت</th></tr>{% for r in rows %}<tr><td>{{r[0]}}</td><td>{{r[1]}}</td><td>{{r[2]}}</td></tr>{% endfor %}</table></div>"""
    return page(body, "گزارش", a=a, rows=rows)

@app.route("/people")
@owner_required
def people():
    q=request.args.get("q","").strip()
    rows=[u for u in load_data()["users"] if q.lower() in u["name"].lower()]
    rows.sort(key=lambda u:u["id"], reverse=True)
    body="""<div class="card"><h2 style="color:var(--gold)">لیست افراد</h2><form><input name="q" value="{{q}}" placeholder="جست‌وجوی نام"><button>جست‌وجو</button></form><table><tr><th>نام</th><th>شناسه مرورگر</th><th>ورودها</th><th>حضورها</th><th>وضعیت</th><th>جزئیات</th></tr>{% for u in rows %}<tr><td>{{u['name']}}</td><td class="small">{{u['device_id'][:10]}}...</td><td>{{u['visits']}}</td><td>{{u['attendance_count']}}</td><td>{{'مسدود' if u['banned'] else 'فعال'}}</td><td><a class="btn secondary" href="{{url_for('person_detail',uid=u['id'])}}">مشاهده</a></td></tr>{% endfor %}</table></div>"""
    return page(body, "افراد", rows=rows, q=q)

@app.route("/person/<int:uid>")
@owner_required
def person_detail(uid):
    data=load_data()
    u=next((u for u in data["users"] if u["id"]==uid),None)
    if not u: abort(404)
    marks=[m for m in data["marks"] if m["user_id"]==uid]
    marks.sort(key=lambda m:m["id"],reverse=True)
    for m in marks:
        a=get_attendance(data,m["attendance_id"])
        m["title"]=a["title"] if a else "حضور و غیاب حذف‌شده"
    bcount=sum(1 for b in data["bans"] if b.get("user_id")==uid)
    body="""<div class="card"><h2 style="color:var(--gold)">{{u['name']}}</h2><p>شناسه مرورگر: {{u['device_id']}}</p><p>اولین ورود: {{u['first_seen']}}</p><p>آخرین فعالیت: {{u['last_seen']}}</p><p>تعداد ورود ثبت‌شده: {{u['visits']}}</p><p>تعداد حضورها: {{u['attendance_count']}}</p><p>تعداد دفعات بن: {{bcount}}</p><p>وضعیت: {{'مسدود' if u['banned'] else 'فعال'}}</p><a class="btn danger" href="{{url_for('ban_user',uid=u['id'])}}">بن کردن</a><h3>سوابق حضور</h3>{% for m in marks %}<p>{{m['title']}} — {{m['selected_name']}} — {{m['marked_at']}}</p>{% else %}<p>بدون سابقه</p>{% endfor %}</div>"""
    return page(body, "مشخصات کاربر", u=u, marks=marks, bcount=bcount)

@app.route("/ban-user", methods=["GET","POST"])
@owner_required
def ban_user():
    q=request.args.get("q","").strip()
    uid=request.args.get("uid",type=int)
    rows=[u for u in load_data()["users"] if q.lower() in u["name"].lower()]
    if request.method=="POST":
        try: uid=int(request.form.get("uid",""))
        except ValueError: uid=-1
        reason=request.form.get("reason","مسدودسازی توسط مالک").strip() or "مسدودسازی توسط مالک"
        browser,device=browser_info()
        def do_ban(data):
            u=next((u for u in data["users"] if u["id"]==uid),None)
            if not u: return False
            u["banned"]=True
            bid=next_id(data,"ban")
            data["bans"].append({"id":bid,"user_id":uid,"name":u["name"],"device_id":u["device_id"],"reason":reason,"browser":browser,"device":device,"created_at":stamp(),"active":True})
            return True
        if update_data(do_ban): flash("کاربر مسدود شد.")
        return redirect(url_for("bans"))
    body="""<div class="card"><h2 style="color:var(--gold)">بن کردن کاربر</h2><form><input name="q" value="{{q}}" placeholder="جست‌وجوی نام"><button>جست‌وجو</button></form>{% for u in rows %}<form method="post" class="tile"><b>{{u['name']}}</b><p class="small">شناسه: {{u['device_id']}} | ورودها: {{u['visits']}} | حضورها: {{u['attendance_count']}}</p><input type="hidden" name="uid" value="{{u['id']}}"><input name="reason" placeholder="دلیل مسدودسازی" value="مسدودسازی توسط مالک"><button class="danger">مسدود کردن این کاربر</button></form>{% else %}<p>کاربری پیدا نشد.</p>{% endfor %}</div>"""
    return page(body, "بن کاربر", rows=rows, q=q)

@app.route("/bans")
@owner_required
def bans():
    rows=sorted(load_data()["bans"],key=lambda b:b["id"],reverse=True)
    body="""<div class="card"><h2 style="color:var(--gold)">لیست بن‌ها</h2><table><tr><th>نام</th><th>شناسه مرورگر</th><th>نوع دستگاه</th><th>مرورگر</th><th>دلیل</th><th>تاریخ</th><th>عملیات</th></tr>{% for b in rows %}<tr><td>{{b['name']}}</td><td class="small">{{b['device_id']}}</td><td>{{b['device']}}</td><td>{{b['browser']}}</td><td>{{b['reason']}}</td><td>{{b['created_at']}}</td><td>{% if b['active'] %}<form method="post" action="{{url_for('unban',bid=b['id'])}}"><button class="secondary">رفع بن</button></form>{% else %}<span class="pill">رفع شده</span>{% endif %}</td></tr>{% endfor %}</table></div>"""
    return page(body, "لیست بن‌ها", rows=rows)

@app.route("/unban/<int:bid>",methods=["POST"])
@owner_required
def unban(bid):
    def do_unban(data):
        b=get_ban(data,bid)
        if not b: return
        b["active"]=False
        if b.get("user_id"):
            still=any(x.get("user_id")==b["user_id"] and x.get("active",True) for x in data["bans"])
            if not still:
                u=next((u for u in data["users"] if u["id"]==b["user_id"]),None)
                if u: u["banned"]=False
    update_data(do_unban)
    flash("مسدودی رفع شد.")
    return redirect(url_for("bans"))

asgi_app = WSGIMiddleware(app)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False)
