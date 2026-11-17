ADMIN_USER = "1234"
ADMIN_PASS = "12345678"
SECRET_KEY = "change-this-secret-key"
LOGO = "https://i.postimg.cc/nzR1sLqp/inbound802808668939009025.png"
PORT = 5000

import os, json, secrets, threading, sqlite3, html, time
from datetime import datetime, timedelta
from flask import Flask, request, session, redirect, send_from_directory, jsonify, g, send_file

BASE = os.path.dirname(os.path.abspath(__file__))
UP = os.path.join(BASE, "uploads")
BK = os.path.join(BASE, "backups")
DB = os.path.join(BASE, "iad.db")
os.makedirs(UP, exist_ok=True)
os.makedirs(BK, exist_ok=True)
lock = threading.RLock()

app = Flask(__name__)
app.secret_key = SECRET_KEY
app.config["MAX_CONTENT_LENGTH"] = 200 * 1024 * 1024
app.permanent_session_lifetime = timedelta(days=3650)

ROLES = {"admin": "แอดมิน", "director": "ผู้อำนวยการ", "vice": "รองผู้อำนวยการ", "assist": "ผู้ช่วยผู้อำนวยการ", "exec": "บริหาร", "head": "ผู้ควบคุมฝ่าย", "deputy": "รองผู้ควบคุมฝ่าย", "staff": "เจ้าหน้าที่"}
TOP = ("admin", "director", "vice", "assist", "exec")
DEPTS = {"adm": "ฝ่ายธุรการ", "inv": "ฝ่ายสืบสวนสอบสวนและพิจารณาคดีและคำร้อง", "lead": "ผู้ควบคุมฝ่ายและคณะบริหาร"}
SUBS = {"case": "ฝ่ายพิจารณาคดีและคำร้อง", "inv": "ฝ่ายสืบสวนสอบสวน"}
AST = ["สมัครเรียบร้อย", "อยู่ในขั้นตอนรอสัมภาษณ์", "อยู่ในขั้นตอนรอสอบ", "อยู่ในขั้นตอนรออบรม", "เป็นเจ้าหน้าที่แล้ว"]
LST = ["สมัครผ่านแล้ว", "รอสัมภาษณ์", "รอสอบ", "รออบรม"]
LEADF = ["เรซูเม่", "รายละเอียดผลงานที่เคยทำมา", "เอกสารแต่งตั้งต่างๆ", "รูปภาพการเปิดรับสมัคร"]
CHN = {1: "ประกาศข่าวสาร", 2: "เข้าสู่ระบบต่างๆ", 3: "รายชื่ออดีตแผนกตรวจสอบภายใน", 4: "ระเบียบต่างๆ", 5: "รับสมัครฝ่ายต่างๆ", 6: "ดูสถิติผู้สมัคร", 7: "สมัครผู้ควบคุมฝ่ายและคณะบริหาร", 8: "รีวิวพนักงานหรือร้องเรียนพฤติกรรม", 9: "ข้อกฎหมาย", 10: "แจ้งขอโรลคณะบริหาร"}
DEFSN = ["ขาดรวมพล 1", "ขาดรวมพล 2", "ขาดรวมพล 3", "ขาดรายงานตัวประจำสัปดาห์ 1", "ขาดรายงานตัวประจำสัปดาห์ 2", "ขาดรายงานตัวประจำสัปดาห์ 3", "ตักเตือน 1", "ตักเตือน 2", "ตักเตือน 3", "พักราชการ"]

K = {
    "news": dict(f=[("title", "หัวข้อ", 0), ("text", "รายละเอียด", 1)], p="top", img=1),
    "former": dict(f=[("rank", "ยศ", 0), ("rb", "ชื่อ Roblox", 0), ("start", "วันที่ดำรงตำแหน่ง", 0), ("end", "วันที่สิ้นสุดดำรงตำแหน่ง", 0), ("reason", "เหตุผลที่ถูกปลด", 0)], p="top", img=0),
    "rule": dict(f=[("title", "หัวข้อ", 0), ("text", "คำอธิบายระเบียบ", 1)], p="top", img=1),
    "lawcat": dict(f=[("title", "ชื่อหมวดหมู่", 0)], p="admin", img=0),
    "law": dict(f=[("title", "หัวข้อย่อย", 0), ("text", "รายละเอียด", 1)], p="admin", img=0),
    "field": dict(f=[("label", "ชื่อช่องกรอก", 0), ("type", "ชนิด", 2)], p="admin", img=0),
    "sn": dict(f=[("name", "ชื่อสถานะ", 0)], p="admin", img=0),
    "alert": dict(f=[], p="admin", img=1),
}


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def conn():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c


def init():
    with lock:
        c = conn()
        c.execute("create table if not exists docs(id integer primary key autoincrement, kind text, dept text, data text, ts text)")
        c.commit()
        c.close()
    if not rows("sn"):
        for n in DEFSN:
            add("sn", {"name": n})


def add(kind, data, dept=""):
    with lock:
        c = conn()
        cur_ = c.execute("insert into docs(kind,dept,data,ts) values(?,?,?,?)", (kind, dept, json.dumps(data, ensure_ascii=False), now()))
        c.commit()
        i = cur_.lastrowid
        c.close()
    return i


def pack(r):
    d = json.loads(r["data"])
    d["id"] = r["id"]
    d["ts"] = r["ts"]
    d["dept"] = r["dept"]
    d["kind"] = r["kind"]
    return d


def rows(kind, dept=None, f=None):
    sql = "select * from docs where kind=?"
    a = [kind]
    if dept is not None:
        sql += " and dept=?"
        a.append(dept)
    with lock:
        c = conn()
        res = c.execute(sql + " order by id", a).fetchall()
        c.close()
    out = [pack(r) for r in res]
    if f:
        out = [d for d in out if f(d)]
    return out


def one(i, kind=None):
    try:
        i = int(i)
    except Exception:
        return None
    with lock:
        c = conn()
        r = c.execute("select * from docs where id=?", (i,)).fetchone()
        c.close()
    if not r or (kind and r["kind"] != kind):
        return None
    return pack(r)


def upd(i, **kw):
    d = one(i)
    if not d:
        return
    dept = kw.pop("_dept", d["dept"])
    for k in ("id", "ts", "dept", "kind"):
        d.pop(k, None)
    d.update(kw)
    with lock:
        c = conn()
        c.execute("update docs set data=?, dept=? where id=?", (json.dumps(d, ensure_ascii=False), dept, i))
        c.commit()
        c.close()


def delete(i):
    with lock:
        c = conn()
        c.execute("delete from docs where id=?", (i,))
        c.commit()
        c.close()


def dump():
    with lock:
        c = conn()
        res = [dict(r) for r in c.execute("select * from docs").fetchall()]
        c.close()
    return res


def backup_loop():
    while True:
        try:
            fn = os.path.join(BK, "backup_" + datetime.now().strftime("%Y%m%d_%H%M") + ".json")
            with open(fn, "w", encoding="utf-8") as f:
                json.dump(dump(), f, ensure_ascii=False)
            fs = sorted(os.listdir(BK))
            for x in fs[:-72]:
                os.remove(os.path.join(BK, x))
        except Exception:
            pass
        time.sleep(3600)


def e(x):
    return html.escape(str(x if x is not None else ""))


def imgs(l):
    return "".join('<a href="%s" target="_blank"><img class="th" src="%s"></a>' % (e(u), e(u)) for u in (l or []))


def saveimgs(name="img"):
    out = []
    for f in request.files.getlist(name):
        if f and f.filename:
            ext = f.filename.rsplit(".", 1)[-1].lower()
            if ext in ("png", "jpg", "jpeg", "gif", "webp"):
                n = secrets.token_hex(10) + "." + ext
                f.save(os.path.join(UP, n))
                out.append("/uploads/" + n)
    return out


@app.route("/uploads/<n>")
def uploads(n):
    return send_from_directory(UP, n)


def top(u):
    return bool(u) and u["role"] in TOP


def lead(u):
    return bool(u) and u["role"] in ("head", "deputy")


def mgr(u):
    return top(u) or lead(u)


def rank(u):
    return u.get("title") or ROLES.get(u["role"], "")


def cur():
    if "u" in g:
        return g.u
    u = None
    if session.get("admin"):
        u = {"id": 0, "role": "admin", "rb": ADMIN_USER, "dept": "", "st": [], "uname": ADMIN_USER}
    elif session.get("uid"):
        u = one(session["uid"], "user")
        if not u:
            session.pop("uid", None)
    g.u = u
    return u


def applicant():
    a = one(session.get("app"), "app") if session.get("app") else None
    return a if a and a.get("approved") else None


def ident():
    return session.get("rb") or cur() or applicant()


def tog(n):
    r = rows("tog")
    if not r:
        add("tog", {str(i): i <= 4 for i in range(1, 11)})
        r = rows("tog")
    return bool(r[0].get(str(n)))


def sn_names():
    return [d["name"] for d in rows("sn")]


@app.before_request
def guard():
    session.permanent = True
    p = request.path
    if p.startswith("/uploads") or p.startswith("/chat/susp") or p in ("/logout", "/rbout"):
        return
    u = cur()
    if u and u["role"] != "admin" and "พักราชการ" in u.get("st", []):
        return redirect("/chat/susp")
    if session.get("rb") and session.get("rbk") == "user":
        nm = session["rb"].lower()
        if not any(x["name"].lower() == nm for x in rows("rbuser")):
            session.pop("rb", None)
            session.pop("rbk", None)


CSS = """
*{box-sizing:border-box}
body{margin:0;font-family:'Sarabun','Tahoma',sans-serif;background:radial-gradient(circle at top,#13214a 0,#070b16 60%);color:#e8ecf5;min-height:100vh;overflow-x:hidden}
.wrap{max-width:900px;margin:0 auto;padding:14px;position:relative;z-index:2}
.top{display:flex;align-items:center;gap:12px;padding:10px 14px;background:linear-gradient(90deg,#7a0012,#0b2a7a);border-bottom:3px solid #e11d2e;position:sticky;top:0;z-index:5}
.top .s1{font-size:12px;opacity:.85}.top .s2{font-size:18px;font-weight:700}
.bk{background:#0a1330;color:#fff;border:1px solid #fff5;border-radius:8px;padding:8px 12px;font-size:15px;cursor:pointer}
.brand{text-align:center;padding:24px 10px 6px}
.brand img{width:190px;max-width:55%;filter:drop-shadow(0 0 14px #1d4ed8)}
.unit{font-size:22px;font-weight:800;letter-spacing:1px;background:linear-gradient(90deg,#ff1f3d,#2563ff,#ff1f3d);-webkit-background-clip:text;color:transparent}
.hello{font-size:26px;font-weight:800;margin-top:6px}.hello2{font-size:18px;color:#cbd5f5}
.card{background:linear-gradient(145deg,#101a33,#0a1022);border:1px solid #25346a;border-left:5px solid #d62828;border-radius:10px;padding:12px;margin:10px 0;box-shadow:0 4px 14px #0008}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:12px;margin-top:14px}
.tile{display:block;text-decoration:none;color:#fff;background:linear-gradient(145deg,#14234f,#0b1226);border:1px solid #2b3d7a;border-bottom:4px solid #e11d2e;border-radius:12px;padding:16px 10px;text-align:center;font-weight:700;transition:.2s}
.tile:hover{transform:translateY(-3px);border-bottom-color:#2563ff;box-shadow:0 6px 20px #2563ff55}
.tile i{display:block;font-style:normal;font-size:34px;margin-bottom:6px}
.btn,button.btn{display:inline-block;background:linear-gradient(90deg,#c1121f,#1d4ed8);color:#fff;border:0;border-radius:8px;padding:10px 18px;font-size:16px;font-weight:700;cursor:pointer;text-decoration:none;margin:4px 2px}
.sm{display:inline-block;background:#1e2d5e;color:#fff;border:1px solid #3b4f95;border-radius:6px;padding:4px 10px;font-size:13px;cursor:pointer;text-decoration:none;margin:2px}
.sm.r{background:#7a0012;border-color:#c1121f}
input,select,textarea{width:100%;background:#0a1330;color:#fff;border:1px solid #34478a;border-radius:8px;padding:9px;margin:4px 0;font-size:15px;font-family:inherit}
input[type=checkbox]{width:auto}
label{font-size:14px;color:#c9d3ff}
table{width:100%;border-collapse:collapse;font-size:14px}th,td{border:1px solid #2b3d7a;padding:6px;text-align:left;vertical-align:top}th{background:#1a2a60}
details{background:#0d1633;border:1px solid #2b3d7a;border-radius:8px;padding:8px;margin:8px 0}summary{cursor:pointer;font-weight:700}
.chip{display:inline-block;background:#7a0012;border-radius:12px;padding:2px 9px;font-size:12px;margin:2px}
.mut{color:#8fa0d8;font-size:12px}.pre{white-space:pre-wrap;word-break:break-word}
.th{max-width:140px;max-height:140px;border-radius:6px;margin:4px;border:2px solid #2563ff}
.err{background:#5b0010;border:1px solid #ff3b50;padding:10px;border-radius:8px;margin:8px 0}.ok{background:#0b3d20;border:1px solid #2fbf6b;padding:10px;border-radius:8px;margin:8px 0}
.cb{height:55vh;overflow-y:auto;background:#070d20;border:1px solid #2b3d7a;border-radius:10px;padding:8px}
.m{background:#13224f;border-radius:10px;padding:7px 10px;margin:6px 0;max-width:90%;word-break:break-word}.m b{font-size:12px;color:#9db4ff;display:block}.m.ann{border:2px solid #e11d2e;background:#2a0a14}
.cf{display:flex;gap:6px;margin-top:8px;flex-wrap:wrap}.cf input[type=text],.cf #ct{flex:1;min-width:150px}
.fl{position:fixed;top:-60px;z-index:1;font-size:28px;opacity:.28;animation:fall linear infinite;pointer-events:none}
@keyframes fall{to{transform:translateY(115vh) rotate(360deg)}}
.modal{position:fixed;inset:0;background:#000c;z-index:50;display:flex;align-items:center;justify-content:center;overflow:auto}
.mbox{background:#0a1022;border:6px solid;border-image:repeating-linear-gradient(45deg,#e11d2e 0 14px,#1d4ed8 14px 28px) 6;padding:14px;max-width:92vw;max-height:92vh;overflow:auto;text-align:center}
.mbox img{max-width:100%;margin:6px 0}
#nt{position:fixed;right:10px;bottom:10px;z-index:40}#nt div{background:#0b2a7a;border:2px solid #e11d2e;border-radius:10px;padding:8px;margin-top:6px}
a{color:#8fb0ff}
"""

JS = """
(function(){var ic=['\\u{1F4C4}','\\u26D3','\\u{1F512}','\\u{1F6E1}','\\u{1F526}','\\u{1FAAA}','\\u{1F52B}','\\u{1F4DC}','\\u{1F50D}','\\u{1F3CF}'];
for(var i=0;i<20;i++){var s=document.createElement('span');s.className='fl';s.textContent=ic[i%ic.length];s.style.left=(Math.random()*100)+'vw';s.style.animationDuration=(9+Math.random()*14)+'s';s.style.animationDelay=(-Math.random()*20)+'s';document.body.appendChild(s)}
setInterval(function(){var a=document.activeElement;if(a&&(a.tagName=='INPUT'||a.tagName=='TEXTAREA'))return;location.reload()},3600000)})();
"""

NOTIF = """
(function(){var b=document.createElement('div');b.id='nt';document.body.appendChild(b);
async function p(){try{var r=await fetch('/notif');var j=await r.json();b.innerHTML='';j.forEach(function(x){var d=document.createElement('div');d.textContent=x.name+' ขอเป็นเพื่อน ';var a=document.createElement('button');a.className='sm';a.textContent='รับ';a.onclick=async function(){await fetch('/friend/ok/'+x.id,{method:'POST'});p()};d.appendChild(a);b.appendChild(d)})}catch(z){}}
p();setInterval(p,6000)})();
"""

CHATJS = """
var last=0,box=document.getElementById('cb');
function add(m){var d=document.createElement('div');d.className='m'+(m.ann?' ann':'');var h=document.createElement('b');h.textContent=m.name+'  '+m.ts;d.appendChild(h);
if(m.title){var t=document.createElement('div');t.style.fontWeight='700';t.textContent=m.title;d.appendChild(t)}
var p=document.createElement('div');p.textContent=m.text;d.appendChild(p);
(m.imgs||[]).forEach(function(u){var i=document.createElement('img');i.src=u;i.className='th';d.appendChild(i)});box.appendChild(d);box.scrollTop=box.scrollHeight}
async function poll(){try{var r=await fetch('/chat/'+CH+'/poll?after='+last);var j=await r.json();j.msgs.forEach(function(m){add(m);last=m.id});var s=document.getElementById('stt');if(s&&j.status)s.textContent=j.status}catch(x){}}
document.getElementById('cf').onsubmit=async function(ev){ev.preventDefault();var f=new FormData();f.append('text',document.getElementById('ct').value);var fs=document.getElementById('ci').files;for(var i=0;i<fs.length;i++)f.append('img',fs[i]);document.getElementById('ct').value='';document.getElementById('ci').value='';await fetch('/chat/'+CH+'/send',{method:'POST',body:f});poll()};
poll();setInterval(poll,1500);
"""


def page(title, body, brand=False, alert=""):
    u = cur()
    if brand:
        hd = '<div class="brand"><img src="%s"><div class="unit">กองพันสารวัตรทหารบกที่ 11</div><div class="hello">สวัสดี</div><div class="hello2">แผนกตรวจสอบภายใน</div></div>' % e(LOGO)
    else:
        hd = '<div class="top"><button class="bk" onclick="history.back()">&#8592; ย้อนกลับ</button><div><div class="s1">แผนกตรวจสอบภายใน</div><div class="s2">%s</div></div></div>' % e(title)
    ex = ""
    if u and u["role"] != "admin":
        ex += "<script>" + NOTIF + "</script>"
    if u and u["role"] == "admin":
        ex += "<script>setInterval(function(){var a=document.createElement('a');a.href='/backup';a.download='';document.body.appendChild(a);a.click();a.remove()},3600000)</script>"
    return '<!doctype html><html lang="th"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>%s</title><style>%s</style></head><body>%s<div class="wrap">%s</div>%s<script>%s</script>%s</body></html>' % (e(title), CSS, hd, body, alert, JS, ex)


def fm(action, inner, btn="ตกลง", files=False, cls="btn"):
    return '<form method="post" action="%s" %s>%s<input type="hidden" name="next" value="%s"><button class="%s">%s</button></form>' % (action, 'enctype="multipart/form-data"' if files else "", inner, e(request.path), cls, btn)


def inp(name, label, area=0, val="", req=True, typ="text"):
    r = "required" if req else ""
    if area == 1:
        return '<label>%s</label><textarea name="%s" rows="4" %s>%s</textarea>' % (e(label), name, r, e(val))
    if area == 2:
        return '<label>%s</label><select name="%s"><option value="text">ข้อความ</option><option value="image">รูปภาพ</option></select>' % (e(label), name)
    return '<label>%s</label><input type="%s" name="%s" value="%s" %s>' % (e(label), typ, name, e(val), r)


def fileinp(name="img", label="รูปภาพ (เลือกจากคลังรูปภาพได้หลายรูป)"):
    return '<label>%s</label><input type="file" name="%s" accept="image/*" multiple>' % (e(label), name)


def back():
    return redirect(request.form.get("next") or "/")


def deny(msg="ไม่มีสิทธิ์เข้าถึง"):
    return page("ไม่อนุญาต", '<div class="err">%s</div><a class="btn" href="/">กลับหน้าแรก</a>' % e(msg))


def allow(kind):
    u = cur()
    if not u:
        return False
    return u["role"] == "admin" if K[kind]["p"] == "admin" else top(u)


def fields_form(kind, d=None, dept="", ref=""):
    s = ""
    for k, lb, ar in K[kind]["f"]:
        s += inp(k, lb, ar, (d or {}).get(k, ""), req=(k != "text"))
    s += '<input type="hidden" name="dept" value="%s"><input type="hidden" name="ref" value="%s">' % (e(dept), e(ref))
    if K[kind]["img"]:
        s += fileinp()
    return s


def addbox(kind, label="เพิ่มรายการ", dept="", ref=""):
    if not allow(kind):
        return ""
    return '<details><summary>+ %s</summary>%s</details>' % (e(label), fm("/a/" + kind, fields_form(kind, None, dept, ref), "บันทึก", True))


def ctl(d):
    if not allow(d["kind"]):
        return ""
    return '<a class="sm" href="/edit/%s">แก้ไข</a>' % d["id"] + fm("/del/%s" % d["id"], "", "ลบ", False, "sm r")


@app.route("/a/<kind>", methods=["POST"])
def a_add(kind):
    if kind not in K or not allow(kind):
        return deny()
    d = {k: request.form.get(k, "").strip() for k, _, _ in K[kind]["f"]}
    if K[kind]["img"]:
        d["imgs"] = saveimgs()
    if kind == "law":
        d["cat"] = request.form.get("ref", "")
    add(kind, d, request.form.get("dept", ""))
    return back()


@app.route("/edit/<int:i>", methods=["GET", "POST"])
def a_edit(i):
    d = one(i)
    if not d or d["kind"] not in K or not allow(d["kind"]):
        return deny()
    kind = d["kind"]
    if request.method == "POST":
        nd = {k: request.form.get(k, "").strip() for k, _, _ in K[kind]["f"]}
        if K[kind]["img"]:
            nd["imgs"] = (d.get("imgs") or []) + saveimgs()
        upd(i, **nd)
        return redirect(request.form.get("next") or "/")
    nx = request.referrer or "/"
    body = '<div class="card"><form method="post" enctype="multipart/form-data">%s<input type="hidden" name="next" value="%s"><button class="btn">บันทึกการแก้ไข</button></form>%s</div>' % (fields_form(kind, d), e(nx), imgs(d.get("imgs")))
    return page("แก้ไขรายการ", body)


@app.route("/del/<int:i>", methods=["POST"])
def a_del(i):
    d = one(i)
    u = cur()
    if not d or not u:
        return deny()
    if d["kind"] in K and allow(d["kind"]):
        if d["kind"] == "lawcat":
            for x in rows("law", f=lambda z: z.get("cat") == str(i)):
                delete(x["id"])
        delete(i)
    elif d["kind"] == "review" and (top(u) or (lead(u) and u["dept"] == d["dept"])):
        delete(i)
    elif d["kind"] in ("rolereq",) and top(u):
        delete(i)
    else:
        return deny()
    return back()


def tiles(lst):
    return '<div class="grid">' + "".join('<a class="tile" href="%s"><i>%s</i>%s</a>' % (h, ic, e(t)) for h, t, ic in lst) + "</div>"


@app.route("/")
def home():
    if ident():
        return redirect("/menu")
    return page("หน้าแรก", '<div style="text-align:center"><a class="btn" href="/rb">เข้าสู่ระบบ</a></div>', brand=True)


@app.route("/rb", methods=["GET", "POST"])
def rb_login():
    msg = ""
    if request.method == "POST":
        nm = request.form.get("rb", "").strip()
        if not nm:
            msg = "กรุณากรอกชื่อ Roblox"
        elif any(x["name"].lower() == nm.lower() for x in rows("rbban")):
            msg = "ชื่อนี้ไม่ได้รับอนุญาตให้เข้าสู่ระบบ"
        elif any(x["name"].lower() == nm.lower() for x in rows("rbuser")):
            msg = "ชื่อผู้ใช้นี้ซ้ำแล้ว กรุณาใช้ชื่ออื่น"
        else:
            add("rbuser", {"name": nm})
            session["rb"] = nm
            session["rbk"] = "user"
            session["alert"] = 1
            return redirect("/menu")
    body = ('<div class="err">%s</div>' % e(msg) if msg else "") + '<div class="card"><form method="post">%s<button class="btn">เข้าสู่ระบบ</button></form></div>' % inp("rb", "ชื่อ Roblox")
    return page("เข้าสู่ระบบ Roblox", body, brand=True)


@app.route("/rbout")
def rbout():
    session.clear()
    return redirect("/")


@app.route("/logout")
def logout():
    for k in ("admin", "uid", "app"):
        session.pop(k, None)
    return redirect("/menu")


@app.route("/alertok", methods=["POST"])
def alertok():
    session.pop("alert", None)
    return redirect("/menu")


@app.route("/menu")
def menu():
    if not ident():
        return redirect("/rb")
    u = cur()
    t = [(1, "/news", "ประกาศข่าวสาร", "📢"), (2, "/login", "เข้าสู่ระบบต่างๆ", "🔐"), (3, "/former", "รายชื่ออดีตแผนกตรวจสอบภายใน", "📜"), (4, "/rules", "ระเบียบต่างๆ", "📘"), (5, "/apply", "รับสมัครฝ่ายต่างๆ", "📝"), (6, "/stats", "ดูสถิติผู้สมัคร", "📊"), (7, "/leadapply", "สมัครผู้ควบคุมฝ่ายและคณะบริหาร", "🎖"), (8, "/review", "รีวิวพนักงานหรือร้องเรียนพฤติกรรม", "⚠️"), (10, "/rolereq", "แจ้งขอโรลคณะบริหาร", "🛡")]
    lst = []
    for n, h, tt, ic in t:
        if not tog(n):
            continue
        if n in (4, 6) and not u:
            continue
        lst.append((h, tt, ic))
    if u:
        lst.append(("/panel", "แผงจัดการของฉัน", "🧰"))
        if u["role"] != "admin":
            lst.append(("/profile", "จัดการโปรไฟล์", "👤"))
    if applicant():
        lst.append(("/myapp", "ห้องผู้สมัครของฉัน", "💬"))
    lst.append(("/rbout", "ออกจากระบบ Roblox", "🚪"))
    al = ""
    if session.get("alert"):
        ims = []
        for a in rows("alert"):
            ims += a.get("imgs", [])
        if ims:
            al = '<div class="modal"><div class="mbox">%s<form method="post" action="/alertok"><button class="btn">ถัดไป</button></form></div></div>' % "".join('<img src="%s">' % e(x) for x in ims)
        else:
            session.pop("alert", None)
    return page("เมนูหลัก", '<div class="card">ยินดีต้อนรับ <b>%s</b></div>' % e(session.get("rb") or (u and u["rb"]) or "") + tiles(lst), alert=al)


def need(n):
    if not ident():
        return redirect("/rb")
    if not tog(n):
        return deny("ช่องนี้ปิดอยู่")
    return None


@app.route("/news")
def news():
    r = need(1)
    if r:
        return r
    b = addbox("news", "เพิ่มประกาศ")
    for d in reversed(rows("news")):
        b += '<details><summary>%s <span class="mut">%s</span></summary><div class="pre">%s</div>%s%s</details>' % (e(d["title"]), e(d["ts"]), e(d.get("text", "")), imgs(d.get("imgs")), ctl(d))
    return page(CHN[1], b or "ยังไม่มีประกาศ")


@app.route("/login")
def login_menu():
    r = need(2)
    if r:
        return r
    t = [("/login/director", "เข้าสู่ระบบผู้อำนวยการ", "🎖"), ("/login/lead", "เข้าสู่ระบบผู้ควบคุมฝ่ายและรองผู้ควบคุมฝ่าย", "🛡"), ("/login/staff", "เข้าสู่ระบบเจ้าหน้าที่ตรวจสอบภายใน", "🪪"), ("/login/applicant", "เข้าสู่ระบบผู้สมัคร", "📝")]
    return page(CHN[2], tiles(t))


@app.route("/login/<k>", methods=["GET", "POST"])
def login_do(k):
    r = need(2)
    if r:
        return r
    if k not in ("director", "lead", "staff", "applicant"):
        return deny("ไม่พบหน้า")
    msg = ""
    if request.method == "POST":
        un = request.form.get("uname", "").strip()
        pw = request.form.get("pw", "")
        if k == "director" and un == ADMIN_USER and pw == ADMIN_PASS:
            session["admin"] = 1
            session["rb"] = ADMIN_USER
            return redirect("/panel")
        if k == "applicant":
            a = [x for x in rows("app") if x.get("uname") == un and x.get("pw") == pw and x.get("approved")]
            if a:
                session["app"] = a[0]["id"]
                session["rb"] = a[0]["rb"]
                return redirect("/myapp")
        else:
            roles = {"director": TOP[1:], "lead": ("head", "deputy"), "staff": ("staff",)}[k]
            us = [x for x in rows("user") if x.get("uname") == un and x.get("pw") == pw and pw and x["role"] in roles]
            if us:
                session["uid"] = us[0]["id"]
                session["rb"] = us[0]["rb"]
                return redirect("/panel")
        msg = "ชื่อผู้ใช้หรือรหัสไม่ถูกต้อง หรือยังไม่ได้รับการอนุมัติ"
    body = ('<div class="err">%s</div>' % e(msg) if msg else "") + '<div class="card"><form method="post">%s%s<button class="btn">เข้าสู่ระบบ</button></form></div>' % (inp("uname", "ชื่อผู้ใช้"), inp("pw", "รหัสผ่าน", typ="password"))
    if k == "staff":
        ds = '<select name="dept"><option value="adm">ฝ่ายธุรการ</option><option value="case">ฝ่ายพิจารณาคดีและคำร้อง</option><option value="inv">ฝ่ายสืบสวนสอบสวน</option></select>'
        body += '<details><summary>ขอสมัครบัญชีเจ้าหน้าที่ (รอผู้ควบคุมฝ่ายอนุมัติ)</summary><form method="post" action="/sreq">%s%s%s<label>ฝ่าย</label>%s<button class="btn">ส่งคำขอ</button></form></details>' % (inp("uname", "ชื่อผู้ใช้"), inp("pw", "รหัสผ่าน", typ="password"), inp("rb", "ชื่อ Roblox"), ds)
    return page({"director": "เข้าสู่ระบบผู้อำนวยการ", "lead": "เข้าสู่ระบบผู้ควบคุมฝ่าย", "staff": "เข้าสู่ระบบเจ้าหน้าที่", "applicant": "เข้าสู่ระบบผู้สมัคร"}[k], body)


def uname_taken(un):
    return un == ADMIN_USER or any(x.get("uname") == un for x in rows("user")) or any(x.get("uname") == un for x in rows("app"))


@app.route("/sreq", methods=["POST"])
def sreq():
    un = request.form.get("uname", "").strip()
    d = request.form.get("dept", "adm")
    if not un or uname_taken(un) or any(x.get("uname") == un for x in rows("sreq")):
        return deny("ชื่อผู้ใช้นี้ถูกใช้แล้ว")
    add("sreq", {"uname": un, "pw": request.form.get("pw", ""), "rb": request.form.get("rb", "").strip(), "sub": d}, "adm" if d == "adm" else "inv")
    return page("ส่งคำขอแล้ว", '<div class="ok">ส่งคำขอแล้ว รอผู้ควบคุมฝ่ายอนุมัติ</div>')


@app.route("/former")
def former():
    r = need(3)
    if r:
        return r
    b = addbox("former", "เพิ่มรายชื่ออดีต")
    b += '<div style="overflow-x:auto"><table><tr><th>ยศ</th><th>ชื่อ Roblox</th><th>เริ่ม</th><th>สิ้นสุด</th><th>เหตุผล</th><th>บันทึกเมื่อ</th><th></th></tr>'
    for d in reversed(rows("former")):
        b += "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (e(d.get("rank")), e(d.get("rb")), e(d.get("start")), e(d.get("end")), e(d.get("reason")), e(d["ts"]), ctl(d))
    return page(CHN[3], b + "</table></div>")


@app.route("/rules")
def rules():
    r = need(4)
    if r:
        return r
    u = cur()
    if not u:
        return deny("เฉพาะเจ้าหน้าที่ภายในเท่านั้น")
    b = ""
    for dp, nm in (("dress", "ระเบียบแต่งกาย"), ("duty", "กฎระเบียบและการปฏิบัติหน้าที่")):
        b += "<h3>%s</h3>" % nm + addbox("rule", "เพิ่ม" + nm, dp)
        for d in rows("rule", dp):
            b += '<details><summary>%s</summary><div class="pre">%s</div>%s%s</details>' % (e(d.get("title")), e(d.get("text", "")), imgs(d.get("imgs")), ctl(d))
    return page(CHN[4], b)


@app.route("/apply")
def apply_menu():
    r = need(5)
    if r:
        return r
    return page(CHN[5], tiles([("/apply/adm", "สมัครธุรการ", "🗂"), ("/apply/inv", "รับสมัครสืบสวนสอบสวนและพิจารณาคดีและคำร้อง", "🔎"), ("/result", "ดูผลการสมัคร", "📋")]))


def form_fields(d):
    if d == "lead":
        return [{"label": x, "type": "image"} for x in LEADF]
    return rows("field", d)


def submit_app(d, back_to):
    rb = request.form.get("rb", "").strip()
    un = request.form.get("uname", "").strip()
    pw = request.form.get("pw", "")
    if not rb or not un or not pw:
        return deny("กรุณากรอกชื่อ Roblox ชื่อผู้ใช้ และรหัสผ่านให้ครบ")
    if uname_taken(un) or any(x.get("uname") == un for x in rows("sreq")):
        return deny("ชื่อผู้ใช้นี้ถูกใช้แล้ว")
    vals = []
    for i, f in enumerate(form_fields(d)):
        if f["type"] == "image":
            vals.append({"label": f["label"], "type": "image", "val": saveimgs("f%d" % i)})
        else:
            vals.append({"label": f["label"], "type": "text", "val": request.form.get("f%d" % i, "")})
    add("app", {"rb": rb, "uname": un, "pw": pw, "vals": vals, "approved": 0, "status": "รออนุมัติ"}, d)
    return page("ส่งแล้ว", '<div class="ok">ส่งใบสมัครแล้ว รอการอนุมัติ หลังอนุมัติให้เข้าสู่ระบบผู้สมัครด้วยชื่อผู้ใช้และรหัสที่ตั้งไว้</div>')


def apply_form(d, title):
    u = cur()
    s = ""
    for i, f in enumerate(form_fields(d)):
        s += fileinp("f%d" % i, f["label"]) if f["type"] == "image" else inp("f%d" % i, f["label"], 1 if f["type"] == "area" else 0)
    b = '<div class="card"><form method="post" enctype="multipart/form-data">%s%s%s%s<button class="btn">ส่งใบสมัคร</button></form></div>' % (inp("rb", "ชื่อ Roblox"), inp("uname", "ชื่อผู้ใช้สำหรับเข้าสู่ระบบผู้สมัคร"), inp("pw", "รหัสผ่าน", typ="password"), s)
    if u and u["role"] == "admin" and d != "lead":
        b += "<details><summary>จัดการช่องกรอก (แอดมิน)</summary>"
        b += addbox("field", "เพิ่มช่องกรอก", d)
        for f in rows("field", d):
            b += '<div class="card">%s (%s) %s</div>' % (e(f["label"]), e(f["type"]), ctl(f))
        b += "</details>"
    return page(title, b)


@app.route("/apply/<d>", methods=["GET", "POST"])
def apply_do(d):
    r = need(5)
    if r:
        return r
    if d not in ("adm", "inv"):
        return deny("ไม่พบหน้า")
    if request.method == "POST":
        return submit_app(d, "/apply")
    return apply_form(d, "สมัครธุรการ" if d == "adm" else "รับสมัครสืบสวนสอบสวนและพิจารณาคดีและคำร้อง")


@app.route("/leadapply", methods=["GET", "POST"])
def leadapply():
    r = need(7)
    if r:
        return r
    if request.method == "POST":
        return submit_app("lead", "/")
    return apply_form("lead", CHN[7])


@app.route("/result", methods=["GET", "POST"])
def result():
    r = need(5)
    if r:
        return r
    b = '<div class="card"><form method="post">%s<button class="btn">ค้นหา</button></form></div>' % inp("rb", "ชื่อ Roblox")
    if request.method == "POST":
        nm = request.form.get("rb", "").strip().lower()
        fnd = [x for x in rows("app") if x["rb"].lower() == nm and x.get("approved")]
        if not fnd:
            b += '<div class="err">ไม่มีในฐานข้อมูล</div>'
        for x in fnd:
            st = "ข้อมูลเป็นความลับ" if x["dept"] == "inv" else x.get("status")
            b += '<div class="card"><b>%s</b><br>%s<br>สถานะ: %s</div>' % (e(x["rb"]), e(DEPTS[x["dept"]]), e(st))
    return page("ดูผลการสมัคร", b)


@app.route("/stats")
def stats():
    r = need(6)
    if r:
        return r
    if not cur():
        return deny()
    u = cur()
    ap = rows("app")
    b = '<div style="overflow-x:auto"><table><tr><th>สถานะ</th><th>ธุรการ</th><th>สืบสวนฯ</th><th>ผู้ควบคุมฯ/บริหาร</th>%s</tr>' % ("<th></th>" if u["role"] == "admin" else "")
    for s in ["รออนุมัติ"] + AST + [x for x in LST if x not in AST]:
        c = [len([x for x in ap if x["dept"] == d and x.get("status") == s]) for d in ("adm", "inv", "lead")]
        b += "<tr><td>%s</td><td>%d</td><td>%d</td><td>%d</td>" % (e(s), c[0], c[1], c[2])
        if u["role"] == "admin":
            b += "<td>" + fm("/statclear", '<input type="hidden" name="s" value="%s">' % e(s), "ล้าง", False, "sm r") + "</td>"
        b += "</tr>"
    return page(CHN[6], b + '</table></div><div class="mut">อัปเดตอัตโนมัติทุก 1 ชั่วโมง</div>')


@app.route("/statclear", methods=["POST"])
def statclear():
    u = cur()
    if not u or u["role"] != "admin":
        return deny()
    for x in rows("app", f=lambda z: z.get("status") == request.form.get("s")):
        delete(x["id"])
    return back()


@app.route("/review", methods=["GET", "POST"])
def review():
    r = need(8)
    if r:
        return r
    msg = ""
    if request.method == "POST":
        nm = request.form.get("rb", "").strip().lower()
        t = [x for x in rows("user") if x["rb"].lower() == nm]
        if not t:
            msg = "ชื่อ Roblox ไม่ตรงกับรายชื่อเจ้าหน้าที่ ไม่สามารถส่งได้"
        else:
            add("review", {"rb": t[0]["rb"], "text": request.form.get("text", ""), "imgs": saveimgs(), "by": session.get("rb", "")}, t[0]["dept"])
            msg = "ok"
    b = ""
    if msg == "ok":
        b += '<div class="ok">ส่งเรียบร้อย</div>'
    elif msg:
        b += '<div class="err">%s</div>' % e(msg)
    b += '<div class="card"><form method="post" enctype="multipart/form-data">%s%s%s<button class="btn">ส่ง</button></form></div>' % (inp("rb", "ชื่อ Roblox ของเจ้าหน้าที่"), inp("text", "พฤติกรรม", 1), fileinp())
    u = cur()
    if mgr(u):
        b += "<h3>รายการที่ส่งเข้ามา</h3>"
        for d in reversed(rows("review")):
            if top(u) or d["dept"] == u["dept"]:
                b += '<details><summary>%s <span class="mut">%s</span></summary><div class="pre">%s</div>%s%s</details>' % (e(d["rb"]), e(d["ts"]), e(d.get("text")), imgs(d.get("imgs")), fm("/del/%s" % d["id"], "", "ลบ", False, "sm r"))
    return page(CHN[8], b)


@app.route("/rolereq", methods=["GET", "POST"])
def rolereq():
    r = need(10)
    if r:
        return r
    msg = ""
    if request.method == "POST":
        un = request.form.get("uname", "").strip()
        if uname_taken(un):
            msg = "ชื่อผู้ใช้นี้ถูกใช้แล้ว"
        else:
            add("rolereq", {k: request.form.get(k, "").strip() for k in ("rb", "rank", "pos", "uname", "pw")})
            msg = "ok"
    b = '<div class="ok">ส่งเรียบร้อย</div>' if msg == "ok" else ('<div class="err">%s</div>' % e(msg) if msg else "")
    b += '<div class="card"><form method="post">%s%s%s%s%s<button class="btn">ส่ง</button></form></div>' % (inp("rb", "ชื่อ Roblox"), inp("rank", "ยศ"), inp("pos", "ตำแหน่ง"), inp("uname", "ชื่อผู้ใช้ที่ต้องการ"), inp("pw", "รหัสผ่าน", typ="password"))
    u = cur()
    if top(u):
        b += "<h3>คำขอที่รออนุมัติ</h3>"
        for d in rows("rolereq"):
            b += '<div class="card">%s | %s | %s %s %s</div>' % (e(d["rb"]), e(d["rank"]), e(d["pos"]), fm("/rolereq/ok/%s" % d["id"], "", "อนุมัติ", False, "sm"), fm("/del/%s" % d["id"], "", "ไม่อนุมัติ", False, "sm r"))
    return page(CHN[10], b)


@app.route("/rolereq/ok/<int:i>", methods=["POST"])
def rolereq_ok(i):
    d = one(i, "rolereq")
    if not top(cur()) or not d:
        return deny()
    add("user", {"uname": d["uname"], "pw": d["pw"], "rb": d["rb"], "role": "exec", "title": (d["rank"] + " " + d["pos"]).strip(), "sub": "", "st": [], "avatar": "", "bio": ""}, "")
    delete(i)
    return back()


@app.route("/panel")
def panel():
    u = cur()
    if not u:
        return redirect("/menu")
    t = []
    r = u["role"]
    if mgr(u) or r == "staff":
        t.append(("/roster", "รายชื่อเจ้าหน้าที่" if r == "staff" else "รายชื่อผู้ควบคุมฝ่ายและเจ้าหน้าที่", "👥"))
    if top(u):
        t += [("/queue/adm", "ใบสมัครธุรการ", "🗂"), ("/queue/inv", "ใบสมัครสืบสวนฯ", "🔎"), ("/queue/lead", "ใบสมัครผู้ควบคุมฝ่ายและบริหาร", "🎖"), ("/sreqs", "คำขอบัญชีเจ้าหน้าที่", "🪪"), ("/former", "รายชื่ออดีต", "📜"), ("/rolereq", "คำขอโรลบริหาร", "🛡"), ("/accounts", "ตั้งบัญชีผู้ควบคุมฝ่ายและบริหาร", "🔑"), ("/chat/app:adm", "แชทผู้สมัครธุรการ", "💬"), ("/chat/app:inv", "แชทผู้สมัครสืบสวนฯ", "💬"), ("/chat/app:lead", "แชทผู้สมัครผู้ควบคุมฝ่าย/บริหาร", "💬"), ("/annc/adm", "ประกาศผู้สมัครธุรการ", "📣"), ("/annc/inv", "ประกาศผู้สมัครสืบสวนฯ", "📣"), ("/annc/lead", "ประกาศผู้สมัครบริหาร", "📣"), ("/review", "รีวิว/ร้องเรียน", "⚠️"), ("/chat/susp", "แชทผู้ถูกพักราชการ", "⛔")]
    if lead(u):
        d = u["dept"]
        t += [("/queue/" + d, "ใบสมัครของฝ่าย", "🗂"), ("/sreqs", "คำขอบัญชีเจ้าหน้าที่", "🪪"), ("/chat/app:" + d, "แชทผู้สมัครของฝ่าย", "💬"), ("/annc/" + d, "ประกาศถึงผู้สมัคร", "📣"), ("/review", "รีวิว/ร้องเรียน", "⚠️"), ("/chat/susp", "แชทผู้ถูกพักราชการ", "⛔")]
    if r == "admin":
        t += [("/toggles", "เปิดปิดช่องต่างๆ", "🎚"), ("/alerts", "ประกาศแจ้งเตือน", "🖼"), ("/laws", "ข้อกฎหมาย", "⚖️"), ("/snmgr", "จัดการสถานะประจำวัน", "🏷"), ("/rbusers", "รายชื่อผู้เข้าสู่ระบบเว็บไซต์", "🌐"), ("/backup", "ดาวน์โหลดไฟล์สำรอง", "💾")]
    t += [("/rules", "ระเบียบต่างๆ", "📘"), ("/stats", "สถิติผู้สมัคร", "📊")]
    if r != "admin":
        t += [("/profile", "จัดการโปรไฟล์", "👤"), ("/friends", "เพื่อน", "🤝")]
    t.append(("/logout", "ออกจากระบบ", "🚪"))
    return page("แผงจัดการ", '<div class="card">%s <b>%s</b></div>' % (e(rank(u)), e(u["rb"])) + tiles(t))


def can_status(a, t):
    if a["id"] == t["id"] and a["role"] != "admin":
        return False
    r, tr = a["role"], t["role"]
    if r == "admin":
        return tr != "admin"
    if r == "exec":
        return tr in ("head", "deputy", "assist", "staff")
    if r in ("director", "vice", "assist"):
        return tr in ("head", "deputy")
    if r in ("head", "deputy"):
        return tr == "staff" and t["dept"] == a["dept"]
    return False


def can_del(a, t):
    if a["id"] == t["id"]:
        return False
    if a["role"] == "admin":
        return t["role"] != "admin"
    if a["role"] in TOP:
        return t["role"] in ("head", "deputy", "staff")
    if lead(a):
        return t["role"] == "staff" and t["dept"] == a["dept"]
    return False


def urow(a, t):
    chips = "".join('<span class="chip">%s</span>' % e(s) for s in t.get("st", []))
    b = '<div class="card"><a href="/user/%s"><b>%s</b></a> <span class="mut">%s%s</span><div>%s</div>' % (t["id"], e(t["rb"]), e(rank(t)), (" - " + SUBS[t["sub"]]) if t.get("sub") in SUBS else "", chips)
    if can_status(a, t):
        cb = "".join('<label><input type="checkbox" name="st" value="%s" %s> %s</label><br>' % (e(s), "checked" if s in t.get("st", []) else "", e(s)) for s in sn_names())
        b += "<details><summary>สถานะ</summary>%s</details>" % fm("/status/%s" % t["id"], cb, "บันทึกสถานะ", False, "sm")
    if can_del(a, t):
        if t["role"] == "staff" and mgr(a):
            mv = '<select name="to"><option value="adm">ฝ่ายธุรการ</option><option value="case">ฝ่ายพิจารณาคดีและคำร้อง</option><option value="inv">ฝ่ายสืบสวนสอบสวน</option></select>'
            b += "<details><summary>ย้ายฝ่าย</summary>%s</details>" % fm("/move/%s" % t["id"], mv, "ส่ง", False, "sm")
        b += "<details><summary>แก้ไข</summary>%s</details>" % fm("/uedit/%s" % t["id"], inp("rb", "ชื่อ Roblox", 0, t["rb"]), "บันทึก", False, "sm")
        if t["role"] == "staff":
            b += fm("/udel/%s" % t["id"], "", "ลบ", False, "sm r")
        else:
            rs = inp("reason", "เหตุผลที่ลบ (พิมพ์เอง)") + inp("start", "วันที่เริ่มทำงาน (พิมพ์เอง)") + inp("end", "วันที่หยุดทำงาน (พิมพ์เอง)")
            b += "<details><summary>ลบ</summary>%s</details>" % fm("/udel/%s" % t["id"], rs, "ยืนยันลบ", False, "sm r")
    return b + "</div>"


@app.route("/roster")
def roster():
    u = cur()
    if not u:
        return deny()
    us = rows("user")
    b = ""
    if u["role"] == "staff":
        for t in us:
            if t["id"] == u["id"]:
                b += urow(u, t)
        return page("รายชื่อของฉัน", b)
    if not mgr(u):
        return deny()
    if top(u):
        ex = [t for t in us if t["role"] in TOP]
        b += "<h3>คณะบริหาร</h3>" + "".join(urow(u, t) for t in ex)
    for d in ("adm", "inv"):
        if not top(u) and u["dept"] != d:
            continue
        mem = [t for t in us if t["dept"] == d]
        b += "<h2>%s</h2>" % e(DEPTS[d])
        for t in [x for x in mem if x["role"] == "head"] + [x for x in mem if x["role"] == "deputy"]:
            b += urow(u, t)
        if d == "adm":
            b += "<h3>สมาชิก</h3>" + "".join(urow(u, t) for t in mem if t["role"] == "staff")
        else:
            for sb in ("case", "inv"):
                b += "<h3>%s</h3>" % e(SUBS[sb]) + "".join(urow(u, t) for t in mem if t["role"] == "staff" and t.get("sub") == sb)
        b += "<details><summary>+ เพิ่มสมาชิก</summary>%s</details>" % fm("/uadd/" + d, inp("rb", "ชื่อ Roblox") + ('<label>ฝ่ายย่อย</label><select name="sub"><option value="case">ฝ่ายพิจารณาคดีและคำร้อง</option><option value="inv">ฝ่ายสืบสวนสอบสวน</option></select>' if d == "inv" else ""), "เพิ่ม")
    return page("รายชื่อ", b)


@app.route("/uadd/<d>", methods=["POST"])
def uadd(d):
    u = cur()
    if d not in ("adm", "inv") or not mgr(u) or (lead(u) and u["dept"] != d):
        return deny()
    rb = request.form.get("rb", "").strip()
    if rb:
        add("user", {"uname": "m_" + secrets.token_hex(4), "pw": "", "rb": rb, "role": "staff", "sub": request.form.get("sub", "") if d == "inv" else "", "st": [], "avatar": "", "bio": ""}, d)
    return back()


def target(i):
    a = cur()
    t = one(i, "user")
    return a, t


@app.route("/status/<int:i>", methods=["POST"])
def status(i):
    a, t = target(i)
    if not a or not t or not can_status(a, t):
        return deny()
    sel = [x for x in request.form.getlist("st") if x in sn_names()]
    upd(i, st=sel)
    return back()


@app.route("/move/<int:i>", methods=["POST"])
def move(i):
    a, t = target(i)
    if not a or not t or not can_del(a, t) or not mgr(a):
        return deny()
    to = request.form.get("to")
    if to not in ("adm", "case", "inv"):
        return deny()
    upd(i, sub="" if to == "adm" else to, _dept="adm" if to == "adm" else "inv")
    return back()


@app.route("/uedit/<int:i>", methods=["POST"])
def uedit(i):
    a, t = target(i)
    if not a or not t or not can_del(a, t):
        return deny()
    if request.form.get("rb", "").strip():
        upd(i, rb=request.form["rb"].strip())
    return back()


@app.route("/udel/<int:i>", methods=["POST"])
def udel(i):
    a, t = target(i)
    if not a or not t or not can_del(a, t):
        return deny()
    if t["role"] != "staff":
        f = request.form
        if not (f.get("reason", "").strip() and f.get("start", "").strip() and f.get("end", "").strip()):
            return deny("ต้องกรอกเหตุผล วันที่เริ่ม และวันที่หยุดทำงาน")
        add("former", {"rank": rank(t), "rb": t["rb"], "start": f["start"], "end": f["end"], "reason": f["reason"]})
    delete(i)
    return back()


@app.route("/accounts", methods=["GET", "POST"])
def accounts():
    u = cur()
    if not top(u):
        return deny()
    msg = ""
    opts = ["director", "vice", "assist", "exec", "head", "deputy"] if u["role"] == "admin" else ["head", "deputy"]
    if request.method == "POST":
        f = request.form
        un = f.get("uname", "").strip()
        ro = f.get("role")
        if ro not in opts or not un or not f.get("pw") or uname_taken(un):
            msg = "ข้อมูลไม่ถูกต้องหรือชื่อผู้ใช้ซ้ำ"
        else:
            dp = f.get("dept", "adm") if ro in ("head", "deputy") else ""
            add("user", {"uname": un, "pw": f["pw"], "rb": f.get("rb", "").strip(), "role": ro, "sub": "", "st": [], "avatar": "", "bio": ""}, dp)
            msg = "ok"
    b = '<div class="ok">เพิ่มบัญชีแล้ว</div>' if msg == "ok" else ('<div class="err">%s</div>' % e(msg) if msg else "")
    ro = "".join('<option value="%s">%s</option>' % (o, ROLES[o]) for o in opts)
    b += '<div class="card"><form method="post">%s%s%s<label>ตำแหน่ง</label><select name="role">%s</select><label>ฝ่าย (สำหรับผู้ควบคุมฝ่าย)</label><select name="dept"><option value="adm">ธุรการ</option><option value="inv">สืบสวนสอบสวนและพิจารณาคดี</option></select><button class="btn">เพิ่มบัญชี</button></form></div>' % (inp("uname", "ชื่อผู้ใช้"), inp("pw", "รหัสผ่าน"), inp("rb", "ชื่อ Roblox"), ro)
    b += "<h3>บัญชีทั้งหมด</h3>"
    for t in rows("user"):
        if t["role"] != "staff":
            b += urow(u, t)
    return page("จัดการบัญชี", b)


@app.route("/sreqs")
def sreqs():
    u = cur()
    if not mgr(u):
        return deny()
    b = ""
    for d in rows("sreq"):
        if top(u) or d["dept"] == u["dept"]:
            b += '<div class="card">%s | %s | %s %s %s</div>' % (e(d["rb"]), e(d["uname"]), e(SUBS.get(d["sub"], "ฝ่ายธุรการ")), fm("/sreq/ok/%s" % d["id"], "", "อนุมัติ", False, "sm"), fm("/sreq/no/%s" % d["id"], "", "ไม่อนุมัติ", False, "sm r"))
    return page("คำขอบัญชีเจ้าหน้าที่", b or "ไม่มีคำขอ")


@app.route("/sreq/<act>/<int:i>", methods=["POST"])
def sreq_act(act, i):
    u = cur()
    d = one(i, "sreq")
    if not mgr(u) or not d or (lead(u) and u["dept"] != d["dept"]):
        return deny()
    if act == "ok":
        add("user", {"uname": d["uname"], "pw": d["pw"], "rb": d["rb"], "role": "staff", "sub": "" if d["sub"] == "adm" else d["sub"], "st": [], "avatar": "", "bio": ""}, d["dept"])
    delete(i)
    return back()


@app.route("/queue/<d>")
def queue(d):
    u = cur()
    if d not in DEPTS or not (top(u) or (lead(u) and u["dept"] == d and d != "lead")):
        return deny()
    b = ""
    sts = LST if d == "lead" else AST
    for x in reversed(rows("app", d)):
        v = "".join("<div><b>%s:</b> %s</div>" % (e(z["label"]), imgs(z["val"]) if z["type"] == "image" else e(z["val"])) for z in x["vals"])
        c = '<div class="card"><b>%s</b> <span class="mut">%s</span>%s' % (e(x["rb"]), e(x["ts"]), v)
        if not x.get("approved"):
            c += fm("/app/ok/%s" % x["id"], "", "อนุมัติ", False, "sm") + fm("/app/no/%s" % x["id"], "", "ไม่อนุมัติ", False, "sm r")
        else:
            so = "".join('<option %s>%s</option>' % ("selected" if s == x.get("status") else "", e(s)) for s in sts)
            c += "<div>สถานะ: <b>%s</b></div>" % e(x.get("status"))
            c += fm("/app/st/%s" % x["id"], '<select name="s">%s</select>' % so, "อัปเดตสถานะผู้สมัคร", False, "sm")
            if x.get("status") == "เป็นเจ้าหน้าที่แล้ว" and d != "lead":
                c += fm("/app/staff/%s" % x["id"], "", "เพิ่มเข้าทะเบียนฝ่ายและลบผู้สมัคร", False, "sm")
                try:
                    if datetime.now() - datetime.strptime(x.get("sts", now()), "%Y-%m-%d %H:%M:%S") > timedelta(days=3):
                        c += '<div class="err">เกิน 3 วันแล้ว ควรเพิ่มเข้าทะเบียน</div>'
                except Exception:
                    pass
            c += fm("/app/no/%s" % x["id"], "", "ลบ", False, "sm r")
        b += c + "</div>"
    return page("ใบสมัคร - " + DEPTS[d], b or "ไม่มีใบสมัคร")


@app.route("/app/<act>/<int:i>", methods=["POST"])
def app_act(act, i):
    u = cur()
    x = one(i, "app")
    if not x or not (top(u) or (lead(u) and u["dept"] == x["dept"] and x["dept"] != "lead")):
        return deny()
    if act == "ok":
        upd(i, approved=1, status="สมัครผ่านแล้ว" if x["dept"] == "lead" else "สมัครเรียบร้อย")
    elif act == "st":
        s = request.form.get("s")
        upd(i, status=s, sts=now())
    elif act == "staff" and x["dept"] != "lead":
        add("user", {"uname": "m_" + secrets.token_hex(4), "pw": "", "rb": x["rb"], "role": "staff", "sub": "case" if x["dept"] == "inv" else "", "st": [], "avatar": "", "bio": ""}, x["dept"])
        delete(i)
    elif act == "no":
        delete(i)
    return back()


@app.route("/annc/<d>", methods=["GET", "POST"])
def annc(d):
    u = cur()
    if d not in DEPTS or not (top(u) or (lead(u) and u["dept"] == d and d != "lead")):
        return deny()
    msg = ""
    if request.method == "POST":
        add("msg", {"name": who(), "title": request.form.get("title", ""), "text": request.form.get("text", ""), "imgs": saveimgs(), "ann": 1}, "app:" + d)
        msg = '<div class="ok">ประกาศแล้ว</div>'
    return page("ประกาศผู้สมัคร", msg + '<div class="card"><form method="post" enctype="multipart/form-data">%s%s%s<button class="btn">ประกาศ</button></form></div>' % (inp("title", "หัวข้อ"), inp("text", "รายละเอียด", 1), fileinp()))


def who():
    u = cur()
    if u:
        return u["rb"] + " (" + rank(u) + ")"
    a = applicant()
    return a["rb"] if a else "?"


def friends_ok(a, b):
    return any(x.get("state") == "ok" and {str(x["a"]), str(x["b"])} == {str(a), str(b)} for x in rows("friend"))


def chat_ok(ch):
    u = cur()
    k, _, v = ch.partition(":")
    if k == "susp":
        return bool(u) and (("พักราชการ" in u.get("st", [])) or mgr(u))
    if k == "app":
        a = applicant()
        if a and a["dept"] == v:
            return True
        return bool(u) and (top(u) or (lead(u) and u["dept"] == v))
    if k == "dm" and u and u["id"]:
        p = v.split("-")
        return len(p) == 2 and str(u["id"]) in p and friends_ok(p[0], p[1])
    return False


def chatbox(ch):
    return '<div id="cb" class="cb"></div><form id="cf" class="cf"><input id="ct" type="text" placeholder="พิมพ์ข้อความ" autocomplete="off"><input type="file" id="ci" accept="image/*" multiple><button class="btn">ส่ง</button></form><script>var CH="%s";%s</script>' % (e(ch), CHATJS)


@app.route("/chat/<ch>")
def chat(ch):
    if not chat_ok(ch):
        return deny()
    nm = {"susp": "แชทผู้ถูกพักราชการ", "app": "แชทผู้สมัคร", "dm": "แชทเพื่อน"}[ch.split(":")[0]]
    extra = ""
    u = cur()
    if u and "พักราชการ" in u.get("st", []):
        extra = '<div class="err">คุณอยู่ในสถานะพักราชการ ใช้งานได้เฉพาะแชทนี้</div><a class="sm" href="/logout">ออกจากระบบ</a>'
    return page(nm + (" - " + DEPTS.get(ch.partition(":")[2], "") if ch.startswith("app:") else ""), extra + chatbox(ch))


@app.route("/chat/<ch>/poll")
def chat_poll(ch):
    if not chat_ok(ch):
        return jsonify(msgs=[])
    after = int(request.args.get("after", 0) or 0)
    ms = [{"id": m["id"], "name": m["name"], "text": m.get("text", ""), "title": m.get("title", ""), "imgs": m.get("imgs", []), "ann": m.get("ann", 0), "ts": m["ts"]} for m in rows("msg", ch, lambda z: z["id"] > after)]
    st = ""
    a = applicant()
    if a:
        x = one(a["id"], "app")
        st = x.get("status", "") if x else ""
    return jsonify(msgs=ms[-200:], status=st)


@app.route("/chat/<ch>/send", methods=["POST"])
def chat_send(ch):
    if not chat_ok(ch):
        return jsonify(ok=0)
    t = request.form.get("text", "").strip()
    im = saveimgs()
    if t or im:
        add("msg", {"name": who(), "text": t, "imgs": im}, ch)
    return jsonify(ok=1)


@app.route("/myapp")
def myapp():
    a = applicant()
    if not a:
        return deny()
    b = '<div class="card">สถานะของฉัน: <b id="stt">%s</b></div>' % e(a.get("status"))
    b += "<details><summary>ประกาศจากผู้อำนวยการ</summary>" + "".join('<div class="card"><b>%s</b><div class="pre">%s</div>%s</div>' % (e(d["title"]), e(d.get("text", "")), imgs(d.get("imgs"))) for d in reversed(rows("news"))) + "</details>"
    return page("ห้องผู้สมัคร", b + chatbox("app:" + a["dept"]))


@app.route("/profile", methods=["GET", "POST"])
def profile():
    u = cur()
    if not u or u["role"] == "admin":
        return deny()
    if request.method == "POST":
        im = saveimgs("avatar")
        kw = {"bio": request.form.get("bio", "")[:50]}
        if im:
            kw["avatar"] = im[0]
        upd(u["id"], **kw)
        return redirect("/profile")
    u = one(u["id"])
    b = '<div class="card">%s<br><b>%s</b> <span class="mut">%s</span><form method="post" enctype="multipart/form-data">%s%s<button class="btn">ตกลง</button></form></div>' % ('<img class="th" src="%s">' % e(u["avatar"]) if u.get("avatar") else "", e(u["rb"]), e(rank(u)), fileinp("avatar", "เปลี่ยนรูปโปรไฟล์ (เลือกจากคลังรูปภาพ)"), '<label>ข้อความหน้าโปรไฟล์ (ไม่เกิน 50 ตัวอักษร)</label><input name="bio" maxlength="50" value="%s">' % e(u.get("bio", "")))
    return page("จัดการโปรไฟล์", b)


@app.route("/user/<int:i>")
def user_view(i):
    a = cur()
    t = one(i, "user")
    if not a or not t:
        return deny()
    b = '<div class="card">%s<br><b>%s</b> <span class="mut">%s</span><div class="pre">%s</div>' % ('<img class="th" src="%s">' % e(t["avatar"]) if t.get("avatar") else "", e(t["rb"]), e(rank(t)), e(t.get("bio", "")))
    if a["id"] != t["id"] and a["role"] != "admin":
        b += fm("/friend/add/%s" % i, "", "เพิ่มเพื่อน", False, "sm")
    return page("โปรไฟล์", b + "</div>")


@app.route("/friend/<act>/<int:i>", methods=["POST"])
def friend(act, i):
    u = cur()
    if not u or not u["id"]:
        return deny()
    if act == "add":
        if not any({str(x["a"]), str(x["b"])} == {str(u["id"]), str(i)} for x in rows("friend")):
            add("friend", {"a": u["id"], "b": i, "state": "pending"})
    elif act == "ok":
        for x in rows("friend", f=lambda z: z["id"] == i and str(z["b"]) == str(u["id"])):
            upd(i, state="ok")
    return back() if request.form.get("next") else jsonify(ok=1)


@app.route("/notif")
def notif():
    u = cur()
    if not u or not u["id"]:
        return jsonify([])
    out = []
    for x in rows("friend", f=lambda z: z.get("state") == "pending" and str(z["b"]) == str(u["id"])):
        s = one(x["a"], "user")
        out.append({"id": x["id"], "name": s["rb"] if s else "?"})
    return jsonify(out)


@app.route("/friends")
def friends():
    u = cur()
    if not u or not u["id"]:
        return deny()
    b = ""
    for x in rows("friend", f=lambda z: z.get("state") == "ok" and str(u["id"]) in (str(z["a"]), str(z["b"]))):
        o = x["b"] if str(x["a"]) == str(u["id"]) else x["a"]
        t = one(o, "user")
        if t:
            lo, hi = sorted([int(u["id"]), int(o)])
            b += '<div class="card"><a href="/user/%s">%s</a> <a class="sm" href="/chat/dm:%d-%d">แชท</a></div>' % (t["id"], e(t["rb"]), lo, hi)
    return page("เพื่อน", b or "ยังไม่มีเพื่อน")


@app.route("/toggles", methods=["GET", "POST"])
def toggles():
    u = cur()
    if not u or u["role"] != "admin":
        return deny()
    tog(1)
    r = rows("tog")[0]
    if request.method == "POST":
        n = request.form.get("n")
        upd(r["id"], **{n: not r.get(n)})
        return redirect("/toggles")
    b = ""
    for n, nm in CHN.items():
        on = r.get(str(n))
        b += '<div class="card">%d. %s %s</div>' % (n, e(nm), '<form method="post" style="display:inline"><input type="hidden" name="n" value="%d"><button class="sm">%s</button></form>' % (n, "เปิดอยู่ (กดเพื่อปิด)" if on else "ปิดอยู่ (กดเพื่อเปิด)"))
    return page("เปิดปิดช่องต่างๆ", b)


@app.route("/alerts")
def alerts():
    u = cur()
    if not u or u["role"] != "admin":
        return deny()
    b = addbox("alert", "เพิ่มรูปประกาศแจ้งเตือน")
    for d in rows("alert"):
        b += '<div class="card">%s %s</div>' % (imgs(d.get("imgs")), ctl(d))
    return page("ประกาศแจ้งเตือน", b)


@app.route("/laws")
def laws():
    u = cur()
    if not u or u["role"] != "admin":
        return deny()
    b = addbox("lawcat", "เพิ่มหมวดหมู่")
    for c in rows("lawcat"):
        b += "<details><summary>%s</summary>%s%s" % (e(c["title"]), ctl(c), addbox("law", "เพิ่มหัวข้อย่อย", "", str(c["id"])))
        for l in rows("law", f=lambda z: z.get("cat") == str(c["id"])):
            b += '<div class="card"><b>%s</b><div class="pre">%s</div>%s</div>' % (e(l["title"]), e(l.get("text", "")), ctl(l))
        b += "</details>"
    return page("ข้อกฎหมาย", b)


@app.route("/snmgr")
def snmgr():
    u = cur()
    if not u or u["role"] != "admin":
        return deny()
    b = addbox("sn", "เพิ่มสถานะ")
    b += "<table>" + "".join("<tr><td>%s</td><td>%s</td></tr>" % (e(d["name"]), ctl(d)) for d in rows("sn")) + "</table>"
    return page("จัดการสถานะประจำวัน", b)


@app.route("/rbusers")
def rbusers():
    u = cur()
    if not u or u["role"] != "admin":
        return deny()
    b = "".join('<div class="card">%s <span class="mut">%s</span> %s</div>' % (e(d["name"]), e(d["ts"]), fm("/rbdel/%s" % d["id"], "", "ลบ", False, "sm r")) for d in rows("rbuser"))
    return page("รายชื่อผู้เข้าสู่ระบบเว็บไซต์", b or "ยังไม่มี")


@app.route("/rbdel/<int:i>", methods=["POST"])
def rbdel(i):
    u = cur()
    d = one(i, "rbuser")
    if not u or u["role"] != "admin" or not d:
        return deny()
    add("rbban", {"name": d["name"]})
    delete(i)
    return back()


@app.route("/backup")
def backup():
    u = cur()
    if not u or u["role"] != "admin":
        return deny()
    fn = os.path.join(BK, "download_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".json")
    with open(fn, "w", encoding="utf-8") as f:
        json.dump(dump(), f, ensure_ascii=False)
    return send_file(fn, as_attachment=True)


init()
threading.Thread(target=backup_loop, daemon=True).start()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=PORT, debug=False, threaded=True)
