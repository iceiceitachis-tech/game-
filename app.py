# -*- coding: utf-8 -*-
# ============ ตั้งค่าตรงนี้ (แก้เองได้) ============
ADMIN_USER = "1234"
ADMIN_PASS = "1234"
SECRET_KEY = "เปลี่ยนเป็นข้อความอะไรก็ได้ยาวๆ"
PORT = 5000
# ===================================================
# วิธีรัน:  pip install flask   แล้ว   python app.py   -> เปิด http://localhost:5000

import os, json, uuid, hmac, time, threading
from flask import Flask, request, jsonify, session, send_from_directory, Response

BASE = os.path.dirname(os.path.abspath(__file__))
UP = os.path.join(BASE, "uploads")
DB = os.path.join(BASE, "data.json")
os.makedirs(UP, exist_ok=True)
lock = threading.Lock()
app = Flask(__name__)
app.secret_key = SECRET_KEY
app.config["MAX_CONTENT_LENGTH"] = 300 * 1024 * 1024
EXT = {"jpg", "jpeg", "png", "gif", "webp", "bmp", "heic", "avif"}


def load():
    try:
        with open(DB, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"images": [], "texts": [], "layout": "grid"}


def save(d):
    with open(DB, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)


def admin_only(fn):
    def w(*a, **k):
        if not session.get("admin"):
            return jsonify(error="unauthorized"), 401
        return fn(*a, **k)
    w.__name__ = fn.__name__
    return w


@app.route("/")
def index():
    return Response(HTML, mimetype="text/html")


@app.route("/uploads/<path:n>")
def uploads(n):
    return send_from_directory(UP, n)


@app.route("/api/data")
def data():
    d = load()
    d["admin"] = bool(session.get("admin"))
    return jsonify(d)


@app.route("/api/login", methods=["POST"])
def login():
    j = request.get_json(silent=True) or {}
    time.sleep(0.4)
    ok = hmac.compare_digest(str(j.get("u", "")), ADMIN_USER) and hmac.compare_digest(str(j.get("p", "")), ADMIN_PASS)
    session["admin"] = ok
    return jsonify(ok=ok)


@app.route("/api/logout", methods=["POST"])
def logout():
    session.pop("admin", None)
    return jsonify(ok=True)


@app.route("/api/upload", methods=["POST"])
@admin_only
def upload():
    n = 0
    with lock:
        d = load()
        for f in request.files.getlist("files"):
            ext = (f.filename or "x.jpg").rsplit(".", 1)[-1].lower()
            if ext not in EXT:
                ext = "jpg"
            name = uuid.uuid4().hex + "." + ext
            f.save(os.path.join(UP, name))
            d["images"].append({"id": uuid.uuid4().hex, "file": name})
            n += 1
        save(d)
    return jsonify(ok=True, added=n)


@app.route("/api/text", methods=["POST"])
@admin_only
def add_text():
    t = ((request.get_json(silent=True) or {}).get("text") or "").strip()[:500]
    if t:
        with lock:
            d = load()
            d["texts"].append({"id": uuid.uuid4().hex, "text": t})
            save(d)
    return jsonify(ok=True)


@app.route("/api/delete", methods=["POST"])
@admin_only
def delete():
    j = request.get_json(silent=True) or {}
    i = j.get("id")
    with lock:
        d = load()
        for im in d["images"]:
            if im["id"] == i:
                try:
                    os.remove(os.path.join(UP, im["file"]))
                except OSError:
                    pass
        d["images"] = [x for x in d["images"] if x["id"] != i]
        d["texts"] = [x for x in d["texts"] if x["id"] != i]
        save(d)
    return jsonify(ok=True)


@app.route("/api/layout", methods=["POST"])
@admin_only
def layout():
    with lock:
        d = load()
        d["layout"] = str((request.get_json(silent=True) or {}).get("layout", "grid"))[:20]
        save(d)
    return jsonify(ok=True)


HTML = r'''<!DOCTYPE html>
<html lang="th"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>ลุงตึ๋งกระเทียมซิ่ง</title>
<link href="https://fonts.googleapis.com/css2?family=Prompt:wght@400;600;800&display=swap" rel="stylesheet">
<style>
:root{--g:#b6ff3b;--o:#ff8a1f;--p:#9b5cff;--bg:#120a24}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
body{margin:0;font-family:Prompt,sans-serif;color:#fff;background:radial-gradient(1200px 700px at 20% -10%,#3a1b7a 0,transparent 60%),radial-gradient(900px 600px at 100% 10%,#7a2b6e 0,transparent 55%),var(--bg);min-height:100vh;overflow-x:hidden}
.view{display:none}.view.on{display:block}
button{font:inherit;cursor:pointer;border:0;color:#fff}
.btn{padding:14px 26px;border-radius:999px;font-weight:600;font-size:1.05rem;background:linear-gradient(135deg,var(--o),#ff4f7b);box-shadow:0 8px 24px #ff4f7b55;transition:.2s}
.btn:active{transform:scale(.95)}.btn.g{background:linear-gradient(135deg,var(--g),#2ee59d);color:#10250a;box-shadow:0 8px 24px #b6ff3b44}
.btn.s{padding:9px 16px;font-size:.9rem}.btn.glass{background:#ffffff1f;box-shadow:none;backdrop-filter:blur(8px)}
/* splash */
#splash{min-height:100vh;display:none;align-items:center;justify-content:center;text-align:center;padding:24px;position:relative;overflow:hidden}
#splash.on{display:flex}
.fl{position:absolute;bottom:-60px;font-size:2rem;animation:up linear infinite;opacity:.5}
@keyframes up{to{transform:translateY(-115vh) rotate(360deg)}}
.card{position:relative;z-index:2;max-width:480px;width:100%;padding:34px 22px;border-radius:32px;background:#ffffff14;border:1px solid #ffffff30;backdrop-filter:blur(14px);box-shadow:0 20px 60px #0008}
.logo{font-size:5rem;animation:bob 2s ease-in-out infinite}
@keyframes bob{50%{transform:translateY(-12px) rotate(-6deg)}}
h1{margin:.2em 0;font-weight:800;font-size:2.2rem;background:linear-gradient(90deg,var(--g),var(--o),#ff4f7b);-webkit-background-clip:text;background-clip:text;color:transparent}
.stack{display:flex;flex-direction:column;gap:14px;margin-top:22px}
#hello{min-height:2.4em;font-size:1.25rem;font-weight:600;color:var(--g)}
/* home */
header{position:sticky;top:0;z-index:20;display:flex;justify-content:space-between;align-items:center;padding:12px 16px;background:#120a24cc;backdrop-filter:blur(12px);border-bottom:1px solid #ffffff20}
.brand{font-weight:800;font-size:1.15rem}
.wrap{max-width:1100px;margin:0 auto;padding:18px 14px 90px}
.hero{text-align:center;padding:10px 0 18px}
.hero p{opacity:.8;margin:.3em 0 1em}
.bar{display:flex;flex-wrap:wrap;gap:10px;justify-content:center;margin:12px 0;padding:12px;border-radius:20px;background:#b6ff3b18;border:1px dashed #b6ff3b88}
select{font:inherit;padding:9px 14px;border-radius:999px;border:0;background:#fff;color:#222}
.stage{position:relative;margin-top:14px;border-radius:28px;padding:10px;background:#ffffff0a;border:1px solid #ffffff1a}
.stage.flow{display:grid;grid-template-columns:repeat(auto-fill,minmax(125px,1fr));gap:12px;grid-auto-flow:dense}
.stage.flow .tile{position:relative;aspect-ratio:1}.stage.flow .tile.w{grid-column:span 2;grid-row:span 2}
.stage.free .tile{position:absolute}
.tile{border-radius:16px;overflow:hidden;cursor:pointer;box-shadow:0 6px 18px #0007;border:2px solid #ffffff55;transition:left .9s cubic-bezier(.2,.9,.3,1.2),top .9s cubic-bezier(.2,.9,.3,1.2),width .6s,height .6s,transform .9s;animation:pop .6s backwards}
@keyframes pop{from{opacity:0;transform:scale(.3)}}
.tile:hover{z-index:5;filter:brightness(1.15)}
.tile img{width:100%;height:100%;object-fit:cover;display:block}
.tile.t{display:flex;align-items:center;justify-content:center;text-align:center;padding:6px;font-weight:600;background:linear-gradient(135deg,var(--p),#ff4f7b);overflow:hidden;line-height:1.15;word-break:break-word}
.empty{text-align:center;padding:60px 10px;opacity:.7}
/* modal */
.modal{position:fixed;inset:0;z-index:50;background:#000b;display:none;align-items:center;justify-content:center;padding:18px}
.modal.on{display:flex}
.box{width:100%;max-width:380px;padding:24px;border-radius:26px;background:#1d1238;border:1px solid #ffffff30;text-align:center}
.box input,.box textarea{width:100%;margin:6px 0;padding:13px;border-radius:14px;border:0;font:inherit;background:#ffffff1f;color:#fff}
.box img{max-width:100%;max-height:60vh;border-radius:16px}
#lbtxt{font-size:1.4rem;font-weight:600;padding:20px;word-break:break-word}
.toast{position:fixed;left:50%;bottom:24px;transform:translateX(-50%);z-index:99;padding:12px 20px;border-radius:999px;background:var(--g);color:#10250a;font-weight:600;display:none}
/* game */
#game{position:fixed;inset:0;background:#0b0618;touch-action:none}
#cv{width:100%;height:100%;display:block}
.hud{position:fixed;top:0;left:0;right:0;display:flex;justify-content:space-between;align-items:center;padding:10px 14px;font-weight:800;font-size:1.1rem;pointer-events:none;text-shadow:0 2px 6px #000}
.hud button{pointer-events:auto}
.ctl{position:fixed;bottom:14px;left:0;right:0;display:flex;justify-content:space-between;padding:0 16px;pointer-events:none}
.ctl button{pointer-events:auto;width:72px;height:72px;border-radius:50%;font-size:1.8rem;background:#ffffff26;backdrop-filter:blur(6px);touch-action:none;user-select:none}
.ctl .fire{background:linear-gradient(135deg,var(--o),#ff4f7b);width:84px;height:84px}
</style></head><body>

<div id="splash" class="view on"></div>

<div id="home" class="view">
<header><div class="brand">🧄 ลุงตึ๋งกระเทียมซิ่ง</div>
<button class="btn s glass" id="adminBtn" onclick="adminClick()">🔐 เข้าระบบ Admin</button></header>
<div class="wrap">
<div class="hero"><h1>ศูนย์รวมรูปภาพ &amp; ข้อความ</h1><p>ดูภาพเก๋ๆ แล้วมาเล่นเกมยิงกันเลย!</p>
<button class="btn g" onclick="startGame()">🎮 เล่นเกม</button></div>
<div class="bar" id="adminBar" style="display:none">
<button class="btn s" onclick="$('#file').click()">➕ เพิ่มรูปภาพ</button>
<button class="btn s" onclick="openM('#txtM')">✍️ เพิ่มข้อความ</button>
<select id="layoutSel" onchange="setLayout(this.value)"></select>
<button class="btn s glass" onclick="logout()">ออกจากระบบ</button>
<input type="file" id="file" accept="image/*" multiple hidden></div>
<div class="stage flow" id="stage"></div>
</div></div>

<div id="game" class="view">
<canvas id="cv"></canvas>
<div class="hud"><span>⭐ <b id="sc">0</b> &nbsp;🏆 <b id="best">0</b></span><span id="lives"></span><button class="btn s glass" onclick="exitGame()">✖ ออก</button></div>
<div class="ctl"><button id="bL">◀</button><button id="bF" class="fire">🔥</button><button id="bR">▶</button></div>
</div>

<div class="modal" id="loginM"><div class="box"><h2>🔐 เข้าระบบ Admin</h2>
<input id="u" placeholder="ชื่อผู้ใช้" autocomplete="username"><input id="p" type="password" placeholder="รหัสผ่าน" autocomplete="current-password">
<div id="lerr" style="color:#ff7b7b;min-height:1.4em"></div>
<button class="btn g" onclick="doLogin()">เข้าสู่ระบบ</button> <button class="btn glass s" onclick="closeM('#loginM')">ยกเลิก</button></div></div>
<div class="modal" id="txtM"><div class="box"><h2>✍️ เพิ่มข้อความ</h2><textarea id="tx" rows="4" placeholder="พิมพ์ข้อความ..."></textarea>
<button class="btn g" onclick="addText()">เพิ่ม</button> <button class="btn glass s" onclick="closeM('#txtM')">ยกเลิก</button></div></div>
<div class="modal" id="lb" onclick="if(event.target===this)closeM('#lb')"><div class="box" style="max-width:600px"><div id="lbc"></div>
<button class="btn glass s" id="delBtn" style="display:none;margin-top:12px;background:#ff3b5c">🗑 ลบ</button>
<button class="btn glass s" style="margin-top:12px" onclick="closeM('#lb')">ปิด</button></div></div>
<div class="toast" id="toast"></div>

<script>
const $=s=>document.querySelector(s);
const S={images:[],texts:[],layout:'grid',admin:false};
const LAYOUTS=[['grid','▦ ตารางเรียบร้อย'],['mosaic','🧱 โมเสก'],['flower','🌸 ดอกไม้'],['heart','❤️ หัวใจ'],['car','🚗 รถยนต์'],['circle','⭕ วงกลม'],['star','⭐ ดาว'],['spiral','🌀 เกลียว'],['wave','🌊 คลื่น'],['scatter','✨ กระจัดกระจาย']];
$('#layoutSel').innerHTML=LAYOUTS.map(l=>`<option value="${l[0]}">${l[1]}</option>`).join('');
const openM=s=>$(s).classList.add('on'),closeM=s=>$(s).classList.remove('on');
function toast(t){const e=$('#toast');e.textContent=t;e.style.display='block';clearTimeout(e._t);e._t=setTimeout(()=>e.style.display='none',2200)}
function show(v){document.querySelectorAll('.view').forEach(e=>e.classList.remove('on'));$('#'+v).classList.add('on');if(v==='home')place()}
const post=(u,b)=>fetch(u,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b||{})}).then(r=>r.json());

/* splash */
(function(){
 let f='';for(let i=0;i<18;i++)f+=`<span class="fl" style="left:${Math.random()*100}%;animation-duration:${6+Math.random()*8}s;animation-delay:${-Math.random()*10}s">${['🧄','🏍️','✨','🔥'][i%4]}</span>`;
 $('#splash').innerHTML=f+`<div class="card"><div class="logo">🧄</div><h1>ลุงตึ๋งกระเทียมซิ่ง</h1><div id="hello"></div>
 <div class="stack"><button class="btn" onclick="hi()">👋 สวัสดี ลุงตึ๋งกระเทียมซิ่ง สวัสดีค่ะ/ครับ</button>
 <button class="btn g" onclick="show('home')">เข้าสู่เว็บไซต์ →</button></div></div>`;
})();
function hi(){$('#hello').textContent='🙏 ลุงตึ๋งกระเทียมซิ่ง สวัสดีค่ะ/ครับ 🧄';
 for(let i=0;i<24;i++){const s=document.createElement('span');s.className='fl';s.textContent=['🧄','🎉','💚','🔥'][i%4];s.style.cssText=`left:${Math.random()*100}%;animation-duration:${2+Math.random()*2}s;opacity:.9`;$('#splash').appendChild(s);setTimeout(()=>s.remove(),4200)}}

/* data */
async function load(){const d=await fetch('/api/data').then(r=>r.json());Object.assign(S,d);build();adminUI()}
function adminUI(){$('#adminBar').style.display=S.admin?'flex':'none';$('#adminBtn').textContent=S.admin?'✅ Admin':'🔐 เข้าระบบ Admin';$('#layoutSel').value=S.layout}
function adminClick(){S.admin?window.scrollTo({top:0,behavior:'smooth'}):openM('#loginM')}
async function doLogin(){const r=await post('/api/login',{u:$('#u').value,p:$('#p').value});
 if(r.ok){closeM('#loginM');$('#p').value='';toast('เข้าสู่ระบบแล้ว ✅');load()}else $('#lerr').textContent='ชื่อหรือรหัสไม่ถูกต้อง'}
async function logout(){await post('/api/logout');load()}
async function setLayout(v){S.layout=v;place();await post('/api/layout',{layout:v})}
async function addText(){const t=$('#tx').value.trim();if(!t)return;await post('/api/text',{text:t});$('#tx').value='';closeM('#txtM');load()}

/* upload (ย่อรูปก่อนส่ง ให้เร็วบนมือถือ) */
async function shrink(f){if(f.type==='image/gif')return f;try{const b=await createImageBitmap(f),k=Math.min(1,1600/Math.max(b.width,b.height)),c=document.createElement('canvas');
 c.width=b.width*k;c.height=b.height*k;c.getContext('2d').drawImage(b,0,0,c.width,c.height);
 const bl=await new Promise(r=>c.toBlob(r,'image/jpeg',.86));return new File([bl],'p.jpg',{type:'image/jpeg'})}catch(e){return f}}
$('#file').onchange=async e=>{const fs=[...e.target.files];let n=0;
 for(const f of fs){toast(`กำลังอัปโหลด ${++n}/${fs.length}...`);const fd=new FormData();fd.append('files',await shrink(f));await fetch('/api/upload',{method:'POST',body:fd})}
 e.target.value='';toast('เพิ่มรูปเรียบร้อย 🎉');load()};

/* tiles */
let items=[];
function build(){items=[...S.images.map(i=>({id:i.id,src:'/uploads/'+i.file})),...S.texts.map(t=>({id:t.id,text:t.text}))];
 const st=$('#stage');st.innerHTML='';
 if(!items.length){st.className='stage flow';st.innerHTML='<div class="empty" style="grid-column:1/-1">🧄 ยังไม่มีรูปภาพ<br>เข้าระบบ Admin เพื่อเพิ่มรูปได้เลย</div>';return}
 items.forEach((it,i)=>{const d=document.createElement('div');d.className='tile'+(it.text?' t':'');
  if(it.text)d.innerHTML='<span></span>',d.firstChild.textContent=it.text;else d.innerHTML=`<img src="${it.src}" loading="lazy" alt="">`;
  d.onclick=()=>lightbox(it);st.appendChild(d)});place()}
function lightbox(it){$('#lbc').innerHTML=it.text?'<div id="lbtxt"></div>':`<img src="${it.src}">`;if(it.text)$('#lbtxt').textContent=it.text;
 const b=$('#delBtn');b.style.display=S.admin?'inline-block':'none';b.onclick=async()=>{if(confirm('ลบอันนี้?')){await post('/api/delete',{id:it.id});closeM('#lb');load()}};openM('#lb')}

/* shapes (หน่วย 0..1) */
const circ=(cx,cy,r,n=90)=>Array.from({length:n+1},(_,i)=>{const a=i/n*Math.PI*2;return[cx+r*Math.cos(a),cy+r*Math.sin(a)]});
const sc=(p,k)=>p.map(([x,y])=>[.5+(x-.5)*k,.5+(y-.5)*k]);
const rings=(p,n)=>{const k=Math.max(1,Math.ceil(n/20));return Array.from({length:k},(_,i)=>sc(p,1-i*(.62/k)))};
function shape(L,n){
 const T=a=>a;
 if(L==='circle')return rings(circ(.5,.5,.46),n);
 if(L==='heart'){const p=[];for(let i=0;i<=140;i++){const t=i/140*Math.PI*2;p.push([.5+16*Math.sin(t)**3/36,.46-(13*Math.cos(t)-5*Math.cos(2*t)-2*Math.cos(3*t)-Math.cos(4*t))/36])}return rings(p,n)}
 if(L==='star'){const p=[];for(let i=0;i<=10;i++){const r=i%2?.2:.5,a=-Math.PI/2+i*Math.PI/5;p.push([.5+r*Math.cos(a),.54+r*Math.sin(a)])}return rings(p,n)}
 if(L==='flower'){const p=[];for(let i=0;i<=360;i++){const a=i/360*Math.PI*2,r=.47*Math.abs(Math.cos(3*a));p.push([.5+r*Math.cos(a),.5+r*Math.sin(a)])}return[...rings(p,n),circ(.5,.5,.06,30)]}
 if(L==='spiral'){const p=[];for(let i=0;i<=300;i++){const t=i/300,a=t*Math.PI*6,r=.04+.44*t;p.push([.5+r*Math.cos(a),.5+r*Math.sin(a)])}return[p]}
 if(L==='wave'){return[.25,.5,.75].map((y,j)=>Array.from({length:101},(_,i)=>{const x=i/100;return[.05+x*.9,y+.09*Math.sin(x*Math.PI*4+j)]}))}
 if(L==='car'){const body=[[.04,.6],[.04,.44],[.2,.4],[.3,.2],[.64,.2],[.76,.4],[.96,.45],[.96,.6],[.04,.6]];
  const win=[[.31,.4],[.35,.26],[.5,.26],[.5,.4],[.31,.4]],win2=[[.54,.4],[.54,.26],[.62,.26],[.7,.4],[.54,.4]];
  return[body,win,win2,circ(.25,.64,.1,40),circ(.75,.64,.1,40)]}
 return[]}
function sample(paths,n){const segs=[];let Lt=0;paths.forEach(p=>{for(let i=1;i<p.length;i++){const d=Math.hypot(p[i][0]-p[i-1][0],p[i][1]-p[i-1][1]);segs.push([p[i-1],p[i],d]);Lt+=d}});
 const step=Lt/n,out=[];let t=step/2,acc=0;for(const[a,b,d]of segs){while(out.length<n&&t<=acc+d){const f=(t-acc)/d;out.push([a[0]+(b[0]-a[0])*f,a[1]+(b[1]-a[1])*f]);t+=step}acc+=d}
 while(out.length<n)out.push(out[out.length-1]||[.5,.5]);return{pts:out,step}}
const rnd=s=>()=>(s=(s*16807)%2147483647)/2147483647;

function place(){const st=$('#stage'),T=[...st.querySelectorAll('.tile')],n=T.length;if(!n)return;
 const L=S.layout;
 if(L==='grid'||L==='mosaic'){st.className='stage flow';st.style.height='';T.forEach((t,i)=>{t.style.cssText='';t.classList.toggle('w',L==='mosaic'&&i%5===0)});return}
 const W=st.clientWidth-20;if(W<50)return;
 const H=Math.round(W*({car:.78,wave:.95}[L]||1.05));st.className='stage free';st.style.height=H+'px';
 T.forEach(t=>t.classList.remove('w'));
 let pos,size;
 if(L==='scatter'){const r=rnd(12345);size=Math.max(54,Math.min(130,Math.sqrt(W*H/n)*.95));pos=T.map(()=>[r()*(W-size),r()*(H-size),(r()-.5)*30])}
 else{const{pts,step}=sample(shape(L,n),n);size=Math.max(40,Math.min(150,step*W*.9*1.35));
  pos=pts.map(([x,y])=>[W/2+(x-.5)*W*.9-size/2,y*W*.9+(H-W*.9)/2-size/2,0])}
 T.forEach((t,i)=>{const[x,y,r]=pos[i];t.style.cssText=`left:${x+10}px;top:${y+10}px;width:${size}px;height:${size}px;transform:rotate(${r}deg);transition-delay:${Math.min(i*12,500)}ms;animation:none;border-radius:${L==='circle'||L==='flower'?'50%':'16px'}`;
  if(t.classList.contains('t'))t.style.fontSize=Math.max(8,size*.15)+'px'})}
addEventListener('resize',()=>{if($('#home').classList.contains('on'))place()});

/* ===== GAME ===== */
const G={run:false,keys:{},hold:{}};
function startGame(){show('game');const cv=$('#cv'),x=cv.getContext('2d');let W,H,dpr=Math.min(devicePixelRatio||1,2);
 const rs=()=>{W=innerWidth;H=innerHeight;cv.width=W*dpr;cv.height=H*dpr;x.setTransform(dpr,0,0,dpr,0,0)};rs();G.rs=rs;addEventListener('resize',rs);
 const imgs=S.images.map(i=>{const m=new Image();m.src='/uploads/'+i.file;return m});
 let sc=0,lives=3,best=+localStorage.getItem('lungBest')||0,en=[],bl=[],pt=[],pl={x:W/2},cd=0,sp=0,last=performance.now(),over=false;
 const stars=Array.from({length:60},()=>[Math.random(),Math.random(),Math.random()*1.6+.3]);
 G.run=true;G.reset=()=>{sc=0;lives=3;en=[];bl=[];pt=[];over=false;hud()};
 const hud=()=>{$('#sc').textContent=sc;$('#best').textContent=best;$('#lives').textContent='❤️'.repeat(Math.max(lives,0))};hud();
 const R=()=>Math.max(26,Math.min(50,W*.075));
 function spawn(){const r=R()*(.8+Math.random()*.4);en.push({x:r+Math.random()*(W-2*r),y:-r,r,vy:70+Math.min(sc,1500)*.12+Math.random()*50,ph:Math.random()*6,img:imgs.length?imgs[Math.random()*imgs.length|0]:null,hue:Math.random()*360})}
 function fire(){bl.push({x:pl.x,y:H-130});}
 function boom(e){for(let i=0;i<14;i++){const a=Math.random()*6.28,v=80+Math.random()*180;pt.push({x:e.x,y:e.y,vx:Math.cos(a)*v,vy:Math.sin(a)*v,l:.6,c:Math.random()<.5?'#b6ff3b':'#ff8a1f'})}}
 function loop(now){if(!G.run)return;const dt=Math.min((now-last)/1000,.05);last=now;
  if(!over){const mv=(G.keys.ArrowRight||G.keys.d||G.hold.R?1:0)-(G.keys.ArrowLeft||G.keys.a||G.hold.L?1:0);pl.x=Math.max(30,Math.min(W-30,pl.x+mv*560*dt));
   cd-=dt;if((G.keys[' ']||G.hold.F||G.touch)&&cd<=0){fire();cd=.17}
   sp-=dt;if(sp<=0){spawn();sp=Math.max(.35,1.1-sc/1500)}
   en.forEach(e=>{e.y+=e.vy*dt;e.ph+=dt*2;e.dx=Math.sin(e.ph)*18});
   bl.forEach(b=>b.y-=900*dt);
   bl.forEach(b=>en.forEach(e=>{if(!b.d&&!e.d&&Math.hypot(b.x-(e.x+e.dx),b.y-e.y)<e.r+6){b.d=e.d=1;sc+=10;boom({x:e.x+e.dx,y:e.y});hud()}}));
   en.forEach(e=>{if(!e.d&&e.y-e.r>H-100){e.d=1;lives--;hud();if(lives<=0){over=true;if(sc>best){best=sc;localStorage.setItem('lungBest',best)}hud()}}});
   en=en.filter(e=>!e.d);bl=bl.filter(b=>!b.d&&b.y>-20)}
  pt.forEach(p=>{p.x+=p.vx*dt;p.y+=p.vy*dt;p.l-=dt});pt=pt.filter(p=>p.l>0);
  const g=x.createLinearGradient(0,0,0,H);g.addColorStop(0,'#0b0618');g.addColorStop(1,'#2a1050');x.fillStyle=g;x.fillRect(0,0,W,H);
  x.fillStyle='#fff';stars.forEach(s=>{s[1]=(s[1]+s[2]*dt*.05)%1;x.globalAlpha=.3+s[2]*.3;x.fillRect(s[0]*W,s[1]*H,s[2],s[2])});x.globalAlpha=1;
  en.forEach(e=>{const cx=e.x+e.dx;x.save();x.beginPath();x.arc(cx,e.y,e.r,0,6.28);x.clip();
   if(e.img&&e.img.complete&&e.img.naturalWidth){const m=e.img,k=Math.max(2*e.r/m.naturalWidth,2*e.r/m.naturalHeight),w=m.naturalWidth*k,h=m.naturalHeight*k;x.drawImage(m,cx-w/2,e.y-h/2,w,h)}
   else{x.fillStyle='#2b6b2b';x.fill();x.font=e.r*1.4+'px serif';x.textAlign='center';x.textBaseline='middle';x.fillText('🧄',cx,e.y+2)}
   x.restore();x.lineWidth=4;x.strokeStyle=`hsl(${e.hue},90%,60%)`;x.beginPath();x.arc(cx,e.y,e.r,0,6.28);x.stroke()});
  x.shadowColor='#b6ff3b';x.shadowBlur=12;x.fillStyle='#d8ff7a';bl.forEach(b=>x.fillRect(b.x-3,b.y-12,6,20));x.shadowBlur=0;
  pt.forEach(p=>{x.globalAlpha=p.l/.6;x.fillStyle=p.c;x.fillRect(p.x,p.y,4,4)});x.globalAlpha=1;
  const gy=H-110;x.fillStyle='#ff8a1f';x.fillRect(pl.x-8,gy-30,16,40);x.fillStyle='#ffd37a';x.fillRect(pl.x-4,gy-38,8,12);
  x.fillStyle='#9b5cff';x.beginPath();x.roundRect(pl.x-34,gy+4,68,26,10);x.fill();x.fillStyle='#b6ff3b';x.beginPath();x.arc(pl.x,gy+17,7,0,6.28);x.fill();
  x.strokeStyle='#ff4f7b66';x.setLineDash([6,8]);x.beginPath();x.moveTo(0,H-100);x.lineTo(W,H-100);x.stroke();x.setLineDash([]);
  if(over){x.fillStyle='#000a';x.fillRect(0,0,W,H);x.fillStyle='#fff';x.textAlign='center';x.font='800 38px Prompt';x.fillText('จบเกม! 💥',W/2,H/2-40);x.font='600 24px Prompt';x.fillText('คะแนน '+sc+'   สูงสุด '+best,W/2,H/2);x.fillStyle='#b6ff3b';x.font='600 20px Prompt';x.fillText('แตะหน้าจอเพื่อเล่นใหม่',W/2,H/2+44)}
  requestAnimationFrame(loop)}
 cv.onpointerdown=e=>{if(over){G.reset();return}G.touch=true;pl.x=e.clientX;cv.setPointerCapture(e.pointerId)};
 cv.onpointermove=e=>{if(G.touch)pl.x=Math.max(30,Math.min(W-30,e.clientX))};
 cv.onpointerup=cv.onpointercancel=()=>G.touch=false;
 requestAnimationFrame(t=>{last=t;loop(t)})}
function exitGame(){G.run=false;G.touch=false;removeEventListener('resize',G.rs);show('home')}
addEventListener('keydown',e=>{G.keys[e.key.length===1?e.key.toLowerCase():e.key]=1;if(G.run&&[' ','ArrowLeft','ArrowRight'].includes(e.key))e.preventDefault()});
addEventListener('keyup',e=>{G.keys[e.key.length===1?e.key.toLowerCase():e.key]=0});
[['bL','L'],['bR','R'],['bF','F']].forEach(([id,k])=>{const b=$('#'+id);b.onpointerdown=e=>{G.hold[k]=1;b.setPointerCapture(e.pointerId)};b.onpointerup=b.onpointercancel=()=>G.hold[k]=0;b.oncontextmenu=e=>e.preventDefault()});
load();
</script></body></html>'''

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=PORT, debug=False)
