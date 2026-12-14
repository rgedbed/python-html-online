import os, sqlite3, secrets, hashlib, hmac, time, json, html
from datetime import datetime, timezone, timedelta
from fastapi import FastAPI, Request, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse

DB=os.getenv('NEGIN_DB','negin.sqlite3')
KEY=os.getenv('NEGIN_SECRET','')
ADMIN=os.getenv('ADMIN_USERNAME','gedbeds')
ADMIN_PASS=os.getenv('ADMIN_PASSWORD','')
if len(KEY)<32: raise RuntimeError('NEGIN_SECRET must contain at least 32 random characters')
if len(ADMIN_PASS)<12: raise RuntimeError('Set ADMIN_PASSWORD to a strong password of at least 12 characters')
app=FastAPI(title='Negin')
COOKIE='negin_session'
def connect():
    c=sqlite3.connect(DB,timeout=20); c.row_factory=sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON'); c.execute('PRAGMA journal_mode=WAL'); return c
def stamp(): return datetime.now(timezone.utc).isoformat()
def phash(p,s=None):
    s=s or secrets.token_bytes(16)
    return s.hex()+'$'+hashlib.pbkdf2_hmac('sha256',p.encode(),s,310000).hex()
def pcheck(p,v):
    try:
        s,d=v.split('$',1)
        return hmac.compare_digest(hashlib.pbkdf2_hmac('sha256',p.encode(),bytes.fromhex(s),310000).hex(),d)
    except Exception: return False
def sign(p): return p+'.'+hmac.new(KEY.encode(),p.encode(),hashlib.sha256).hexdigest()
def unsign(v):
    try:
        p,s=v.rsplit('.',1)
        if not hmac.compare_digest(s,hmac.new(KEY.encode(),p.encode(),hashlib.sha256).hexdigest()): return None
        uid,exp=p.split(':')
        return int(uid) if int(exp)>=int(time.time()) else None
    except Exception: return None
def init():
    with connect() as c:
        c.executescript('CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,username TEXT UNIQUE NOT NULL,password TEXT NOT NULL,role TEXT DEFAULT "user",banned INTEGER DEFAULT 0,reason TEXT DEFAULT "",support TEXT DEFAULT "",created TEXT NOT NULL); CREATE TABLE IF NOT EXISTS attempts(ip TEXT PRIMARY KEY,n INTEGER NOT NULL,until INTEGER NOT NULL); CREATE TABLE IF NOT EXISTS lists(id INTEGER PRIMARY KEY,title TEXT NOT NULL,token TEXT UNIQUE NOT NULL,names TEXT NOT NULL,duration INTEGER NOT NULL,created TEXT NOT NULL,closed INTEGER DEFAULT 0); CREATE TABLE IF NOT EXISTS locks(user_id INTEGER PRIMARY KEY REFERENCES users(id),name TEXT NOT NULL); CREATE TABLE IF NOT EXISTS attendance(id INTEGER PRIMARY KEY,list_id INTEGER REFERENCES lists(id),user_id INTEGER REFERENCES users(id),name TEXT NOT NULL,at TEXT NOT NULL,UNIQUE(list_id,user_id)); CREATE TABLE IF NOT EXISTS presence(user_id INTEGER PRIMARY KEY,last_seen INTEGER NOT NULL);')
        u=c.execute('SELECT id FROM users WHERE username=?',(ADMIN,)).fetchone()
        if u: c.execute('UPDATE users SET password=?,role="admin" WHERE username=?',(phash(ADMIN_PASS),ADMIN))
        else: c.execute('INSERT INTO users(username,password,role,created) VALUES(?,?,?,?)',(ADMIN,phash(ADMIN_PASS),'admin',stamp()))
def user(req):
    uid=unsign(req.cookies.get(COOKIE,''))
    if not uid:return None
    with connect() as c:return c.execute('SELECT * FROM users WHERE id=?',(uid,)).fetchone()
def auth(req):
    u=user(req)
    if not u: raise HTTPException(401,'ابتدا وارد حساب شوید.')
    if u['banned']: raise HTTPException(403,'حساب مسدود است. کد پشتیبانی: '+(u['support'] or 'ندارد'))
    return u
def admin(req):
    u=auth(req)
    if u['role']!='admin': raise HTTPException(403,'دسترسی مدیر لازم است.')
    return u
def page(req,body):
    u=user(req); nav=(html.escape(u['username'])+' | <a href="/logout">خروج</a>') if u else '<a href="/">ورود</a>'
    return HTMLResponse('<!doctype html><html lang="fa" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>نگین</title><link rel="stylesheet" href="/style.css"><body><header><a href="/" class="brand">نگین</a>'+nav+'</header><main>'+body+'</main><footer>سامانه حضور و غیاب نگین</footer></body></html>')
@app.get('/style.css')
def css():
    return HTMLResponse('*{box-sizing:border-box}body{margin:0;background:#101010;color:#eee;font:16px Tahoma;line-height:1.9}header{display:flex;justify-content:space-between;padding:16px 6%;border-bottom:1px solid #70551e}.brand,h1,h2{color:#e7bd55}.brand{font-size:25px;text-decoration:none}a{color:#e7bd55}main{max-width:1100px;margin:30px auto;padding:0 18px}.card{background:#1b1b1b;border:1px solid #70551e;border-radius:15px;padding:22px;margin:18px 0}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:15px}input,textarea,select{display:block;width:100%;padding:12px;margin:8px 0 15px;background:#101010;color:white;border:1px solid #70551e;border-radius:8px}button{background:#d7ad45;color:#16120a;border:0;border-radius:8px;padding:11px 18px;cursor:pointer;font-weight:bold}table{width:100%;border-collapse:collapse}td,th{text-align:right;padding:9px;border-bottom:1px solid #444}footer{text-align:center;color:#888;padding:30px}')
@app.get('/')
def home(req:Request):
    u=user(req)
    if u:return RedirectResponse('/admin' if u['role']=='admin' else '/')
    return page(req,'<section class="card"><h1>به نام خداوند</h1><h2>سامانه حضور و غیاب نگین</h2><div class="grid"><div><h3>ورود</h3><form method="post" action="/login"><input name="username" placeholder="نام کاربری" required><input name="password" type="password" placeholder="رمز عبور" required><button>ورود</button></form></div><div><h3>ثبت‌نام</h3><form method="post" action="/register"><input name="username" placeholder="نام کاربری انگلیسی" pattern="[A-Za-z0-9_.-]+" minlength="3" maxlength="40" required><input name="password" type="password" placeholder="رمز حداقل ۱۰ نویسه" minlength="10" required><button>ساخت حساب</button></form></div></div><p>ورود مهمان غیرفعال است.</p></section>')
@app.post('/register')
def register(username:str=Form(...),password:str=Form(...)):
    username=username.strip()
    if len(username)<3 or len(username)>40 or not all(x.isalnum() or x in '_.-' for x in username): raise HTTPException(400,'نام کاربری نامعتبر است.')
    if len(password)<10: raise HTTPException(400,'رمز باید حداقل ۱۰ نویسه باشد.')
    try:
        with connect() as c:c.execute('INSERT INTO users(username,password,created) VALUES(?,?,?)',(username,phash(password),stamp()))
    except sqlite3.IntegrityError: raise HTTPException(409,'نام کاربری تکراری است.')
    return RedirectResponse('/',303)
@app.post('/login')
def login(req:Request,username:str=Form(...),password:str=Form(...)):
    ip=req.client.host if req.client else 'unknown'
    with connect() as c:
        a=c.execute('SELECT * FROM attempts WHERE ip=?',(ip,)).fetchone()
        if a and a['until']>int(time.time()): raise HTTPException(429,'ورود موقتاً محدود شده است.')
        u=c.execute('SELECT * FROM users WHERE username=?',(username.strip(),)).fetchone()
        if not u or not pcheck(password,u['password']):
            n=(a['n'] if a else 0)+1; until=int(time.time())+900 if n>=4 else 0
            c.execute('INSERT INTO attempts(ip,n,until) VALUES(?,?,?) ON CONFLICT(ip) DO UPDATE SET n=excluded.n,until=excluded.until',(ip,n,until))
            raise HTTPException(401,'نام کاربری یا رمز اشتباه است.')
        c.execute('DELETE FROM attempts WHERE ip=?',(ip,))
        if u['banned']: raise HTTPException(403,'حساب مسدود است. کد پشتیبانی: '+(u['support'] or 'ندارد'))
    r=RedirectResponse('/admin' if u['role']=='admin' else '/',303)
    r.set_cookie(COOKIE,sign(str(u['id'])+':'+str(int(time.time())+604800)),httponly=True,samesite='strict',secure=os.getenv('COOKIE_SECURE','0')=='1',max_age=604800)
    return r
@app.get('/logout')
def logout():
    r=RedirectResponse('/',303);r.delete_cookie(COOKIE);return r
@app.get('/admin')
def dashboard(req:Request):
    admin(req)
    with connect() as c:
        ls=c.execute('SELECT * FROM lists ORDER BY id DESC').fetchall()
        us=c.execute('SELECT id,username,role,banned,reason FROM users ORDER BY id DESC').fetchall()
        online=c.execute('SELECT COUNT(*) n FROM presence WHERE last_seen>?',(int(time.time())-90,)).fetchone()['n']
    lr=''.join('<tr><td>'+str(x['id'])+'</td><td>'+html.escape(x['title'])+'</td><td>'+str(x['duration'])+' دقیقه</td><td><a href="/attendance/'+x['token']+'">لینک</a></td><td>'+('بسته' if x['closed'] else 'باز')+'</td><td><a href="/report/'+str(x['id'])+'">گزارش</a><form method="post" action="/close/'+str(x['id'])+'"><button>بستن</button></form></td></tr>' for x in ls)
    ur=''.join('<tr><td>'+str(x['id'])+'</td><td>'+html.escape(x['username'])+'</td><td>'+('بن' if x['banned'] else 'فعال')+'</td><td>'+html.escape(x['reason'] or '')+'</td><td><form method="post" action="/ban/'+str(x['id'])+'"><input name="reason" placeholder="دلیل" required><button>بن</button></form><form method="post" action="/unban/'+str(x['id'])+'"><button>رفع بن</button></form></td></tr>' for x in us)
    return page(req,'<h1>پنل مدیریت نگین</h1><section class="card">آنلاین (۹۰ ثانیه اخیر): '+str(online)+' | کاربران: '+str(len(us))+'</section><section class="card"><h2>ساخت حضور و غیاب</h2><form method="post" action="/create"><input name="title" placeholder="عنوان" required><textarea name="names" rows="7" placeholder="هر نام در یک خط" required></textarea><label>مدت به دقیقه</label><input type="number" name="duration" min="1" max="10080" value="30" required><button>ساخت لینک</button></form></section><section class="card"><h2>فهرست‌ها</h2><table><tr><th>ID</th><th>عنوان</th><th>مدت</th><th>لینک</th><th>وضعیت</th><th>گزارش</th></tr>'+lr+'</table><a href="/export">خروجی data.json</a></section><section class="card"><h2>کاربران و بن</h2><table><tr><th>ID</th><th>کاربر</th><th>وضعیت</th><th>دلیل</th><th>عملیات</th></tr>'+ur+'</table></section>')
@app.post('/create')
def create(req:Request,title:str=Form(...),names:str=Form(...),duration:int=Form(...)):
    admin(req); ns=list(dict.fromkeys(x.strip() for x in names.splitlines() if x.strip()))
    if not title.strip() or not ns or len(ns)>1000 or not 1<=duration<=10080: raise HTTPException(400,'اطلاعات نامعتبر است.')
    token=secrets.token_urlsafe(24)
    with connect() as c:c.execute('INSERT INTO lists(title,token,names,duration,created) VALUES(?,?,?,?,?)',(title.strip(),token,json.dumps(ns,ensure_ascii=False),duration,stamp()))
    return RedirectResponse('/admin',303)
@app.get('/attendance/{token}')
def attendance(req:Request,token:str):
    u=auth(req)
    with connect() as c:
        x=c.execute('SELECT * FROM lists WHERE token=?',(token,)).fetchone()
        if not x: raise HTTPException(404,'فهرست پیدا نشد.')
        done=c.execute('SELECT id FROM attendance WHERE list_id=? AND user_id=?',(x['id'],u['id'])).fetchone()
    deadline=datetime.fromisoformat(x['created'])+timedelta(minutes=x['duration'])
    if x['closed'] or done or datetime.now(timezone.utc)>deadline:
        return page(req,'<section class="card"><h2>'+html.escape(x['title'])+'</h2>'+('فهرست بسته است.' if x['closed'] else 'قبلاً ثبت کرده‌اید.' if done else 'مهلت تمام شده است.')+'</section>')
    opts=''.join('<option value="'+html.escape(n,quote=True)+'">'+html.escape(n)+'</option>' for n in json.loads(x['names']))
    return page(req,'<section class="card"><h2>'+html.escape(x['title'])+'</h2><p>نام انتخابی به حساب شما متصل می‌شود و بعداً قابل تغییر نیست.</p><form method="post" action="/submit/'+token+'"><select name="chosen" required><option value="">انتخاب نام</option>'+opts+'</select><button>ثبت حضور</button></form></section>')
@app.post('/submit/{token}')
def submit(req:Request,token:str,chosen:str=Form(...)):
    u=auth(req)
    with connect() as c:
        c.execute('BEGIN IMMEDIATE'); x=c.execute('SELECT * FROM lists WHERE token=?',(token,)).fetchone()
        if not x: raise HTTPException(404,'فهرست پیدا نشد.')
        if x['closed'] or chosen not in json.loads(x['names']): raise HTTPException(400,'نام نامعتبر یا فهرست بسته است.')
        if datetime.now(timezone.utc)>datetime.fromisoformat(x['created'])+timedelta(minutes=x['duration']): raise HTTPException(400,'مهلت تمام شده است.')
        lock=c.execute('SELECT name FROM locks WHERE user_id=?',(u['id'],)).fetchone()
        if lock and lock['name']!=chosen:
            code=secrets.token_hex(4).upper()
            c.execute('UPDATE users SET banned=1,reason=?,support=? WHERE id=?',('تلاش برای تغییر نام انتخابی',code,u['id']))
            return page(req,'<section class="card"><h2>حساب مسدود شد</h2>کد پشتیبانی: '+code+'</section>')
        if not lock:c.execute('INSERT INTO locks(user_id,name) VALUES(?,?)',(u['id'],chosen))
        try:c.execute('INSERT INTO attendance(list_id,user_id,name,at) VALUES(?,?,?,?)',(x['id'],u['id'],chosen,stamp()))
        except sqlite3.IntegrityError: raise HTTPException(409,'قبلاً حضور ثبت کرده‌اید.')
    return page(req,'<section class="card"><h1>حضور ثبت شد</h1></section>')
@app.post('/close/{lid}')
def close(req:Request,lid:int):
    admin(req)
    with connect() as c:c.execute('UPDATE lists SET closed=1 WHERE id=?',(lid,))
    return RedirectResponse('/admin',303)
@app.get('/report/{lid}')
def report(req:Request,lid:int):
    admin(req)
    with connect() as c:
        x=c.execute('SELECT * FROM lists WHERE id=?',(lid,)).fetchone()
        if not x: raise HTTPException(404,'فهرست پیدا نشد.')
        rows=c.execute('SELECT a.*,u.username FROM attendance a JOIN users u ON u.id=a.user_id WHERE list_id=?',(lid,)).fetchall()
    got={r['name']:r for r in rows}; deadline=datetime.fromisoformat(x['created'])+timedelta(minutes=x['duration']); out=''
    for n in json.loads(x['names']):
        a=got.get(n)
        if not a: state,detail='غایب','-'
        else:
            late=max(0,int((datetime.fromisoformat(a['at'])-deadline).total_seconds()//60))
            state,detail=('حاضر','به‌موقع') if late==0 else ('با تأخیر',str(late)+' دقیقه')
        out+='<tr><td>'+html.escape(n)+'</td><td>'+state+'</td><td>'+detail+'</td><td>'+ (html.escape(a['username']) if a else '-')+'</td></tr>'
    return page(req,'<section class="card"><h2>گزارش '+html.escape(x['title'])+'</h2><table><tr><th>نام</th><th>وضعیت</th><th>جزئیات</th><th>حساب</th></tr>'+out+'</table></section>')
@app.post('/ban/{uid}')
def ban(req:Request,uid:int,reason:str=Form(...)):
    admin(req); code=secrets.token_hex(4).upper()
    with connect() as c:c.execute('UPDATE users SET banned=1,reason=?,support=? WHERE id=? AND role!="admin"',(reason[:300],code,uid))
    return RedirectResponse('/admin',303)
@app.post('/unban/{uid}')
def unban(req:Request,uid:int):
    admin(req)
    with connect() as c:c.execute('UPDATE users SET banned=0,reason="",support="" WHERE id=? AND role!="admin"',(uid,))
    return RedirectResponse('/admin',303)
@app.post('/heartbeat')
def heartbeat(req:Request):
    u=auth(req)
    with connect() as c:c.execute('INSERT INTO presence(user_id,last_seen) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET last_seen=excluded.last_seen',(u['id'],int(time.time())))
    return {'ok':True}
@app.get('/export')
def export(req:Request):
    admin(req)
    with connect() as c:data={t:[dict(r) for r in c.execute('SELECT * FROM '+t).fetchall()] for t in ('users','lists','locks','attendance')}
    for x in data['users']:x.pop('password',None)
    return JSONResponse(data,headers={'Content-Disposition':'attachment; filename="data.json"'})
@app.middleware('http')
async def headers(req,call_next):
    r=await call_next(req);r.headers['X-Content-Type-Options']='nosniff';r.headers['X-Frame-Options']='DENY';r.headers['Referrer-Policy']='same-origin';r.headers['Content-Security-Policy']="default-src 'self'; style-src 'self' 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'";return r
@app.on_event('startup')
def startup():init()
